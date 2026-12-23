"""Exercise kernel geometry, snapshots and control through the main campaign APIs."""

import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from app import dnd2024 as dnd, inventory, models
from app.combat_v2 import session
from app.combat_v2.engine import CombatEngine
from app.main import create_app
from test_main_battle_flow import ready, settlement_call, wait_room


def setup_encounter(
    app,
    client,
    monkeypatch,
    *,
    enemy_hp=8,
    enemy_x=1,
    conditions=(),
    walls=(),
    prepare=None,
    enemy_options=None,
    map_options=None,
    surprised=(),
    dice=None,
):
    rid = ready(app, client)
    if prepare:
        with app.state.store.edit(rid) as live:
            prepare(live["characters"][0]["dnd"])
    room = app.state.store.get("rooms", rid)
    cid = room["characters"][0]["id"]
    board = dict(
        width=8,
        height=5,
        regions=[dict(id="ground", name="山道", runs=[[y, 0, 8] for y in range(5)])],
        obstacles=list(walls),
    ) | (map_options or {})
    placements = [dict(actor=cid, x=0, y=0), dict(actor="guard", x=enemy_x, y=0)]
    placements += [
        dict(actor=c["id"], x=5, y=i) for i, c in enumerate(room["characters"][1:], 1)
    ]
    config = dict(
        map=board,
        enemies=[
            dict(
                ref="guard",
                name="守卫",
                hp=enemy_hp,
                ac=5,
                dex=1,
                range=[5, 5],
                speed=30,
                attack_bonus=2,
                damage="1d6+1",
                **(enemy_options or {}),
            )
        ],
        placements=placements,
        opening="守卫冲出树丛。",
        end_conditions=list(conditions),
        surprised=list(surprised),
    )
    observed = []

    async def model(profile, messages, tools=None):
        offered = [tool["function"]["name"] for tool in tools or []]
        if "create_battle" in offered:
            return dict(
                role="assistant",
                tool_calls=[
                    {
                        "id": "start",
                        "type": "function",
                        "function": dict(
                            name="create_battle", arguments=json.dumps(config)
                        ),
                    }
                ],
            )
        if "服务器战果" in messages[-1]["content"]:
            observed.append(messages[-1]["content"])
            return dict(role="assistant", content="山道恢复安静。")
        if "settle_scene" in offered:
            return settlement_call()
        if "服务器结算回执" in messages[-1]["content"]:
            return dict(role="assistant", content="山道恢复安静。")
        return dict(role="assistant", content="我留意四周。")

    monkeypatch.setattr(models, "complete", model)
    monkeypatch.setattr(session, "engine", lambda: CombatEngine(dice or (lambda sides: sides)))
    response = client.post(f"/api/rooms/{rid}/turn")
    assert response.status_code == 200, response.text
    saved = wait_room(app, rid, lambda r: not r["busy"])
    assert not saved["error"], saved["error"]
    assert saved["combat"]["kernel"] == session.VERSION
    return rid, cid, observed


def info(client, rid):
    response = client.get(f"/api/rooms/{rid}/combat-v2")
    assert response.status_code == 200, response.text
    return response.json()


def operate(client, rid, snapshot, op, **fields):
    return client.post(
        f"/api/rooms/{rid}/combat-v2/command",
        json={
            "encounter_id": snapshot["encounter_id"],
            "revision": snapshot["revision"],
            "op": op,
            **fields,
        },
    )


def test_browser_damage_choice_keeps_the_rule_value(tmp_path, monkeypatch):
    app = create_app(tmp_path, battle_lab=False)
    with TestClient(app) as client:
        rid, _, _ = setup_encounter(app, client, monkeypatch)
        board = info(client, rid)
        weapon = next(w["id"] for w in board["weapons"] if "guard" in w["targets"])
        response = operate(
            client, rid, board, "act",
            intent=dict(action_id="core.attack", target_id="guard", weapon_id=weapon),
        )
        assert response.status_code == 200, response.text
        board = info(client, rid)
        window = board["decisions"]
        assert window["rule_id"] == "feat.savage-attacker"
        assert "伤害掷骰" in window["description"]
        response = operate(client, rid, board, "answer", window_id=window["id"], accept=True)
        assert response.status_code == 200, response.text

        board = info(client, rid)
        window = board["decisions"]
        assert window["rule_id"] == "feat.savage-attacker.choose"
        assert window["target_ids"] == ["first", "second"]
        assert window["target_labels"]["first"].startswith("第一组（")
        assert window["target_labels"]["second"].startswith("第二组（")
        response = operate(
            client, rid, board, "answer",
            window_id=window["id"], accept=True, target_id="second",
        )
        assert response.status_code == 200, response.text


def test_main_action_uses_kernel_rolls_and_hands_off_once(tmp_path, monkeypatch):
    app = create_app(tmp_path, battle_lab=False)
    with TestClient(app) as client:
        rid, cid, observed = setup_encounter(app, client, monkeypatch)
        board = info(client, rid)
        assert board["current_id"] == cid and board["can_act"]
        assert [row["kind"] for row in board["events"]].count("initiative") == len(
            board["order"]
        )
        assert client.get(f"/api/rooms/{rid}").json()["phase"] == "battle"
        assert "combat_v2" not in client.get(f"/api/rooms/{rid}").json()
        weapon = next(w["id"] for w in board["weapons"] if "guard" in w["targets"])
        response = operate(
            client,
            rid,
            board,
            "act",
            intent=dict(action_id="core.attack", target_id="guard", weapon_id=weapon),
        )
        assert response.status_code == 200, response.text
        waiting = info(client, rid)
        assert waiting["decisions"]["rule_id"] == "feat.savage-attacker"
        resolved = operate(client, rid, waiting, "answer", window_id=waiting["decisions"]["id"], accept=False)
        assert resolved.status_code == 200, resolved.text
        saved = wait_room(app, rid, lambda r: r["combat"]["story_status"] == "done")
        assert saved["combat"]["outcome"] == "victory" and len(observed) == 1
        assert any(
            e["kind"] == "roll" and e["purpose"] == "attack"
            for e in saved["combat_v2"]["events"]
        )
        assert any(
            e["kind"] == "damage" and e["target"] == "guard"
            for e in saved["combat_v2"]["events"]
        )
        assert client.get(f"/api/rooms/{rid}").json()["phase"] == "story"
        assert len([e for e in saved["events"] if e.get("battle_result")]) == 1
        assert client.post(f"/api/rooms/{rid}/battle/retry").status_code == 200
        assert len(observed) == 1
        replay = operate(
            client,
            rid,
            board,
            "act",
            intent=dict(action_id="core.attack", target_id="guard", weapon_id=weapon),
        )
        assert replay.json() == response.json()


