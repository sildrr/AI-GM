import asyncio
import json
import pytest

from app import knowledge, theater_table
from app.engine import Engine
from app.store import emit
from scripts.theater.runner import play
from test_theater import show


def test_player_track(show, monkeypatch):
    store, room = show
    monkeypatch.setattr(knowledge, "gm_context", lambda room: None)
    for profile in store.profiles.values():
        profile["demo"] = False
    with store.edit(room["id"]) as live:
        live.update(player_table=True, text_only=True)
        emit(live, "world_fact", "秘密暗号", audience="gm")
    players = []
    lines = iter(
        ["Claude，走窗户？", "你先看看窗户有多窄。", "<PASS>", "好险。", "<PASS>"]
    )

    async def reply(self, rid, purpose, profile, messages, tools=None, **kwargs):
        if purpose == "stage_reply":
            assert not tools and "秘密暗号" not in str(messages)
            return dict(content=next(lines))
        if purpose == "pc_action":
            assert "窗户有多窄" in str(messages)
            players.append(profile["id"])
            return dict(
                content=json.dumps(
                    dict(
                        action="改走正门",
                        roleplay="借过",
                        player_comment="我收回刚才的话" if len(players) == 1 else "",
                    )
                )
            )
        assert "窗户有多窄" not in str(messages) and "我收回刚才的话" not in str(
            messages
        )
        if any(t["function"]["name"] == "settle_scene" for t in tools or []):
            args = dict(completed_quests=[], rewards=[], elapsed_seconds=0)
            return dict(
                tool_calls=[
                    dict(
                        id="settle",
                        type="function",
                        function=dict(name="settle_scene", arguments=json.dumps(args)),
                    )
                ]
            )
        return dict(content="你们怎么做？" if not players else "门突然合上了。")

    monkeypatch.setattr(Engine, "complete", reply)
    monkeypatch.setattr(Engine, "complete_once", reply)
    status = asyncio.run(play(store, 2))
    assert status["status"] == "paused", status
    r = store.get("rooms", room["id"])
    assert len(players) == 4
    assert [t["phase"] for t in r["table_talk"]] == [
        "提议",
        "接话",
        "玩家发言",
        "结果反应",
    ]
    assert all(
        e["text"] == "改走正门\n角色台词：「借过」"
        for e in r["events"]
        if e["kind"] == "action"
    )
    text = store.path.with_name("transcript.md").read_text()
    assert "秘密暗号" not in text
    assert (
        text.index("走窗户")
        < text.index("我收回")
        < text.index("改走")
        < text.index("借过")
        < text.index("突然")
        < text.index("好险")
    )
    assert not store.path.with_name("frames.jsonl.gz").exists()


@pytest.mark.parametrize(
    "text", ['{"player_comment":"行动"}', '{"action":{}}', "<PASS>", "不合格式"]
)
def test_require_action(text):
    with pytest.raises(ValueError):
        theater_table.parse(text)


def test_natural_roll_and_no_duplicate(show, monkeypatch):
    store, room = show
    for p in store.profiles.values():
        p["demo"] = False
    with store.edit(room["id"]) as live:
        live.update(round=3, player_table=True)
        emit(live, "narration", "桌上有卷轴", round=1)
        emit(live, "action", "打开", round=2)
        emit(live, "rules", "检定", operation="check", result=dict(natural=1))
        emit(live, "narration", "纸掉地上了", round=2)
    calls = []

    async def reply(self, rid, purpose, profile, messages, **kwargs):
        assert "自然骰：1" in str(messages)
        calls.append(1)
        return dict(content="<PASS>")

    monkeypatch.setattr(Engine, "complete_once", reply)
    engine = Engine(store)
    for _ in range(2):
        asyncio.run(
            theater_table.exchange(engine, store.get("rooms", room["id"]), "react")
        )
    assert len(calls) == 2


def test_export_keeps_player_track(show):
    from test_theater import frames

    store, room = show
    with store.edit(room["id"]) as live:
        live["player_table"] = True
        emit(live, "narration", "听到敲门声", round=1)
    with store.edit(room["id"]) as live:
        live["table_talk"] = [
            theater_table.line(live, live["characters"][0], "提议", "要不翻窗？")
        ]
    assert frames(store)[-1]["table_talk"][0]["text"] == "要不翻窗？"
    assert "要不翻窗？" in store.path.with_name("transcript.md").read_text()


def test_model_names_and_prompts(show, monkeypatch):
    from scripts.theater.cast import create
    from scripts.theater.transcript import write
    from app import theater, companions
    from app.engine import pc_messages

    store, old = show
    room = create(old["cast_profiles"])
    room["cast_models"] = old["cast_models"]
    assert theater_table.enabled(room)
    assert [c["name"] for c in room["characters"]] == [
        "DeepSeek",
        "Claude",
        "Gemini",
        "GPT",
    ]
    assert len({c["id"] for c in room["characters"]}) == 4
    for actor in room["characters"]:
        key = actor["companion_id"]
        assert not actor["persona"]
        assert actor["name"] == companions.catalog()["personas"][key]["name"]
        sys = theater_table.persona(room, actor)
        others = [c["name"] for c in room["characters"] if c["id"] != actor["id"]]
        assert "称呼朋友用 " + "、".join(others) + "。" in sys
        seats = theater_table.context(room, actor).split("同桌：")[1].splitlines()[0]
        assert actor["name"] not in seats and all(n in seats for n in others)
        assert theater.PLAYERS[key]["personality"] in sys
        assert companions.catalog()["personas"][key]["prompt"] not in sys
        assert theater.PLAYERS[key]["bit"]["hint"] not in sys
        assert actor["id"] in sys and actor["role"] in sys
        assert " 饰 " not in theater_table.context(room, actor)
    write(store, room, "prepared")
    intro = store.path.with_name("transcript.md").read_text()
    assert "DeepSeek（战士" in intro and " 饰 " not in intro
    old["player_table"] = True
    c = old["characters"][0]
    assert "DeepSeek 饰 伊岚" in theater_table.seat(c)
    for protocol in ("responses_prefix", "anthropic_breakpoint", None):
        monkeypatch.setattr(
            "app.engine.models.companion_cache_protocol", lambda p: protocol
        )
        msgs, _ = pc_messages(old, c, {}, False)
        assert c["persona"] not in str(msgs) and "伊岚" in str(msgs)
    assert c["persona"]


