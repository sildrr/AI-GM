"""2024 attack cantrips share constraints with ordinary native combat."""

import copy
import pytest
from app import dnd2024 as dnd, rules, tactical, rule_runtime, rule_constraints
from app.rule_context import room_scope
from test_class_abilities import build
from test_battle_improvements import command


def die(monkeypatch, value=20):
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, sides: [min(value, sides)] * n)


def caster(spell, level=5):
    room, c, enemy = build("wizard", level)
    c["dnd"]["prepared"] = [spell]
    return room, c, enemy


def test_chill_touch_blocks_all_healing_until_end_of_next_caster_turn(monkeypatch):
    room, c, enemy = caster("chill-touch")
    die(monkeypatch)
    hp = enemy["hp"]
    command(room, c, "cast", spell="chill-touch", targets=[enemy["id"]])
    assert hp - enemy["hp"] == 4 * 10  # level 5 critical.
    hp = enemy["hp"]
    assert dnd.heal(room, enemy, 100)["healed"] == 0
    assert enemy["hp"] == hp
    rule_runtime.on_turn(room, "turn_end", c["id"])
    assert rule_constraints.blocked(enemy, "healing")
    room["combat"]["serial"] += 2
    rule_runtime.on_turn(room, "turn_end", c["id"])
    assert dnd.heal(room, enemy, 100)["healed"] == 40


def test_shocking_grasp_prevents_opportunity_attacks_but_keeps_other_reactions(monkeypatch):
    room, c, enemy = caster("shocking-grasp")
    die(monkeypatch)
    enemy["dnd"]["enemy_range"] = [5, 5]
    start, end = dict(x=1, y=1), dict(x=0, y=1)
    assert enemy["id"] in tactical.reaction_candidates(room, c, start, end, [])
    command(room, c, "cast", spell="shocking-grasp", targets=[enemy["id"]])
    assert enemy["id"] not in tactical.reaction_candidates(room, c, start, end, [])
    assert room["combat"]["budgets"][enemy["id"]]["reaction"] == 1
    room["combat"]["serial"] += 1
    rule_runtime.on_turn(room, "turn_start", enemy["id"])
    assert enemy["id"] in tactical.reaction_candidates(room, c, start, end, [])


def test_missed_touch_has_no_restriction_and_no_2014_metal_armor_advantage(monkeypatch):
    room, c, enemy = caster("shocking-grasp")
    die(monkeypatch, 1)
    result = command(room, c, "cast", spell="shocking-grasp", targets=[enemy["id"]])
    assert not result["effects"][0]["hit"]
    assert not result["effects"][0]["attack"]["advantage"]
    assert not rule_constraints.blocked(enemy, "opportunity_attacks")


def test_mind_sliver_next_save_penalty_is_consumed_once_and_checks_do_not_consume(monkeypatch):
    room, c, enemy = caster("mind-sliver")
    die(monkeypatch, 1)
    command(room, c, "cast", spell="mind-sliver", targets=[enemy["id"]])
    assert rule_constraints.blocked(enemy, "save_penalty")
    with room_scope(room):
        dnd.d20(enemy, "str", "check")
        assert rule_constraints.blocked(enemy, "save_penalty")
        first = dnd.d20(enemy, "str", "save")
        second = dnd.d20(enemy, "str", "save")
    assert second["bonus"] - first["bonus"] == 1
    assert not rule_constraints.blocked(enemy, "save_penalty")


def test_blade_ward_penalizes_weapon_and_spell_attacks_and_concentration_cleans_up(monkeypatch):
    room, c, enemy = caster("blade-ward")
    command(room, c, "cast", spell="blade-ward", targets=[c["id"]])
    die(monkeypatch, 10)
    hp = c["hp"]
    room["combat"]["index"] = room["combat"]["order"].index(enemy["id"])
    result = command(room, enemy, "attack", target_id=c["id"], weapon=enemy["dnd"]["weapons"][0])
    assert rule_constraints.blocked(c, "incoming_attack_penalty")
    assert result["attack"]["bonus"] == enemy["dnd"]["enemy_attack_bonus"] - 4
    assert c["hp"] <= hp
    # Direct D20 path used by template spell attacks receives the same modifier.
    with room_scope(room):
        penalized = dnd.d20(enemy, "str", "attack", attack_target=c)
        ordinary = dnd.d20(enemy, "str", "attack")
    assert ordinary["bonus"] - penalized["bonus"] == 4
    dnd.drop_concentration(room, c)
    assert not rule_constraints.blocked(c, "incoming_attack_penalty")


@pytest.mark.parametrize("wounded,expected", [(False, 16), (True, 24)])
def test_toll_the_dead_chooses_damage_die_from_target_hp(wounded, expected, monkeypatch):
    room, c, enemy = caster("toll-the-dead")
    if wounded:
        enemy["hp"] -= 1
    hp = enemy["hp"]
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, sides: [1 if sides == 20 else sides] * n)
    command(room, c, "cast", spell="toll-the-dead", targets=[enemy["id"]])
    assert hp - enemy["hp"] == expected


def test_constraint_restore_rejects_forged_restrictions_and_preserves_valid_state(monkeypatch):
    room, c, enemy = caster("chill-touch")
    die(monkeypatch)
    command(room, c, "cast", spell="chill-touch", targets=[enemy["id"]])
    rule_constraints.validate(room, enemy)
    before = copy.deepcopy(enemy)
    state = next(effect for effect in enemy["dnd"]["effects"] if effect.get("type") == "rule_constraint")
    state["constraint"]["restriction"] = "opportunity_attacks"
    with pytest.raises(ValueError):
        rule_constraints.validate(room, enemy)
    enemy.clear()
    enemy.update(before)
    rule_constraints.validate(room, enemy)


def test_overlapping_mind_slivers_do_not_stack_or_leak_into_later_saves(monkeypatch):
    room, c, enemy = caster("mind-sliver")
    die(monkeypatch, 1)
    command(room, c, "cast", spell="mind-sliver", targets=[enemy["id"]])
    # A second caster owns an independent duration for the same spell.
    other = copy.deepcopy(c)
    other["id"] = "second-wizard"
    room["characters"].append(other)
    room["combat"]["positions"][other["id"]] = dict(x=1, y=2)
    room["combat"]["order"].append(other["id"])
    room["combat"]["budgets"][other["id"]] = copy.deepcopy(room["combat"]["budgets"][c["id"]])
    room["combat"]["budgets"][other["id"]]["action"] = 1
    room["combat"]["index"] = room["combat"]["order"].index(other["id"])
    # Do not consume the first sliver on the second sliver's own save.
    first = enemy["dnd"]["effects"].pop()
    command(room, other, "cast", spell="mind-sliver", targets=[enemy["id"]])
    enemy["dnd"]["effects"].insert(0, first)
    with room_scope(room):
        first_save = dnd.d20(enemy, "str", "save")
        next_save = dnd.d20(enemy, "str", "save")
    assert next_save["bonus"] - first_save["bonus"] == 1
    assert not rule_constraints.blocked(enemy, "save_penalty")