def test_closed_map_door_controls_routes_and_can_be_opened_from_kernel(
    tmp_path, monkeypatch
):
    app = create_app(tmp_path, battle_lab=False)
    with TestClient(app) as client:
        door = dict(
            id="pass", kind="door", **{"from": {"x": 5, "y": 0}, "to": {"x": 5, "y": 5}}
        )
        rid, _, _ = setup_encounter(app, client, monkeypatch, enemy_x=2, walls=[door])
        board = info(client, rid)
        assert not any(
            row["destination"] == dict(x=1, y=0) and len(row["path"]) == 1
            for row in board["reachable"]
        )
        assert not next(u for u in board["units"] if u["id"] == "guard")["visible"]
        assert next(obj for obj in board["objects"] if obj["id"] == "map:pass")[
            "interactions"
        ] == ["open"]
        response = operate(
            client,
            rid,
            board,
            "act",
            intent=dict(
                action_id="core.utilize", target_id="map:pass", interaction="open"
            ),
        )
        assert response.status_code == 200, response.text
        opened = info(client, rid)
        assert next(w for w in opened["map"]["obstacles"] if w["id"] == "pass")[
            "is_open"
        ]
        assert any(row["path"] == [dict(x=1, y=0)] for row in opened["reachable"])
        stale = operate(client, rid, board, "end_turn")
        assert stale.status_code == 409


def test_model_knows_allies_behind_a_door_without_marking_them_visible(tmp_path, monkeypatch):
    from app.combat_v2.interface import view
    from app.combat_v2.state import Position

    app = create_app(tmp_path, battle_lab=False)
    with TestClient(app) as client:
        door = dict(
            id="pass", kind="door", **{"from": {"x": 5, "y": 0}, "to": {"x": 5, "y": 5}}
        )
        rid, cid, _ = setup_encounter(app, client, monkeypatch, enemy_x=2, walls=[door])
        room = app.state.store.get("rooms", rid)
        state = session.load(room)
        ally = room["characters"][1]["id"]
        state.creatures[ally].location = Position(x=1, y=0)
        state.creatures[ally].hp = 0
        state.creatures[ally].unconscious = True
        token = session.reserve_controller(state, room)

        def units(*, for_model):
            return {unit["id"]: unit for unit in view(room, state, token, for_model=for_model)["units"]}

        hidden = units(for_model=True)
        assert hidden[cid]["visible"]
        assert hidden[ally]["allied"] and not hidden[ally]["visible"]
        assert "guard" not in hidden
        assert units(for_model=False)[ally]["visible"]

        state.objects["map:pass"].condition = "open"
        exposed = units(for_model=True)
        assert exposed[ally]["visible"]
        assert exposed["guard"]["visible"]


def test_reaction_permissions_and_pending_window_restore(tmp_path, monkeypatch):
    app = create_app(tmp_path, battle_lab=False)
    # Keep the AI reactor suspended so we can transfer ownership and serialize the pending action.
    monkeypatch.setattr(app.state.engine.battles, "kick", lambda rid: None)
    with TestClient(app) as client:
        rid, cid, _ = setup_encounter(app, client, monkeypatch, enemy_hp=100)
        before = info(client, rid)
        route = next(r for r in before["reachable"] if "守卫" in r["opportunity"])
        assert "守卫" in route["opportunity"]
        response = operate(
            client,
            rid,
            before,
            "act",
            intent=dict(action_id="core.move", path=route["path"]),
        )
        assert response.status_code == 200, response.text
        waiting = info(client, rid)
        window = waiting["decisions"]
        assert (
            window["owner_id"] == "guard"
            and window["rule_id"] == "core.opportunity_attack"
        )
        assert not waiting["can_act"]
        assert (
            operate(
                client, rid, waiting, "answer", window_id=window["id"], accept=False
            ).status_code
            == 403
        )
        exported = client.get(f"/api/rooms/{rid}/export").json()
        restored = client.post(
            "/api/restore",
            json=dict(bundle=exported, name="战斗副本", dm_profile="fake"),
        )
        assert restored.status_code == 200, restored.text
        restored_id = restored.json()["id"]
        copy_board = info(client, restored_id)
        assert (
            copy_board["decisions"]["id"] == window["id"]
            and copy_board["current_id"] == cid
        )
        with app.state.store.edit(restored_id) as live:
            from app.combat_v2.interface import Command

            session.execute(
                live,
                "dm",
                Command(
                    encounter_id=copy_board["encounter_id"],
                    revision=copy_board["revision"],
                    op="answer",
                    window_id=window["id"],
                    accept=False,
                ),
            )
        resumed = info(client, restored_id)
        assert resumed["decisions"] is None
        assert (
            next(u for u in resumed["units"] if u["id"] == cid)["position"]
            == route["destination"]
        )
        from app.combat_v2.automation import play

        async def unexpected_model(*args):
            pytest.fail("An ordinary enemy must answer its reaction locally")

        asyncio.run(play(app.state.store, unexpected_model, rid))
        resolved = info(client, rid)
        assert resolved["decisions"] is None
        assert any(
            event["kind"] == "decision" and event.get("accepted")
            and event.get("owner") == "guard"
            for event in resolved["events"]
        )


