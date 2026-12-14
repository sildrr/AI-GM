import copy
import pytest
from fastapi.testclient import TestClient
from app import battlefield as grid, tactical, battle_preview, dnd2024 as dnd, rules
from app.main import create_app, character


def setup():
    c = character("测试战士", "战士", "host", "demo", "human")
    dnd.initialize(c)
    room = dict(
        id="battle",
        characters=[c],
        ruleset="dnd2024",
        events=[],
        requests={},
        initiative=[],
        dm_profile="demo",
        busy=False,
        paused=False,
        error="",
        run_id=None,
        battle_lab=True,
        revision=7,
    )
    dnd.execute(room, tactical.example(room))
    room["combat"]["index"] = room["combat"]["order"].index(c["id"])
    return room, c


def command(room, c, op, **kw):
    return dnd.execute(
        room, dict(op=op, actor_id=c["id"], turn_id=tactical.turn_id(room), **kw)
    )


def fallen(room, x=2, y=1):
    c = character("倒地队友", "战士", "other", "demo", "human")
    dnd.initialize(c)
    c["hp"] = 0
    c["conditions"] = ["prone", "unconscious"]
    c["dnd"]["death"].update(successes=1, failures=1)
    room["characters"].append(c)
    room["combat"]["positions"][c["id"]] = dict(x=x, y=y)
    room["combat"]["order"].append(c["id"])
    room["combat"]["budgets"][c["id"]] = dnd.budget(c)
    return c


def fixed(monkeypatch, value):
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, s: [value] * n)


def test_fallen_units_can_be_crossed_but_not_used_as_destination():
    room, c = setup()
    body = room["combat"]["enemies"][0]
    room["combat"]["positions"][body["id"]] = dict(x=2, y=1)
    body["hp"] = 0
    body["dnd"]["death"]["dead"] = True
    before = copy.deepcopy(room)
    preview = battle_preview.preview(
        room, c["id"], tactical.turn_id(room), "move", to=dict(x=3, y=1)
    )
    assert (
        preview["path"] == [dict(x=1, y=1), dict(x=2, y=1), dict(x=3, y=1)]
        and preview["cost_ft"] == 10
    )
    assert room == before
    assert not any(p["x"] == 2 and p["y"] == 1 for p in grid.reachable(room, c["id"]))
    result = command(room, c, "move", to=dict(x=3, y=1))
    assert (
        result["spent_ft"] == preview["cost_ft"]
        and result["path"] == preview["path"][1:]
    )
    assert room["combat"]["positions"][body["id"]] == dict(x=2, y=1)
    with pytest.raises(ValueError, match="不能停留"):
        command(room, c, "move", to=dict(x=2, y=1))


def test_route_preview_reports_exact_opportunity_exit_without_consuming_reaction():
    room, c = setup()
    room["combat"]["positions"][c["id"]] = dict(x=9, y=5)
    guard = room["combat"]["enemies"][1]
    before = copy.deepcopy(room)
    preview = battle_preview.preview(
        room, c["id"], tactical.turn_id(room), "move", to=dict(x=9, y=4)
    )
    assert preview["risks"] == [
        dict(reactor_id=guard["id"], at=dict(x=9, y=5), leaving_to=dict(x=9, y=4))
    ]
    assert preview["threat_cells"] and room == before
    command(room, c, "move", to=dict(x=9, y=4))
    assert room["combat"]["reaction"]["reactor"] == preview["risks"][0]["reactor_id"]


def test_disengage_removes_route_warning_and_dead_units_have_no_threat():
    room, c = setup()
    room["combat"]["positions"][c["id"]] = dict(x=9, y=5)
    command(room, c, "action", action="disengage")
    assert not battle_preview.preview(
        room, c["id"], tactical.turn_id(room), "move", to=dict(x=9, y=4)
    )["risks"]
    guard = room["combat"]["enemies"][1]
    guard["hp"] = 0
    assert not battle_preview.threat_cells(room, c)


def test_thrown_and_ranged_range_bands_and_wall_occlusion():
    room, c = setup()
    c["dnd"]["weapons"] = ["dagger"]
    preview = battle_preview.preview(
        room, c["id"], tactical.turn_id(room), "attack", weapon="dagger"
    )
    assert (preview["normal_range_ft"], preview["max_range_ft"]) == (20, 60)
    assert {p["band"] for p in preview["range_cells"]} == {"normal", "long"}
    room["combat"]["map"]["obstacles"][0]["blocks_vision"] = True
    preview = battle_preview.preview(
        room, c["id"], tactical.turn_id(room), "attack", weapon="dagger"
    )
    assert not any(p["x"] == 9 and p["y"] == 2 for p in preview["range_cells"])


