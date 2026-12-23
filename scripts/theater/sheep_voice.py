"""Local, duration-preserving sheep voice postprocessing for the theater."""

import json
import os
from pathlib import Path
import sys
import tempfile

import numpy as np
import soundfile as sf
from scipy.ndimage import gaussian_filter1d, uniform_filter1d
from scipy.signal import iirpeak, lfilter, resample_poly, butter, sosfilt

sys.path.insert(
    0, str(Path(__file__).resolve().parents[2] / ".runtime/index-tts/qwen/pm")
)
import parselmouth as pm
from parselmouth.praat import call

RATE = 24000


def rms(x):
    return np.sqrt(np.mean(x**2))


def reference(path):
    raw, sr = sf.read(path)
    return sosfilt(
        butter(3, [125, 4300], btype="bandpass", fs=RATE, output="sos"),
        resample_poly(raw, RATE, sr),
    )


def transform(x, raw, depth=3.65, mix=0.135):
    if len(x) < RATE * 0.08 or rms(x) < 1e-6:
        return x
    man = call(pm.Sound(x, RATE), "To Manipulation", 0.005, 65, 310)
    tier = call(man, "Extract pitch tier")
    n = call(tier, "Get number of points")
    if n < 2:
        return x
    t = np.array([call(tier, "Get time from index", i + 1) for i in range(n)])
    f = np.array([call(tier, "Get value at index", i + 1) for i in range(n)])
    v = np.zeros_like(x)
    v[np.rint(t * RATE).astype(int).clip(0, len(v) - 1)] = 1
    time = np.arange(len(x)) / RATE
    # Gate vibrato on sustained voicing. Avoid moving consonants and pauses.
    mask = np.clip(gaussian_filter1d(v, RATE * 0.024) * RATE * 0.005, 0, 1)
    phase = (
        2 * np.pi * 6.3 * time
        + 0.6 * np.sin(2 * np.pi * 1.1 * time)
        + 0.24 * np.sin(2 * np.pi * 2.5 * time)
    )
    amount = mask * (0.77 + 0.23 * np.cos(time * 2 * np.pi * 1.4))
    target = f * 2 ** (np.interp(t, time, 6 + depth * amount * np.sin(phase)) / 12)
    call(tier, "Remove points between", 0, len(x) / RATE)
    for sec, hz in zip(t, target):
        call(tier, "Add point", sec, hz)
    call([tier, man], "Replace pitch tier")
    y = call(man, "Get resynthesis (overlap-add)").values[0]
    b, a = iirpeak(1130, 2.3, fs=RATE)
    y = (y + 0.83 * mask * lfilter(b, a, y)) * (1 - 0.26 * amount * (1 + np.cos(phase)))
    # Follow each voiced phrase with a crossfaded loop of the same ewe call.
    ratio = gaussian_filter1d(
        np.clip(np.interp(time, t, target) / 172, 0.72, 1.62), 0.009 * RATE
    )
    energy = lambda a: np.sqrt(
        np.maximum(0, uniform_filter1d(a * a, round(0.05 * RATE)))
    )
    clip = raw[round(1.24 * RATE) : round(1.94 * RATE)].copy()
    fade = round(0.08 * RATE)
    ramp = np.linspace(0, 1, fade)
    clip[:fade] = clip[:fade] * ramp + clip[-fade:] * (1 - ramp)
    clip = clip[:-fade]
    idx = np.cumsum(ratio) % len(clip)
    layer = np.interp(idx, np.arange(len(clip)), clip)
    layer = layer / np.maximum(0.035, energy(layer)) * energy(y) * mask
    # Limit gain for whispers or lines with very little voiced material.
    y = y + layer * min(0.4, mix * rms(y) / max(rms(layer), 1e-8))
    return y * min(0.91 / max(abs(y).max(), 1e-8), 0.084 / max(rms(y), 1e-8))


def main():
    settings, jobs = json.load(sys.stdin)
    raw = reference(settings["sample"])
    for src, dst in jobs:
        x, s = sf.read(src)
        if s != RATE or x.ndim != 1:
            raise ValueError("白羊变声需要 24 kHz 单声道")
        y = transform(x, raw, settings["depth"], settings["mix"])
        if len(y) != len(x) or not np.isfinite(y).all() or rms(y) < 1e-6:
            raise ValueError("白羊变声失败")
        with tempfile.TemporaryDirectory(dir=Path(dst).parent) as d:
            temp = Path(d) / "out.wav"
            sf.write(temp, y, s, subtype="PCM_16")
            os.replace(temp, dst)


if __name__ == "__main__":
    main()
