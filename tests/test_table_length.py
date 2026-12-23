import asyncio
import json
from types import SimpleNamespace

import pytest
from app import theater_table as table, theater, models
from app.engine import Engine
from scripts.theater import show as program
from test_theater import show


def issue(show, answers):
    store, room = show
    room.update(player_table=True, round=2)
    program.configure(room)
    actor = room["characters"][2]
    store.profiles[actor["profile_id"]]["demo"] = False
    calls = []

    async def complete(rid, purpose, profile, messages, **kwargs):
        calls.append((kwargs["table_mode"], profile["id"], messages))
        result = answers[len(calls) - 1]
        if isinstance(result, Exception):
            raise result
        return {"content": result}

    engine = SimpleNamespace(store=store, complete_once=complete)
    line = asyncio.run(
        table.speak(engine, room, actor, "测试私密上下文", theater.TABLE["plan"], [])
    )
    return line, calls, room


def test_condense_target_and_privacy(show):
    draft = json.dumps(dict(text="我来试试！" * 40 + "GPT，你敢赌吗？", reply_to="GPT"))
    text = "GPT，我来试试！你敢赌吗？"
    line, calls, room = issue(show, [draft, text])
    assert line == (text, room["characters"][3]["id"])
    assert [c[0] for c in calls] == ["dialogue", "condense"]
    assert calls[0][1] == calls[1][1]
    assert "测试私密上下文" not in str(calls[1])
    assert "秘密任务" not in str(calls[1])
    assert theater.TABLE["brief"] in calls[0][2][-1]["content"]


@pytest.mark.parametrize("text", ["好" * 150, "<PASS>", "秘密任务" + "哈" * 160])
def test_single_call(show, text):
    line, calls, _ = issue(show, [text])
    assert len(calls) == 1
    assert (line is not None) == (len(text) == 150)


@pytest.mark.parametrize(
    "answer,reason",
    [
        ("GPT" + "呀" * 151, "condense_too_long"),
        ("我的秘密任务是...", "condense_private"),
        ("Claude，你来吗？", "condense_target"),
        (asyncio.TimeoutError(), "condense_timeout"),
        (models.ModelError("出错"), "condense_model_error"),
        ("<PASS>", "condense_pass"),
    ],
)
def test_no_invalid_rewrites(show, answer, reason, monkeypatch):
    records = []
    monkeypatch.setattr("app.diagnostics.record", lambda **row: records.append(row))
    line, calls, _ = issue(show, ["GPT，你敢赌吗？" + "呀" * 151, answer])
    assert not line and len(calls) == 2
    assert records[-1]["outcome"] == reason


def test_table_budget_isolation(monkeypatch):
    calls = []

    async def request(profile, messages, tools, **kw):
        calls.append(kw)
        if len(calls) == 1:
            raise models.OutputTruncated("max_tokens")
        return dict(content="收到")

    monkeypatch.setattr(models, "complete", request)
    for purpose, meta in [
        ("stage_reply", dict(table_mode="dialogue")),
        ("pc_action", {}),
    ]:
        asyncio.run(
            Engine.complete_at_endpoint(
                None,
                "room",
                purpose,
                dict(protocol="gemini", model="gemini-4-hydrogen"),
                [],
                None,
                **meta
            )
        )
    assert calls == [dict(short_table_reply=True), dict(output_limit=8192), {}]


def test_short_direct_reply_after_dash(show):
    line, calls, room = issue(show, ["本喵认栽——**Claude**，你敢打赌吗？"])
    assert line[1] == room["characters"][1]["id"]
    assert len(calls) == 1


def test_request_to_decide(show):
    line, calls, room = issue(show, ["这颗石子什么时候丢，**GPT你拿主意**，我等你。"])
    assert line[1] == room["characters"][3]["id"]