def test_aoe_preview_and_execution_use_identical_targets_and_preserve_slots_during_preview():
    room, c = setup()
    c["dnd"] = dnd.make_sheet(c, class_id="wizard")
    c["dnd"]["level"] = 5
    c["dnd"]["slots"] = dnd.slots("wizard", 5)
    c["dnd"]["prepared"] = ["fireball"]
    dnd.refresh(c)
    room["combat"]["positions"][c["id"]] = dict(x=3, y=3)
    target = room["combat"]["enemies"][0]
    room["combat"]["positions"][target["id"]] = dict(x=4, y=3)
    before = copy.deepcopy(room)
    preview = battle_preview.preview(
        room,
        c["id"],
        tactical.turn_id(room),
        "cast",
        to=dict(x=3, y=3),
        spell="fireball",
        slot_level=3,
    )
    assert (
        preview["friendly_targets"] == [c["id"]]
        and preview["area_cells"]
        and preview["radius_ft"] == 20
    )
    assert preview["slots"]["remaining"] == 2 and room == before
    result = command(
        room, c, "cast", spell="fireball", slot_level=3, target_point=dict(x=3, y=3)
    )
    assert {e["target"] for e in result["effects"]} == set(preview["targets"])
    assert c["dnd"]["slots"]["3"]["remaining"] == 1 and result["spell"] == "火球术"


def test_empty_slots_are_visible_in_preview_and_cast_cannot_spend_them():
    room, c = setup()
    c["dnd"] = dnd.make_sheet(c, class_id="cleric")
    c["dnd"]["prepared"] = ["healing-word"]
    c["dnd"]["slots"]["1"]["remaining"] = 0
    preview = battle_preview.preview(
        room, c["id"], tactical.turn_id(room), "cast", spell="healing-word"
    )
    assert preview["has_slot"] is False and preview["slots"]["remaining"] == 0
    with pytest.raises(ValueError):
        command(room, c, "cast", spell="healing-word", targets=[c["id"]], slot_level=1)


def test_stabilization_uses_help_action_and_medicine_not_free_healing(monkeypatch):
    room, c = setup()
    target = fallen(room)
    fixed(monkeypatch, 12)
    result = command(room, c, "stabilize", target_id=target["id"], dc=0)
    assert result["check"]["dc"] == 10 and result["stable"] and result["rolls"]
    assert target["hp"] == 0 and "unconscious" in target["conditions"]
    assert target["dnd"]["death"] == dict(
        successes=0, failures=0, stable=True, dead=False
    )
    assert room["combat"]["budgets"][c["id"]]["action"] == 0
    with pytest.raises(ValueError, match="不需要稳定"):
        command(room, c, "stabilize", target_id=target["id"])


def test_failed_or_remote_stabilization_and_enemy_targets(monkeypatch):
    room, c = setup()
    target = fallen(room, 4, 1)
    before = room["combat"]["budgets"][c["id"]]["action"]
    with pytest.raises(ValueError, match="5英尺"):
        command(room, c, "stabilize", target_id=target["id"])
    assert room["combat"]["budgets"][c["id"]]["action"] == before
    with pytest.raises(ValueError, match="我方"):
        command(room, c, "stabilize", target_id=room["combat"]["enemies"][0]["id"])
    room["combat"]["positions"][target["id"]] = dict(x=2, y=1)
    fixed(monkeypatch, 1)
    result = command(room, c, "stabilize", target_id=target["id"])
    assert not result["stable"] and target["dnd"]["death"]["failures"] == 1
    assert room["combat"]["budgets"][c["id"]]["action"] == 0


def test_healing_revives_but_does_not_stand_up_a_fallen_ally(monkeypatch):
    room, c = setup()
    target = fallen(room, 3, 1)
    c["dnd"] = dnd.make_sheet(c, class_id="cleric")
    c["dnd"]["prepared"] = ["healing-word"]
    fixed(monkeypatch, 2)
    before = c["dnd"]["slots"]["1"]["remaining"]
    command(room, c, "cast", spell="healing-word", targets=[target["id"]], slot_level=1)
    assert (
        target["hp"] > 0
        and "unconscious" not in target["conditions"]
        and "prone" in target["conditions"]
    )
    assert c["dnd"]["slots"]["1"]["remaining"] == before - 1
    assert (
        not target["dnd"]["death"]["stable"] and target["dnd"]["death"]["failures"] == 0
    )