def test_invalid_enemy_model_batch_hands_turn_to_host(
    tmp_path, monkeypatch
):
    app = create_app(tmp_path, battle_lab=False)
    with TestClient(app) as client:
        rid, cid, _ = setup_encounter(
            app, client, monkeypatch, enemy_hp=100, enemy_x=4,
            enemy_options={"model_controlled": True},
        )
        with app.state.store.edit(rid) as room:
            state = session.load(room)
            state.turn_index = state.order.index("guard")
            room["combat_v2"]["state"] = state.model_dump(mode="json")
        calls = []

        async def complete(rid, purpose, profile, messages, tools):
            assert (
                purpose == "battle_v2" and tools[0]["function"]["name"] == "battle_act"
            )
            assert "当前单位" in messages[0]["content"]
            calls.append(1)

            def call(key, op):
                return dict(
                    type="function",
                    id=key,
                    function=dict(name="battle_act", arguments=json.dumps({"op": op})),
                )

            return dict(
                role="assistant",
                tool_calls=[call("a", "end_turn"), call("b", "end_turn")],
            )

        from app.combat_v2.automation import play

        # Let the next actor be human to leave the model loop at a known boundary.
        with app.state.store.edit(rid) as room:
            state = session.load(room)
            state.order = [
                "guard",
                cid,
                *[k for k in state.order if k not in {"guard", cid}],
            ]
            state.turn_index = 0
            initial = state.revision
            room["combat_v2"]["state"] = state.model_dump(mode="json")
        asyncio.run(play(app.state.store, complete, rid))
        board = info(client, rid)
        assert len(calls) == 2
        assert board["revision"] == initial
        assert board["current_id"] == "guard" and board["host_takeover"] and board["can_act"]
        assert operate(client, rid, board, "end_turn").status_code == 200
        resumed = info(client, rid)
        assert resumed["current_id"] == cid and not resumed["host_takeover"]


def test_invalid_model_reaction_hands_only_the_window_to_host(tmp_path, monkeypatch):
    from app.combat_v2.automation import play

    app = create_app(tmp_path, battle_lab=False)
    monkeypatch.setattr(app.state.engine.battles, "kick", lambda rid: None)
    with TestClient(app) as client:
        rid, cid, _ = setup_encounter(
            app, client, monkeypatch, enemy_hp=100, enemy_options={"model_controlled": True},
        )
        board = info(client, rid)
        route = next(r for r in board["reachable"] if r["opportunity"])
        response = operate(client, rid, board, "act", intent={
            "action_id": "core.move", "path": route["path"],
        })
        assert response.status_code == 200, response.text
        assert not info(client, rid)["can_act"]

        async def complete(*args):
            return {"content": "I would take the opportunity attack."}

        asyncio.run(play(app.state.store, complete, rid))
        board = info(client, rid)
        assert board["host_takeover"] and board["can_act"]
        assert board["current_id"] == cid and board["focus_id"] == "guard"
        response = operate(
            client, rid, board, "answer", window_id=board["decisions"]["id"], accept=False,
        )
        assert response.status_code == 200, response.text
        resumed = info(client, rid)
        assert not resumed["host_takeover"] and not resumed["decisions"]
        assert resumed["can_act"] and resumed["current_id"] == cid


@pytest.mark.parametrize("retreat", [False, True])
def test_ordinary_enemy_turn_never_requests_model(tmp_path, monkeypatch, retreat):
    app = create_app(tmp_path, battle_lab=False)
    director = app.state.engine.battles
    monkeypatch.setattr(director, "kick", lambda rid: None)
    with TestClient(app) as client:
        enemy_options = {}
        if retreat:
            enemy_options["tactics"] = {
                "retreat": {"hp_at_most": 100, "cells": [{"x": 7, "y": 0}]},
            }
        rid, cid, observed = setup_encounter(
            app, client, monkeypatch, enemy_hp=100, enemy_x=4,
            enemy_options=enemy_options,
        )
        with app.state.store.edit(rid) as room:
            state = session.load(room)
            state.order = ["guard", cid, *[key for key in state.order if key not in {"guard", cid}]]
            state.turn_index = 0
            room["combat_v2"]["state"] = state.model_dump(mode="json")
            if not retreat:
                del room["combat_v2"]["state"]["creatures"]["guard"]["model_controlled"]

        async def unexpected_model(*args):
            pytest.fail("Ordinary enemies must never call the model")

        monkeypatch.setattr(director, "complete", unexpected_model)
        client.portal.call(director.run, rid)
        room = app.state.store.get("rooms", rid)
        events = [event for event in room["combat_v2"]["events"] if event["actor_id"] == "guard"]
        assert any(event.get("action_id") == "core.move" for event in events)
        assert any(event["kind"] == "retreated" for event in events) is retreat
        if retreat:
            assert room["combat"]["outcome"] == "victory"
            enemy = room["combat"]["enemies"][0]
            assert enemy["retreated"] and enemy["hp"] == 100 and not enemy["dnd"]["death"]["dead"]
            wait_room(app, rid, lambda room: room["combat"]["story_status"] == "done")
            assert len(observed) == 1 and '"retreated": true' in observed[0]
        else:
            assert any(event.get("action_id") == "core.attack" for event in events)
            assert session.load(room).current.id == cid


