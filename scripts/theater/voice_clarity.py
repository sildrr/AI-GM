"""Controlled listening tests for a reviewed feature timeline, at 24 kHz mono."""

from pathlib import Path
import json
import subprocess

import numpy as np
from scipy.signal import butter, sosfilt, sosfiltfilt
from scipy.ndimage import uniform_filter1d, gaussian_filter1d
import soundfile as sf

RATE = 24000


def articulate(x):
    """Attenuate dominant sibilants locally without shelving all consonants."""

    def band(cut, mode):
        return butter(2, cut, fs=RATE, btype=mode, output="sos")

    def power(y):
        return uniform_filter1d(y * y, 480).clip(min=0)

    x = sosfilt(band(92, "high"), x)
    high = sosfiltfilt(band(4800, "high"), x)
    # De-ess only when the upper band dominates a voiced frame.
    ratio = power(high) / (power(x) + 1e-6)
    attenuation = gaussian_filter1d(np.clip((ratio - 0.12) * 0.65, 0, 0.36), 84)
    body = sosfiltfilt(band([240, 850], "bandpass"), x)
    return x + 0.14 * body - attenuation * high


def take(path):
    x, s = sf.read(path)
    if s != RATE or x.ndim != 1:
        raise ValueError(path)
    voice = np.flatnonzero(
        uniform_filter1d(x * x, 360) > max(1e-6, x.dot(x) / len(x) * 0.001)
    )
    a = max(0, voice[0] - 960)
    b = min(len(x), voice[-1] + 1200)
    x = x[a:b].copy()
    x[:168] *= np.linspace(0, 1, 168)
    x[-264:] *= np.linspace(1, 0, 264)
    return x


def master(x, ff, tempo=1):
    cmd = [
        ff,
        "-v",
        "error",
        "-f",
        "f32le",
        "-ar",
        str(RATE),
        "-ac",
        "1",
        "-i",
        "-",
        "-af",
        f"atempo={tempo},loudnorm=I=-17:LRA=8:TP=-2",
        "-ar",
        str(RATE),
        "-f",
        "f32le",
        "-",
    ]
    return np.frombuffer(
        subprocess.check_output(cmd, input=x.astype("<f4").tobytes()), "<f4"
    )


def audition(work, ff):
    rows = json.loads((work / "timing.json").read_text())
    stem = np.memmap(work / "speech.pcm", dtype="<i2", mode="r")
    q = work / "clarity"
    out = work.parents[1] / "exports"
    for test in json.loads((q / "select.json").read_text()):
        audio = []
        marks = []
        for i, variants in test["items"]:
            row = rows[i]
            for v in variants:
                marks.append((round(sum(map(len, audio)) / RATE, 2), i, v, row["text"]))
                if v == "original":
                    x = (
                        stem[1000 * row["start"] : 1000 * row["end"]].astype("f")
                        / 32768
                    )
                    x = x[: np.flatnonzero(abs(x) > 0.002)[-1] + 600]
                else:
                    parts = []
                    for j, file in enumerate(v.split("+")):
                        if j:
                            parts.append(np.zeros(2400))
                        parts.append(take(q / f"{i}-{file}.wav"))
                    x = np.concatenate(parts)
                    if row["role"] == "gemini":
                        x = articulate(x)
                audio.extend([master(x, ff), np.zeros(11040)])
            audio.append(np.zeros(9200))
        dest = out / test["name"]
        sf.write(dest.with_suffix(".wav"), np.concatenate(audio), RATE)
        dest.with_suffix(".txt").write_text(
            "\n".join(
                f'{t:06.2f}  {rows[i]["actor"]}  {v}  {s}' for t, i, v, s in marks
            )
        )


if __name__ == "__main__":
    import sys

    audition(Path(sys.argv[1]), sys.argv[2])
