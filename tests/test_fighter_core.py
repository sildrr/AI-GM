"""Fighter core behavior through commands, optional windows and progression."""

import copy
import pytest
from app import (
    dnd2024 as dnd,
    rules,
    character_rules as cr,
    rule_decisions as decisions,
    rule_runtime as rt,
    inventory,
)
from app.rule_library import library
from test_class_abilities import build, fixed
from test_battle_improvements import command
from test_fighting_styles import answer, turn


@pytest.fixture(autouse=True)
def versions(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path / "runtime"))


@pytest.mark.parametrize(
    "level,attacks,masteries",
    [(1, 1, 3), (4, 1, 4), (5, 2, 4), (10, 2, 5), (11, 3, 5), (16, 3, 6), (20, 4, 6)],
)
def test_level_training_and_attack_action_budget(
    level, attacks, masteries, monkeypatch
):
    from app.martial_training import attacks_per_action, mastery_limit

    room, c, e = build(level=level)
    fixed(monkeypatch, 15)
    assert (
        attacks_per_action(room, c) == attacks and mastery_limit(room, c) == masteries
    )
    for _ in range(attacks):
        command(room, c, "attack", target_id=e["id"], weapon="longsword")
    before = copy.deepcopy(room)
    with pytest.raises(ValueError, match="资源"):
        command(room, c, "attack", target_id=e["id"], weapon="longsword")
    assert room == before


@pytest.mark.parametrize("accept", [True, False])
def test_indomitable_explicit_decision_without_reaction_cost(monkeypatch, accept):
    room, c, e = build(level=9)
    room["host"] = "host"
    fixed(monkeypatch, 2)
    c["dnd"]["resources"]["indomitable"] = 1
    before = copy.deepcopy(room["combat"]["budgets"][c["id"]])
    result = command(room, c, "check", ability="wis", kind="save", dc=30)
    assert result["waiting_for_rule_decision"]
    window = decisions.public(room, "host")[0]
    assert window["name"] == "不屈" and window["visible"]["result"]["dc"] == 30
    result = answer(room, "accept" if accept else "decline")
    assert c["dnd"]["resources"]["indomitable"] == (0 if accept else 1)
    assert room["combat"]["budgets"][c["id"]] == before
    assert not result["success"]
    if accept:
        assert (
            result["natural"] == 2 and result["total"] == result["original_total"] + 9
        )


def test_indomitable_death_save_uses_new_natural_one(monkeypatch):
    room, c, e = build(level=9)
    room["host"] = "host"
    c["hp"] = 0
    c["conditions"] = ["unconscious"]
    fixed(monkeypatch, 1)
    previous = room["combat"]["order"][
        (room["combat"]["order"].index(c["id"]) - 1) % len(room["combat"]["order"])
    ]
    room["combat"]["index"] = room["combat"]["order"].index(previous)
    result = command(room, dnd.actor(room, previous), "end_turn")
    assert result["waiting_for_rule_decision"]
    answer(room)
    assert (
        c["dnd"]["death"]["failures"] == 2 and c["dnd"]["resources"]["indomitable"] == 0
    )


def test_indomitable_short_rest_does_not_refill_long_rest_does(monkeypatch):
    room, c, e = build(level=17)
    room["combat"]["active"] = False
    rt.sync_resources(room, c)
    c["dnd"]["resources"]["indomitable"] = 0
    dnd.execute(room, dict(op="rest", actor_id=c["id"], kind="short"))
    assert c["dnd"]["resources"]["indomitable"] == 0
    dnd.execute(room, dict(op="rest", actor_id=c["id"], kind="long"))
    assert c["dnd"]["resources"]["indomitable"] == 3


def test_shift_free_safe_movement_after_second_wind(monkeypatch):
    room, c, e = build(level=5)
    room["host"] = "host"
    c["hp"] = 1
    fixed(monkeypatch, 4)
    start = copy.deepcopy(room["combat"]["positions"][c["id"]])
    movement = room["combat"]["budgets"][c["id"]]["movement"]
    result = command(room, c, "feature", feature="second_wind")
    assert result["waiting_for_rule_decision"]
    window = decisions.public(room, "host")[0]
    assert window["name"] == "战术转进"
    points = window["parameters"][0]["points"]
    assert points
    chosen = points[-1]["position"]
    answer(
        room,
        selections=[dict(id="destination", value=dict(kind="point", position=chosen))],
    )
    assert room["combat"]["positions"][c["id"]] != start
    assert (
        room["combat"]["budgets"][c["id"]]["movement"] == movement
        and room["combat"]["budgets"][c["id"]]["bonus"] == 0
    )
    assert not room["combat"].get("reaction") and c["hp"] == 10