def test_table_bit_cooldown(show):
    from app import theater

    _, room = show
    actor = room["characters"][0]
    room["round"] = 2
    emit(room, "narration", "桌上有白米饭", round=1)
    hint = theater.PLAYERS["deepseek"]["bit"]["hint"]
    assert hint in theater_table.context(room, actor)
    room["table_talk"] = [theater_table.line(room, actor, "提议", "我要白米饭")]
    assert hint not in theater_table.context(room, actor)


def test_directed_followup(show, monkeypatch):
    store, room = show
    for p in store.profiles.values():
        p["demo"] = False
    rid = room["id"]
    with store.edit(rid) as live:
        live.update(player_table=True, round=6, busy=True, run_id="r")
        emit(live, "narration", "危险逼近，怎么办？", round=5)
    engine = Engine(store)
    q = "GPT，你找后门去了是吧？那我守前门也不怕——就问一句，那狼要是嗅着羊味闯进来，你是回来帮我堵门，还是自己先从后巷溜了？"
    q2 = "DeepSeek，你刚才让古兹转告“在酒馆后头等”。我们是真打算在后头等，还是只是说给他听的？"
    responses = iter(
        [
            "我想挡住狼",
            "DeepSeek，可它会咬人，你确定？",
            q,
            json.dumps(dict(text="我回来。你顶得住么？", reply_to="DeepSeek")),
            "GPT，那就说定了？",
            "当然是骗他的。",
        ]
    )
    calls = []

    async def reply(rid, purpose, profile, messages, **kwargs):
        calls.append(profile["id"])
        if len(calls) == 4:
            assert q in messages[-1]["content"]
        if len(calls) == 6:
            assert q2 in messages[-1]["content"]
        return dict(content=next(responses))

    monkeypatch.setattr(engine, "complete_once", reply)
    asyncio.run(theater_table.exchange(engine, store.get("rooms", rid), "plan", "r"))
    assert calls == ["deepseek", "claude", "deepseek", "gpt", "deepseek"]
    with store.edit(rid) as live:
        live.update(round=7)
        ds, cl, *_ = live["characters"]
        assert not theater_table.addressed(live, ds, "我看 GPT 去找门了。")
        assert not theater_table.addressed(live, ds, "DeepSeek，你来？", "deepseek")
        emit(live, "action", "在酒馆后头等", character_id=ds["id"], round=7)
        theater_table.comment(live, cl, q2, None)
        emit(live, "action", "我护住羊", character_id=cl["id"], round=7)
    for _ in range(2):
        asyncio.run(theater_table.answer_comment(engine, store.get("rooms", rid), "r"))
    r = store.get("rooms", rid)
    assert calls[5:] == ["deepseek"]
    assert r["table_talk"][-1]["text"] == "当然是骗他的。"
    assert r["table_talk"][-1]["after_seq"] == r["table_talk"][-2]["after_seq"]
    assert len([e for e in r["events"] if e["kind"] == "action"]) == 2


def test_quiet_seat_and_direct_reply(show, monkeypatch):
    from app import story_focus

    store, room = show
    for p in store.profiles.values():
        p["demo"] = False
    with store.edit(room["id"]) as live:
        live.update(player_table=True, round=6, busy=True, run_id="r")
        ds, cl, ge, gpt = live["characters"]
        emit(live, "narration", "卷轴已送达", round=5)
        live["table_talk"] = [
            dict(theater_table.line(live, c, "接话", "之前的发言"), round=5)
            for c in (cl, ge, ge, ds)
        ]
        story_focus.set_current(live, [ge["id"]])
    engine = Engine(store)
    calls = []

    async def reply(rid, purpose, profile, messages, **kwargs):
        calls.append(profile["id"])
        return dict(
            content=(
                "Gemini，你想试吗？"
                if len(calls) == 1
                else "好啊" if len(calls) == 2 else "<PASS>"
            )
        )

    monkeypatch.setattr(engine, "complete_once", reply)
    asyncio.run(
        theater_table.exchange(engine, store.get("rooms", room["id"]), "plan", "r")
    )
    assert calls == ["gpt", "gemini", "deepseek"]
    assert story_focus.current(store.get("rooms", room["id"])) == [ge["id"]]


def test_group_handoff(show):
    from app import story_focus
    from test_theater_handoff import settle

    _, r = show
    r.update(player_table=True, round=6)
    a, b, c, d = [x["id"] for x in r["characters"]]
    story_focus.set_current(r, [b, c])
    assert not story_focus.waiting_players(r)
    emit(
        r,
        "scene_settlement",
        "",
        audience="gm",
        round=4,
        receipt=dict(focus_actor_ids=[c]),
    )
    assert story_focus.waiting_players(r) == {a, d}
    assert settle(r, [c, b])["focus_actor_ids"] == []
    assert settle(r, [a, d])["focus_actor_ids"] == [a, d]
    assert settle(dict(r, player_table=False), [b, c])["focus_actor_ids"] == [b, c]
    r["characters"][0]["hp"] = 0
    assert story_focus.waiting_players(r) == {d}
