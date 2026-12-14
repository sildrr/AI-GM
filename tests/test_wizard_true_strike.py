import copy

import pytest

from app import dnd2024 as dnd
from test_battle_improvements import command
from test_wizard_persistent_spells import setup, dice


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def prepare(level=1, cls="wizard", subclass=None):
    room, caster, enemy = setup("true-strike", cls, level, subclass)
    caster["dnd"].update(spellcasting="int", weapons=["dagger"], shield=False)
    caster["dnd"]["abilities"].update(int=18, str=8, dex=10)
    dnd.refresh(caster)
    enemy["ac"] = 10
    return room, caster, enemy


def cast(room, caster, enemy, kind="radiant", weapon="dagger"):
    return command(room, caster, "cast", spell="true-strike", targets=[enemy["id"]],
                   parameters=dict(weapon=weapon, damage_type=kind))


@pytest.mark.parametrize("level,extra", [(1, 0), (5, 6), (11, 12), (17, 18)])
@pytest.mark.parametrize("kind", ["radiant", "weapon"])
def test_spellcasting_ability_and_level_scaling(level, extra, kind, monkeypatch):
    room, caster, enemy = prepare(level)
    dice(monkeypatch)
    before = enemy["hp"]
    slots = copy.deepcopy(caster["dnd"]["slots"])
    result = cast(room, caster, enemy, kind)
    assert result["hit"]
    assert result["attack"]["total"] == 14 + caster["dnd"]["proficiency"]
    assert before - enemy["hp"] == 8 + extra
    assert caster["dnd"]["slots"] == slots
    assert room["combat"]["budgets"][caster["id"]]["action"] == 0


@pytest.mark.parametrize("kind", ["radiant", "weapon"])
def test_critical_doubles_weapon_and_extra_dice(kind, monkeypatch):
    room, caster, enemy = prepare(5)
    dice(monkeypatch, 20)
    before = enemy["hp"]
    result = cast(room, caster, enemy, kind)
    assert result["critical"]
    assert before - enemy["hp"] == 24


def test_original_weapon_damage_and_bonus_radiant_use_separate_resistances(monkeypatch):
    room, caster, enemy = prepare(5)
    dice(monkeypatch)
    enemy["dnd"]["immunities"] = ["piercing"]
    before = enemy["hp"]
    cast(room, caster, enemy, "weapon")
    assert before - enemy["hp"] == 6


def test_unproficient_weapon_is_rejected_atomically():
    room, caster, enemy = prepare()
    caster["dnd"]["weapons"] = ["longsword"]
    before = copy.deepcopy(room)
    with pytest.raises(ValueError, match="熟练"):
        cast(room, caster, enemy, weapon="longsword")
    assert room == before


def test_unarmed_is_not_a_material_weapon():
    room, caster, enemy = prepare()
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        cast(room, caster, enemy, weapon="unarmed")
    assert room == before


def test_eldritch_knight_uses_same_template_and_spends_only_magic_action(monkeypatch):
    room, caster, enemy = prepare(7, "fighter", "eldritch-knight")
    dice(monkeypatch)
    result = cast(room, caster, enemy)
    assert result["definition_id"] == "spell.true_strike"
    assert result["hit"]


def test_miss_deals_no_extra_damage(monkeypatch):
    room, caster, enemy = prepare(17)
    dice(monkeypatch, 1)
    before = enemy["hp"]
    result = cast(room, caster, enemy)
    assert not result["hit"] and enemy["hp"] == before


@pytest.mark.parametrize("choice", ["accept", "decline"])
def test_shield_window_resumes_without_rerolling_attack(choice, monkeypatch):
    from app import rules
    from test_reaction_spells import answer

    room, caster, enemy = prepare(5)
    enemy["dnd"].update(prepared=["shield"], spellcasting="int",
                          rule_grants=["spell.shield"], slots=dnd.slots("wizard", 3),
                          npc_ac=15)
    enemy["ac"] = 15
    dice(monkeypatch)
    before = enemy["hp"]
    slots_before = enemy["dnd"]["slots"]["1"]["remaining"]
    result = cast(room, caster, enemy)
    assert result["waiting_for_rule_decision"]
    assert enemy["hp"] == before

    def remaining_rolls(count, sides):
        assert sides != 20, "反应重放不应重新掷命中骰"
        return [sides] * count

    monkeypatch.setattr(rules.dice, "roll_dice", remaining_rolls)
    result = answer(room, choice)
    assert result["hit"] == (choice == "decline")
    assert before - enemy["hp"] == (14 if choice == "decline" else 0)
    assert room["combat"]["budgets"][caster["id"]]["action"] == 0
    assert enemy["dnd"]["slots"]["1"]["remaining"] == slots_before - (choice == "accept")


def test_war_magic_preserves_remaining_weapon_attack(monkeypatch):
    import json

    room, caster, enemy = prepare(7, "fighter", "eldritch-knight")
    dice(monkeypatch)
    before = enemy["hp"]
    command(room, caster, "feature", feature="war_magic", targets=[enemy["id"]],
            parameters=dict(spell="true-strike", slot=0,
                            spell_parameters=json.dumps(dict(weapon="dagger", damage_type="weapon"))))
    assert before - enemy["hp"] == 14
    budget = room["combat"]["budgets"][caster["id"]]
    assert budget["action"] == 0 and budget["attacks"] == 1
    command(room, caster, "attack", target_id=enemy["id"], weapon="dagger")
    assert budget["attacks"] == 0


def test_mixed_damage_consumes_temporary_hp_once(monkeypatch):
    room, caster, enemy = prepare(5)
    dice(monkeypatch)
    enemy["dnd"].update(resistances=["piercing"], temp_hp=5)
    before = enemy["hp"]
    result = cast(room, caster, enemy, "weapon")
    assert [part["applied"] for part in result["damage"]["parts"]] == [4, 6]
    assert enemy["dnd"]["temp_hp"] == 0
    assert before - enemy["hp"] == 5


def test_wizard_preparation_counts_cantrips_separately_and_rejects_excess():
    room, caster, enemy = prepare()
    room["combat"]["active"] = False
    selected = ["fire-bolt", "ray-of-frost", "true-strike", "magic-missile",
                "mage-armor", "shield", "sleep"]
    command(room, caster, "prepare", spells=selected)
    assert caster["dnd"]["prepared"] == selected
    before = copy.deepcopy(room)
    with pytest.raises(ValueError, match="额度"):
        command(room, caster, "prepare", spells=selected + ["burning-hands"])
    assert room == before
