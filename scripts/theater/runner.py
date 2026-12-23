"""One writer per isolated show. No background story or battle races."""

import asyncio
import json

from app import (
    theater_table,
    character_loadout,
    models,
    progression,
    rule_decisions,
    session_flow,
)
from app.combat_v2 import automation, party, session
from app.combat_v2.interface import view
from app.engine import Engine
from app.store import uid, emit
from .cast import train
from . import show
from .decisions import economics
from .recording import fields


def checkpoint(store, room, status, reason=""):
    battle = room.get("combat_v2") or {}
    info = dict(
        status=status,
        reason=reason,
        scene=room["round"],
        revision=room["revision"],
        events=len(room["events"]),
        cast=room["cast_models"],
        battle_round=battle["state"]["round"] if battle.get("active") else None,
        outcome=(room.get("combat") or {}).get("outcome"),
    )
    if decision := rule_decisions.pending(room):
        info["window"] = fields(decision["window"], "id actor_id title choices decline")
    if (room.get("pending_trade") or {}).get("status") == "open":
        info["trade_id"] = room["pending_trade"]["id"]
    if battle.get("active"):
        state = session.load(room)
        info["battle"] = dict(
            encounter_id=state.id,
            revision=state.revision,
            actor=session.focus(state).id,
            window_id=state.decision.id if state.decision else None,
        )
    path = store.path.with_name("summary.json")
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(info, ensure_ascii=False, indent=2))
    temp.replace(path)
    if room.get("player_table") or room.get("text_only"):
        from .transcript import write

        write(store, room, status)
    return info


def fallback(room):
    state = session.load(room)
    token = session.reserve_controller(state, room)
    if not token.startswith("player:"):
        raise ValueError("非主持接管窗口")
    decision = automation.fallback(
        state, view(room, state, token, for_model=True), room["combat_v2"]["events"]
    )
    actor = session.focus(state).name
    action = decision.intent.action_id if decision.intent else decision.op
    session.execute(room, token, decision)
    emit(
        room,
        "battle",
        f"{actor} 的指令未通过校验，服务器接管本步（{action}）。",
        operation="fallback",
    )


def progress_key(room):
    battle = room.get("combat_v2") or {}
    if battle.get("active"):
        state = battle["state"]
        return (
            state["id"],
            tuple(
                (
                    k,
                    u["hp"],
                    u["location"]["x"],
                    u["location"]["y"],
                    u["dead"],
                    u["retreated"],
                )
                for k, u in state["creatures"].items()
            ),
        )
    return (room["round"], len(room["events"]), len(room.get("pending_checks", [])))


async def step(engine, room):
    store, rid = engine.store, room["id"]
    if party.active(room):
        state = session.load(room)
        if session.reserve_controller(state, room).startswith("player:"):
            with store.edit(rid) as live:
                fallback(live)
        else:
            await automation.play(
                store, engine.complete, rid, stop_after_round=state.round
            )
        return
    if rule_decisions.pending(room):
        if not await engine.battles.ai_rule_decision(rid, room):
            raise ValueError("待主持裁定的规则窗口，选择已保留")
        return
    if room.get("pending_checks"):
        with store.edit(rid) as live:
            session_flow.resolve_check(live, live["pending_checks"][0]["id"])
        return
    if progression.pending(room):
        with store.edit(rid) as live:
            for c in progression.pending(live):
                train(live, c)
                sheet = c["dnd"]
                progression.confirm(
                    live,
                    c,
                    (sheet.get("level_confirmation") or {}).get("id")
                    or sheet.get("rule_review"),
                )
        return
    if room.get("rest_vote"):
        raise ValueError("意外的真人投票，需主持检查")
    if await economics(engine, room):
        return
    run = uid()
    with store.edit(rid) as live:
        character_loadout.close_preparation(live)
        live.update(busy=True, error="", run_id=run)
    if engine.needs_aftermath(room):
        await engine.aftermath(rid, run)
    else:
        await engine.run(rid, run)


async def play(store, turns, *, engine=None, max_steps=500):
    (room,) = store.all("rooms")
    rid = room["id"]
    engine = engine or Engine(store)
    engine.battles.kick = lambda _: None
    engine.battles.on_story_check = None
    engine.portraits.enqueue = lambda *_: None
    limit = room["round"] + turns
    status, reason = "interrupted", "进程中断，可从最近一次提交继续"
    last = None
    repeats = 0
    rounds = []
    try:
        if room.get("theater_show"):
            await show.introduce(engine, room)
        for _ in range(max_steps):
            while engine.tasks:
                await asyncio.gather(*list(engine.tasks))
            room = store.get("rooms", rid)
            if room.get("error"):
                raise ValueError(room["error"])
            if room["busy"] or room["paused"]:
                raise ValueError("当前任务尚未释放")
            pending = (
                party.active(room)
                or engine.needs_aftermath(room)
                or rule_decisions.pending(room)
                or room.get("pending_checks")
                or room.get("story_power")
                or progression.pending(room)
                or room.get("dm_checkpoint")
                or (room.get("pending_trade") or {}).get("status") == "open"
                or room.get("pending_rewards")
                or any(
                    e["kind"] == "reward"
                    for e in room["events"][room.get("loot_cursor", 0) :]
                )
            )
            if theater_table.enabled(room) and (not pending or party.active(room)):
                await theater_table.exchange(
                    engine, room, "tactics" if party.active(room) else "react"
                )
                room = store.get("rooms", rid)
            if not pending:
                if room.get("theater_show"):
                    await show.judge(engine, room)
                    room = store.get("rooms", rid)
                lines = [
                    e["text"].strip()
                    for e in room["events"]
                    if e["kind"] == "narration"
                ]
                if lines and lines[-1].endswith("【全剧终】"):
                    status, reason = "finished", "主持宣布结局"
                    break
                if len(lines) >= 3 and len(set(lines[-3:])) == 1:
                    raise ValueError("连续三幕叙述相同")
                if all(c["dnd"]["death"]["dead"] for c in room["characters"]):
                    status, reason = "finished", "队伍全灭"
                    break
                if room["round"] >= limit:
                    status, reason = "paused", "已达到本次幕数"
                    break
            key = progress_key(room)
            if party.active(room):
                current = room["combat_v2"]["state"]["round"]
                if not rounds or current != rounds[-1][0]:
                    rounds.append((current, key))
                    if len(rounds) >= 4 and len({k for _, k in rounds[-4:]}) == 1:
                        raise ValueError("连续三个完整战斗轮没有位移、伤亡或撤退")
            else:
                rounds.clear()
            repeats = repeats + 1 if key == last else 0
            if repeats >= 8:
                raise ValueError("连续八批操作未取得进展，已保留断点")
            last = key
            info = checkpoint(store, room, "running")
            print(
                f"第 {room['round']} 幕 · 修订 {room['revision']} · 战斗轮 {info['battle_round'] or '—'}",
                flush=True,
            )
            await step(engine, room)
        else:
            raise ValueError("达到自动步数上限")
        if status == "finished" and room.get("theater_show"):
            await show.close(engine, room)
            if room.get("aftershow_enabled"):
                await show.aftershow(engine, store.get("rooms", rid))
    except (ValueError, PermissionError, models.ModelError) as exc:
        status, reason = "blocked", str(exc)[:300]
    finally:
        await engine.close()
        with store.edit(rid) as live:
            live.update(busy=False, run_id=None, activity="")
        info = checkpoint(store, live, status, reason)
        if not live.get("text_only"):
            store.export()
    return info
