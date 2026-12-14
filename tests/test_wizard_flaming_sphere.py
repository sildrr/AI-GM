import copy

import pytest

from app import dnd2024 as dnd, inventory, rule_ongoing, rule_runtime, rule_world
from app.rule_state_validation import restore
from test_battle_improvements import command
from test_wizard_persistent_spells import setup, turn, dice


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def prepare(cls="wizard", level=7, subclass=None):
    room, caster, enemy = setup("flaming-sphere", cls, level, subclass)
    inventory.add(room, inventory.items(caster), "phb-f40c9eecac07", 1)
    caster["dnd"]["spellcasting"] = "int"
    dnd.refresh(caster)
    room["combat"]["positions"][enemy["id"]] = dict(x=5, y=1)
    for other in room["combat"]["enemies"][1:]:
        room["combat"]["positions"][other["id"]] = dict(x=20, y=10)
    return room, caster, enemy


def cast(room, caster, rank=2, point=None):
    return command(room, caster, "cast", spell="flaming-sphere", slot_level=rank,
                   target_point=point or dict(x=4, y=1))


def move_sphere(room, caster, point):
    return command(room, caster, "feature", feature="flaming_sphere_move", target_point=point)


@pytest.mark.parametrize("cls,level,subclass", [("wizard", 7, None), ("fighter", 19, "eldritch-knight")])
@pytest.mark.parametrize("rank,damage", [(2, 12), (4, 24)])
def test_flaming_sphere_shared_cast_and_turn_end_damage(cls, level, subclass, rank, damage, monkeypatch):
    room, caster, enemy = prepare(cls, level, subclass)
    dice(monkeypatch, 1)
    before = enemy["hp"]
    result = cast(room, caster, rank)
    assert result["definition_id"] == "spell.flaming_sphere"
    assert enemy["hp"] == before
    turn(room, enemy, "turn_end")
    assert before - enemy["hp"] == damage
    assert caster["dnd"]["concentration"]


def test_flaming_sphere_successful_save_halves_and_upcast_is_saved(monkeypatch):
    room, caster, enemy = prepare()
    dice(monkeypatch, 20)
    before = enemy["hp"]
    cast(room, caster, 3)
    turn(room, enemy, "turn_end")
    assert before - enemy["hp"] == 9


def test_flaming_sphere_bonus_move_reuses_cast_and_triggers_new_space(monkeypatch):
    room, caster, enemy = prepare()
    dice(monkeypatch, 1)
    cast(room, caster)
    turn(room, caster)
    room["combat"]["positions"][enemy["id"]] = dict(x=8, y=1)
    before = enemy["hp"]
    slots = copy.deepcopy(caster["dnd"]["slots"])
    result = move_sphere(room, caster, dict(x=8, y=1))
    assert before - enemy["hp"] == 12
    assert caster["dnd"]["slots"] == slots
    assert room["combat"]["budgets"][caster["id"]]["bonus"] == 0
    assert not any(row.get("event") == "spell_declared" for row in result["trace"])


def test_flaming_sphere_move_requires_later_turn_and_is_atomic(monkeypatch):
    room, caster, enemy = prepare()
    dice(monkeypatch, 1)
    cast(room, caster)
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        move_sphere(room, caster, dict(x=8, y=1))
    assert room == before


def test_flaming_sphere_stops_with_concentration_and_restores_from_snapshot(monkeypatch):
    room, caster, enemy = prepare()
    dice(monkeypatch, 1)
    cast(room, caster)
    restored = copy.deepcopy(room)
    restore(restored)
    restored_caster = dnd.actor(restored, caster["id"])
    dnd.drop_concentration(restored, restored_caster)
    rule_runtime.expire(restored)
    assert not list(rule_ongoing.states(restored))
    assert not restored["rule_runtime"].get("zones")


def test_flaming_sphere_occupied_initial_space_rolls_back():
    room, caster, enemy = prepare()
    before = copy.deepcopy(room)
    with pytest.raises(ValueError, match="占据"):
        cast(room, caster, point=dict(x=5, y=1))
    assert room == before


