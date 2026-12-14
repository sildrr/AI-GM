import copy

import pytest

from app import dnd2024 as dnd, rule_runtime, inventory, item_catalog, rules
from app.rule_context import room_scope
from app.rule_state_validation import restore
from test_battle_improvements import command
from test_wizard_persistent_spells import setup, dice, turn


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def prepare(cls="wizard", level=7, subclass=None):
    room, caster, enemy = setup("slow", cls, level, subclass)
    room["custom_items"] = {"molasses-test": dict(item_catalog.DEFINITIONS["diamond-50gp"],
        id="molasses-test", name="糖蜜", tags=["material.slow"], quantity=1)}
    inventory.add(room, inventory.items(caster), "molasses-test", 1)
    caster["dnd"]["spellcasting"] = "int"
    dnd.refresh(caster)
    room["combat"]["positions"][caster["id"]] = dict(x=1, y=1)
    room["combat"]["positions"][enemy["id"]] = dict(x=5, y=1)
    return room, caster, enemy


@pytest.mark.parametrize("cls,level,subclass", [("wizard", 7, None), ("fighter", 19, "eldritch-knight")])
def test_slow_applies_shared_stats_and_save_penalty(cls, level, subclass, monkeypatch):
    room, caster, enemy = prepare(cls, level, subclass)
    before_ac = enemy["ac"]
    before_speed = enemy["dnd"]["effective_speed"]
    dice(monkeypatch, 1)
    with room_scope(room):
        before_save = dnd.d20(enemy, "dex", "save")["bonus"]
    command(room, caster, "cast", spell="slow", slot_level=3,
            target_point={"x": 6, "y": 1}, targets=[enemy["id"]])
    assert enemy["ac"] == before_ac - 2
    assert enemy["dnd"]["effective_speed"] == before_speed / 2
    with room_scope(room):
        result = dnd.d20(enemy, "dex", "save")
        assert result["bonus"] == before_save - 2
        assert not result["disadvantage"]
        assert not dnd.d20(enemy, "str", "attack")["disadvantage"]


def test_slow_successful_save_does_not_install_effect(monkeypatch):
    room, caster, enemy = prepare()
    dice(monkeypatch, 20)
    before = copy.deepcopy(enemy)
    command(room, caster, "cast", spell="slow", slot_level=3,
            target_point={"x": 6, "y": 1}, targets=[enemy["id"]])
    assert enemy["ac"] == before["ac"]
    assert enemy["dnd"]["effective_speed"] == before["dnd"]["effective_speed"]
    assert not any(e.get("type") == "rule_ongoing" for e in enemy["dnd"]["effects"])


def test_slow_repeated_save_ends_only_that_target(monkeypatch):
    room, caster, enemy = prepare()
    _, _, second = setup("slow")
    second["id"] = "second"
    second["dnd"]["spellcasting"] = "int"
    room["characters"].append(second)
    room["combat"]["order"].append(second["id"])
    room["combat"]["budgets"][second["id"]] = dnd.budget(second)
    room["combat"]["positions"][second["id"]] = dict(x=6, y=1)
    dice(monkeypatch, 1)
    before_ac = enemy["ac"]
    second_ac = second["ac"]
    command(room, caster, "cast", spell="slow", slot_level=3,
            target_point={"x": 6, "y": 1}, targets=[enemy["id"], second["id"]])
    assert enemy["ac"] == before_ac - 2 and second["ac"] == second_ac - 2
    dice(monkeypatch, 20)
    turn(room, enemy, "turn_end")
    assert enemy["ac"] == before_ac
    assert second["ac"] == second_ac - 2


def test_slow_snapshot_restore_and_material_free(monkeypatch):
    room, caster, enemy = prepare()
    before_items = copy.deepcopy(caster["dnd"]["inventory"])
    before_ac = enemy["ac"]
    dice(monkeypatch, 1)
    dice_result = command(room, caster, "cast", spell="slow", slot_level=3,
                          target_point={"x": 6, "y": 1}, targets=[enemy["id"]])
    assert dice_result["definition_id"] == "spell.slow"
    assert caster["dnd"]["inventory"] == before_items
    restored = copy.deepcopy(room)
    restore(restored)
    target = dnd.actor(restored, enemy["id"])
    assert target["ac"] == before_ac - 2


def test_slow_limits_reaction_action_choice_and_attack_count(monkeypatch):
    room, caster, enemy = prepare()
    dice(monkeypatch, 1)
    command(room, caster, "cast", spell="slow", slot_level=3,
            target_point={"x": 6, "y": 1}, targets=[enemy["id"]])
    turn(room, enemy)
    dnd.turn_budget(room, enemy, "action")
    with pytest.raises(ValueError, match="动作或附赠动作"):
        dnd.turn_budget(room, enemy, "bonus")
    with pytest.raises(ValueError, match="反应"):
        dnd.turn_budget(room, enemy, "reaction")

    room["combat"]["budgets"][enemy["id"]] = dnd.budget(enemy)
    dnd.turn_budget(room, enemy, attack=True, action_tag="attack")
    assert room["combat"]["budgets"][enemy["id"]]["attacks"] == 0


def test_slow_somatic_failure_consumes_action_and_slot_without_effect(monkeypatch):
    room, caster, enemy = prepare()
    monkeypatch.setattr(rules.dice, "roll_dice", lambda count, sides: [1 if sides == 20 else 100] * count)
    command(room, caster, "cast", spell="slow", slot_level=3,
            target_point={"x": 1, "y": 1}, targets=[caster["id"]])
    turn(room, caster)
    monkeypatch.setattr(rules.dice, "roll_dice", lambda count, sides: [1 if sides == 100 else 20] * count)
    before_slot = caster["dnd"]["slots"]["3"]["remaining"]
    before_items = copy.deepcopy(caster["dnd"]["inventory"])
    result = command(room, caster, "cast", spell="slow", slot_level=3,
                     target_point={"x": 6, "y": 1}, targets=[enemy["id"]])
    assert result["cast_failed"]
    assert result["failure_reason"] == "somatic_gesture_failed"
    assert caster["dnd"]["slots"]["3"]["remaining"] == before_slot - 1
    assert caster["dnd"]["inventory"] == before_items
    assert enemy["ac"] == 12
    assert not enemy["dnd"]["effects"]


def test_slow_somatic_failure_check_allows_cast_at_roll_above_threshold(monkeypatch):
    room, caster, enemy = prepare()
    monkeypatch.setattr(rules.dice, "roll_dice", lambda count, sides: [1 if sides == 20 else 100] * count)
    command(room, caster, "cast", spell="slow", slot_level=3,
            target_point={"x": 1, "y": 1}, targets=[caster["id"]])
    turn(room, caster)
    monkeypatch.setattr(rules.dice, "roll_dice", lambda count, sides: [100 if sides == 100 else 1] * count)
    result = command(room, caster, "cast", spell="slow", slot_level=3,
                     target_point={"x": 6, "y": 1}, targets=[enemy["id"]])
    assert not result.get("cast_failed")
    assert enemy["ac"] == 10

