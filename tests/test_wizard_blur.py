"""Blur shares the real attack pipeline and observes the attacker's actual senses."""

import copy
import json
import pytest
from app import battlefield as grid, dnd2024 as dnd, rule_runtime as runtime, rule_world, tactical
from app.rule_context import room_scope
from app.rule_state_validation import restore
from app.rule_library import library
from app.rule_constraints import active, blurred_attack
from test_wizard_persistent_spells import setup, turn, dice
from test_battle_improvements import command


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def cast_blur(room, c):
    return command(room, c, "cast", spell="blur", slot_level=2)


def sense(room, c, kind, distance=10, blocked_by=()):
    effect = dict(id="test.sense", source=c["id"], target=c["id"], spec=dict(
        id="test.sense", kind="perception_knowledge", applies_to=["spell.blur"],
        senses=[dict(kind=kind, range_ft=dict(type="constant", value=distance), blocked_by=list(blocked_by))],
        tracks=["visible", "located"], audience="observer_controller"))
    room.setdefault("rule_runtime", {}).setdefault("perceptions", []).append(effect)
    return effect


@pytest.mark.parametrize("cls,subclass,level", [("wizard", None, 7), ("fighter", "eldritch-knight", 13)])
def test_blur_self_only_spends_action_slot_and_reuses_shared_definition(cls, subclass, level):
    room, c, enemy = setup("blur", cls, level, subclass)
    before = c["dnd"]["slots"]["2"]["remaining"]
    result = cast_blur(room, c)
    assert result["definition_id"] == "spell.blur"
    assert c["dnd"]["slots"]["2"]["remaining"] == before - 1
    assert room["combat"]["budgets"][c["id"]]["action"] == 0
    assert active(c, "blurred_attacks") and not active(enemy, "blurred_attacks")
    assert blurred_attack(room, enemy, c)
    assert not blurred_attack(room, c, enemy)


def test_native_weapon_and_compiled_spell_attacks_both_receive_disadvantage(monkeypatch):
    room, c, enemy = setup("blur")
    dice(monkeypatch, 1)
    cast_blur(room, c)
    results = []
    original = dnd.d20

    def record(*args, **kwargs):
        result = original(*args, **kwargs)
        if len(args) > 2 and args[2] == "attack":
            results.append(result)
        return result

    monkeypatch.setattr(dnd, "d20", record)
    turn(room, enemy)
    dnd.attack(room, enemy, c, "longsword")
    assert results[-1]["disadvantage"]
    enemy["dnd"].update(prepared=["fire-bolt"], spellcasting="int", rule_grants=["spell.fire_bolt"])
    room["combat"]["positions"][enemy["id"]] = dict(x=5, y=1)
    turn(room, enemy)
    command(room, enemy, "cast", spell="fire-bolt", targets=[c["id"]])
    assert len(results) == 2 and results[-1]["disadvantage"]


def test_blur_disadvantage_cancels_advantage_without_affecting_saves_or_checks(monkeypatch):
    room, c, enemy = setup("blur")
    dice(monkeypatch)
    cast_blur(room, c)
    with room_scope(room):
        attack = dnd.d20(enemy, "str", "attack", advantage=True, attack_target=c)
        check = dnd.d20(enemy, "str", "check", attack_target=c)
        save = dnd.d20(enemy, "str", "save", attack_target=c)
    assert not attack["advantage"] and not attack["disadvantage"]
    assert not check["disadvantage"] and not save["disadvantage"]


@pytest.mark.parametrize("kind,immune", [("blindsight", True), ("truesight", True), ("darkvision", False), ("tremorsense", False), ("hearing", False)])
def test_only_in_range_blindsight_and_truesight_bypass_blur(kind, immune):
    room, c, enemy = setup("blur")
    cast_blur(room, c)
    sense(room, enemy, kind, 10)
    assert blurred_attack(room, enemy, c) is not immune
    room["combat"]["positions"][enemy["id"]] = dict(x=5, y=1)
    assert blurred_attack(room, enemy, c)


@pytest.mark.parametrize("change", ["suppressed", "suppressed_by", "expires_hours", "blindness", "deafness"])
def test_unavailable_special_sense_does_not_bypass_blur(change):
    room, c, enemy = setup("blur")
    cast_blur(room, c)
    effect = sense(room, enemy, "blindsight", 10, ["blindness", "deafness"])
    if change in {"blindness", "deafness"}:
        enemy["conditions"].append("blinded" if change == "blindness" else "deafened")
    else:
        effect[change] = True if change == "suppressed" else ["test"] if change == "suppressed_by" else 0
    assert blurred_attack(room, enemy, c)


