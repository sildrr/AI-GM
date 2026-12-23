"""Analyze an existing theater directory without starting or mutating a campaign."""

import argparse
import asyncio
from pathlib import Path

from .analyze import analyze
from .editor import review
from .report import dump, report, write
from .source import extract, frames


async def build(directory, profile=None):
    cast, rows, battles = extract(frames(directory))
    root = directory / "production"
    src = root / "source"
    out = root / "analysis"
    for folder in (src, out):
        folder.mkdir(exist_ok=True, parents=True)
    dump(src / "cast.json", cast)
    dump(src / "events.jsonl", rows)
    dump(src / "battles.jsonl", battles)
    suggestions = await review(rows, profile, out) if profile else []
    story, stats, clips, dropped = analyze(cast, rows, battles, suggestions)
    editor = profile["model"] if profile else None
    dump(out / "story.json", story)
    dump(out / "statistics.json", stats)
    dump(out / "highlights.json", dict(editor=editor, clips=clips, rejected=dropped))
    markdown, evidence = report(rows, story, stats, clips, dropped, editor)
    write(out / "evidence.md", evidence)
    write(out / "highlights.md", markdown)
    return out / "highlights.md"


def main():
    parser = argparse.ArgumentParser(description="从剧场录像生成高光候选和统计")
    parser.add_argument("directory", type=Path)
    parser.add_argument(
        "--editor", help="可选的后期模型配置 ID。省略时仅做离线规则分析"
    )
    parser.add_argument("--source-db", type=Path, default=Path(".runtime/game.sqlite3"))
    args = parser.parse_args()
    profile = None
    if args.editor:
        from scripts.narrative_playtest import read_source

        profile = read_source(args.source_db, None)[0].get(args.editor)
        if not profile:
            parser.error("找不到后期模型配置")
    print(asyncio.run(build(args.directory.resolve(), profile)))


if __name__ == "__main__":
    main()
