import asyncio
import copy
import json
import pytest
from fastapi.testclient import TestClient
from app import models, tactical
from app.engine import Engine
from app.main import create_app
from app.store import Store
from app.battle_director import START_TOOL
from test_battle_improvements import setup
from test_models import PROFILE, Stream, packet, install
import httpx


@pytest.mark.parametrize("streaming", [True, False])
@pytest.mark.parametrize("valid_json", [True, False])
def test_output_limit_is_not_misreported_as_connection_failure(
    monkeypatch, streaming, valid_json
):
    def handler(request):
        body = json.loads(request.content)
        assert body["max_tokens"] == 8192
        args = "{}" if valid_json else '{"map":'
        if streaming:
            wire = packet(
                {
                    "tool_calls": [
                        dict(
                            index=0,
                            id="cut",
                            function=dict(name="create_battle", arguments=args),
                        )
                    ]
                }
            ) + packet(finish="length")
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                stream=Stream([wire]),
            )
        return httpx.Response(
            200,
            json=dict(
                choices=[
                    dict(
                        finish_reason="length",
                        message=dict(
                            role="assistant",
                            tool_calls=[
                                dict(
                                    id="cut",
                                    function=dict(name="create_battle", arguments=args),
                                )
                            ],
                        ),
                    )
                ]
            ),
        )

    install(monkeypatch, handler)
    with pytest.raises(models.ModelError, match="长度上限"):
        asyncio.run(
            models.complete(
                PROFILE | dict(stream=streaming),
                [dict(role="user", content="build")],
                [START_TOOL],
            )
        )


def generation_store(tmp_path):
    room, c = setup()
    room["combat"].pop("map")
    room["combat"].pop("positions")
    room.update(
        busy=True,
        run_id="setup",
        host="host",
        members=["host"],
        premise="山道上的遭遇",
        name="导入副本",
        round=12,
        dm_profile="real",
    )
    room["dm_checkpoint"] = dict(
        round=12, messages=[dict(role="user", content="STALE-CHECKPOINT")]
    )
    store = Store(tmp_path / "game.sqlite3")
    store.put("rooms", room)
    store.put("profiles", dict(id="real", model="test", tools=True))
    return store, room, c


def response(room, invalid=False):
    args = tactical.example(room)
    args.pop("op")
    if invalid:
        args["map"]["regions"][0]["runs"].pop()
    return dict(
        role="assistant",
        content="",
        tool_calls=[
            dict(
                id="setup-call",
                type="function",
                function=dict(name="create_battle", arguments=json.dumps(args)),
            )
        ],
    )


def test_setup_repairs_invalid_geometry_without_advancing_story_or_spending_pc_resources(
    tmp_path, monkeypatch
):
    store, room, c = generation_store(tmp_path)
    engine = Engine(store)
    monkeypatch.setattr(engine.battles, "kick", lambda _: None)
    seen = []

    async def fake(profile, messages, tools=None):
        seen.append(copy.deepcopy(messages))
        assert [t["function"]["name"] for t in tools] == ["create_battle"]
        assert "STALE-CHECKPOINT" not in json.dumps(messages)
        if len(seen) == 2:
            assert store.get("rooms", room["id"])["combat"] == room["combat"]
            assert "校验失败" in messages[-1]["content"]
        return response(room, invalid=len(seen) == 1)

    monkeypatch.setattr(models, "complete", fake)
    asyncio.run(engine.setup_battle(room["id"], "setup"))
    saved = store.get("rooms", room["id"])
    assert len(seen) == 2 and saved["combat"]["map"]
    assert not saved["busy"] and not saved["error"]
    assert saved["characters"] == room["characters"] and saved["round"] == 12
    assert "dm_checkpoint" not in saved
    assert not any(
        e["kind"] == "action" for e in saved["events"][len(room["events"]) :]
    )


def test_failed_setup_keeps_imported_battle_and_checkpoint(tmp_path, monkeypatch):
    store, room, c = generation_store(tmp_path)
    engine = Engine(store)
    calls = []

    async def fake(*args):
        calls.append(1)
        return response(room, invalid=True)

    monkeypatch.setattr(models, "complete", fake)
    asyncio.run(engine.setup_battle(room["id"], "setup"))
    saved = store.get("rooms", room["id"])
    assert len(calls) == 3 and "校验失败" in saved["error"] and not saved["busy"]
    assert (
        saved["combat"] == room["combat"] and saved["characters"] == room["characters"]
    )
    assert saved["dm_checkpoint"] == room["dm_checkpoint"]


def test_setup_cancellation_discards_late_model_result(tmp_path, monkeypatch):
    store, room, c = generation_store(tmp_path)
    engine = Engine(store)

    async def fake(*args):
        with store.edit(room["id"]) as live:
            live["run_id"] = "other"
        return response(room)

    monkeypatch.setattr(models, "complete", fake)
    asyncio.run(engine.setup_battle(room["id"], "setup"))
    assert store.get("rooms", room["id"])["combat"] == room["combat"]


def test_setup_endpoint_is_host_only_and_does_not_use_story_scheduler(
    tmp_path, monkeypatch
):
    app = create_app(tmp_path, battle_lab=True)
    seen = []
    monkeypatch.setattr(
        app.state.engine, "launch_battle_setup", lambda *args: seen.append(args)
    )
    monkeypatch.setattr(
        app.state.engine, "launch", lambda *args: pytest.fail("story scheduler invoked")
    )
    with TestClient(app) as client:
        client.post(
            "/api/auth/register", json=dict(username="host", password="test-password")
        )
        room = client.post("/api/rooms", json=dict(name="setup")).json()
        rid = room["id"]
        app.state.store.put("profiles", dict(id="real", model="test", tools=True))
        with app.state.store.edit(rid) as live:
            live["dm_profile"] = "real"
        assert client.post(f"/api/rooms/{rid}/battle/generate").status_code == 200
        assert len(seen) == 1
        assert client.post(f"/api/rooms/{rid}/battle/generate").status_code == 409
        client.post("/api/auth/logout")
        client.post(
            "/api/auth/register", json=dict(username="other", password="test-password")
        )
        assert client.post(f"/api/rooms/{rid}/battle/generate").status_code in (
            403,
            404,
        )


@pytest.mark.parametrize("streaming", [True, False])
def test_claude_truncated_tool_reports_length_and_uses_encounter_budget(
    monkeypatch, streaming
):
    def handler(request):
        assert json.loads(request.content)["max_tokens"] == 8192
        if not streaming:
            return httpx.Response(200, json=dict(stop_reason="max_tokens", content=[]))
        events = [
            dict(
                type="content_block_start",
                index=0,
                content_block=dict(
                    type="tool_use", id="cut", name="create_battle", input={}
                ),
            ),
            dict(
                type="content_block_delta",
                index=0,
                delta=dict(type="input_json_delta", partial_json='{"map":'),
            ),
            dict(type="content_block_stop", index=0),
            dict(type="message_delta", delta=dict(stop_reason="max_tokens")),
            dict(type="message_stop"),
        ]
        wire = "".join("data: " + json.dumps(e) + "\n\n" for e in events).encode()
        return httpx.Response(
            200, headers={"content-type": "text/event-stream"}, stream=Stream([wire])
        )

    install(monkeypatch, handler)
    with pytest.raises(models.ModelError, match="长度上限"):
        asyncio.run(
            models.complete(
                PROFILE | dict(protocol="anthropic", stream=streaming),
                [dict(role="user", content="build")],
                [START_TOOL],
            )
        )
