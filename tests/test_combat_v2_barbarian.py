"""Focused battle scenarios for the Barbarian and its 2024 paths."""

import pytest

from app.combat_v2.barbarian import (
    CALM,
    HAMSTRING,
    PERSISTENT,
    RAGE,
    RAGING,
    RECKLESS,
    RELENTLESS,
    STAGGER_SAVE,
    SUNDER,
)
from app.combat_v2.barbarian_paths import (
    BRANCHES,
    DIVINE_FURY,
    FANATICAL,
    GODS,
    GODS_FORM,
    INTIMIDATE,
    INTIMIDATED,
    LIFE_FORCE,
    RETALIATE,
    REVIVIFY,
    ROOTS,
    STOPPED,
    TRAVEL,
)
from app.combat_v2.effects import flight_speed, has, speed
from app.combat_v2.engine import CombatEngine
from app.combat_v2.state import Weapon
from test_combat_v2 import FixedDice
from test_combat_v2_actions import advance, point, scene, use
from test_combat_v2_warlock import answer


def setup(rank, path=None):
    state, unit, enemy, ally = scene("spell.magic-missile")
    unit.classes = {"barbarian": rank}
    unit.barbarian_subclass = path
    unit.ability_scores = {"str": 18, "dex": 12, "con": 16}
    unit.resources = {RAGE: 4}
    unit.weapons = {
        "greataxe": Weapon(
            id="greataxe",
            attack_ability="str",
            attack_bonus=8,
            damage_sides=12,
            damage_bonus=4,
        )
    }
    enemy.hp = enemy.max_hp = 120
    enemy.weapons = {
        "blade": Weapon(
            id="blade", attack_bonus=8, damage_sides=8, damage_type="slashing"
        )
    }
    ally.location = point(0, 1)
    return state, unit, enemy, ally


def fixed(sides):
    return 15 if sides == 20 else min(sides, 4)


def attack(engine, state, target, **options):
    return use(
        engine, state, "core.attack", target_id=target, weapon_id="greataxe", **options
    )


def test_rage_stops_spells_and_expires_without_sustaining():
    state, unit, enemy, _ = setup(5)
    unit.concentration = "previous-spell"
    engine = CombatEngine(fixed)
    state = use(engine, state, RAGE).state
    assert state.current.resources[RAGE] == 3 and has(state.current, RAGING)
    assert state.current.concentration is None
    with pytest.raises(ValueError, match="Spell unavailable"):
        use(engine, state, "spell.magic-missile", slot=1, targets=[enemy.id] * 3)
    state = advance(engine, advance(engine, advance(engine, state)))
    assert has(state.current, RAGING)
    state = advance(engine, state)
    assert not has(state.creatures[unit.id], RAGING)


def test_brutal_strike_waives_advantage_and_stacks_frenzy_and_rage_damage():
    state, unit, enemy, _ = setup(9, "path-of-the-berserker")
    engine = CombatEngine(fixed)
    state = use(engine, state, RAGE).state
    outcome = attack(
        engine, state, enemy.id, reckless=True, brutal_strikes=["hamstring"]
    )
    state = outcome.state
    assert [
        row["value"] for row in outcome.events if row.get("purpose") == "attack"
    ] == [15]
    assert state.creatures[enemy.id].hp == 93
    assert has(state.current, RECKLESS) and has(state.creatures[enemy.id], HAMSTRING)
    assert (
        speed(state.creatures[enemy.id]) == 15 and state.current.barbarian_attacks == 1
    )
    with pytest.raises(ValueError, match="凶蛮打击"):
        attack(engine, state, enemy.id, brutal_strikes=["forceful"])
    assert state.current.barbarian_attacks == 1