def test_companion_turn_still_requests_its_model(tmp_path, monkeypatch):
    from app.combat_v2.automation import play

    app = create_app(tmp_path, battle_lab=False)
    monkeypatch.setattr(app.state.engine.battles, "kick", lambda rid: None)
    with TestClient(app) as client:
        rid, cid, _ = setup_encounter(app, client, monkeypatch, enemy_x=4)
        with app.state.store.edit(rid) as room:
            companion = room["characters"][1]
            profile = {"id": "companion-model", "model": "deepseek-v4-flash", "tools": True}
            companion["profile_id"] = profile["id"]
            companion["companion_id"] = "deepseek"
            room["companion_chat"] = {"guests": {}, "requests": {}, "job": None, "messages": [
                dict(kind="human", name="主持者", text="等会儿先移动寻找掩护。", at="2026-11-30T06:00:00Z"),
            ]}
            state = session.load(room)
            state.order = [companion["id"], cid, *[
                key for key in state.order if key not in {companion["id"], cid}
            ]]
            state.turn_index = 0
            room["combat_v2"]["state"] = state.model_dump(mode="json")
        app.state.store.put("profiles", profile)
        calls = []

        async def complete(room_id, purpose, selected, messages, tools):
            calls.append((purpose, selected["id"]))
            assert "扮演者是跨战役 AI 伙伴 DeepSeek" in messages[0]["content"]
            assert messages[1]["_cache_prefix"] and "战场地图" in json.loads(messages[1]["content"])
            assert "等会儿先移动寻找掩护。" not in messages[1]["content"]
            live = json.loads(messages[-1]["content"])
            assert live["桌外讨论"][0]["text"] == "等会儿先移动寻找掩护。"
            assert "path" not in live["战况"]["reachable"][0]
            assert "obstacle_states" in live["战况"]
            actions = [
                dict(action_id="core.move", point=dict(x=6, y=1)),
                dict(action_id="core.move", point=dict(x=5, y=1)),
                dict(action_id="core.dodge"),
                dict(action_id="core.move", point=dict(x=5, y=1)),
            ]
            return dict(
                tool_calls=[dict(
                    id="companion-plan", function=dict(
                        name="battle_act", arguments=json.dumps(dict(op="plan", actions=actions)),
                    ),
                )],
            )

        asyncio.run(play(app.state.store, complete, rid))
        assert calls == [("battle_v2", "companion-model")]
        board = info(client, rid)
        assert board["current_id"] == cid
        assert next(u for u in board["units"] if u["id"] == companion["id"])["companion_id"] == "deepseek"
        actions = [e["action_id"] for e in board["events"] if e["kind"] == "action_used"]
        assert actions == ["core.move", "core.dodge", "core.move"]


def test_companion_scouts_around_cover_then_replans_on_visible_enemy(tmp_path, monkeypatch):
    from app.combat_v2.automation import fallback, play
    from app.combat_v2.geometry import sees_creature
    from app.combat_v2.interface import view
    from app.combat_v2.state import Position

    app = create_app(tmp_path, battle_lab=False)
    monkeypatch.setattr(app.state.engine.battles, "kick", lambda rid: None)
    wall = {"id": "cover", "kind": "wall", "from": {"x": 5, "y": 0}, "to": {"x": 5, "y": 6}}
    with TestClient(app) as client:
        rid, human, _ = setup_encounter(app, client, monkeypatch, enemy_x=2, walls=[wall])
        with app.state.store.edit(rid) as room:
            companion = room["characters"][1]
            profile = {"id": "scout-model", "model": "deepseek-v4-flash", "tools": True}
            companion["profile_id"] = profile["id"]
            state = session.load(room)
            state.creatures[human].location = Position(x=1, y=4)
            scout = state.creatures[companion["id"]]
            scout.location = Position(x=0, y=0)
            state.order = [scout.id, human, *[key for key in state.order if key not in {scout.id, human}]]
            state.turn_index = 0
            room["combat_v2"]["state"] = state.model_dump(mode="json")
            assert not sees_creature(state, scout, state.creatures["guard"])
            snapshot = view(room, state, session.reserve_controller(state, room), for_model=True)
            assert fallback(state, snapshot).intent.action_id == "core.move", (
                scout.movement, len(snapshot["reachable"]), snapshot["phase"],
            )
        app.state.store.put("profiles", profile)
        calls = []

        async def complete(room_id, purpose, selected, messages, tools):
            board = json.loads(messages[-1]["content"])["战况"]
            visible_ids = [row["id"] for row in board["units"]]
            calls.append(visible_ids)
            if len(calls) == 1:
                assert "guard" not in visible_ids and "候选侦查落点" in messages[0]["content"]
                landing = next(route["destination"] for route in board["scout_routes"]
                               if sees_creature(state, scout.model_copy(update={
                                   "location": Position.model_validate(route["destination"]),
                               }), state.creatures["guard"]))
                args = dict(op="plan", actions=[dict(action_id="core.move", point=landing)])
            else:
                assert "guard" in visible_ids
                args = dict(op="end_turn")
            return dict(tool_calls=[dict(id="scout-plan", function=dict(
                name="battle_act", arguments=json.dumps(args),
            ))])

        asyncio.run(play(app.state.store, complete, rid))
        assert len(calls) == 2 and info(client, rid)["current_id"] == human


