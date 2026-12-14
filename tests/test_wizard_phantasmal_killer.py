import copy
import json

import pytest

from app import dnd2024 as dnd, rule_runtime as runtime, rule_ongoing
from app.rule_context import room_scope
from app.rule_state_validation import restore
from test_wizard_persistent_spells import setup, turn, dice
from test_battle_improvements import command


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def prepare(cls="wizard", level=9, subclass=None):
    room, caster, enemy = setup("phantasmal-killer", cls, level, subclass)
    caster["dnd"]["spellcasting"] = "int"
    dnd.refresh(caster)
    return room, caster, enemy


def cast(room, caster, enemy, rank=4):
    return command(room, caster, "cast", spell="phantasmal-killer", slot_level=rank,
                   targets=[enemy["id"]])


@pytest.mark.parametrize("cls,level,subclass", [("wizard", 9, None), ("fighter", 19, "eldritch-knight")])
@pytest.mark.parametrize("save_roll,expected", [(1, 40), (20, 20)])
def test_initial_save_damage_and_shared_definition(cls, level, subclass, save_roll, expected, monkeypatch):
    room, caster, enemy = prepare(cls, level, subclass)
    dice(monkeypatch, save_roll)
    hp = enemy["hp"]
    result = cast(room, caster, enemy)
    assert result["definition_id"] == "spell.phantasmal_killer"
    assert hp - enemy["hp"] == expected
    assert bool(list(rule_ongoing.states(room))) == (save_roll == 1)
    assert bool(caster["dnd"]["concentration"]) == (save_roll == 1)


def test_failed_repeat_save_damages_once_and_success_ends_without_damage(monkeypatch):
    room, caster, enemy = prepare()
    dice(monkeypatch, 1)
    cast(room, caster, enemy, 5)
    hp = enemy["hp"]
    turn(room, enemy, "turn_end")
    assert hp - enemy["hp"] == 50
    runtime.on_turn(room, "turn_end", enemy["id"])
    assert hp - enemy["hp"] == 50
    dice(monkeypatch, 20)
    turn(room, enemy, "turn_end")
    assert hp - enemy["hp"] == 50
    assert not list(rule_ongoing.states(room))
    assert not caster["dnd"]["concentration"]


def test_disadvantage_only_affects_attacks_and_checks_and_ends_with_concentration(monkeypatch):
    room, caster, enemy = prepare()
    dice(monkeypatch, 1)
    cast(room, caster, enemy)
    with room_scope(room):
        for kind in ("attack", "check", "save"):
            result = dnd.d20(enemy, "dex", kind)
            assert result["disadvantage"] == (kind != "save")
    assert not enemy["conditions"]
    dnd.drop_concentration(room, caster)
    with room_scope(room):
        assert not dnd.d20(enemy, "dex", "check")["disadvantage"]


def test_restore_suppression_and_expiry(monkeypatch):
    room, caster, enemy = prepare()
    dice(monkeypatch, 1)
    cast(room, caster, enemy)
    restored = json.loads(json.dumps(room))
    restore(restored)
    holder, state = next(rule_ongoing.states(restored))
    state["suppressed"] = True
    hp = holder["hp"]
    turn(restored, holder, "turn_end")
    assert holder["hp"] == hp
    state.pop("suppressed")
    turn(restored, holder, "turn_end")
    assert hp - holder["hp"] == 40
    restored["elapsed_hours"] = restored.get("elapsed_hours", 0) + 1 / 60
    runtime.expire(restored)
    assert not list(rule_ongoing.states(restored))


def test_invisible_target_rejected_atomically():
    room, caster, enemy = prepare()
    enemy["conditions"].append("invisible")
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        cast(room, caster, enemy)
    assert room == before