def test_staggering_and_sundering_apply_to_the_next_eligible_rolls():
    state, unit, enemy, ally = setup(17)
    ally.weapons = {"rapier": Weapon(id="rapier", attack_bonus=0, damage_sides=6)}
    enemy.ac = 19
    engine = CombatEngine(fixed)
    state = attack(
        engine,
        state,
        enemy.id,
        reckless=True,
        brutal_strikes=["staggering", "sundering"],
    ).state
    assert has(state.creatures[enemy.id], STAGGER_SAVE) and has(
        state.creatures[enemy.id], SUNDER
    )
    state = advance(engine, advance(engine, state))
    outcome = use(engine, state, "core.attack", target_id=enemy.id, weapon_id="rapier")
    assert any(e["kind"] == "final_hit" for e in outcome.events)
    assert not has(outcome.state.creatures[enemy.id], SUNDER)


def test_relentless_rage_restores_hp_and_increases_the_next_dc():
    state, unit, enemy, _ = setup(11)
    unit.hp = 5
    unit.max_hp = 40
    enemy.weapons["blade"].damage_bonus = 30
    engine = CombatEngine(fixed)
    state = use(engine, state, RAGE).state
    state = advance(engine, state)
    state = use(
        engine, state, "core.attack", weapon_id="blade", target_id=unit.id
    ).state
    state = answer(engine, state, rule=RELENTLESS)
    assert state.creatures[unit.id].hp == 22
    assert state.creatures[unit.id].resources[RELENTLESS] == 1
    assert has(state.creatures[unit.id], RAGING)


def test_berserker_retaliates_against_adjacent_spell_damage_and_spends_one_reaction():
    state, unit, enemy, _ = setup(10, "berserker")
    enemy.feature = ["spell.magic-missile"]
    enemy.spell_slots = {"1": 1}
    engine = CombatEngine(fixed)
    state = advance(engine, state)
    state = use(
        engine, state, "spell.magic-missile", slot=1, targets=[unit.id] * 3
    ).state
    state = answer(engine, state, rule=RETALIATE, choice="greataxe")
    assert state.creatures[unit.id].hp == unit.hp - 15
    assert not state.creatures[unit.id].reactions
    assert state.creatures[enemy.id].hp == 112 and not state.reaction_attacks


def test_wild_heart_eagle_joins_rage_and_pounce_without_spending_walking_speed():
    state, unit, _, ally = setup(14, "wild-heart")
    ally.location = point(4)
    engine = CombatEngine(fixed)
    state = use(
        engine, state, RAGE, option="eagle", path_power="falcon", path=[point(0, 1)]
    ).state
    assert state.current.location == point(0, 1)
    assert state.current.dashes == 1 and state.current.movement == 80
    assert (
        f"disengage:{unit.id}" in state.used_this_turn
        and flight_speed(state.current) == 40
    )


def test_world_tree_relocates_an_active_foe_and_can_stop_it_until_turn_end():
    state, unit, enemy, ally = setup(6, "path-of-the-world-tree")
    ally.location = point(5)
    enemy.saves = {"str": -8}
    engine = CombatEngine(fixed)
    state = use(engine, state, RAGE).state
    assert state.current.temp_hp == 6
    state = advance(engine, state)
    state = answer(engine, state, rule=BRANCHES, choice="0,1")
    state = answer(engine, state, rule=STOPPED)
    assert state.current.id == enemy.id and state.current.location == point(0, 1)
    assert not state.creatures[unit.id].reactions and not state.current.movement
    state = advance(engine, state)
    assert not has(state.creatures[enemy.id], STOPPED)


def test_world_tree_temp_hp_expires_with_its_own_rage_and_long_travel_is_once():
    state, unit, enemy, ally = setup(14, "world-tree")
    enemy.location = point(11, 2)
    engine = CombatEngine(fixed)
    state = use(
        engine,
        state,
        RAGE,
        point=point(8),
        long_travel=True,
        travel_allies={ally.id: point(8, 1)},
    ).state
    assert state.current.location == point(8) and state.creatures[
        ally.id
    ].location == point(8, 1)
    for _ in range(2):
        state = advance(engine, state)
        if state.decision:
            state = answer(engine, state, rule=BRANCHES, accept=False)
    state = advance(engine, state)
    state = answer(engine, state, rule=LIFE_FORCE, choice=ally.id)
    assert state.creatures[ally.id].temp_hp == 12
    with pytest.raises(ValueError, match="每次狂暴"):
        use(engine, state, TRAVEL, point=point(0), long_travel=True)
    state = use(engine, state, CALM).state
    assert state.creatures[ally.id].temp_hp == 0
    assert state.current.temp_hp == 14


