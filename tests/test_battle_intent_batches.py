import asyncio
import copy
import json
import httpx
import pytest
from app import models, tactical
from app.battle_director import BattleDirector, INTENT_TOOL
from app.store import Store
from test_battle_improvements import setup
from test_models import PROFILE, install


def call(room, c, key, op, **kw):
    return dict(
        id=key,
        type="function",
        function=dict(
            name="battle_act",
            arguments=json.dumps(
                dict(op=op, actor_id=c["id"], turn_id=tactical.turn_id(room), **kw)
            ),
        ),
    )


def fixture(tmp_path):
    room, c = setup()
    c.update(mode="ai", profile_id="fake")
    room.update(busy=True, run_id="decision", host="host", members=["host"])
    store = Store(tmp_path / "game.sqlite3")
    store.put("rooms", room)
    store.put("profiles", dict(id="fake", tools=True))
    return store, room, c, BattleDirector(store)


def run_turn(director, room, c):
    return asyncio.run(
        director.ai_turn(
            room["id"],
            c["id"],
            c["control_version"],
            tactical.turn_id(room),
            None,
            "decision",
        )
    )


@pytest.mark.parametrize("protocol", ["openai", "anthropic"])
def test_only_tactical_tool_requests_force_single_call(monkeypatch, protocol):
    seen = []

    def respond(request):
        body = json.loads(request.content)
        seen.append(body)
        if protocol == "openai":
            return httpx.Response(
                200,
                json=dict(
                    choices=[
                        dict(
                            finish_reason="stop",
                            message=dict(role="assistant", content="test"),
                        )
                    ]
                ),
            )
        return httpx.Response(
            200,
            json=dict(stop_reason="end_turn", content=[dict(type="text", text="test")]),
        )

    install(monkeypatch, respond)
    profile = PROFILE | dict(protocol=protocol, stream=False)
    asyncio.run(models.complete(profile, [], [INTENT_TOOL]))
    asyncio.run(models.complete(profile, [], models.TOOLS[:1]))
    if protocol == "openai":
        assert seen[0]["parallel_tool_calls"] is False
        assert seen[0]["tool_choice"] == dict(
            type="function", function=dict(name="battle_act")
        )
    else:
        assert seen[0]["tool_choice"] == dict(
            type="tool", name="battle_act", disable_parallel_tool_use=True
        )
        assert "parallel_tool_calls" not in seen[0]
    assert "tool_choice" not in seen[1] and "parallel_tool_calls" not in seen[1]


def test_rejected_batch_executes_nothing_and_feedback_covers_all_calls(
    tmp_path, monkeypatch
):
    store, room, c, director = fixture(tmp_path)
    seen = []

    async def fake(profile, messages, tools=None):
        seen.append(copy.deepcopy(messages))
        if len(seen) == 1:
            return dict(
                role="assistant",
                tool_calls=[
                    call(room, c, "move-batch", "move", to=dict(x=2, y=1)),
                    call(room, c, "end-batch", "end_turn"),
                ],
            )
        live = store.get("rooms", room["id"])
        assert (
            live["combat"] == room["combat"]
            and live["characters"] == room["characters"]
        )
        feedback = messages[-2:]
        assert [m["tool_call_id"] for m in feedback] == ["move-batch", "end-batch"]
        assert all("均未执行" in m["content"] for m in feedback)
        return dict(
            role="assistant", tool_calls=[call(room, c, "end-only", "end_turn")]
        )

    monkeypatch.setattr(models, "complete", fake)
    run_turn(director, room, c)
    saved = store.get("rooms", room["id"])
    assert len(seen) == 2 and "move-batch" not in str(saved["requests"])
    assert not any(e.get("operation") == "move" for e in saved["events"])
    assert saved["combat"]["positions"][c["id"]] == room["combat"]["positions"][c["id"]]


