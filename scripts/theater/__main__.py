"""Run from project root with python -m scripts.theater."""

import argparse
import asyncio
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import sqlite3
from uuid import uuid4

from app import companions, knowledge
from scripts.narrative_playtest import ROOT, read_source
from .cast import CAST, MODULE, create
from .recording import Recorder
from .runner import play, checkpoint
from .decisions import intervene


def bindings(rows, overrides):
    backups = {p.get("fallback_profile_id") for p in rows.values()}
    chosen = {}
    for key in ["dm", *CAST]:
        family = "gpt" if key == "dm" else key
        options = [
            pid
            for pid, p in rows.items()
            if p.get("tools", True)
            and not p.get("demo")
            and "image" not in p.get("model", "").lower()
            and companions.profile_companion(p) == family
        ]
        automatic = [pid for pid in options if pid not in backups]
        pid = (
            overrides.get(key)
            or next((pid for pid in automatic if "sonnet" in rows[pid]["model"]), None)
            or next(iter(automatic), None)
        )
        if pid not in options:
            raise ValueError(f"没有可用的 {key} 文字模型配置")
        chosen[key] = pid
    return chosen


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source-db", type=Path, default=ROOT / ".runtime/game.sqlite3"
    )
    parser.add_argument("--library", type=Path)
    parser.add_argument("--turns", type=int, default=2)
    parser.add_argument("--max-steps", type=int, default=500)
    parser.add_argument(
        "--player-table",
        action="store_true",
        help="旧剧场续跑时启用玩家讨论，保留原名。新剧场默认开启",
    )
    parser.add_argument("--text-only", action="store_true", help="仅导出文字记录")
    parser.add_argument("--prepare", action="store_true", help="只建卡，不调用模型")
    parser.add_argument(
        "--profile", action="append", default=[], help="例如 claude=配置ID"
    )
    parser.add_argument("--decision", type=Path, help="续跑前按文件手动处理一个窗口")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--output", type=Path)
    group.add_argument(
        "--export", type=Path, help="从已停止的剧场目录重新导出，不运行模型"
    )
    group.add_argument("--resume", type=Path)
    parser.add_argument(
        "--no-missions", action="store_true", help="新剧场关闭秘密任务和节目访谈"
    )
    parser.add_argument(
        "--mission",
        action="append",
        default=[],
        help="指定任务，例如 deepseek=shortcut",
    )
    parser.add_argument(
        "--judge", help="独立裁判使用的配置 ID，默认复用主持模型，独立请求"
    )
    parser.add_argument(
        "--aftershow",
        action=argparse.BooleanOptionalAction,
        help="揭晓后四位嘉宾依次闲聊，新节目默认开启",
    )
    parser.add_argument("--module", help="新剧场的 D&D 模组 ID")
    parser.add_argument("--memories", type=Path, help="上一期公开发言的选段清单")
    args = parser.parse_args()
    if (args.resume or args.export) and (args.module or args.memories):
        parser.error("续跑和导出不能更换模组或记忆")
    if args.aftershow and args.no_missions:
        parser.error("赛后闲聊需要节目环节")
    if (args.resume or args.export) and (
        args.no_missions or args.mission or args.judge
    ):
        parser.error("节目任务只在新建剧场时配置")
    if args.no_missions and (args.mission or args.judge):
        parser.error("关闭任务后无法指定任务和裁判")
    if args.export:
        directory = args.export.resolve()
        db_path = directory / "game.sqlite3"
        if not (directory / ".theater.lock").is_file() or not db_path.is_file():
            parser.error("请选择已存在的剧场目录")
        with (directory / ".theater.lock").open("r") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True) as db:
                if not db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='frames'"
                ).fetchone():
                    parser.error("缺少录像帧")
            Recorder(db_path, {}).export()
        return 0
    if args.turns < 1 or args.max_steps < 1:
        parser.error("幕数和步骤上限必须为正数")
    if args.decision and not args.resume:
        parser.error("--decision 仅供续跑")
    if args.library:
        os.environ["GM_LIBRARY_INDEX"] = str(args.library.resolve())
    directory = (
        args.resume
        or args.output
        or ROOT
        / ".runtime/theater"
        / (datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid4().hex[:6])
    ).resolve()
    path = directory / "game.sqlite3"
    source = args.source_db.resolve()
    if path.resolve() == source:
        parser.error("不能操作源数据库")
    profiles, _ = read_source(source, None)
    overrides = dict(pair.split("=", 1) for pair in args.profile)
    if overrides.keys() - {"dm", *CAST}:
        parser.error("未知的角色配置")
    if args.resume:
        if (
            args.prepare
            or not path.is_file()
            or not (directory / ".theater.lock").is_file()
        ):
            parser.error("请选择已存在的剧场目录")
    else:
        directory.mkdir(parents=True, mode=0o700)
    with (directory / ".theater.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        store = Recorder(path, profiles, source)
        if args.resume:
            (room,) = store.all("rooms")
            if not room.get("theater") or room["host"] != "theater":
                parser.error("非剧场存档")
            knowledge.selection(room["adventure"]["collection_id"])
            overrides = {**room["cast_profiles"], **overrides}
        ids = bindings(profiles, overrides)
        models = {k: profiles[v]["model"] for k, v in ids.items()}
        if args.resume:
            with store.edit(room["id"]) as live:
                live.update(
                    aftershow_enabled=(
                        args.aftershow
                        if args.aftershow is not None
                        else room.get("aftershow_enabled", False)
                    ),
                    player_table=args.player_table or room.get("player_table", False),
                    text_only=args.text_only or room.get("text_only", False),
                    busy=False,
                    paused=False,
                    activity="",
                    run_id=None,
                    error="",
                    model_retries={},
                    dm_profile=ids["dm"],
                    cast_profiles=ids,
                    cast_models=models,
                )
                if args.decision:
                    intervene(live, json.loads(args.decision.read_text()))
                for c in live["characters"]:
                    c["profile_id"] = ids[c["companion_id"]]
        else:
            room = create(ids, player_table=True, module=args.module or MODULE)
            room["aftershow_enabled"] = (
                not args.no_missions and args.aftershow is not False
            )
            if args.memories:
                from .show import guest_memories

                room["guest_memories"] = guest_memories(
                    args.memories, args.module or MODULE
                )
            room.update(cast_profiles=ids, cast_models=models, text_only=args.text_only)
            if not args.no_missions:
                from .show import configure

                if args.judge and args.judge not in profiles:
                    parser.error("裁判模型配置不存在")
                configure(room, dict(x.split("=", 1) for x in args.mission), args.judge)
            store.put("rooms", room)
        print(directory, models, flush=True)
        if args.prepare:
            checkpoint(store, room, "prepared")
            if not room.get("text_only"):
                store.export()
            return 0
        if args.resume:
            checkpoint(store, store.get("rooms", room["id"]), "running")
        result = asyncio.run(play(store, args.turns, max_steps=args.max_steps))
        print(result["status"], result["reason"])
        return int(result["status"] not in {"paused", "finished"})


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, sqlite3.Error) as exc:
        raise SystemExit(str(exc)) from None
    except KeyboardInterrupt:
        raise SystemExit(130)
