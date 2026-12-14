"""2024 movable damage zones use original slots and one shared per-turn limit."""

import copy
import json
import pytest
from app import battlefield as grid, dnd2024 as dnd, rule_runtime as runtime, rule_world, rule_ongoing
from app.class_abilities import options
from app.rule_state_validation import restore
from test_wizard_persistent_spells import setup, turn, dice
from test_battle_improvements import command


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def prepare(cls="wizard", level=7, subclass=None):
    room, c, enemy = setup("cloud-of-daggers", cls, level, subclass)
    room["combat"]["positions"][enemy["id"]] = dict(x=4, y=1)
    for actor in room["combat"]["enemies"][1:]:
        room["combat"]["positions"][actor["id"]] = dict(x=20, y=10)
    return room, c, enemy


def cast(room, c, rank=2, point=None):
    return command(room, c, "cast", spell="cloud-of-daggers", slot_level=rank,
                   target_point=point or dict(x=4, y=1))


def shift(room, c, point):
    return command(room, c, "feature", feature="cloud_of_daggers_move", target_point=point)


def move(room, actor, destination, **kwargs):
    old = room["combat"]["positions"][actor["id"]]
    room["combat"]["positions"][actor["id"]] = destination
    rule_world.moved(room, actor["id"], old, destination, **kwargs)


@pytest.mark.parametrize("cls,level,subclass", [("wizard", 7, None), ("fighter", 19, "eldritch-knight")])
@pytest.mark.parametrize("rank", [2, 4])
def test_creation_enter_and_end_share_one_damage_per_turn(cls, level, subclass, rank, monkeypatch):
    room, c, enemy = prepare(cls, level, subclass)
    dice(monkeypatch)
    before = enemy["hp"]
    result = cast(room, c, rank)
    assert result["definition_id"] == "spell.cloud_of_daggers"
    assert before - enemy["hp"] == rank * 8
    move(room, enemy, dict(x=5, y=1))
    move(room, enemy, dict(x=4, y=1))
    runtime.on_turn(room, "turn_end", enemy["id"])
    assert before - enemy["hp"] == rank * 8
    turn(room, enemy)
    assert before - enemy["hp"] == rank * 8  # No turn-start damage in 2024.
    runtime.on_turn(room, "turn_end", enemy["id"])
    assert before - enemy["hp"] == rank * 16


@pytest.mark.parametrize("mode", ["walk", "forced", "teleport"])
def test_entering_on_a_different_turn_triggers_but_reentering_same_turn_does_not(mode, monkeypatch):
    room, c, enemy = prepare()
    dice(monkeypatch)
    cast(room, c, point=dict(x=5, y=1))
    before = enemy["hp"]
    kw = {} if mode == "walk" else {mode: True}
    move(room, enemy, dict(x=5, y=1), **kw)
    assert before - enemy["hp"] == 16
    move(room, enemy, dict(x=4, y=1), **kw)
    move(room, enemy, dict(x=5, y=1), **kw)
    assert before - enemy["hp"] == 16
    turn(room, c)
    move(room, enemy, dict(x=4, y=1), **kw)
    move(room, enemy, dict(x=5, y=1), **kw)
    assert before - enemy["hp"] == 32


def test_teleporting_through_zone_does_not_enter_but_walking_through_does(monkeypatch):
    room, c, enemy = prepare()
    dice(monkeypatch)
    cast(room, c, point=dict(x=5, y=1))
    before = enemy["hp"]
    move(room, enemy, dict(x=6, y=1), teleport=True)
    assert enemy["hp"] == before
    move(room, enemy, dict(x=4, y=1))
    assert before - enemy["hp"] == 16


