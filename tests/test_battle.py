import asyncio
import copy
import json
import time
import pytest
from fastapi.testclient import TestClient
from app import battlefield as grid, tactical, dnd2024 as dnd, rules, models
from app.main import create_app, character
from app.battle_director import BattleDirector


def scene():
    c = character("玩家", "战士", "host", "demo", "human")
    dnd.initialize(c)
    r = dict(
        id="room",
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
    )
    dnd.execute(r, tactical.example(r))
    r["combat"]["index"] = r["combat"]["order"].index(c["id"])
    return r, c


def intent(r, c, op, **kw):
    return dnd.execute(
        r, dict(op=op, actor_id=c["id"], turn_id=tactical.turn_id(r), **kw)
    )


def test_map_partition_and_boundaries():
    r, c = scene()
    m = r["combat"]["map"]
    assert grid.visible(m, dict(x=3, y=2), dict(x=9, y=2))
    path, cost = grid.path(m, dict(x=5, y=2), dict(x=6, y=2))
    assert cost > 5  # Must use the stairs route, not cross the visible balcony edge.
    for mutate in [
        lambda v: v["regions"][0]["runs"][0].__setitem__(2, 7),
        lambda v: v["regions"].pop(),
        lambda v: v["transitions"][0].pop("kind"),
    ]:
        raw = copy.deepcopy(m)
        mutate(raw)
        with pytest.raises(ValueError):
            grid.validate(raw)


def test_visibility_is_a_straight_segment_not_graph_reachability():
    terrain = grid.validate(
        dict(
            width=6,
            height=6,
            regions=[dict(id="floor", runs=[[y, 0, 6] for y in range(6)])],
            obstacles=[
                dict(
                    id="wall",
                    kind="wall",
                    **{"from": dict(x=16.25, y=0), "to": dict(x=16.25, y=18)}
                )
            ],
        )
    )
    assert grid.path(terrain, dict(x=1, y=1), dict(x=4, y=1))[1] > 15
    assert not grid.visible(terrain, dict(x=1, y=1), dict(x=4, y=1))


def test_movement_is_split_costed_and_occupied_positions_are_rejected():
    r, c = scene()
    p = r["combat"]["positions"][c["id"]]
    result = intent(r, c, "move", to=dict(x=p["x"] + 1, y=p["y"]))
    assert result["spent_ft"] == 5 and result["movement_remaining"] == 25
    result = intent(r, c, "move", to=dict(x=p["x"] + 1, y=p["y"] + 1))
    assert result["movement_remaining"] == 20
    with pytest.raises(ValueError, match="超出|须为"):
        intent(r, c, "move", to=dict(x=999, y=1))
    with pytest.raises(ValueError, match="已被单位占据"):
        intent(
            r, c, "move", to=r["combat"]["positions"][r["combat"]["enemies"][0]["id"]]
        )
    with pytest.raises(ValueError, match="剩余移动"):
        intent(r, c, "move", to=dict(x=11, y=7))
    with pytest.raises(ValueError, match="to坐标"):
        intent(r, c, "action", action="move", feet=0)


def test_range_and_turn_validation_ignore_forged_distance():
    r, c = scene()
    enemy = r["combat"]["enemies"][0]
    with pytest.raises(ValueError, match="射程"):
        intent(
            r,
            c,
            "attack",
            target_id=enemy["id"],
            weapon=c["dnd"]["weapons"][0],
            distance=0,
        )
    with pytest.raises(ValueError, match="回合已变化"):
        dnd.execute(
            r, dict(op="move", actor_id=c["id"], turn_id="old", to=dict(x=2, y=2))
        )
    before = r["combat"]["budgets"][c["id"]]["action"]
    r["combat"]["positions"][c["id"]] = dict(x=9, y=3)
    result = intent(
        r, c, "attack", target_id=enemy["id"], weapon=c["dnd"]["weapons"][0]
    )
    assert r["combat"]["budgets"][c["id"]]["action"] == before - 1
    assert result["rolls"] and result["attack"]["dc"] == enemy["ac"]
    if result["hit"]:
        assert len(result["rolls"]) >= 2


def test_reaction_pauses_movement_and_resumes_after_decision():
    r, c = scene()
    guard = r["combat"]["enemies"][1]
    r["combat"]["positions"][c["id"]] = dict(x=9, y=5)
    result = intent(r, c, "move", to=dict(x=9, y=4))
    assert result["waiting_for_reaction"] and result["spent_ft"] == 0
    request = r["combat"]["reaction"]
    assert request["reactor"] == guard["id"]
    with pytest.raises(ValueError, match="反应窗口"):
        intent(r, c, "end_turn")
    intent(r, guard, "reaction", reaction_id=request["id"], accept=False)
    assert r["combat"]["positions"][c["id"]] == dict(x=9, y=4)
    assert not r["combat"].get("reaction")
    assert r["combat"]["budgets"][guard["id"]]["reaction"] == 1


