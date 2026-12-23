"""Run from AI-GM with the application Python. Render in the audio environment."""

import argparse
import asyncio
import json
import os
import re
import subprocess
from pathlib import Path

from .analysis.__main__ import build
from . import editorial


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("run", type=Path)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--draft", type=Path, help="人工选段 JSON")
    mode.add_argument("--editor", help="调用指定模型生成选段和解说")
    p.add_argument("--source-db", type=Path, default=Path(".runtime/game.sqlite3"))
    p.add_argument("--project", default="studio")
    p.add_argument("--name", default="episode")
    p.add_argument("--music", type=Path, default=Path(".runtime/theater/media/score"))
    p.add_argument("--cel", type=Path, default=Path(".runtime/theater/media/cel"))
    p.add_argument("--host-voice")
    p.add_argument("--publish", action="store_true", help="在本地导出，默认只做预览")
    p.add_argument("--voice", action="store_true", help="合成缺少或改动过的台词")
    args = p.parse_args()
    if not all(re.fullmatch(r"[\w-]+", x) for x in (args.name, args.project)):
        p.error("项目名和文件名限文字、数字、下划线与连字符")
    root = args.run.resolve() / "production"
    work = root / args.project
    settings = work / "episode.json"
    cmd = [
        os.getenv("THEATER_RENDER_PYTHON", ".runtime/index-tts/env/bin/python"),
        "-m",
        "scripts.theater.production",
        str(args.run),
        "--project",
        args.project,
        "--name",
        args.name,
    ]
    if args.draft or args.editor:
        if settings.exists():
            p.error("已有时间线。请另选 --project 或省略 --draft/--editor 复用当前剪辑")
        if not args.cel.is_dir() or not args.music.is_dir():
            p.error("请指定立绘和音乐目录 --cel 与 --music")
        asyncio.run(build(args.run.resolve()))
        if args.draft:
            units, _ = editorial.inputs(root)
            draft = json.loads(args.draft.read_text())
        else:
            from scripts.narrative_playtest import read_source

            profile = read_source(args.source_db.resolve(), None)[0].get(args.editor)
            if not profile:
                p.error("未找到剪辑模型")
            units, draft = asyncio.run(editorial.generate(root, profile))
        script = editorial.compile_script(units, draft)
        editorial.export(root, script)
        work.mkdir(parents=True, exist_ok=True)
        (work / "screenplay.json").write_text(
            json.dumps(script, ensure_ascii=False, indent=2)
        )
        cmd.extend(
            [
                "--from-script",
                str(work / "screenplay.json"),
                "--title",
                script["title"],
                "--music",
                str(args.music),
                "--cel",
                str(args.cel),
            ]
        )
    elif not settings.exists():
        p.error("首次生成需要 --draft 或 --editor")
    if not args.publish:
        cmd.append("--preview")
    if args.voice:
        cmd.append("--voice")
    if args.host_voice:
        cmd.extend(["--host-voice", args.host_voice])
    env = os.environ.copy()
    if not env.get("FFMPEG"):
        env["FFMPEG"] = subprocess.check_output(
            [
                ".runtime/export-env/bin/python",
                "-c",
                "from scripts.theater.export import encoder;print(encoder())",
            ],
            text=True,
        ).strip()
    subprocess.run(cmd, env=env, check=True)
    print(
        args.run.resolve() / "exports" / (args.name + ".mp4")
        if args.publish
        else work / "preview.jpg"
    )


if __name__ == "__main__":
    main()