def test_shift_uses_magic_action_and_original_slot_without_recasting(monkeypatch):
    room, c, enemy = prepare()
    dice(monkeypatch)
    cast(room, c, 4)
    turn(room, c)
    before_slots = copy.deepcopy(c["dnd"]["slots"])
    c["dnd"]["effects"].append(dict(type="silence"))
    room["combat"]["positions"][enemy["id"]] = dict(x=8, y=1)
    before = enemy["hp"]
    result = shift(room, c, dict(x=8, y=1))
    assert before - enemy["hp"] == 32
    assert c["dnd"]["slots"] == before_slots
    assert room["combat"]["budgets"][c["id"]]["action"] == 0
    assert not any(row.get("event") == "spell_declared" for row in result["trace"])
    runtime.on_turn(room, "turn_end", enemy["id"])
    assert before - enemy["hp"] == 32


@pytest.mark.parametrize("reason", ["unowned", "same_turn", "too_far", "same_point", "no_action"])
def test_invalid_zone_moves_roll_back(reason, monkeypatch):
    room, c, enemy = prepare()
    dice(monkeypatch)
    point = dict(x=8, y=1)
    if reason != "unowned":
        cast(room, c)
    if reason != "same_turn":
        turn(room, c)
    if reason == "too_far":
        point = dict(x=15, y=1)
    if reason == "same_point":
        point = dict(x=4, y=1)
    if reason == "no_action":
        room["combat"]["budgets"][c["id"]]["action"] = 0
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        shift(room, c, point)
    assert room == before


def test_shift_range_is_from_zone_can_teleport_behind_wall_and_skips_intervening_creatures(monkeypatch):
    room, c, enemy = prepare()
    dice(monkeypatch)
    cast(room, c)
    turn(room, c)
    room["combat"]["positions"][c["id"]] = dict(x=23, y=11)
    room["combat"]["positions"][enemy["id"]] = dict(x=6, y=1)
    terrain = copy.deepcopy(room["combat"]["map"])
    terrain["obstacles"].append(dict(id="wall", kind="wall", **{
        "from": dict(x=30, y=0), "to": dict(x=30, y=15)}))
    room["combat"]["map"] = grid.validate(terrain)
    before = enemy["hp"]
    shift(room, c, dict(x=9, y=1))
    assert enemy["hp"] == before
    zone = room["rule_runtime"]["zones"][0]
    assert zone["origin"] == rule_world.xyz(room, dict(x=9, y=1))


@pytest.mark.parametrize("reason", ["concentration", "duration", "dispel"])
def test_zone_and_continuation_stop_together(reason, monkeypatch):
    from app.rule_effects import end
    room, c, enemy = prepare()
    dice(monkeypatch)
    cast(room, c)
    if reason == "concentration":
        dnd.drop_concentration(room, c)
    elif reason == "duration":
        room["elapsed_hours"] = room.get("elapsed_hours", 0) + 61 / 3600
    else:
        end(room, room["rule_runtime"]["zones"][0]["id"])
    runtime.expire(room)
    assert not list(rule_ongoing.states(room))
    assert not room["rule_runtime"].get("zones")
    assert not c["dnd"].get("concentration")


def test_json_roundtrip_preserves_shared_limit_and_actor_owned_continuation(monkeypatch):
    room, c, enemy = prepare()
    dice(monkeypatch)
    cast(room, c)
    room = json.loads(json.dumps(room))
    rule_world.restore_state(room, copy.deepcopy(room))
    restore(room)
    c, enemy = dnd.actor(room, c["id"]), dnd.actor(room, enemy["id"])
    before = enemy["hp"]
    move(room, enemy, dict(x=5, y=1))
    move(room, enemy, dict(x=4, y=1))
    assert enemy["hp"] == before
    turn(room, c)
    row = next(o for o in options(room, c) if o["id"] == "cloud_of_daggers_move")
    assert row["available"]
    points = next(p for p in row["parameters"] if p["id"] == "point")["points"]
    assert dict(x=8, y=1) in [p["position"] for p in points]
    assert dict(x=4, y=1) not in [p["position"] for p in points]
    assert dict(x=15, y=1) not in [p["position"] for p in points]
    assert not any(o["id"] == "cloud_of_daggers_move" for o in options(room, enemy))