@pytest.mark.parametrize("response", ["attack_list", "invalid_missiles", "empty"])
def test_companion_accepts_valid_plan_or_hands_turn_to_host(tmp_path, monkeypatch, response):
    from app.combat_v2.automation import play

    app = create_app(tmp_path, battle_lab=False)
    monkeypatch.setattr(app.state.engine.battles, "kick", lambda rid: None)
    with TestClient(app) as client:
        rid, cid, _ = setup_encounter(app, client, monkeypatch, enemy_hp=100, enemy_x=4)
        with app.state.store.edit(rid) as room:
            companion = room["characters"][1]
            state = session.load(room)
            actor = state.creatures[companion["id"]]
            actor.location = actor.location.model_copy(update={"x": 4, "y": 1})
            state.order.remove(actor.id)
            state.order.remove(cid)
            state.order[:0] = [actor.id, cid]
            state.turn_index = 0
            room["combat_v2"]["state"] = state.model_dump(mode="json")
        calls = []

        async def complete(room_id, purpose, profile, messages, tools):
            assert "每回合最多消耗一个法术位施法" in messages[0]["content"]
            snapshot = json.loads(messages[1]["content"])
            calls.append(snapshot)
            if response == "attack_list":
                weapon = next(w for w in snapshot["战况"]["weapons"] if "guard" in w["targets"])
                actions = [dict(action_id="core.attack", weapon_id=weapon["id"], targets=["guard"])]
            elif response == "invalid_missiles":
                targets = ["guard"] if len(calls) == 1 else []
                actions = [dict(action_id="spell.magic-missile", slot=1, targets=targets)]
            else:
                actions = []
            return dict(
                _request_id=f"plan-{len(calls)}",
                tool_calls=[dict(
                    id=f"call-{len(calls)}", function=dict(
                        name="battle_act", arguments=json.dumps(dict(op="plan", actions=actions)),
                    ),
                )],
            )

        asyncio.run(play(app.state.store, complete, rid))
        board = info(client, rid)
        actions = [
            e["action_id"] for e in board["events"]
            if e["kind"] == "action_used" and e["actor_id"] == actor.id
        ]
        assert len(calls) == (1 if response == "attack_list" else 2)
        if response == "attack_list":
            assert board["current_id"] == cid and not board["host_takeover"]
            assert actions == ["core.attack"]
        else:
            assert board["current_id"] == actor.id and board["host_takeover"] and board["can_act"]
            assert actions == []
            assert app.state.store.get("rooms", rid)["characters"][1]["mode"] == "ai"
            asyncio.run(play(app.state.store, complete, rid))
            assert len(calls) == 2
            path = tmp_path / "logs/model-requests.jsonl"
            rejection = json.loads(path.read_text().splitlines()[-1])
            assert rejection["event"] == "model_action_rejected"
            assert rejection["request_id"] == "plan-2"
            assert rejection["detail"]["handed_to_host"]
            if response == "invalid_missiles":
                assert "targets 应有 3 项" in rejection["detail"]["error"]
            with TestClient(app) as guest:
                assert guest.post("/api/auth/register", json={
                    "username": "guest", "password": "guest-password",
                }).status_code == 200
                teammate = app.state.store.get("rooms", rid)["characters"][2]["id"]
                invite = client.post(f"/api/rooms/{rid}/invites/{teammate}").json()["code"]
                assert guest.post("/api/join", json={"code": invite}).status_code == 200
                guest_board = info(guest, rid)
                assert guest_board["host_takeover"] and not guest_board["can_act"]
                assert operate(guest, rid, guest_board, "end_turn").status_code == 403
            response = operate(client, rid, board, "act", intent={"action_id": "core.dodge"})
            assert response.status_code == 200, response.text
            board = info(client, rid)
            assert board["host_takeover"] and board["budget"]["actions"] == 0
            assert operate(client, rid, board, "end_turn").status_code == 200
            assert not info(client, rid)["host_takeover"]


@pytest.mark.parametrize("spell", ["spell.fire-bolt", "spell.magic-missile"])
def test_model_spell_targets_are_checked_before_executing_turn(tmp_path, monkeypatch, spell):
    from app.combat_v2.automation import play

    app = create_app(tmp_path, battle_lab=False)
    monkeypatch.setattr(app.state.engine.battles, "kick", lambda rid: None)
    with TestClient(app) as client:
        rid, cid, _ = setup_encounter(app, client, monkeypatch, enemy_hp=100, enemy_x=4)
        with app.state.store.edit(rid) as room:
            state = session.load(room)
            actor = state.creatures[room["characters"][1]["id"]]
            actor.feature = [spell]
            actor.spell_slots = {"1": 1}
            state.order = [actor.id, cid, *[
                key for key in state.order if key not in {actor.id, cid}
            ]]
            state.turn_index = 0
            room["combat_v2"]["state"] = state.model_dump(mode="json")
        calls = []

        async def complete(room_id, purpose, profile, messages, tools):
            calls.append(json.loads(messages[1]["content"])["战况"])
            live = session.load(app.state.store.get("rooms", rid))
            assert live.revision == state.revision
            assert live.current.location == actor.location
            properties = tools[0]["function"]["parameters"]["$defs"]["Intent"]["properties"]
            assert "targets" in properties and "target_id" not in properties
            cast = dict(action_id=spell)
            if spell == "spell.fire-bolt":
                cast["target_id"] = "guard"
            else:
                cast.update(slot=1, skill=None, interaction=None)
            actions = [dict(action_id="core.move", point=dict(x=6, y=1)), cast]
            return dict(tool_calls=[dict(
                id=str(len(calls)),
                function=dict(
                    name="battle_act", arguments=json.dumps(dict(op="plan", actions=actions)),
                ),
            )])

        asyncio.run(play(app.state.store, complete, rid))
        assert len(calls) == (2 if spell == "spell.magic-missile" else 1)
        board = info(client, rid)
        events = [e for e in board["events"] if e["actor_id"] == actor.id]
        if spell == "spell.magic-missile":
            assert board["current_id"] == actor.id and board["host_takeover"]
            assert board["revision"] == state.revision
            assert not any(e["kind"] == "action_used" for e in events)
            failure = json.loads((tmp_path / "logs/model-requests.jsonl").read_text().splitlines()[-1])
            assert "第 2 步" in failure["detail"]["error"]
        else:
            assert board["current_id"] == cid
            assert [e["action_id"] for e in events if e["kind"] == "action_used"] == [
                "core.move", spell,
            ]
            assert any(e["kind"] == "damage" and e["target"] == "guard" for e in events)


