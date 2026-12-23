"""Turn a reviewed editorial script into a scored, source-linked shot list."""

import json
import re
import wave
from . import dub


def phrases(text):
    line = ""
    for bit in re.findall(
        r"[^，。！？；、：…]+[，。！？；、：…”」]*", text.replace("**", "")
    ):
        if line and len(line + bit) > 43:
            yield line
            line = ""
        line += bit
    if line:
        yield line


def voice(b, plan):
    name = b["speaker"]
    if name == "解说":
        return "host"
    change = plan.get("voice_changes", {}).get(name)
    if change and b.get("scene", 0) >= change[0]:
        return change[1]
    if name in plan.get("voices", {}):
        return plan["voices"][name]
    return (
        name.lower()
        if name.lower() in ("deepseek", "claude", "gemini", "gpt", "dm")
        else "npc"
    )


def lines(script, plan):
    rows = []
    for i, c in enumerate(script["chapters"]):
        for b in c["beats"]:
            if b["kind"] == "visual":
                continue
            for part in phrases(b["text"]):
                rows.append(
                    dict(
                        index=len(rows),
                        line=part,
                        actor=b["speaker"],
                        role=voice(b, plan),
                        cast_voice=voice(b, plan),
                        scene=i + 1,
                        chapter=c["title"],
                        kind=b["kind"],
                        refs=b["refs"],
                        source_scene=b.get("scene"),
                        events=[],
                    )
                )
    return rows


def record(script, work, plan):
    config = json.loads((dub.HERE / "audio/voices.json").read_text())
    config["index_tts"]["roles"].append("host")
    config["index_tts"]["aliases"]["host"] = "scholar"
    config["index_tts"]["pronunciations"].update(
        {"Lv.5": "五级", "一行字": "一hang2字"}
    )
    return dub.score(lines(script, plan), work / "speech", config)


def assemble(script, work, plan):
    """Place visual inserts on their own beats. Timing units are 1/24 second."""
    raw = iter(record(script, work, plan))
    rows = []
    at = 0
    location = plan.get("opening", "inn")
    for i, c in enumerate(script["chapters"]):
        for b in c["beats"]:
            key = b["refs"][0]
            scene = b.get("scene")
            if scene:
                location = next(
                    (bg for end, bg in plan["locations"] if scene <= end), location
                )
            if b["kind"] == "visual":
                dice = bool(re.search(r"/ DC \d+", b["text"]))
                group = [
                    dict(
                        line=b["text"],
                        actor=b["speaker"],
                        kind="visual",
                        scene=i + 1,
                        chapter=c["title"],
                        refs=b["refs"],
                        source_scene=scene,
                        role="",
                        samples=0,
                        lead=0,
                        gain=0,
                        start=0,
                        end=96 if dice else 70,
                        events=["roll"] if dice else [],
                    )
                ]
            else:
                group = [next(raw) for _ in phrases(b["text"])]
            for r in group:
                duration = r["end"] - r["start"]
                r.update(
                    index=len(rows),
                    background=plan.get("sets", {}).get(key, location),
                    start=at,
                    end=at + duration,
                )
                if not rows or rows[-1]["refs"] != r["refs"]:
                    if event := plan.get("highlights", {}).get(key):
                        r["events"].append(event)
                at += duration
                rows.append(r)
    assert next(raw, None) is None
    silent = work / "speech/silent.wav"
    with wave.open(str(silent), "wb") as f:
        f.setparams((1, 2, 24000, 0, "NONE", ""))
        f.writeframes(bytes(2))
    for r in rows:
        if r["kind"] == "visual":
            r["file"] = silent.name
    return rows
