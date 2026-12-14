"""Run a bounded, isolated D&D narrative playtest without a web server."""

import argparse
import asyncio
from collections import Counter
from datetime import datetime
import fcntl
import json
from pathlib import Path
import sqlite3
import sys
from uuid import uuid4
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import character_loadout, commerce, dnd2024 as dnd, inventory, knowledge, models
from app import progression, rule_decisions, session_flow
from app.combat_v2 import party, session
from app.combat_v2.engine import Outcome
from app.engine import Engine
from app.store import Store, emit, now, uid

ROSTER = (
    ("伊岚", "战士", "做事直接，遇险时愿意打头，优先保护同伴。"),
    ("米拉", "牧师", "冷静体贴，重视伤员和证词，遇到危险会先确认退路。"),
    ("艾文", "法师", "对线索和旧史好奇，重视证据，愿意提出可落实的调查办法。"),
    ("塔琳", "游荡者", "谨慎敏锐，擅长侦察，汇报发现后愿意和队友一起做决定。"),
)
MODEL_NAMES = ("gpt-6.2-sol", "deepseek-v4-flash")
PREFERRED_PROFILES = ("local-gpt", "opencode-myllm-deepseek-v4-flash")
NEW_HOST = "narrative-playtest"


class PlaytestStore(Store):
    def __init__(self, path, profiles, profile_source=None):
        super().__init__(path)
        self.profiles = profiles
        self.profile_source = profile_source

    def get(self, table, key):
        if table == "profiles":
            if self.profile_source and key:
                with sqlite3.connect(self.profile_source.as_uri() + "?mode=ro", uri=True) as source:
                    if row := source.execute("SELECT data FROM profiles WHERE id = ?", (key,)).fetchone():
                        return json.loads(row[0])
            return self.profiles.get(key)
        return super().get(table, key)


def read_source(path, campaign):
    with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as source:
        profiles = {pid: json.loads(raw) for pid, raw in source.execute("SELECT id, data FROM profiles")}
        if not campaign:
            return profiles, None
        rows = source.execute(
            """SELECT data FROM rooms WHERE id = ? OR json_extract(data, '$.name') = ?""",
            (campaign, campaign),
        ).fetchall()
        if len(rows) != 1:
            raise ValueError("找不到唯一匹配的战役，请检查名称或使用战役 ID。")
        return profiles, json.loads(rows[0][0])


def find_profile(profiles, model, preferred):
    def matches(profile):
        return (
            profile and not profile.get("demo") and profile.get("tools", True)
            and profile.get("model", "").lower().rsplit("/", 1)[-1] == model
        )

    default = profiles.get(preferred)
    if matches(default):
        return default["id"]
    backups = {row.get("fallback_profile_id") for row in profiles.values()}
    picked = next((key for key, row in profiles.items() if key not in backups and matches(row)), None)
    if not picked:
        raise ValueError(f"找不到已开启工具调用的 {model} 模型配置。")
    return picked


def start_room(room, module, dm, pc):
    fresh = room is None
    if fresh:
        adventure = knowledge.selection(module)
        room = dict(name=f"叙事自动测试 · {adventure['title']}", premise="", gm_notes="",
                    characters=[], events=[], round=1, initiative=[], elapsed_hours=0,
                    ruleset=dnd.RULESET, rules_version="5.2.1", adventure=adventure)
        for name, role, persona in ROSTER:
            actor = dict(id=uid(), name=name, role=f"{role} · Lv.1", persona=persona,
                         hp=12, max_hp=12, ac=13, conditions=[], dex_mod=2,
                         handoff="", owner=None, mode="ai", profile_id=pc, control_version=0)
            dnd.initialize(actor)
            actor["dnd"]["configured"] = True
            room["characters"].append(actor)
    elif room.get("ruleset") != dnd.RULESET or room.get("battle_lab") or len(room["characters"]) != 4:
        raise ValueError("源战役须为四人 D&D 主战役。")
    elif room.get("busy") or any(room.get(key) for key in ("dm_checkpoint", "story_power", "rest_vote")):
        raise ValueError("请选择已完成当前裁定的战役，或从模组开场开始。")
    room.update(id=uid(), host=NEW_HOST, members=[NEW_HOST], invites={}, read={}, recaps={},
                requests={}, revision=0, created_at=now(), dm_profile=dm, busy=False,
                paused=False, run_id=None, error="", activity="", model_retries={},
                party_confirmed=True, character_creation_ids=[])
    for key in ("companion_chat", "tool_results", "chat_scene_end_round"):
        room.pop(key, None)
    for actor in room["characters"]:
        actor.update(owner=None, mode="ai", profile_id=pc)
        actor.pop("companion_id", None)
    room["gm_notes"] = (room.get("gm_notes") or "") + (
        "\n本测试的战斗直接由服务器结为胜利。按服务器战果续写，可写事后可观察的结果，"
        "不要凭空为角色分配具体战斗行动、伤害或消耗。"
    )
    inventory.ensure_room(room)
    emit(room, "playtest", "后台叙事实测已启动，地图战斗将自动登记为胜利。")
    return room