@pytest.mark.parametrize("recover", [False, True])
def test_model_turn_plan_survives_player_reaction_and_hands_over_failed_step(tmp_path, monkeypatch, recover):
    from app.combat_v2.automation import play

    app = create_app(tmp_path, battle_lab=False)
    monkeypatch.setattr(app.state.engine.battles, "kick", lambda rid: None)
    with TestClient(app) as client:
        rid, cid, _ = setup_encounter(
            app, client, monkeypatch, enemy_hp=100,
            enemy_options={"model_controlled": True},
        )
        with app.state.store.edit(rid) as room:
            state = session.load(room)
            state.creatures[cid].hand_weapons = {"main_hand": "dagger"}
            state.order.remove("guard")
            state.order.insert(0, "guard")
            state.turn_index = 0
            room["combat_v2"]["state"] = state.model_dump(mode="json")

        calls = []

        async def complete(room_id, purpose, profile, messages, tools):
            if calls:
                assert "此前成功的步骤已经结算" in messages[-1]["content"]
            calls.append(json.loads(messages[1]["content"]))
            actions = [
                dict(action_id="core.move", point=dict(x=3, y=0)),
                dict(action_id="core.dodge"),
                dict(action_id="core.move", point=dict(x=0, y=0)),
            ]
            if recover and len(calls) == 2:
                return dict(tool_calls=[dict(id="2", function=dict(
                    name="battle_act", arguments=json.dumps(dict(op="end_turn")),
                ))])
            return dict(tool_calls=[dict(
                id=str(len(calls)),
                function=dict(
                    name="battle_act", arguments=json.dumps(dict(op="plan", actions=actions)),
                ),
            )])

        asyncio.run(play(app.state.store, complete, rid))
        board = info(client, rid)
        assert len(calls) == 1
        assert board["decisions"]["owner_id"] == cid
        assert board["decisions"]["rule_id"] == "core.opportunity_attack"
        response = operate(
            client, rid, board, "answer", window_id=board["decisions"]["id"], accept=False,
        )
        assert response.status_code == 200
        asyncio.run(play(app.state.store, complete, rid))
        board = info(client, rid)
        assert len(calls) == 2
        if recover:
            assert board["current_id"] == cid and not board["host_takeover"]
            assert [e["action_id"] for e in board["events"] if e["kind"] == "action_used"] == [
                "core.move", "core.dodge"
            ]
            return
        assert board["current_id"] == "guard" and board["host_takeover"] and board["can_act"]
        assert board["budget"]["actions"] == 0
        actions = [e["action_id"] for e in board["events"] if e["kind"] == "action_used"]
        assert actions == ["core.move", "core.dodge"]
        assert operate(client, rid, board, "end_turn").status_code == 200
        assert info(client, rid)["current_id"] == cid


def test_campaign_refresh_during_fighter_turn_uses_native_combat(tmp_path, monkeypatch):
    app = create_app(tmp_path, battle_lab=False)
    monkeypatch.setattr(app.state.engine.battles, "kick", lambda rid: None)

    def prepare(sheet):
        sheet.update(class_id="fighter", resources={"second_wind": 2})

    with TestClient(app) as client:
        rid, cid, _ = setup_encounter(app, client, monkeypatch, prepare=prepare)
        board = info(client, rid)
        assert board["current_id"] == cid
        assert "fighter.second_wind" in {action["id"] for action in board["actions"]}
        response = client.get(f"/api/rooms/{rid}")
        assert response.status_code == 200
        assert response.json()["phase"] == "battle"


def test_second_account_only_controls_the_bound_character(tmp_path, monkeypatch):
    app = create_app(tmp_path, battle_lab=False)
    monkeypatch.setattr(app.state.engine.battles, "kick", lambda rid: None)
    with TestClient(app) as host:
        rid, cid, _ = setup_encounter(app, host, monkeypatch, enemy_hp=100, enemy_x=3)
        room = app.state.store.get("rooms", rid)
        teammate = room["characters"][1]["id"]
        with app.state.store.edit(rid) as live:
            live["characters"][1]["companion_id"] = "deepseek"
        before = next(u for u in info(host, rid)["units"] if u["id"] == teammate)
        assert before["companion_id"] == "deepseek"
        outsider = TestClient(app)
        assert (
            outsider.post(
                "/api/auth/register",
                json=dict(username="teammate", password="companion-pass"),
            ).status_code
            == 200
        )
        assert outsider.get(f"/api/rooms/{rid}/combat-v2").status_code == 403
        code = host.post(f"/api/rooms/{rid}/invites/{teammate}").json()["code"]
        assert outsider.post("/api/join", json=dict(code=code)).status_code == 200
        after = next(u for u in info(host, rid)["units"] if u["id"] == teammate)
        assert after["human"] and "companion_id" not in after
        assert not info(outsider, rid)["can_act"]
        with app.state.store.edit(rid) as live:
            state = live["combat_v2"]["state"]
            state["turn_index"] = state["order"].index(teammate)
        view = info(outsider, rid)
        assert view["can_act"] and view["current_id"] == teammate
        assert operate(host, rid, view, "end_turn").status_code == 403
        forged = operate(
            outsider,
            rid,
            view,
            "act",
            intent=dict(action_id="core.dodge", actor_id=cid),
        )
        assert forged.status_code == 403
        assert (
            operate(
                outsider, rid, view, "act", intent=dict(action_id="core.dodge")
            ).status_code
            == 200
        )


def test_flight_preview_and_resolution_use_the_same_altitude(tmp_path, monkeypatch):
    app = create_app(tmp_path, battle_lab=False)
    with TestClient(app) as client:
        rid, cid, _ = setup_encounter(app, client, monkeypatch, enemy_x=3)
        url = f"/api/rooms/{rid}/combat-v2/routes"
        assert client.get(url, params={"altitude": 10}).status_code == 409
        with app.state.store.edit(rid) as room:
            room["combat_v2"]["state"]["creatures"][cid]["natural_flight"] = 30
        board = info(client, rid)
        origin = next(u["position"] for u in board["units"] if u["id"] == cid)
        response = client.get(url, params={"altitude": 10})
        assert response.status_code == 200, response.text
        route = next(
            row for row in response.json()["reachable"] if row["destination"] == origin
        )
        assert route["cost"] == 10
        move = operate(
            client,
            rid,
            board,
            "act",
            intent=dict(
                action_id="core.move",
                path=route["path"],
                altitude=10,
            ),
        )
        assert move.status_code == 200, move.text
        moved = next(u for u in info(client, rid)["units"] if u["id"] == cid)
        assert moved["position"] == origin and moved["altitude"] == 10