def test_shift_illegal_choice_does_not_commit_healing_or_spend(monkeypatch):
    room, c, e = build(level=5)
    room["host"] = "host"
    c["hp"] = 1
    fixed(monkeypatch, 4)
    command(room, c, "feature", feature="second_wind")
    hp = c["hp"]
    left = c["dnd"]["resources"]["second_wind"]
    w = decisions.public(room, "host")[0]
    point = copy.deepcopy(w["parameters"][0]["points"][0]["position"])
    point["x_ft"] = 9999
    with pytest.raises(ValueError):
        answer(
            room,
            selections=[
                dict(id="destination", value=dict(kind="point", position=point))
            ],
        )
    assert c["hp"] == hp and c["dnd"]["resources"]["second_wind"] == left
    answer(room, "decline")
    assert c["hp"] == 10


def test_studied_attack_applies_once_to_same_target_even_spell_attack(monkeypatch):
    room, c, e = build(level=13)
    fixed(monkeypatch, 1)
    first = command(room, c, "attack", target_id=e["id"], weapon="longsword")
    assert not first["hit"]
    fixed(monkeypatch, 15)
    room["combat"]["positions"][e["id"]] = dict(x=4, y=1)
    c["dnd"].update(prepared=["fire-bolt"], spellcasting="int")
    room["combat"]["budgets"][c["id"]]["action"] = 1
    result = command(room, c, "cast", spell="fire-bolt", targets=[e["id"]])
    assert result["effects"][0]["attack"]["advantage"]
    assert not any(r.get("type") == "studied_attack" for r in c["dnd"]["effects"])
    room["combat"]["budgets"][c["id"]]["action"] = 1
    result = command(room, c, "cast", spell="fire-bolt", targets=[e["id"]])
    assert not result["effects"][0]["attack"]["advantage"]


def test_studied_attack_expiry_at_next_owner_turn_end(monkeypatch):
    room, c, e = build(level=13)
    fixed(monkeypatch, 1)
    command(room, c, "attack", target_id=e["id"], weapon="longsword")
    dnd.next_turn(room)
    assert any(r.get("type") == "studied_attack" for r in c["dnd"]["effects"])
    while room["combat"]["order"][room["combat"]["index"]] != c["id"]:
        dnd.next_turn(room)
    dnd.next_turn(room)
    assert not any(r.get("type") == "studied_attack" for r in c["dnd"]["effects"])


@pytest.mark.parametrize("mastery", ["sap", "slow", "push"])
def test_tactical_master_replaces_original_without_stacking(monkeypatch, mastery):
    room, c, e = build(level=9)
    fixed(monkeypatch, 15)
    c["dnd"]["masteries"] = ["longsword"]
    e["dnd"]["effects"] = []
    result = command(
        room,
        c,
        "attack",
        target_id=e["id"],
        weapon="longsword",
        mastery=True,
        mastery_choice=mastery,
    )
    assert result["hit"]
    types = {e["type"] for e in e["dnd"]["effects"]}
    if mastery == "push":
        assert result["mastery"]["distance_ft"] > 0
    else:
        assert mastery in types
    assert "sap" not in types or mastery == "sap"


def test_tactical_master_denies_unmastered_or_early_choice(monkeypatch):
    room, c, e = build(level=8)
    fixed(monkeypatch, 15)
    c["dnd"]["masteries"] = ["longsword"]
    before = copy.deepcopy(room)
    with pytest.raises(ValueError, match="不能"):
        command(
            room,
            c,
            "attack",
            target_id=e["id"],
            weapon="longsword",
            mastery=True,
            mastery_choice="slow",
        )
    assert room == before


