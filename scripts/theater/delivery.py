"""Phrase-level IndexTTS retakes with the original cast. Run in the voice environment."""

import argparse
import json
from pathlib import Path
import re
import sys

import numpy as np
import soundfile as sf
from scipy.ndimage import uniform_filter1d
from .dub import RATE, HERE

sys.path.insert(0, str(HERE.resolve().parents[1] / ".runtime/index-tts/qwen/pm"))
import parselmouth as pm
from parselmouth.praat import call


def phrasing(x, text, focus, ending):
    # Find a soft emphasis window in voiced time; never shift the whole speaker.
    energy = np.sqrt(np.maximum(uniform_filter1d(x * x, 480), 0))
    voiced = np.flatnonzero(energy > max(0.003, energy.max() * 0.038))
    if not len(voiced):
        raise ValueError("合成结果无有效人声")
    start = max(0, voiced[0] - 960)
    end = min(len(x), voiced[-1] + 1200)
    x = x[start:end]
    voiced = voiced - start
    units = lambda s: len(re.findall("[一-鿿]|[A-Za-z]+", s))
    first = text.index(focus)
    weight = units(text[:first]) + 0.5 * units(focus)
    midpoint = (
        voiced[min(len(voiced) - 1, int(len(voiced) * weight / units(text)))] / RATE
    )
    time = np.arange(len(x)) / RATE
    width = min(0.34, 0.09 + 0.055 * units(focus))

    def stress(t):
        return np.exp(-0.5 * ((t - midpoint) / width) ** 2)

    man = call(pm.Sound(x, RATE), "To Manipulation", 0.005, 100, 530)
    tier = call(man, "Extract pitch tier")
    count = call(tier, "Get number of points")
    if count > 4:
        t = np.array([call(tier, "Get time from index", i + 1) for i in range(count)])
        pitches = np.array(
            [call(tier, "Get value at index", i + 1) for i in range(count)]
        )
        # Keep local tonal contours, tilt only the phrase ending.
        shape = 0.72 * stress(t) + ending * np.clip(1 - (t[-1] - t) / 0.38, 0, 1) ** 2
        call(tier, "Remove points between", 0, len(x) / RATE)
        for sec, hz in zip(t, pitches * 2 ** (shape.clip(-1.4, 1.4) / 12)):
            call(tier, "Add point", sec, hz)
        call([tier, man], "Replace pitch tier")
        y = call(man, "Get resynthesis (overlap-add)").values[0]
        if len(x) == len(y):
            x = y
    x = x * 10 ** (0.085 * stress(time))
    x *= np.minimum(1, np.minimum(time, time[-1] - time) / 0.009)
    return x * min(0.115 / np.mean(x * x) ** 0.5, 0.92 / np.max(abs(x)))


def assemble(work):
    jobs = json.loads((work / "lines.json").read_text())
    cut = json.loads((work / "cut.json").read_text())
    for i, job in enumerate(jobs):
        if not job.get("delivery"):
            continue
        parts = []
        for k, (text, pause, focus, ending) in enumerate(job["delivery"]):
            x, s = sf.read(work / f"raw/{i:02}-{k}.wav")
            if s != RATE or x.ndim != 1:
                raise ValueError("需要 24 kHz 单声道音频")
            clip = phrasing(x, text, focus, ending)
            parts.extend([clip, np.zeros(round(pause * RATE / 1000))])
            if k == 0 and cut.get("replay", {}).get("from") == i:
                cut["replay"]["stop"] = len(clip) / RATE
        sf.write(work / f"takes/{i:02}-0.wav", np.concatenate(parts), RATE)
    (work / "cut.json").write_text(json.dumps(cut, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("work", type=Path)
    assemble(parser.parse_args().work)
