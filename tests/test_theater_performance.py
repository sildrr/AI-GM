import asyncio
import json

import pytest

from app import companions, knowledge, theater
from app.engine import Engine
from app.store import emit
from scripts.theater import dub
from scripts.theater.runner import play
from test_theater import show, frames


@pytest.mark.parametrize("key,scene,marker", [
    ("deepseek", "桌上摆着满满的菜和一桶白饭。", "最大份"),
    ("claude", "就说我们没偷吃。", "属实"),
    ("gemini", "一串奇异的符文。", "极其"),
    ("gpt", "这显然是只羊，对吧？", "不代表"),
])
def test_situational_cues(key, scene, marker):
    actor = dict(id="a", companion_id=key)
    e = dict(kind="narration", round=6, text=scene)
    assert marker in companions.stage_cue(actor, [e], 7)
    assert not theater.signature(actor, [dict(e, text=scene + "有人濒死")], 7)
    prior = dict(kind="stage_reply", character_id="a", round=4, text="白饭、诚实、极其、不代表")
    assert not theater.signature(actor, [prior, e], 7)
    assert theater.signature(actor, [prior, e], 8)


def test_stage_exchange_in_live_loop(show, monkeypatch):
    store, room = show
    monkeypatch.setattr(knowledge, "gm_context", lambda room: None)
    for profile in store.profiles.values():
        profile["demo"] = False
    lines = iter(["“白饭还算菜吗？”", "“算你刚刚藏起来的那一碗。”", "我默默把碗往里挪了挪。"])
    calls = []
    actions = iter(["“我没碰过桌上的菜。”", "“你保证？”", "我看门。", "我听脚步声。"])
    async def reply(self, rid, purpose, profile, messages, tools=None, **kwargs):
        if purpose == "pc_action":
            return dict(content=next(actions))
        if purpose == "stage_reply":
            assert not tools and "私密暗号" not in str(messages)
            if calls:
                assert calls[-1][1] in messages[-1]["content"]
            calls.append((profile["id"], next(lines)))
            return dict(content=calls[-1][1])
        if any(t["function"]["name"] == "settle_scene" for t in tools or []):
            args = dict(completed_quests=[], rewards=[], elapsed_seconds=0)
            return dict(tool_calls=[dict(id="one", type="function", function=dict(
                name="settle_scene", arguments=json.dumps(args)))])
        return dict(content="酒馆老板端来了一碗白米饭。")
    with store.edit(room["id"]) as live:
        emit(live, "world_fact", "私密暗号", audience="gm")
    monkeypatch.setattr(Engine, "complete", reply)
    monkeypatch.setattr(Engine, "complete_once", reply)
    status = asyncio.run(play(store, 2))
    live = store.get("rooms", room["id"])
    assert [key for key, _ in calls] == ["deepseek", "claude", "deepseek"], status
    assert sum(e["kind"] == "action" for e in live["events"]) == 4
    cues = dub.cues_for(frames(store), 2, 2)
    assert [(dub.voice_for(c), c["line"]) for c in cues if c["kind"] == "speech"][-3:] == calls
    assert all(c["portrait"] for c in cues if c["kind"] == "speech")


def test_optional_replies_and_retry(show):
    store, room = show
    engine = Engine(store)
    for profile in store.profiles.values():
        profile["demo"] = False
    with store.edit(room["id"]) as live:
        live.update(busy=True, run_id="run", round=2)
        for c in live["characters"][:2]:
            emit(live, "action", "“你说呢？”", c["name"], character_id=c["id"], round=2)
    stale = store.get("rooms", room["id"])
    calls = []
    async def decline(*args, **kwargs):
        calls.append(1)
        return dict(content="<PASS>")
    engine.complete_once = decline
    for _ in range(2):
        asyncio.run(theater.exchange(engine, stale, "run"))
    assert calls == [1]
    assert not any(e["kind"] == "stage_reply" for e in store.get("rooms", room["id"])["events"])
    stale["events"][-1]["text"] = "“我们分头走？”"
    assert not theater.pair_for(stale)


def test_final_dice_only():
    room = dict(characters=[dict(id="a", name="米拉")], events=[], round=2)
    def check(face, success, **extra):
        emit(room, "rules", "观察", operation="check", character_id="a",
             result=dict(rolls=[[1,20]], natural=face, success=success), **extra)
    check(1, False)
    emit(room, "narration", "前一幕", round=1)
    check(20, True, power_id="already_narrated")
    check(1, False, audience="gm")
    check(14, True)
    assert not theater.scene_extremes(room)
    check(1, True)
    check(20, False)
    assert "确实成功" in theater.scene_extremes(room) and "确实失败" in theater.scene_extremes(room)
    assert "大成功" not in theater.scene_extremes(room)
    check(1, False)
    check(20, True)
    text = theater.scene_extremes(room)
    assert text.count("大失败") == text.count("大成功") == 1
    cues = dub.cues_for([dict(scene=2, party=[], events=room["events"][-4:])], 2, 2)
    assert sum("大成功" in c["line"] or "大失败" in c["line"] for c in cues) == 2


def test_attack_highlight():
    from test_combat_v2_actions import scene, use_attack, CombatEngine, FixedDice
    state, actor, target, _ = scene()
    result = use_attack(CombatEngine(FixedDice((20, 1))), state)
    miss = next(e for e in result.events if e["kind"] == "final_miss")
    assert miss["natural"] == 1
    board = dict(active=True, state=dict(creatures={actor.id: dict(name="米拉")}), events=[miss])
    frame = dict(scene=2, battle=board, party=[], events=[])
    assert any("准头" in c["line"] for c in dub.cues_for([frame], 2, 2))
    board["events"] = [dict(miss, kind="final_hit", natural=19, critical=True)]
    assert len(dub.cues_for([frame], 2, 2)) == 1


@pytest.mark.parametrize("model,result", [("deepseek-v4-flash", True), ("deepseek-flash", True), ("other", False)])
def test_short_reply_reasoning(show, monkeypatch, model, result):
    from app import models
    from app.engine import scoped_cache
    store, room = show
    profile = dict(model=model, protocol="openai", id="p")
    engine = Engine(store)
    async def complete(profile, *args, **kwargs):
        return bool(profile.get("disable_thinking"))
    monkeypatch.setattr(models, "complete", complete)
    assert asyncio.run(engine.complete_at_endpoint(room["id"], "stage_reply", profile, [], None)) is result
    assert "disable_thinking" not in profile
    assert scoped_cache(room["id"], "stage_reply", profile, dict(character_id="a")) != scoped_cache(
        room["id"], "pc_action", profile, dict(character_id="a"))
