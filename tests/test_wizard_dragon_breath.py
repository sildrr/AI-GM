import copy

import pytest

from app import dnd2024 as dnd, inventory, rule_ongoing
from test_wizard_persistent_spells import setup, turn, dice
from test_battle_improvements import command


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def prepare(cls="wizard", level=9, subclass=None):
    room, caster, enemy = setup("dragon-s-breath", cls, level, subclass)
    caster["dnd"]["spellcasting"] = "int"
    inventory.add(room, inventory.items(caster), "phb-f40c9eecac07", 1)
    dnd.refresh(caster)
    return room, caster, enemy


@pytest.mark.parametrize("kind", ["acid", "cold", "fire", "lightning", "poison"])
@pytest.mark.parametrize("rank", [2, 4])
def test_self_breath_initial_bonus_and_same_turn_magic_action(kind, rank, monkeypatch):
    room, caster, enemy = prepare()
    dice(monkeypatch, 1)
    result = command(room, caster, "cast", spell="dragon-s-breath", slot_level=rank,
                     parameters={"damage_type": kind})
    assert result["definition_id"] == "spell.dragon_s_breath"
    assert room["combat"]["budgets"][caster["id"]]["bonus"] == 0
    hp = enemy["hp"]
    command(room, caster, "feature", feature="dragon_s_breath", target_point=dict(x=6, y=1))
    assert hp - enemy["hp"] == (rank + 1) * 6
    assert room["combat"]["budgets"][caster["id"]]["action"] == 0
    assert caster["dnd"]["slots"][str(rank)]["remaining"] == caster["dnd"]["slots"][str(rank)]["max"] - 1


def test_breath_ends_with_concentration_and_rejects_action_atomically(monkeypatch):
    room, caster, enemy = prepare()
    dice(monkeypatch)
    command(room, caster, "cast", spell="dragon-s-breath", slot_level=2, parameters={"damage_type": "fire"})
    dnd.drop_concentration(room, caster)
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(room, caster, "feature", feature="dragon_s_breath", target_point=dict(x=6, y=1))
    assert room == before