def test_world_tree_heavy_weapon_reach_and_additional_mastery():
    state, unit, enemy, _ = setup(10, "world-tree")
    enemy.location = point(3)
    enemy.saves = {"con": -6}
    engine = CombatEngine(fixed)
    state = attack(engine, state, enemy.id, reckless=False).state
    state = answer(engine, state, rule=ROOTS, choice="topple")
    assert state.creatures[enemy.id].prone and state.creatures[enemy.id].hp == 112


def test_zealot_can_use_divine_fury_and_save_an_ally_before_zero_hp():
    state, unit, enemy, ally = setup(14, "zealot")
    ally.hp = 1
    unit.resources[GODS] = 1
    engine = CombatEngine(fixed)
    state = use(engine, state, RAGE, payment=GODS).state
    assert has(state.current, GODS_FORM) and flight_speed(state.current) == 40
    state = attack(engine, state, enemy.id, reckless=False).state
    state = answer(engine, state, rule=DIVINE_FURY, choice="necrotic")
    assert state.creatures[enemy.id].hp == 98
    state = advance(engine, state)
    state = use(
        engine, state, "core.attack", weapon_id="blade", target_id=ally.id
    ).state
    state = answer(engine, state, rule=REVIVIFY)
    assert state.creatures[ally.id].hp == 14
    assert (
        state.creatures[unit.id].resources[RAGE] == 2
        and state.creatures[unit.id].resources[GODS] == 0
    )


def test_persistent_rage_initiative_has_advantage_and_resource_recovery():
    state, unit, _, _ = setup(15)
    unit.resources = {RAGE: 0, PERSISTENT: 1}
    dice = FixedDice((20, 2), (20, 16), (20, 11), (20, 10))
    engine = CombatEngine(dice)
    state = engine.roll_initiative(state, state.revision).state
    state = answer(engine, state, rule=PERSISTENT)
    assert state.current.id == unit.id and state.current.initiative == 17
    assert (
        state.current.resources[RAGE] == 5 and state.current.resources[PERSISTENT] == 0
    )
    assert not dice.rolls


def test_intimidation_repeats_the_save_and_a_rage_use_can_reset_it():
    from app.combat_v2.barbarian_paths import RESET

    state, unit, enemy, _ = setup(14, "berserker")
    unit.resources[INTIMIDATE] = 1
    dice = FixedDice((20, 3), (20, 20))
    engine = CombatEngine(dice)
    state = use(engine, state, INTIMIDATE, targets=[enemy.id]).state
    assert has(state.creatures[enemy.id], INTIMIDATED)
    state = use(engine, state, RESET, option=INTIMIDATE).state
    assert (
        state.current.resources[RAGE] == 3 and state.current.resources[INTIMIDATE] == 1
    )
    state = advance(engine, advance(engine, state))
    assert not has(state.creatures[enemy.id], INTIMIDATED) and not dice.rolls


def test_fanatical_focus_rerolls_a_failed_save_with_rage_damage_bonus():
    state, unit, enemy, _ = setup(6, "zealot")
    enemy.feature = ["spell.shatter"]
    enemy.spell_slots = {"2": 1}
    enemy.spell_dc = 20
    engine = CombatEngine(fixed)
    state = use(engine, state, RAGE).state
    state = advance(engine, state)
    state = use(engine, state, "spell.shatter", point=point(0), slot=2).state
    state = answer(engine, state, rule=FANATICAL)
    assert state.creatures[unit.id].hp == unit.hp - 6
    assert state.creatures[unit.id].buff[0].fanatical_spent