def test_special_hp_threshold_finishes_with_surviving_guard(tmp_path, monkeypatch):
    app = create_app(tmp_path, battle_lab=False)
    with TestClient(app) as client:
        rule = dict(
            description="逼守卫投降",
            outcome="ended",
            trigger="hp_at_most",
            actors=["guard"],
            hp=99,
        )
        rid, _, observed = setup_encounter(
            app, client, monkeypatch, enemy_hp=100, conditions=[rule]
        )
        board = info(client, rid)
        weapon = next(w["id"] for w in board["weapons"] if "guard" in w["targets"])
        result = operate(
            client,
            rid,
            board,
            "act",
            intent=dict(
                action_id="core.attack",
                target_id="guard",
                weapon_id=weapon,
            ),
        )
        assert result.status_code == 200, result.text
        waiting = info(client, rid)
        assert waiting["decisions"]["rule_id"] == "feat.savage-attacker"
        resolved = operate(client, rid, waiting, "answer", window_id=waiting["decisions"]["id"], accept=False)
        assert resolved.status_code == 200, resolved.text
        saved = wait_room(app, rid, lambda r: r["combat"]["story_status"] == "done")
        assert saved["combat"]["outcome"] == "ended"
        assert (
            saved["combat"]["end_reason"]["condition"]["description"]
            == rule["description"]
        )
        assert 0 < saved["combat"]["enemies"][0]["hp"] <= 99
        assert len(observed) == 1


def test_backpack_is_read_only_and_abort_clears_pending_reaction(tmp_path, monkeypatch):
    app = create_app(tmp_path, battle_lab=False)
    monkeypatch.setattr(app.state.engine.battles, "kick", lambda rid: None)
    with TestClient(app) as client:
        rid, cid, _ = setup_encounter(app, client, monkeypatch, enemy_hp=100)
        with app.state.store.edit(rid) as room:
            character = room["characters"][0]
            inventory.add(room, inventory.items(character), "potion-of-healing", 1)
        bag = client.get(f"/api/rooms/{rid}/inventory")
        assert bag.status_code == 200, bag.text
        potion = next(
            item
            for item in bag.json()["characters"][0]["usable_items"]
            if item["definition_id"] == "potion-of-healing"
        )
        assert not potion["available"]
        reject = client.post(
            f"/api/rooms/{rid}/inventory/command",
            json=dict(
                request_id="test-backpack",
                command=dict(
                    op="use_item",
                    actor_id=cid,
                    item_id=potion["item_id"],
                ),
            ),
        )
        assert reject.status_code == 409, reject.text
        board = info(client, rid)
        route = next(row for row in board["reachable"] if row["opportunity"])
        response = operate(
            client,
            rid,
            board,
            "act",
            intent=dict(action_id="core.move", path=route["path"]),
        )
        assert response.status_code == 200, response.text
        assert info(client, rid)["decisions"]
        assert client.post(f"/api/rooms/{rid}/battle/abort").status_code == 200
        assert not info(client, rid)["decisions"]
        assert app.state.store.get("rooms", rid)["combat"]["outcome"] == "aborted"


def test_prepared_spell_is_selectable_and_slot_persists_after_combat(
    tmp_path, monkeypatch
):
    app = create_app(tmp_path, battle_lab=False)

    def prepare(sheet):
        sheet.update(
            class_id="wizard",
            level=1,
            prepared=["magic-missile"],
            slots=dnd.slots("wizard", 1),
        )

    with TestClient(app) as client:
        rid, _, observed = setup_encounter(app, client, monkeypatch, prepare=prepare)
        board = info(client, rid)
        spell = next(
            row for row in board["actions"] if row["id"] == "spell.magic-missile"
        )
        assert spell["form"] == "cast" and spell["slots"] == [1]
        from app.combat_v2.interface import view

        room = app.state.store.get("rooms", rid)
        state = session.load(room)
        actor = state.current
        spell_id = "spell.expeditious-retreat"
        payment = "feat.magic-initiate:expeditious-retreat"
        actor.feature.append(spell_id)
        actor.feat_spell_payments[spell_id] = [payment]
        actor.resources[payment] = 1

        def choices():
            snapshot = view(room, state, session.reserve_controller(state, room), for_model=True)
            return {
                row["id"]: row["cast_parameters"]
                for row in snapshot["actions"] if row["form"] == "cast"
            }

        assert choices()[spell_id] == [{"slot": 1}, {"slot": 1, "payment": payment}]
        state.used_this_turn.append(f"spellslot:{actor.id}")
        assert choices()[spell_id] == [{"slot": 1, "payment": payment}]
        actor.spell_slots["1"] = 0
        assert choices() == {spell_id: [{"slot": 1, "payment": payment}]}
        actor.resources[payment] = 0
        assert spell_id not in choices()
        result = operate(
            client,
            rid,
            board,
            "act",
            intent=dict(
                action_id=spell["id"],
                slot=1,
                targets=["guard"] * 3,
            ),
        )
        assert result.status_code == 200, result.text
        saved = wait_room(app, rid, lambda r: r["combat"]["story_status"] == "done")
        assert saved["combat"]["outcome"] == "victory" and len(observed) == 1
        assert saved["characters"][0]["dnd"]["slots"]["1"]["remaining"] == 1


def test_spell_area_preview_matches_resolution_without_spending_resources(tmp_path, monkeypatch):
    app = create_app(tmp_path, battle_lab=False)

    def prepare(sheet):
        sheet.update(class_id="wizard", level=1, prepared=["color-spray"], slots=dnd.slots("wizard", 1))

    with TestClient(app) as client:
        rid, _, _ = setup_encounter(
            app, client, monkeypatch, prepare=prepare,
            walls=[{"id": "wall", "kind": "wall", "from": {"x": 10, "y": 0}, "to": {"x": 10, "y": 8}}],
        )
        board = info(client, rid)
        action = next(row for row in board["actions"] if row["id"] == "spell.color-spray")
        assert action["aim"] == "area" and action["area_preview"]
        intent = dict(action_id=action["id"], slot=1, point={"x": 1, "y": 0})
        payload = dict(op="act", encounter_id=board["encounter_id"], revision=board["revision"], intent=intent)
        url = f"/api/rooms/{rid}/combat-v2/area-preview"
        saved = app.state.store.get("rooms", rid)
        result = client.post(url, json=payload)
        assert result.is_success, result.text
        cells = result.json()["cells"]
        assert {"x": 1, "y": 0} in cells and {"x": 2, "y": 0} not in cells
        assert app.state.store.get("rooms", rid) == saved
        assert client.post(url, json={**payload, "revision": board["revision"] + 1}).status_code == 409
        assert client.post(url, json={**payload, "intent": {**intent, "point": {"x": 80, "y": 0}}}).status_code == 409
        cast = operate(client, rid, board, "act", intent=intent)
        assert cast.is_success, cast.text
        area = next(event for event in info(client, rid)["events"] if event["kind"] == "area")
        assert area["cells"] == cells