def test_reaction_attack_uses_reaction_not_action_and_cannot_repeat(monkeypatch):
    r, c = scene()
    guard = r["combat"]["enemies"][1]
    r["combat"]["positions"][c["id"]] = dict(x=9, y=5)
    intent(r, c, "move", to=dict(x=9, y=4))
    request = r["combat"]["reaction"]
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, s: [1] * n)
    result = intent(r, guard, "reaction", reaction_id=request["id"], accept=True)
    assert not result["hit"] and result["rolls"]
    assert r["combat"]["budgets"][guard["id"]]["reaction"] == 0
    assert r["combat"]["budgets"][guard["id"]]["action"] == 1
    with pytest.raises(ValueError):
        intent(r, guard, "reaction", reaction_id=request["id"], accept=True)


def test_disengage_avoids_opportunity_window():
    r, c = scene()
    r["combat"]["positions"][c["id"]] = dict(x=9, y=5)
    intent(r, c, "action", action="disengage")
    result = intent(r, c, "move", to=dict(x=9, y=4))
    assert not result["waiting_for_reaction"]


def test_server_derives_aoe_targets_including_allies():
    r, c = scene()
    c["dnd"] = dnd.make_sheet(c, class_id="wizard")
    c["dnd"]["level"] = 5
    c["dnd"]["slots"] = dnd.slots("wizard", 5)
    c["dnd"]["prepared"] = ["fireball"]
    dnd.refresh(c)
    p = dict(x=3, y=3)
    r["combat"]["positions"][c["id"]] = p
    enemy = r["combat"]["enemies"][0]
    r["combat"]["positions"][enemy["id"]] = dict(x=4, y=3)
    result = intent(
        r,
        c,
        "cast",
        spell="fireball",
        slot_level=3,
        target_point=p,
        targets=[enemy["id"]],
    )
    assert {e["target"] for e in result["effects"]} == {c["id"], enemy["id"]}
    assert result["rolls"]


def test_victory_is_automatic_without_rewards():
    r, c = scene()
    for e in r["combat"]["enemies"]:
        e["hp"] = 0
        e["dnd"]["death"]["dead"] = True
    result = intent(r, c, "end_turn")
    assert (
        result["ended"]
        and not r["combat"]["active"]
        and r["combat"]["outcome"] == "victory"
    )
    assert c["dnd"]["xp"] == 0 and not c["dnd"]["inventory"]


def test_lab_apis_permissions_idempotency_and_restore(tmp_path, monkeypatch):
    app = create_app(tmp_path, battle_lab=True)
    monkeypatch.setattr(app.state.engine.battles, "kick", lambda rid: None)
    with TestClient(app) as host, TestClient(app) as guest:
        for cli, user in [(host, "host"), (guest, "guest")]:
            cli.post(
                "/api/auth/register", json=dict(username=user, password="test-password")
            )
        r = host.post("/api/rooms", json=dict(name="lab")).json()
        rid = r["id"]
        cid = r["characters"][0]["id"]
        prefix = "/api/rooms/" + rid
        assert "gm_battle_session" in host.cookies and "gm_session" not in host.cookies
        assert guest.post(prefix + "/battle/example").status_code == 403
        assert host.post(prefix + "/battle/example").status_code == 200
        with app.state.store.edit(rid) as live:
            live["combat"]["index"] = live["combat"]["order"].index(cid)
        view = host.get(prefix + "/battle/view").json()
        turn = view["combat"]["turn_id"]
        command = dict(
            request_id="move-unique-1",
            command=dict(op="move", actor_id=cid, turn_id=turn, to=dict(x=2, y=1)),
        )
        first = host.post(prefix + "/dnd/command", json=command)
        assert first.status_code == 200, first.text
        assert host.post(prefix + "/dnd/command", json=command).json() == first.json()
        before = app.state.store.get("rooms", rid)
        forged = host.post(
            prefix + "/dnd/command",
            json=dict(
                request_id="bad-move-000",
                command=dict(
                    op="move", actor_id=cid, turn_id=turn, to=dict(x=99, y=99)
                ),
            ),
        )
        assert forged.status_code == 400 and app.state.store.get("rooms", rid) == before
        bundle = host.get(prefix + "/export").json()
        result = host.post("/api/restore", json=dict(name="restored", bundle=bundle))
        assert result.status_code == 200, result.text
        assert result.json()["combat"]["positions"] == bundle["combat"]["positions"]
        bundle["combat"]["positions"][cid]["x"] = 999
        assert (
            host.post("/api/restore", json=dict(name="bad", bundle=bundle)).status_code
            == 400
        )
        assert host.post(prefix + "/dnd/ai-turn", json={}).status_code == 409