def test_barbarian_sheet_round_trips_champion_hp_and_relentless_rest_recovery():
    from app import dnd2024 as dnd
    from app.combat_v2.party import creature_from_sheet, settle_party
    from app.party_resources import recover

    state, unit, _, _ = setup(20, "wild-heart")
    pc = dict(
        id=unit.id, name="野蛮人", hp=20, max_hp=40, ac=15, conditions=[], mode="ai"
    )
    sheet = pc["dnd"] = dnd.make_sheet(pc, "barbarian")
    sheet.update(
        level=20,
        subclass="path-of-the-wild-heart",
        barbarian_aspect="salmon",
        barbarian_relentless_uses=2,
    )
    sheet["masteries"] = ["greataxe", "longsword", "rapier", "maul"]
    actor = creature_from_sheet(pc, point(0))
    assert actor.max_hp == 80 and actor.hp == 60 and actor.resources[RELENTLESS] == 2
    assert actor.barbarian_aspect == "salmon" and len(actor.mastered_weapons) == 4
    actor.resources[RAGE] = 2
    state.creatures[actor.id] = actor
    room = {"characters": [pc], "events": []}
    settle_party(room, state)
    assert creature_from_sheet(pc, point(0)).max_hp == 80
    recover(room, pc, "short")
    actor = creature_from_sheet(pc, point(0))
    assert actor.resources[RELENTLESS] == 0 and actor.resources[RAGE] == 3


def test_forceful_blow_pushes_and_optional_pursuit_does_not_spend_normal_movement():
    from app.combat_v2.barbarian import BRUTAL

    state, unit, enemy, _ = setup(9)
    engine = CombatEngine(fixed)
    state = use(engine, state, RAGE).state
    state = attack(
        engine, state, enemy.id, reckless=True, brutal_strikes=["forceful"]
    ).state
    assert state.decision.rule_id == BRUTAL + ".pursue"
    assert "2,0" in state.decision.target_ids
    state = answer(engine, state, rule=BRUTAL + ".pursue", choice="2,0")
    assert state.current.location == point(2)
    assert state.creatures[enemy.id].location == point(4)
    assert state.current.movement == 40


@pytest.mark.parametrize("kind, lost", [("fire", 2), ("radiant", 4), ("slashing", 2)])
def test_bear_rage_resists_only_its_eligible_types(kind, lost):
    state, unit, enemy, _ = setup(3, "wild-heart")
    enemy.weapons["blade"].damage_type = kind
    engine = CombatEngine(fixed)
    state = use(engine, state, RAGE, option="bear").state
    state = advance(engine, state)
    state = use(
        engine, state, "core.attack", target_id=unit.id, weapon_id="blade"
    ).state
    assert state.creatures[unit.id].hp == unit.hp - lost


def test_surprise_cancels_existing_initiative_advantage():
    state, unit, _, _ = setup(7)
    dice = FixedDice((20, 15), (20, 10), (20, 8))
    result = CombatEngine(dice).roll_initiative(state, 0, surprised=[unit.id])
    assert result.state.creatures[unit.id].initiative == 16
    assert next(event for event in result.events if event["kind"] == "initiative")["surprised"] is True
    assert not dice.rolls


@pytest.mark.parametrize("surprised", ["enemy", None, ["unknown"], ["enemy", "enemy"]])
def test_initiative_rejects_invalid_surprise_roster(surprised):
    state, _, enemy, _ = setup(7)
    if isinstance(surprised, list):
        surprised = [enemy.id if ref == "enemy" else ref for ref in surprised]
    dice = FixedDice()
    with pytest.raises(ValueError, match="surprised"):
        CombatEngine(dice).roll_initiative(state, 0, surprised=surprised)
    assert not state.initiative_rolled and state.revision == 0
