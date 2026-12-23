"""Isolation and checkpoint tests for the production-only show tracks."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from app import theater_table as table
from app.engine import dm_context_messages, pc_messages
from scripts.theater import show as program
from scripts.theater.analysis.source import extract, frames
from scripts.theater.cast import create
from test_theater import show
from test_theater_missions import game


def test_new_module_uses_recommended_level(show):
    _, r = show
    new = create(r["cast_profiles"], module="wolves-of-welton")
    assert new["starting_level"] == 3
    assert {c["dnd"]["level"] for c in new["characters"]} == {3}


def test_memory_only_reaches_named_guest_at_table(game, monkeypatch):
    store, r = game
    monkeypatch.setattr("app.knowledge.gm_context", lambda room: "sample")
    marker = "往期发言-OK123"
    r["guest_memories"] = {"deepseek": [dict(actor="GPT", text=marker)]}

    async def complete(_, purpose, profile, messages, **meta):
        assert purpose == "stage_reply"
        assert (marker in str(messages)) == (profile["id"] == "deepseek")
        return {"content": "我先去看看。"}

    engine = SimpleNamespace(store=store, complete_once=complete)
    for c in r["characters"]:
        asyncio.run(table.speak(engine, r, c, "", "自由交流", []))
        action, _ = pc_messages(r, c, store.profiles[c["profile_id"]], False)
        assert marker not in str(action)
    assert marker not in str(dm_context_messages(r, dict(protocol="responses"), "DM"))


def test_aftershow_resume_and_source_filter(game, monkeypatch):
    store, r = game
    with store.edit(r["id"]) as live:
        track = live["theater_show"]
        track["intros"] = {k: "你好" for k in track["missions"]}
        track["closed"] = True
        track["aftershow"] = [dict(player="deepseek", text="等一下。")]
        track["private"] = "不能读取"
    room = store.get("rooms", r["id"])
    questions = []

    async def ask(engine, room, purpose, pid, system, user, parse, owner):
        assert "不能读取" not in user and "等一下。" in user
        questions.append(pid)
        return parse("我的第" + str(len(questions)) + "句")

    monkeypatch.setattr(program, "ask", ask)
    for _ in range(2):
        asyncio.run(program.aftershow(SimpleNamespace(store=store), room))
    assert questions == ["claude", "gemini", "gpt"]
    folder = store.path.parent
    _, rows, _ = extract(frames(folder))
    assert [r["id"] for r in rows if r.get("phase") == "赛后闲聊"] == [
        "A-0",
        "A-1",
        "A-2",
        "A-3",
    ]
    assert store.get("rooms", r["id"])["events"] == room["events"]
    path = folder / "choice.json"
    path.write_text(json.dumps(dict(run=".", quotes={"claude": ["A-1"]})))
    (folder / "summary.json").write_text('{"status":"finished"}')
    assert (
        program.guest_memories(path, "wolves-of-welton")["claude"][0]["text"]
        == "我的第1句"
    )
    with pytest.raises(ValueError):
        program.guest_memories(path, "wild-sheep-chase")
    path.write_text(json.dumps(dict(run=".", quotes={"claude": ["M-claude"]})))
    with pytest.raises(ValueError):
        program.guest_memories(path, "wolves-of-welton")