def skip_battle(room):
    state = session.load(room)
    for identifier in room["combat_v2"]["enemies"]:
        enemy = state.creatures[identifier]
        enemy.hp = 0
        enemy.dead = True
        enemy.died_round = state.round
    session.record(room, Outcome(state, []), check_end=False)
    session.finish(room, state, "victory")
    emit(room, "playtest", "战斗已跳过，并按胜利进入正常战后叙述。",
         encounter_id=state.id, operation="skipped_battle")


def resolve_questions(room):
    """Answer mechanics that normally require a UI, using neutral defaults."""
    if decision := rule_decisions.pending(room):
        window = decision["window"]
        actor = dnd.actor(room, window["actor_id"])
        rule_decisions.answer(room, room["host"], dict(
            window_id=window["id"], expected_revision=room["revision"],
            control_version=actor["control_version"], choice=window["decline"],
        ))
        return True
    if checks := room.get("pending_checks"):
        session_flow.resolve_check(room, checks[0]["id"])
        return True
    if (trade := room.get("pending_trade") or {}).get("status") == "open":
        commerce.close(room, {"trade_id": trade["id"]})
        return True
    if members := progression.pending(room):
        for actor in members:
            sheet = actor["dnd"]
            confirmation = (sheet.get("level_confirmation") or {}).get("id") or sheet.get("rule_review")
            if not confirmation:
                raise ValueError(f"{actor['name']} 需要选择升级内容。")
            progression.confirm(room, actor, confirmation)
        return True
    if room.get("rest_vote"):
        raise ValueError("有待完成的队伍休息投票。")
    return False


def write_results(store, rid, original_count, directory, summary):
    room = store.get("rooms", rid)
    events = room["events"][original_count:]
    (directory / "events.jsonl").write_text("".join(
        json.dumps(event, ensure_ascii=False) + "\n" for event in events
    ), encoding="utf-8")
    transcript = ["# 自动叙事实测", f"战役：{room['name']}", ""]
    for e in events:
        if e["kind"] in {"narration", "action", "battle_end", "playtest", "error", "story_power", "rules"}:
            transcript.extend((f"## #{e['seq']} · 第 {e.get('round') or e.get('scene_round') or '—'} 幕 · {e['actor']}",
                               e["text"], ""))
    (directory / "transcript.md").write_text("\n".join(transcript), encoding="utf-8")
    summary.update(last_round=room["round"], elapsed_hours=room.get("elapsed_hours", 0),
                   events=dict(Counter(e["kind"] for e in events)),
                   battles_skipped=sum(e.get("operation") == "skipped_battle" for e in events))
    (directory / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
                                           encoding="utf-8")