def test_main_exposes_map_play_but_not_laboratory_fixture_controls(
    tmp_path, monkeypatch
):
    app = create_app(tmp_path, battle_lab=False)
    monkeypatch.setattr(app.state.engine.battles, "kick", lambda rid: None)
    with TestClient(app) as c:
        c.post(
            "/api/auth/register", json=dict(username="host", password="test-password")
        )
        r = c.post("/api/rooms", json=dict(name="main")).json()
        rid = r["id"]
        assert c.get("/api/rooms/" + rid + "/battle/view").status_code == 200
        assert c.post("/api/rooms/" + rid + "/battle/example").status_code == 404
        assert c.post("/api/rooms/" + rid + "/battle/generate").status_code == 404
        with app.state.store.edit(rid) as live:
            live["party_confirmed"] = True
            live["character_creation_ids"] = []
        raw = app.state.store.get("rooms", rid)
        result = c.post(
            "/api/rooms/" + rid + "/dnd/command",
            json=dict(request_id="start-map-123", command=tactical.example(raw)),
        )
        assert result.status_code == 200
        assert not app.state.store.get("rooms", rid).get("battle_lab")


def test_ai_takeover_during_generation_rejects_old_action(tmp_path, monkeypatch):
    from app.store import Store

    r, c = scene()
    c["mode"] = "ai"
    c["profile_id"] = "real"
    r["members"] = ["host"]
    r["host"] = "host"
    r["revision"] = 0
    store = Store(tmp_path / "game.sqlite3")
    store.put("rooms", r)
    store.put("profiles", dict(id="real", model="fake"))
    director = BattleDirector(store)

    async def fake(profile, messages, tools=None):
        with store.edit(r["id"]) as live:
            live["characters"][0]["mode"] = "human"
            live["characters"][0]["control_version"] += 1
        return dict(
            role="assistant",
            tool_calls=[
                dict(
                    id="late",
                    function=dict(
                        name="battle_act",
                        arguments=json.dumps(
                            dict(
                                op="move",
                                actor_id=c["id"],
                                turn_id=tactical.turn_id(r),
                                to=dict(x=2, y=1),
                            )
                        ),
                    ),
                )
            ],
        )

    monkeypatch.setattr(models, "complete", fake)
    asyncio.run(director.run(r["id"]))
    live = store.get("rooms", r["id"])
    assert live["combat"]["positions"][c["id"]] == r["combat"]["positions"][c["id"]]
    assert not live["busy"]


def test_enemy_decisions_use_dm_model_and_advance_to_human(tmp_path, monkeypatch):
    from app.store import Store

    r, c = scene()
    r.update(host="host", members=["host"], revision=0, dm_profile="dm-model")
    enemy_ids = [e["id"] for e in r["combat"]["enemies"]]
    r["combat"]["order"] = enemy_ids + [c["id"]]
    r["combat"]["index"] = 0
    store = Store(tmp_path / "game.sqlite3")
    store.put("rooms", r)
    store.put("profiles", dict(id="dm-model", model="fake", tools=True))
    seen = []

    async def fake(profile, messages, tools=None):
        state = json.loads(messages[1]["content"])
        seen.append((profile["id"], state["actor_id"]))
        assert "gm_notes" not in state and "handoff" not in state["party"][0]
        return dict(
            role="assistant",
            content=None,
            tool_calls=[
                dict(
                    id="end-" + state["actor_id"],
                    function=dict(
                        name="battle_act",
                        arguments=json.dumps(
                            dict(
                                op="end_turn",
                                actor_id=state["actor_id"],
                                turn_id=state["turn_id"],
                            )
                        ),
                    ),
                )
            ],
        )

    monkeypatch.setattr(models, "complete", fake)
    asyncio.run(BattleDirector(store).run(r["id"]))
    assert seen == [("dm-model", key) for key in enemy_ids]
    live = store.get("rooms", r["id"])
    assert tactical.current(live) == c["id"] and not live["busy"] and not live["error"]


