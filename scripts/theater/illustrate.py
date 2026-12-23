"""Opt-in, single-scene illustration pass. Never invoked by the player."""

import argparse
import asyncio
from pathlib import Path
from app import scene_art
from scripts.narrative_playtest import read_source
from .replay import read_frames


async def illustrate(directory, scene, source, description=None):
    if scene < 1:
        raise ValueError("幕号必须为正数")
    folder = directory / "art"
    for ext in ("jpeg", "png", "webp"):
        cached = folder / f"{scene}.{ext}"
        if cached.is_file():
            return cached
    text = next(
        (
            e["text"]
            for f in read_frames(directory)
            for e in f["events"]
            if e["kind"] == "narration"
            and not e.get("operation")
            and e.get("round", f["scene"]) == scene
        ),
        None,
    )
    if not text:
        raise ValueError("该幕还没有公开旁白")
    profiles, _ = read_source(source, None)
    profile = profiles.get(scene_art.PROFILE_ID)
    if not profile:
        raise ValueError("请先导入 local-gpt-image")
    place = dict(
        location="Wild Sheep Chase",
        plane="material",
        ruleset="dnd2024",
        visual_description=(description or text)[:800],
    )
    data, ext = await scene_art.request_image(
        profile, scene_art.prompt_for(place), "1536x1024"
    )
    folder.mkdir(exist_ok=True)
    target = folder / f"{scene}.{ext}"
    with target.open("xb") as output:
        output.write(data)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("scene", type=int)
    parser.add_argument("--source-db", type=Path, required=True)
    parser.add_argument("--description")
    args = parser.parse_args()
    print(
        asyncio.run(
            illustrate(args.directory, args.scene, args.source_db, args.description)
        )
    )