def test_death_save_runs_once_per_party_turn_not_for_enemies(monkeypatch):
    room, c = setup()
    target = fallen(room)
    fixed(monkeypatch, 10)
    room["combat"]["index"] = room["combat"]["order"].index(target["id"])
    tactical.prepare_turn(room, dnd._execute)
    tactical.prepare_turn(room, dnd._execute)
    saves = [e for e in room["events"] if e.get("operation") == "death_save"]
    assert (
        len(saves) == 1
        and target["dnd"]["death"]["successes"] == 2
        and saves[0]["result"]["rolls"]
    )
    with pytest.raises(ValueError, match="服务器"):
        command(room, target, "death_save")
    enemy = room["combat"]["enemies"][0]
    enemy["hp"] = 0
    room["combat"]["index"] = room["combat"]["order"].index(enemy["id"])
    room["combat"]["serial"] += 1
    tactical.prepare_turn(room, dnd._execute)
    assert len([e for e in room["events"] if e.get("operation") == "death_save"]) == 1


def test_all_unconscious_party_not_immediately_defeated_and_twenty_revives(monkeypatch):
    room, c = setup()
    c["hp"] = 0
    c["conditions"] = ["prone", "unconscious"]
    fixed(monkeypatch, 20)
    assert (
        not tactical.finish_if_needed(room, dnd._execute)
        and room["combat"]["phase"] == "dying"
    )
    tactical.prepare_turn(room, dnd._execute)
    assert c["hp"] == 1 and "unconscious" not in c["conditions"]
    assert (
        not tactical.finish_if_needed(room, dnd._execute)
        and room["combat"]["phase"] == "combat"
    )


def test_after_victory_rescue_phase_waits_for_stabilization(monkeypatch):
    room, c = setup()
    target = fallen(room)
    fixed(monkeypatch, 12)
    for e in room["combat"]["enemies"]:
        e["hp"] = 0
        e["dnd"]["death"]["dead"] = True
    assert not tactical.finish_if_needed(room, dnd._execute)
    assert room["combat"]["active"] and room["combat"]["phase"] == "rescue"
    command(room, c, "stabilize", target_id=target["id"])
    assert room["combat"]["outcome"] == "victory" and not room["combat"]["active"]
    assert target["hp"] == 0 and target["dnd"]["death"]["stable"]


def test_preview_api_is_read_only_and_stale_route_commit_is_rejected(
    tmp_path, monkeypatch
):
    app = create_app(tmp_path, battle_lab=True)
    monkeypatch.setattr(app.state.engine.battles, "kick", lambda rid: None)
    with TestClient(app) as client:
        client.post(
            "/api/auth/register", json=dict(username="host", password="test-password")
        )
        room = client.post("/api/rooms", json=dict(name="preview")).json()
        rid = room["id"]
        cid = room["characters"][0]["id"]
        prefix = "/api/rooms/" + rid
        client.post(prefix + "/battle/example")
        with app.state.store.edit(rid) as live:
            live["combat"]["index"] = live["combat"]["order"].index(cid)
        before = app.state.store.get("rooms", rid)
        response = client.post(
            prefix + "/battle/preview",
            json=dict(
                actor_id=cid,
                turn_id=tactical.turn_id(before),
                mode="move",
                to=dict(x=2, y=1),
            ),
        )
        assert response.status_code == 200 and response.json()["cost_ft"] == 5
        assert app.state.store.get("rooms", rid) == before
        with app.state.store.edit(rid) as live:
            live["revision"] += 1
        response = client.post(
            prefix + "/dnd/command",
            json=dict(
                request_id="stale-route-commit",
                command=dict(
                    op="move",
                    actor_id=cid,
                    turn_id=tactical.turn_id(before),
                    to=dict(x=2, y=1),
                    preview_revision=before["revision"],
                ),
            ),
        )
        assert response.status_code == 400 and "重新预览" in response.json()["detail"]


def test_demo_ai_stabilizes_a_fallen_ally_after_enemies_are_defeated(
    tmp_path, monkeypatch
):
    import asyncio
    from app.store import Store
    from app.battle_director import BattleDirector

    room, c = setup()
    target = fallen(room)
    c["mode"] = "ai"
    fixed(monkeypatch, 12)
    for enemy in room["combat"]["enemies"]:
        enemy["hp"] = 0
        enemy["dnd"]["death"]["dead"] = True
    store = Store(tmp_path / "game.sqlite3")
    store.put("rooms", room)
    store.put("profiles", dict(id="demo", demo=True))
    asyncio.run(BattleDirector(store).run(room["id"]))
    result = store.get("rooms", room["id"])
    assert result["combat"]["outcome"] == "victory" and not result["busy"]
    saved = next(a for a in result["characters"] if a["id"] == target["id"])
    assert saved["hp"] == 0 and saved["dnd"]["death"]["stable"]
    assert any(e.get("operation") == "stabilize" for e in result["events"])