def test_lab_initial_seed_copies_accounts_profiles_but_no_campaigns(tmp_path):
    from battle_launcher import seed
    import sqlite3

    source = tmp_path / "main"
    app = create_app(source, battle_lab=False)
    with TestClient(app) as c:
        c.post(
            "/api/auth/register",
            json=dict(username="existing", password="test-password"),
        )
        c.post("/api/rooms", json=dict(name="real campaign"))
    destination = tmp_path / "lab/game.sqlite3"
    seed(destination, source / "game.sqlite3")
    app = create_app(destination.parent, battle_lab=True)
    with TestClient(app) as c:
        assert (
            c.post(
                "/api/auth/login",
                json=dict(username="existing", password="test-password"),
            ).status_code
            == 200
        )
        boot = c.get("/api/bootstrap").json()
        assert boot["rooms"] == [] and boot["profiles"]
        assert c.get("/api/health").json()["battle_lab"]


def test_abort_is_host_only_and_stops_pending_automatic_turns(tmp_path, monkeypatch):
    app = create_app(tmp_path, battle_lab=True)
    monkeypatch.setattr(app.state.engine.battles, "kick", lambda rid: None)
    with TestClient(app) as host, TestClient(app) as guest:
        for client, user in [(host, "host"), (guest, "guest")]:
            client.post(
                "/api/auth/register", json=dict(username=user, password="test-password")
            )
        room = host.post("/api/rooms", json=dict(name="abort test")).json()
        prefix = "/api/rooms/" + room["id"]
        host.post(prefix + "/battle/example")
        assert guest.post(prefix + "/battle/abort").status_code == 403
        with app.state.store.edit(room["id"]) as live:
            live.update(busy=True, run_id="old-run", paused=True)
        assert host.post(prefix + "/battle/abort").status_code == 200
        result = host.get(prefix).json()
        assert (
            not result["combat"]["active"] and result["combat"]["outcome"] == "aborted"
        )
        assert not result["busy"] and not result["paused"] and result["run_id"] is None


def test_noop_movement_rejected_and_prone_cost_matches_preview():
    room, c = scene()
    p = room["combat"]["positions"][c["id"]]
    with pytest.raises(ValueError, match="已经在该坐标"):
        intent(room, c, "move", to=p)
    c["conditions"].append("prone")
    goal = dict(x=p["x"] + 1, y=p["y"])
    preview = next(
        p
        for p in grid.reachable(room, c["id"])
        if p["x"] == goal["x"] and p["y"] == goal["y"]
    )
    assert preview["cost"] == 10
    assert intent(room, c, "move", to=goal)["spent_ft"] == 10


def test_legacy_rehearsal_rebuilds_enemies_and_map_without_mutating_source(
    tmp_path, monkeypatch
):
    app = create_app(tmp_path, battle_lab=True)
    monkeypatch.setattr(app.state.engine.battles, "kick", lambda rid: None)
    with TestClient(app) as c:
        c.post(
            "/api/auth/register", json=dict(username="host", password="test-password")
        )
        room = c.post("/api/rooms", json=dict(name="legacy import")).json()
        rid = room["id"]
        prefix = "/api/rooms/" + rid
        with app.state.store.edit(rid) as legacy:
            dnd._execute(
                legacy,
                dict(op="start_combat", enemies=[dict(name="旧守卫", hp=20, ac=14)]),
            )
            legacy["combat"]["enemies"][0]["hp"] = 0
            legacy["combat"]["enemies"][0]["dnd"]["death"]["dead"] = True
        source = app.state.store.get("rooms", rid)
        source_id = source["combat"]["enemies"][0]["id"]
        party_hp = [v["hp"] for v in source["characters"]]
        template = c.get(prefix + "/battle/legacy-template")
        assert template.status_code == 200
        cmd = template.json()
        assert cmd["enemies"][0]["hp"] == 20
        assert (
            app.state.store.get("rooms", rid) == source
        )  # Opening the template never starts/revives anything.
        broken = copy.deepcopy(cmd)
        broken["map"]["width"] = 0
        assert (
            c.post(
                prefix + "/battle/rehearse",
                json=dict(request_id="bad-replay-000", command=broken),
            ).status_code
            == 400
        )
        assert app.state.store.get("rooms", rid) == source
        result = c.post(
            prefix + "/battle/rehearse",
            json=dict(request_id="replay-once-001", command=cmd),
        )
        assert result.status_code == 200, result.text
        assert (
            c.post(
                prefix + "/battle/rehearse",
                json=dict(request_id="replay-once-001", command=cmd),
            ).json()
            == result.json()
        )
        live = app.state.store.get("rooms", rid)
        assert live["combat"]["map"] and live["combat"]["active"]
        assert live["combat"]["enemies"][0]["id"] != source_id
        assert (
            live["combat"]["enemies"][0]["hp"] == 20
            and not live["combat"]["enemies"][0]["dnd"]["death"]["dead"]
        )
        assert [v["hp"] for v in live["characters"]] == party_hp