def test_mastery_fill_and_long_rest_one_replacement_survives_equipment_sync():
    room, c, e = build(level=4)
    room["combat"]["active"] = False
    inventory.ensure_room(room)
    c["dnd"]["learned_masteries"] = ["longsword", "shortbow", "dagger"]
    inventory.sync(room, c)
    cr.select_masteries(
        room, c, dict(masteries=["longsword", "shortbow", "dagger", "maul"])
    )
    assert (
        cr.mastery_training(c)["missing"] == 0
        and "maul" in c["dnd"]["learned_masteries"]
    )
    with pytest.raises(ValueError, match="长休"):
        cr.select_masteries(
            room, c, dict(masteries=["longsword", "shortbow", "dagger", "pike"])
        )
    dnd.execute(room, dict(op="rest", actor_id=c["id"], kind="long"))
    cr.select_masteries(
        room, c, dict(masteries=["longsword", "shortbow", "dagger", "pike"])
    )
    inventory.sync(room, c)
    assert "pike" in c["dnd"]["learned_masteries"]
    with pytest.raises(ValueError, match="长休"):
        cr.select_masteries(
            room, c, dict(masteries=["longsword", "shortbow", "dagger", "maul"])
        )


def test_new_passives_roundtrip_and_reject_tampered_policy():
    from app.rule_state_validation import restore
    from app.rule_passives import sync

    room, c, e = build(level=13)
    sync(room, c)
    restore(copy.deepcopy(room))
    row = next(r for r in c["dnd"]["effects"] if r.get("type") == "martial_training")
    row["spec"]["attack_count"] = dict(type="constant", value=99)
    with pytest.raises(ValueError, match="受信"):
        restore(room)


def test_studied_attack_different_target_does_not_consume(monkeypatch):
    from app.martial_training import attack_advantage

    room, c, e = build(level=13)
    fixed(monkeypatch, 1)
    command(room, c, "attack", target_id=e["id"], weapon="longsword")
    other = room["combat"]["enemies"][1]
    assert not attack_advantage(room, c, other)
    assert attack_advantage(room, c, e)
    assert not attack_advantage(room, c, e)


def test_compiled_spell_attack_uses_studied_attack(monkeypatch):
    room, c, e = build(level=13)
    fixed(monkeypatch, 1)
    command(room, c, "attack", target_id=e["id"], weapon="longsword")
    room["combat"]["positions"][e["id"]] = dict(x=4, y=1)
    fixed(monkeypatch, 15)
    c["dnd"].update(
        prepared=["ray-of-sickness"],
        spellcasting="int",
        slots={"1": dict(max=1, remaining=1)},
    )
    room["combat"]["budgets"][c["id"]]["action"] = 1
    result = command(
        room, c, "cast", spell="ray-of-sickness", slot_level=1, targets=[e["id"]]
    )
    assert any(
        t.get("type") == "test" and t["result"].get("advantage")
        for t in result["trace"]
    )


def test_mastery_replacement_rejects_multiple_changes_and_short_rest():
    room, c, e = build(level=4)
    room["combat"]["active"] = False
    c["dnd"]["learned_masteries"] = ["longsword", "shortbow", "dagger", "maul"]
    dnd.execute(room, dict(op="rest", actor_id=c["id"], kind="short"))
    with pytest.raises(ValueError, match="长休"):
        cr.select_masteries(
            room, c, dict(masteries=["longsword", "shortbow", "dagger", "pike"])
        )
    dnd.execute(room, dict(op="rest", actor_id=c["id"], kind="long"))
    with pytest.raises(ValueError, match="一种"):
        cr.select_masteries(
            room, c, dict(masteries=["longsword", "shortbow", "pike", "rapier"])
        )
    assert c["dnd"]["mastery_retrain_available"]


def test_mastery_new_growth_blocks_confirmation_until_filled():
    room, c, e = build(level=4)
    c["dnd"]["detailed_rules"] = True
    c["dnd"]["learned_masteries"] = ["longsword", "dagger", "shortbow"]
    assert any(r["kind"] == "weapon_mastery" for r in cr.requirements(c))
    room["combat"]["active"] = False
    cr.select_masteries(
        room, c, dict(masteries=["longsword", "dagger", "shortbow", "maul"])
    )
    assert not any(r["kind"] == "weapon_mastery" for r in cr.requirements(c))


def test_tactical_master_choice_does_not_change_learned_mastery(monkeypatch):
    room, c, e = build(level=9)
    fixed(monkeypatch, 15)
    c["dnd"]["masteries"] = ["longsword"]
    command(
        room,
        c,
        "attack",
        target_id=e["id"],
        weapon="longsword",
        mastery=True,
        mastery_choice="slow",
    )
    assert c["dnd"]["masteries"] == ["longsword"]
    e["dnd"]["effects"] = []
    command(room, c, "attack", target_id=e["id"], weapon="longsword", mastery=True)
    assert any(r.get("type") == "sap" for r in e["dnd"]["effects"])