def test_all_down_death_saves_resolve_without_enemy_model_calls(tmp_path, monkeypatch):
    import asyncio
    from app.store import Store
    from app.battle_director import BattleDirector

    room, c = setup()
    c["hp"] = 0
    c["conditions"] = ["prone", "unconscious"]
    fixed(monkeypatch, 1)
    store = Store(tmp_path / "game.sqlite3")
    store.put("rooms", room)
    asyncio.run(BattleDirector(store).run(room["id"]))
    result = store.get("rooms", room["id"])
    assert not result["combat"]["active"] and result["combat"]["outcome"] == "defeat"
    assert result["characters"][0]["dnd"]["death"]["dead"]
    assert len([e for e in result["events"] if e.get("operation") == "death_save"]) == 2
    assert not result["error"]


def test_finished_legacy_battle_can_reopen_care_without_resetting_resources(
    tmp_path, monkeypatch
):
    app = create_app(tmp_path, battle_lab=True)
    monkeypatch.setattr(app.state.engine.battles, "kick", lambda rid: None)
    with TestClient(app) as client:
        client.post(
            "/api/auth/register", json=dict(username="host", password="test-password")
        )
        room = client.post("/api/rooms", json=dict(name="care")).json()
        rid = room["id"]
        prefix = "/api/rooms/" + rid
        client.post(prefix + "/battle/example")
        with app.state.store.edit(rid) as live:
            for enemy in live["combat"]["enemies"]:
                enemy["hp"] = 0
                enemy["dnd"]["death"]["dead"] = True
            ally = live["characters"][1]
            ally["hp"] = 0
            ally["dnd"]["death"]["stable"] = True
            ally["conditions"] = ["prone", "unconscious"]
            live["characters"][0]["hp"] = 2
            dnd._execute(live, dict(op="end_combat"))
        before = app.state.store.get("rooms", rid)
        assert client.post(prefix + "/battle/care").status_code == 200
        live = app.state.store.get("rooms", rid)
        assert live["combat"]["care_mode"] and live["combat"]["phase"] == "rescue"
        assert [c["hp"] for c in live["characters"]] == [
            c["hp"] for c in before["characters"]
        ]
        assert [c["dnd"]["slots"] for c in live["characters"]] == [
            c["dnd"]["slots"] for c in before["characters"]
        ]
        assert not tactical.finish_if_needed(live, dnd._execute)
        assert client.post(prefix + "/battle/care/finish").status_code == 200


def test_saving_during_reaction_on_a_fallen_square_preserves_both_positions(
    tmp_path, monkeypatch
):
    app = create_app(tmp_path, battle_lab=True)
    monkeypatch.setattr(app.state.engine.battles, "kick", lambda rid: None)
    with TestClient(app) as client:
        client.post(
            "/api/auth/register", json=dict(username="host", password="test-password")
        )
        room = client.post("/api/rooms", json=dict(name="fallen transit")).json()
        rid = room["id"]
        prefix = "/api/rooms/" + rid
        cid = room["characters"][0]["id"]
        client.post(prefix + "/battle/example")
        with app.state.store.edit(rid) as live:
            battle = live["combat"]
            battle["index"] = battle["order"].index(cid)
            battle["positions"][cid] = dict(x=0, y=1)
            ally = live["characters"][1]
            ally["hp"] = 0
            ally["conditions"] = ["prone", "unconscious"]
            battle["positions"][ally["id"]] = dict(x=1, y=1)
            guard = battle["enemies"][1]
            battle["positions"][guard["id"]] = dict(x=1, y=2)
        live = app.state.store.get("rooms", rid)
        result = client.post(
            prefix + "/dnd/command",
            json=dict(
                request_id="fallen-transit-1",
                command=dict(
                    op="move",
                    actor_id=cid,
                    turn_id=tactical.turn_id(live),
                    to=dict(x=2, y=1),
                ),
            ),
        )
        assert result.status_code == 200 and result.json()["waiting_for_reaction"]
        bundle = client.get(prefix + "/export").json()
        assert (
            bundle["combat"]["positions"][cid]
            == bundle["combat"]["positions"][ally["id"]]
        )
        restored = client.post(
            "/api/restore", json=dict(name="restored transit", bundle=bundle)
        )
        assert restored.status_code == 200, restored.text
        assert restored.json()["combat"]["reaction"]
