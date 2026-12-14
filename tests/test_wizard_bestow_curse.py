import pytest

from app import dnd2024 as dnd, rules, rule_ongoing
from app.rule_context import room_scope
from test_battle_improvements import command
from test_wizard_persistent_spells import setup, turn


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def test_bestow_curse_applies_selected_ability_disadvantage(monkeypatch):
    room, caster, target = setup("bestow-curse", "wizard", 7, None)
    caster["dnd"]["spellcasting"] = "int"
    dnd.refresh(caster)
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, s: [1] * n)
    command(room, caster, "cast", spell="bestow-curse", slot_level=3,
            targets=[target["id"]], parameters={"ability": "str"})
    with room_scope(room):
        assert dnd.d20(target, "str", "check", dc=30)["disadvantage"]
        assert not dnd.d20(target, "dex", "check", dc=30)["disadvantage"]


def test_bestow_curse_attack_option_only_affects_attacks_against_caster(monkeypatch):
    room, caster, target = setup("bestow-curse", "wizard", 7, None)
    caster["dnd"]["spellcasting"] = "int"
    dnd.refresh(caster)
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, s: [1] * n)
    command(room, caster, "cast", spell="bestow-curse", slot_level=3,
            targets=[target["id"]], parameters={"ability": "attack"})
    with room_scope(room):
        assert dnd.d20(target, "str", "attack", dc=30, attack_target=caster)["disadvantage"]
        assert not dnd.d20(target, "str", "attack", dc=30, attack_target=target)["disadvantage"]


def test_bestow_curse_dodge_option_blocks_non_dodge_actions(monkeypatch):
    room, caster, target = setup("bestow-curse", "wizard", 7, None)
    caster["dnd"]["spellcasting"] = "int"
    dnd.refresh(caster)
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, s: [1] * n)
    command(room, caster, "cast", spell="bestow-curse", slot_level=3,
            targets=[target["id"]], parameters={"ability": "dodge"})
    room["combat"]["index"] = room["combat"]["order"].index(target["id"])
    with pytest.raises(ValueError, match="强制执行闪避"):
        command(room, target, "action", action="dash")
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, s: [20] * n)
    turn(room, target, "turn_start")
    assert not any(e.get("constraint", {}).get("restriction") == "forced_dodge"
                   for e in target["dnd"]["effects"])


def test_bestow_curse_damage_option_retaliates_on_melee_hit(monkeypatch):
    room, caster, target = setup("bestow-curse", "wizard", 7, None)
    caster["dnd"]["spellcasting"] = "int"
    dnd.refresh(caster)
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, s: [8] * n)
    command(room, caster, "cast", spell="bestow-curse", slot_level=3,
            targets=[target["id"]], parameters={"ability": "damage"})
    hp = caster["hp"]
    result = rule_ongoing.melee_hit(room, caster, target)
    assert result and hp - caster["hp"] == 8


def test_bestow_curse_repeated_wisdom_save_ends_ongoing_branch(monkeypatch):
    room, caster, target = setup("bestow-curse", "wizard", 7, None)
    caster["dnd"]["spellcasting"] = "int"
    dnd.refresh(caster)
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, s: [1] * n)
    command(room, caster, "cast", spell="bestow-curse", slot_level=3,
            targets=[target["id"]], parameters={"ability": "str"})
    assert any(e.get("type") == "rule_ongoing" for e in target["dnd"]["effects"])
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, s: [20] * n)
    turn(room, target, "turn_start")
    assert not any(e.get("type") == "rule_ongoing" for e in target["dnd"]["effects"])