def test_correction_preserves_previously_executed_movement_without_replay(
    tmp_path, monkeypatch
):
    store, room, c, director = fixture(tmp_path)
    seen = []

    async def fake(*args):
        seen.append(1)
        move = call(room, c, "move", "move", to=dict(x=2, y=1))
        end = call(room, c, "end", "end_turn")
        if len(seen) == 1:
            return dict(role="assistant", tool_calls=[move])
        if len(seen) == 2:
            return dict(role="assistant", tool_calls=[move, end])
        live = store.get("rooms", room["id"])
        assert live["combat"]["positions"][c["id"]] == dict(x=2, y=1)
        assert live["combat"]["budgets"][c["id"]]["movement"] == 25
        return dict(role="assistant", tool_calls=[end])

    monkeypatch.setattr(models, "complete", fake)
    run_turn(director, room, c)
    saved = store.get("rooms", room["id"])
    assert len([e for e in saved["events"] if e.get("operation") == "move"]) == 1
    assert len(seen) == 3


def test_repeated_batches_stop_after_two_corrections_without_spending_resources(
    tmp_path, monkeypatch
):
    store, room, c, director = fixture(tmp_path)
    attempts = []

    async def fake(*args):
        attempts.append(1)
        return dict(
            role="assistant",
            tool_calls=[
                call(room, c, "one", "move", to=dict(x=2, y=1)),
                call(room, c, "two", "end_turn"),
            ],
        )

    monkeypatch.setattr(models, "complete", fake)
    with pytest.raises(models.ModelError, match="自动纠正未成功"):
        run_turn(director, room, c)
    assert len(attempts) == 3
    assert store.get("rooms", room["id"])["combat"] == room["combat"]


def test_human_takeover_does_not_trigger_batch_correction_or_apply_late_intents(
    tmp_path, monkeypatch
):
    store, room, c, director = fixture(tmp_path)
    seen = []

    async def fake(*args):
        seen.append(1)
        with store.edit(room["id"]) as live:
            live["characters"][0]["mode"] = "human"
            live["characters"][0]["control_version"] += 1
        return dict(
            role="assistant",
            tool_calls=[
                call(room, c, "one", "move", to=dict(x=2, y=1)),
                call(room, c, "two", "end_turn"),
            ],
        )

    monkeypatch.setattr(models, "complete", fake)
    run_turn(director, room, c)
    assert len(seen) == 1
    assert store.get("rooms", room["id"])["combat"] == room["combat"]


def test_ai_weapon_attack_rejects_allies_without_spending_action(tmp_path, monkeypatch):
    store, room, c, director = fixture(tmp_path)
    attempts = []

    async def fake(profile, messages, tools=None):
        attempts.append(1)
        if len(attempts) == 1:
            return dict(
                role="assistant",
                tool_calls=[
                    call(
                        room,
                        c,
                        "self-hit",
                        "attack",
                        target_id=c["id"],
                        weapon="unarmed",
                    )
                ],
            )
        feedback = json.loads(messages[-1]["content"])
        assert "同阵营" in feedback["error"]
        assert c["id"] not in feedback["hostile_actor_ids"]
        live = store.get("rooms", room["id"])
        assert live["characters"] == room["characters"]
        assert live["combat"] == room["combat"]
        assert not live["requests"]
        return dict(role="assistant", tool_calls=[call(room, c, "done", "end_turn")])

    monkeypatch.setattr(models, "complete", fake)
    run_turn(director, room, c)
    assert len(attempts) == 2
    assert not any(
        e.get("operation") == "attack" for e in store.get("rooms", room["id"])["events"]
    )


def test_ai_team_view_is_relative_to_actor_not_party_label(tmp_path):
    store, room, c, director = fixture(tmp_path)
    enemy, other = room["combat"]["enemies"][:2]
    view = director.ai_view(room, enemy["id"])
    relations = {u["id"]: u["relation"] for u in view["units"]}
    assert relations[enemy["id"]] == "self"
    assert relations[other["id"]] == "ally"
    assert relations[c["id"]] == "hostile"
    assert view["hostile_actor_ids"] == [c["id"]]
    assert director.ai_view(room, c["id"])["hostile_actor_ids"] == [
        enemy["id"],
        other["id"],
    ]
