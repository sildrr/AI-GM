import copy
import json

import pytest

from app import dnd2024 as dnd, rule_runtime as runtime, rule_control, rule_conditions, inventory
from test_wizard_persistent_spells import setup, turn, dice
from test_battle_improvements import command
from app.rule_state_validation import restore


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def prepare(cls="wizard", level=7, subclass=None):
    room, caster, enemy = setup("fear", cls, level, subclass)
    inventory.add(room, inventory.items(caster), "phb-f40c9eecac07", 1)
    caster["dnd"]["spellcasting"] = "int"
    dnd.refresh(caster)
    room["combat"]["positions"][enemy["id"]] = dict(x=4, y=1)
    return room, caster, enemy


@pytest.mark.parametrize("cls,level,subclass", [("wizard", 7, None), ("fighter", 19, "eldritch-knight")])
def test_fear_failed_save_grants_frightened_and_shared_definition(cls, level, subclass, monkeypatch):
    room, caster, enemy = prepare(cls, level, subclass)
    dice(monkeypatch, 1)
    result = command(room, caster, "cast", spell="fear", slot_level=3, target_point=dict(x=4, y=1))
    assert result["definition_id"] == "spell.fear"
    assert "frightened" in enemy["conditions"]
    assert caster["dnd"]["concentration"]


def test_fear_successful_save_has_no_effect(monkeypatch):
    room, caster, enemy = prepare()
    dice(monkeypatch, 20)
    command(room, caster, "cast", spell="fear", slot_level=3, target_point=dict(x=4, y=1))
    assert "frightened" not in enemy["conditions"]
    assert not caster["dnd"]["concentration"]


def test_fear_repeat_save_requires_no_line_of_sight_and_ends_only_that_target(monkeypatch):
    room, caster, enemy = prepare()
    other = room["combat"]["enemies"][1]
    room["combat"]["positions"][other["id"]] = dict(x=5, y=1)
    dice(monkeypatch, 1)
    command(room, caster, "cast", spell="fear", slot_level=3, target_point=dict(x=4, y=1))
    assert "frightened" in enemy["conditions"] and "frightened" in other["conditions"]
    dice(monkeypatch, 20)
    turn(room, enemy, "turn_end")
    assert "frightened" in enemy["conditions"] and "frightened" in other["conditions"]
    monkeypatch.setattr("app.tactical.can_see", lambda room, observer, target: False)
    turn(room, enemy, "turn_end")
    assert "frightened" not in enemy["conditions"] and "frightened" in other["conditions"]
    dnd.drop_concentration(room, caster)
    assert "frightened" not in other["conditions"]


def test_fear_suppression_and_expiry(monkeypatch):
    room, caster, enemy = prepare()
    dice(monkeypatch, 1)
    command(room, caster, "cast", spell="fear", slot_level=3, target_point=dict(x=4, y=1))
    state = next(iter(rule_control.states(enemy)))
    state["suppressed"] = True
    runtime.on_turn(room, "turn_end", enemy["id"])
    assert "frightened" not in enemy["conditions"]
    state.pop("suppressed")
    rule_conditions.sync(room, enemy)
    assert "frightened" in enemy["conditions"]
    room["elapsed_hours"] = room.get("elapsed_hours", 0) + 1 / 60
    runtime.expire(room)
    assert "frightened" not in enemy["conditions"]


def test_fear_condition_immunity_leaves_no_control_state(monkeypatch):
    room, caster, enemy = prepare()
    enemy["dnd"]["condition_immunities"] = ["frightened"]
    dice(monkeypatch, 1)
    command(room, caster, "cast", spell="fear", slot_level=3, target_point=dict(x=4, y=1))
    assert "frightened" not in enemy["conditions"]
    assert not rule_control.states(enemy)


def test_fear_missing_material_rejects_atomically():
    room, caster, enemy = prepare()
    inventory.items(caster)[:] = []
    before = copy.deepcopy(room)
    with pytest.raises(ValueError, match="材料"):
        command(room, caster, "cast", spell="fear", slot_level=3, target_point=dict(x=4, y=1))
    assert room == before


def test_fear_restore_preserves_sight_gate_and_nonconsumed_material(monkeypatch):
    room, caster, enemy = prepare()
    before = copy.deepcopy(inventory.items(caster))
    dice(monkeypatch, 1)
    command(room, caster, "cast", spell="fear", slot_level=3, target_point=dict(x=4, y=1))
    assert inventory.items(caster) == before
    restored = json.loads(json.dumps(room))
    restore(restored)
    target = dnd.actor(restored, enemy["id"])
    dice(monkeypatch, 20)
    turn(restored, target, "turn_end")
    assert "frightened" in target["conditions"]
    target["conditions"].append("blinded")
    turn(restored, target, "turn_end")
    assert "frightened" not in target["conditions"]