async def play(store, room, directory, turns, original_count, *, stop_when=None):
    rid = room["id"]
    engine = Engine(store)
    # The runner drives checks and aftermath itself and never starts combat AI.
    engine.battles.kick = lambda _: None
    start_round = room["round"]
    story_turns = 0
    summary = dict(first_round=start_round, requested_turns=turns, story_turns=0, status="running",
                   event_start=original_count,
                   dm_model=MODEL_NAMES[0], party_model=MODEL_NAMES[1],
                   party=[c["name"] for c in room["characters"]])
    write_results(store, rid, original_count, directory, summary)
    try:
        for _ in range(turns * 20 + 20):
            room = store.get("rooms", rid)
            if room.get("error"):
                raise ValueError(room["error"])
            if party.active(room):
                with store.edit(rid) as live:
                    skip_battle(live)
                print(f"第 {room['round']} 幕 · 战斗已跳过", flush=True)
                write_results(store, rid, original_count, directory, summary)
                continue
            if dnd.active(room):
                raise ValueError("遇到旧版战斗，请从主战斗内核开始测试。")
            aftermath = engine.needs_aftermath(room)
            if stop_when and not aftermath and not (
                room.get("dm_checkpoint") or room.get("pending_checks") or room.get("story_power")
            ):
                if reason := stop_when(room):
                    summary.update(status="completed", stop_reason=reason)
                    break
            if story_turns >= turns and not aftermath:
                summary["status"] = "completed"
                break
            print(f"第 {room['round']} 幕 · {'战后叙述' if aftermath else '推进叙事'}", flush=True)
            with store.edit(rid) as live:
                if resolve_questions(live):
                    continue
                character_loadout.close_preparation(live)
                run = uid()
                live.update(busy=True, error="", run_id=run)
            await (engine.aftermath(rid, run) if aftermath else engine.run(rid, run))
            if not aftermath:
                story_turns += max(0, store.get("rooms", rid)["round"] - room["round"])
                summary["story_turns"] = story_turns
            write_results(store, rid, original_count, directory, summary)
        else:
            raise ValueError("达到自动步骤上限，可能有待处理的检定或裁定。")
    except asyncio.CancelledError:
        summary.update(status="interrupted", reason="测试已中断。")
        raise
    except (ValueError, models.ModelError) as exc:
        summary.update(status="stopped", reason=str(exc))
    finally:
        await engine.close()
        with store.edit(rid) as live:
            live.update(busy=False, activity="", run_id=None)
        write_results(store, rid, original_count, directory, summary)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-db", type=Path, default=ROOT / ".runtime/game.sqlite3")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--module", default="lost-mine-of-phandelver", help="从指定模组开场开始")
    source.add_argument("--campaign", help="从现有四人战役的隔离副本开始，使用战役名或 ID")
    source.add_argument("--resume", type=Path, help="继续既有的叙事实测目录")
    parser.add_argument("--turns", type=int, default=8, help="主叙事幕数上限，含开场")
    parser.add_argument("--output", type=Path, help="新的输出目录，默认 .runtime/narrative-playtests/")
    args = parser.parse_args()
    if args.turns < 1:
        parser.error("--turns 必须为正数")
    if args.resume and args.output:
        parser.error("--resume 与 --output 不能同时使用")
    try:
        profiles, source_room = read_source(args.source_db, args.campaign)
        dm, pc = (find_profile(profiles, model, preferred)
                  for model, preferred in zip(MODEL_NAMES, PREFERRED_PROFILES))
        stamp = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y%m%d-%H%M%S")
        directory = args.resume or args.output or ROOT / ".runtime/narrative-playtests" / f"{stamp}-{uuid4().hex[:6]}"
        directory = directory.resolve()
        if args.resume:
            if (directory / "game.sqlite3").resolve() == args.source_db.resolve() or not (
                (directory / "summary.json").is_file() and (directory / "game.sqlite3").is_file()
            ):
                raise ValueError("请选择既有测试输出目录。")
        else:
            directory.mkdir(parents=True, mode=0o700)
        with (directory / ".playtest.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError("该测试目录已经有运行中的进程。") from None
            store = PlaytestStore(directory / "game.sqlite3", profiles, args.source_db.resolve())
            if args.resume:
                rooms = store.all("rooms")
                if len(rooms) != 1 or rooms[0]["host"] != NEW_HOST:
                    raise ValueError("不是叙事实测存档。")
                room = rooms[0]
                summary = json.loads((directory / "summary.json").read_text(encoding="utf-8"))
                original_count = summary.get("event_start")
                if original_count is None:
                    with (directory / "events.jsonl").open(encoding="utf-8") as journal:
                        original_count = json.loads(journal.readline())["seq"] - 1
                room.update(busy=False, paused=False, run_id=None, error="", activity="", model_retries={})
            else:
                room = start_room(source_room, args.module, dm, pc)
                original_count = len(room["events"]) - 1
            store.put("rooms", room)
            print(f"日志目录：{directory}", flush=True)
            result = asyncio.run(play(store, room, directory, args.turns, original_count))
    except (OSError, sqlite3.Error, ValueError) as exc:
        parser.exit(2, f"{exc}\n")
    except KeyboardInterrupt:
        return 130
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
