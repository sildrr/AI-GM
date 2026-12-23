"""Optional, non-destructive second pass over a scored episode."""

import hashlib
import json
import math
import subprocess
import wave
from array import array

from . import dub


def take(parts, cache, tempo, presence):
    """Use short, separately performed clauses. Never overwrite the source recordings."""
    from .export import encoder

    digest = hashlib.sha256(json.dumps([tempo, presence, "take-v1"]).encode())
    samples = array("h")
    for path, pause in parts:
        fragment = dub.read_audio(path)
        digest.update(hashlib.sha256(fragment.tobytes()).digest())
        digest.update(str(pause).encode())
        samples.extend(fragment)
        samples.extend([0] * (pause * 24))
    path = cache / (digest.hexdigest() + ".wav")
    if not path.exists():
        filters = ["highpass=f=80"]
        if presence:
            filters.extend(
                ["equalizer=f=300:t=q:w=1:g=-1.5", "equalizer=f=3000:t=q:w=1:g=2.2"]
            )
        if tempo != 1:
            filters.append(f"atempo={tempo}")
        filters.append("alimiter=limit=0.94:level=0:latency=1")
        pcm = subprocess.run(
            [
                encoder(),
                "-loglevel",
                "error",
                "-f",
                "s16le",
                "-ar",
                "24000",
                "-ac",
                "1",
                "-i",
                "pipe:0",
                "-af",
                ",".join(filters),
                "-f",
                "s16le",
                "pipe:1",
            ],
            input=samples.tobytes(),
            stdout=subprocess.PIPE,
            check=True,
        ).stdout
        with wave.open(str(path), "wb") as out:
            out.setparams((1, 2, 24000, 0, "NONE", ""))
            out.writeframes(pcm)
    return dub.measure(path, True)


def direct(rows, cache, path):
    """Cue changes persist until the next marker. Match by source, not final cut position."""
    plan = json.loads(path.read_text())
    at = 0
    track = None
    for r in rows:
        key = r["refs"][0]
        track = plan.get("music", {}).get(key, track)
        if track:
            r["music"] = track
        duration = r["end"] - r["start"]
        if r["samples"]:
            setting = plan.get("roles", {}).get(r["role"], {})
            override = plan.get("takes", {}).get(r["line"], {})
            if setting or override:
                settings = {**setting, **override}
                parts = [
                    (path.parent / name, pause)
                    for name, pause in settings.get("files", [])
                ]
                if not parts:
                    parts = [(cache / r["file"], 0)]
                file, n, gain, _ = take(
                    parts,
                    cache,
                    settings.get("tempo", 1),
                    settings.get("presence", False),
                )
                r.update(file=file, samples=n, gain=gain * settings.get("gain", 1))
                duration = math.ceil(
                    (n + r["lead"] + 24 * settings.get("tail_ms", 180)) / dub.STEP
                )
        r.update(start=at, end=at + duration)
        at += duration
    return rows