def test_second_wind_noncombat_does_not_offer_map_shift(monkeypatch):
    room, c, e = build(level=5)
    room["combat"]["active"] = False
    c["hp"] = 1
    fixed(monkeypatch, 4)
    result = dnd.execute(
        room, dict(op="feature", actor_id=c["id"], feature="second_wind")
    )
    assert c["hp"] == 10 and not decisions.pending(room)


def test_repeated_level_features_report_same_template():
    from app.rules_content import get

    assert (
        get("feature:fighter-1-weapon-mastery")["implementation"]["state"] == "partial"
    )

    for key in [
        "feature:fighter-13-indomitable",
        "feature:fighter-17-indomitable",
        "feature:fighter-17-action-surge",
    ]:
        assert get(key)["implementation"]["state"] == "executable"


def test_mastery_selection_api_bound_actor(tmp_path):
    from fastapi.testclient import TestClient
    from app.main import create_app
    from test_main_battle_flow import ready

    app = create_app(tmp_path)
    with TestClient(app) as client:
        rid = ready(app, client)
        with app.state.store.edit(rid) as room:
            c = room["characters"][0]
            c["dnd"] = dnd.make_sheet(c, class_id="fighter")
            c["dnd"]["level"] = 4
            c["dnd"]["learned_masteries"] = ["longsword", "dagger", "shortbow"]
            cid = c["id"]
            dnd.refresh(c)
        response = client.post(
            "/api/rooms/" + rid + "/dnd/command",
            json=dict(
                request_id="fill-fighter-masteries",
                command=dict(
                    op="select_weapon_masteries",
                    actor_id=cid,
                    masteries=["longsword", "dagger", "shortbow", "maul"],
                ),
            ),
        )
        assert response.status_code == 200, response.text
        saved = app.state.store.get("rooms", rid)["characters"][0]
        assert "maul" in saved["dnd"]["learned_masteries"]


@pytest.mark.parametrize("distance,feet", [("none", 0), ("ft5", 5), ("ft10", 10)])
def test_push_uses_selected_distance_and_one_straight_hex_direction(
    monkeypatch, distance, feet
):
    from app import battlefield as grid

    room, c, e = build(level=9)
    fixed(monkeypatch, 15)
    c["dnd"]["masteries"] = ["longsword"]
    result = command(
        room,
        c,
        "attack",
        target_id=e["id"],
        weapon="longsword",
        mastery=True,
        mastery_choice="push",
        parameters={"push_distance": distance},
    )
    moved = result["mastery"]
    assert moved["distance_ft"] == feet
    points = [moved["origin"]] + moved["path"]
    if len(points) > 2:
        q, r = grid.axial(points[0])
        q1, r1 = grid.axial(points[1])
        q2, r2 = grid.axial(points[2])
        assert (q1 - q, r1 - r) == (q2 - q1, r2 - r1)


def test_push_stops_at_wall_without_going_around(monkeypatch):
    from app.martial_training import push
    from app import battlefield as grid
    from test_hex_battlefield import board, wall

    room, c, e = build(level=9)
    room["combat"]["map"] = board([wall()])
    room["combat"]["positions"][c["id"]] = {"x": 2, "y": 2}
    room["combat"]["positions"][e["id"]] = {"x": 3, "y": 2}
    before = copy.deepcopy(room["combat"]["positions"][e["id"]])
    result = push(room, c, e)
    assert result["distance_ft"] == 0 and result["position"] == before


def test_archived_rule_pack_preserves_native_extra_attacks(tmp_path):
    import shutil
    from app.rule_library import ROOT, Library
    from app.rule_runtime import active_library
    from app.martial_training import attacks_per_action, mastery_limit

    root = tmp_path / "old-pack"
    shutil.copytree(ROOT, root)
    for p in (root / "rules/fighter/core").glob("*.rule.json"):
        if p.stem not in {
            "second-wind.rule",
            "action-surge.rule",
            "tactical-mind.rule",
        }:
            p.unlink()
    lib = Library(root)
    room, c, _ = build(level=20)
    token = active_library.set(lib)
    try:
        assert attacks_per_action(room, c) == 4 and mastery_limit(room, c) == 3
    finally:
        active_library.reset(token)