def test_dm_created_cave_lighting_drives_visibility_and_browser_tiles(tmp_path, monkeypatch):
    from app.battle_director import START_TOOL
    from app.combat_v2.geometry import brightness, visible
    from app.combat_v2.interface import lighting_rows
    from app.combat_v2.state import Position

    assert "illumination" in START_TOOL["function"]["parameters"]["properties"]["map"]["required"]
    app = create_app(tmp_path, battle_lab=False)
    monkeypatch.setattr(app.state.engine.battles, "kick", lambda _: None)
    with TestClient(app) as client:
        rid, cid, _ = setup_encounter(
            app, client, monkeypatch, enemy_x=2,
            walls=[dict(id="door", kind="door", **{"from": dict(x=10, y=0), "to": dict(x=10, y=7)})],
            map_options=dict(illumination="darkness", light_sources=[
                dict(position=dict(x=0, y=0), bright_ft=5, dim_ft=15),
            ]),
        )
        snapshot = info(client, rid)
        assert snapshot["map"]["illumination"] == "darkness"
        assert snapshot["lighting"][0][:4] == ["bright", "bright", "dark", "dark"]
        assert snapshot["lighting"][2][0] == "dim"
        assert snapshot["lighting"][3][7] == "dark"

        state = session.load(app.state.store.get("rooms", rid))
        observer, target = state.creatures[cid], Position(x=2, y=0)
        assert not visible(state, observer, target)
        state.objects["map:door"].condition = "open"
        assert visible(state, observer, target)
        assert brightness(state, target) == "dim"
        assert lighting_rows(state)[0][2] == "dim"


def test_map_rejects_light_with_outer_radius_smaller_than_bright_radius():
    from app import battlefield

    terrain = dict(
        width=4, height=4, illumination="darkness",
        regions=[dict(id="floor", runs=[[y, 0, 4] for y in range(4)])], obstacles=[],
        light_sources=[dict(position=dict(x=1, y=1), bright_ft=15, dim_ft=10)],
    )
    with pytest.raises(ValueError, match="微光外沿半径"):
        battlefield.validate(terrain)


def test_rock_ledge_blocks_sight_until_observer_can_see_over_it(tmp_path, monkeypatch):
    from app.combat_v2.actions import legal_attack_target
    from app.combat_v2.geometry import separated, sees_creature
    from app.combat_v2.state import Position, Weapon

    app = create_app(tmp_path, battle_lab=False)
    monkeypatch.setattr(app.state.engine.battles, "kick", lambda _: None)
    with TestClient(app) as client:
        rid, cid, _ = setup_encounter(
            app, client, monkeypatch,
            map_options=dict(
                regions=[
                    dict(id="lower", runs=[[y, 0, 8] for y in range(3)], elevation_ft=0),
                    dict(id="ledge", runs=[[y, 0, 8] for y in range(3, 5)], elevation_ft=10),
                ],
                transitions=[dict(regions=["lower", "ledge"], kind="stairs")],
            ),
        )
        with app.state.store.edit(rid) as live:
            for actor_id, point in ((cid, (4, 2)), ("guard", (2, 4))):
                actor = live["combat_v2"]["state"]["creatures"][actor_id]
                actor["location"] = dict(zip(("x", "y"), point))
            state = live["combat_v2"]["state"]
            state["turn_index"] = state["order"].index(cid)
        browser = info(client, rid)
        assert not next(u["visible"] for u in browser["units"] if u["id"] == "guard")
        state = session.load(app.state.store.get("rooms", rid))
        observer, guard = state.creatures[cid], state.creatures["guard"]
        bow = Weapon(id="bow", mode="ranged", reach=80)
        assert not legal_attack_target(state, observer, guard, bow)
        assert not sees_creature(state, observer, guard)
        assert not sees_creature(state, guard, observer)

        # Height alone is not cover: flying above the rock restores the ray.
        observer.altitude = 10
        assert legal_attack_target(state, observer, guard, bow)
        assert sees_creature(state, observer, guard)
        assert sees_creature(state, guard, observer)
        observer.location = Position(x=4, y=3)
        observer.altitude = 0
        assert sees_creature(state, observer, guard)

        # A cliff face still blocks the immediate hex even without an extra wall line.
        observer.location, guard.location = Position(x=4, y=2), Position(x=4, y=3)
        assert not sees_creature(state, observer, guard)
        assert not separated(state, observer.location, guard.location, movement=True)


def test_main_battle_rolls_surprise_disadvantage_only_for_selected_enemies(tmp_path, monkeypatch):
    from app.battle_director import START_TOOL
    from test_combat_v2 import FixedDice

    assert "surprised" in START_TOOL["function"]["parameters"]["properties"]
    app = create_app(tmp_path, battle_lab=False)
    monkeypatch.setattr(app.state.engine.battles, "kick", lambda _: None)
    dice = FixedDice((20, 15), (20, 13), (20, 11), (20, 17), (20, 6))
    with TestClient(app) as client:
        rid, cid, _ = setup_encounter(app, client, monkeypatch, surprised=["guard"], dice=dice)
        board = info(client, rid)
        rolls = [event for event in board["events"] if event["kind"] == "roll" and event["purpose"] == "initiative"]
        assert [event["value"] for event in rolls if event["actor_id"] == "guard"] == [17, 6]
        assert [event["value"] for event in rolls if event["actor_id"] == cid] == [15]
        initiatives = {event["target"]: event for event in board["events"] if event["kind"] == "initiative"}
        assert initiatives["guard"]["total"] == 1  # Lower die (6) plus the guard's Dexterity modifier (-5).
        assert initiatives["guard"]["surprised"] is True
        assert not initiatives[cid].get("surprised")
        assert not dice.rolls