def test_blur_uses_attacker_not_defender_senses_and_ends_with_concentration():
    room, c, enemy = setup("blur")
    cast_blur(room, c)
    sense(room, c, "truesight", 60)
    assert blurred_attack(room, enemy, c)
    dnd.drop_concentration(room, c)
    assert not blurred_attack(room, enemy, c)


def test_blur_duration_outside_combat_and_trusted_json_restore():
    room, c, enemy = setup("blur")
    cast_blur(room, c)
    restored = json.loads(json.dumps(room))
    restore(restored)
    assert blurred_attack(restored, dnd.actor(restored, enemy["id"]), dnd.actor(restored, c["id"]))
    state = active(restored["characters"][0], "blurred_attacks")[0]
    state["constraint"]["restriction"] = "healing"
    with pytest.raises(ValueError):
        restore(restored)
    room["combat"]["active"] = False
    room["elapsed_hours"] = room.get("elapsed_hours", 0) + 61 / 3600
    runtime.expire(room)
    assert not blurred_attack(room, enemy, c)


def fog(room, point):
    room.setdefault("rule_runtime", {}).setdefault("zones", []).append(dict(
        id="test.fog", source="test", origin=rule_world.xyz(room, point),
        spec=dict(anchor="fixed", sight="heavily_obscured", geometry=dict(shape="sphere", radius_ft=5))))


def test_truesight_does_not_see_through_fog_or_blindness_but_blindsight_can():
    room, c, enemy = setup("blur")
    cast_blur(room, c)
    sense(room, enemy, "truesight", 60)
    assert not blurred_attack(room, enemy, c)
    enemy["conditions"].append("blinded")
    assert blurred_attack(room, enemy, c)
    enemy["conditions"].clear()
    fog(room, room["combat"]["positions"][c["id"]])
    assert not tactical.can_see(room, enemy["id"], c["id"])
    assert blurred_attack(room, enemy, c)
    sense(room, enemy, "blindsight", 60)
    assert tactical.can_see(room, enemy["id"], c["id"])
    assert not blurred_attack(room, enemy, c)


def test_blur_contract_rejects_penalty_die_on_non_penalty():
    from app.rule_contract_v2 import CombatConstraint
    with pytest.raises(ValueError):
        CombatConstraint(id="invalid", type="combat_constraint", restriction="blurred_attacks", dice_sides=4)
    assert library().require("spell.blur").components.verbal


@pytest.mark.parametrize("kind", ["blindsight", "truesight"])
def test_natural_senses_obey_range_and_walls(kind):
    room, c, enemy = setup("blur")
    cast_blur(room, c)
    enemy["dnd"]["senses"] = {kind: 10}
    assert not blurred_attack(room, enemy, c)
    enemy["conditions"].append("blinded")
    assert blurred_attack(room, enemy, c) == (kind == "truesight")
    enemy["conditions"].clear()
    room["combat"]["positions"][enemy["id"]] = dict(x=5, y=1)
    assert blurred_attack(room, enemy, c)
    enemy["dnd"]["senses"][kind] = 60
    assert not blurred_attack(room, enemy, c)
    terrain = copy.deepcopy(room["combat"]["map"])
    terrain["obstacles"].append(dict(id="cover", kind="wall", **{
        "from": dict(x=18, y=0), "to": dict(x=18, y=15)}))
    room["combat"]["map"] = grid.validate(terrain)
    assert not tactical.can_see(room, enemy["id"], c["id"])
    assert blurred_attack(room, enemy, c)


def test_suppressed_blur_and_recasting_do_not_stack():
    room, c, enemy = setup("blur")
    cast_blur(room, c)
    state = active(c, "blurred_attacks")[0]
    state["suppressed_by"] = ["test"]
    assert not blurred_attack(room, enemy, c)
    state.pop("suppressed_by")
    turn(room, c)
    cast_blur(room, c)
    assert len(active(c, "blurred_attacks")) == 1
    assert blurred_attack(room, enemy, c)


def test_silenced_blur_rolls_back_before_costs():
    room, c, enemy = setup("blur")
    c["dnd"]["effects"].append(dict(type="silence"))
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        cast_blur(room, c)
    assert room == before