def test_cloud_slashing_resistance_and_suppressed_zone(monkeypatch):
    room, c, enemy = prepare()
    dice(monkeypatch)
    enemy["dnd"]["resistances"] = ["slashing"]
    before = enemy["hp"]
    cast(room, c)
    assert before - enemy["hp"] == 8
    room["rule_runtime"]["zones"][0]["suppressed_by"] = ["test"]
    turn(room, enemy, "turn_end")
    assert before - enemy["hp"] == 8
    assert c["dnd"].get("concentration") and list(rule_ongoing.states(room))
    room["rule_runtime"]["zones"][0].pop("suppressed_by")
    turn(room, c)
    shift(room, c, dict(x=5, y=1))
    assert c["dnd"].get("concentration")


def test_moved_cloud_keeps_pinned_original_damage_after_library_refresh(monkeypatch):
    from app.rule_library import Library, library
    room, c, enemy = prepare()
    dice(monkeypatch)
    cast(room, c)
    turn(room, c)
    snapshot = copy.deepcopy(library().snapshot())
    definition = next(d for d in snapshot["pack"]["definitions"] if d["id"] == "spell.cloud_of_daggers")
    next(p for p in definition["programs"] if p["id"] == "cut")["steps"][0]["count"] = {"type":"constant", "value":9}
    newer = Library.from_snapshot(snapshot)
    room["combat"]["positions"][enemy["id"]] = dict(x=8, y=1)
    before = enemy["hp"]
    token = runtime.active_library.set(newer)
    try:
        payload = runtime.legacy_intent(room, c, "action.cloud_of_daggers_move", dict(target_point=dict(x=8,y=1)), newer)
        runtime.execute(room, payload, lib=newer)
        assert before - enemy["hp"] == 16
    finally:
        runtime.active_library.reset(token)


def test_initial_self_damage_breaking_concentration_does_not_reinstall_control(monkeypatch):
    room, c, enemy = prepare()
    dice(monkeypatch, 1)
    cast(room, c, point=room["combat"]["positions"][c["id"]])
    assert not c["dnd"].get("concentration")
    assert not room["rule_runtime"].get("zones")
    assert not list(rule_ongoing.states(room))


def test_flying_above_zone_is_safe_until_descending_into_it(monkeypatch):
    room, c, enemy = prepare()
    dice(monkeypatch)
    enemy["dnd"]["psi_air"] = dict(elevation_ft=10)
    before = enemy["hp"]
    cast(room, c)
    assert enemy["hp"] == before
    turn(room, enemy, "turn_end")
    assert enemy["hp"] == before
    move(room, enemy, dict(x=5, y=1))
    move(room, enemy, dict(x=4, y=1))
    assert enemy["hp"] == before
    point = room["combat"]["positions"][enemy["id"]]
    enemy["dnd"].pop("psi_air")
    rule_world.moved(room, enemy["id"], point, point, forced=True, from_elevation_ft=10, to_elevation_ft=0)
    assert enemy["hp"] == before - 16


def test_world_import_rejects_forged_zone_source_or_policy(monkeypatch):
    room, c, enemy = prepare()
    dice(monkeypatch)
    cast(room, c)
    for field, value in [("definition_id", "spell.grease"), ("spec", {})]:
        broken = copy.deepcopy(room)
        broken["rule_runtime"]["zones"][0][field] = value
        with pytest.raises(ValueError):
            rule_world.restore_state(copy.deepcopy(broken), broken)


def test_improved_war_magic_creates_same_cloud_using_parent_area_coordinates(monkeypatch):
    from app.eldritch_knight import available_spells
    room, c, enemy = prepare("fighter", 18, "eldritch-knight")
    dice(monkeypatch)
    before = enemy["hp"]
    command(room, c, "feature", feature="improved_war_magic", parameters=dict(spell="cloud-of-daggers", slot=2, x=4, y=1))
    assert before - enemy["hp"] == 16
    assert room["combat"]["budgets"][c["id"]]["attacks"] == 1
    assert list(rule_ongoing.states(room))
    assert not any(p["kind"] in {"point", "direction"} for p in available_spells(room, c, 2)["cloud-of-daggers"]["parameters"])
