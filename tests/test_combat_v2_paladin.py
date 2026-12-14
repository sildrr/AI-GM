"""Execution and serialization of Paladin class and oath features."""

import pytest

from app.combat_v2.actions import ATTACK, MOVE
from app.combat_v2.effects import POISONED, speed, flight_speed
from app.combat_v2.engine import CombatEngine
from app.combat_v2.geometry import brightness
from app.combat_v2.paladin import (
    ABJURE,
    ANGEL,
    ANGEL_FEAR,
    ATHLETE,
    CHANNEL,
    DEFENSE,
    ELDER,
    FREE_SMITE,
    INSPIRING,
    LAY_HANDS,
    LEGEND,
    NIMBUS,
    RELENTLESS,
    RESET,
    REVENGE,
    SACRED,
    SENTINEL,
    SMITE,
    SMITE_WARD,
    SENSE,
    STOP,
    VOW,
    WRATH,
    has,
)
from app.combat_v2.state import ActionFrame, Effect
from test_combat_v2_actions import advance, point, scene, use
from test_combat_v2_warlock import answer, turn_to


def paladin(rank, oath=None, *features):
    state, actor, enemy, ally = scene(*features)
    actor.classes = {"paladin": rank}
    actor.paladin_oath = oath
    actor.ability_scores.update(cha=18, str=16)
    actor.spell_modifier = 4
    actor.spell_dc = 16
    actor.spell_slots = {"1": 4, "2": 3, "5": 2}
    actor.resources = {
        LAY_HANDS: 5 * rank,
        CHANNEL: 3,
        FREE_SMITE: 1,
        ELDER: 1,
        NIMBUS: 1,
        LEGEND: 1,
        ANGEL: 1,
        SENTINEL: 1,
        DEFENSE: 4,
    }
    ally.location = point(0, 1)
    enemy.hp = enemy.max_hp = 100
    enemy.ac = 12
    enemy.weapons["sword"] = actor.weapons["rapier"].model_copy(update={"id": "sword"})
    return state, actor, enemy, ally


def die(sides):
    return 14 if sides == 20 else 4


def test_lay_on_hands_combines_healing_and_condition_removal():
    state, actor, enemy, ally = paladin(14)
    ally.hp = 1
    ally.buff = [
        Effect(instance_id="poison", definition_id=POISONED, source_id=enemy.id),
        Effect(
            instance_id="stunned", definition_id="condition.stunned", source_id=enemy.id
        ),
    ]
    outcome = use(
        CombatEngine(die),
        state,
        LAY_HANDS,
        targets=[ally.id],
        dice_count=6,
        option="poisoned,stunned",
    )
    assert outcome.state.creatures[ally.id].hp == 7
    assert not outcome.state.creatures[ally.id].buff
    assert outcome.state.current.resources[LAY_HANDS] == 54
    assert not outcome.state.current.bonus_actions


def test_free_divine_smite_on_undead_extra_attack_and_protective_cover():
    state, actor, enemy, ally = paladin(15, "devotion")
    enemy.creature_type = "undead"
    engine = CombatEngine(die)
    state = use(engine, state, ATTACK, target_id=enemy.id, weapon_id="rapier").state
    state = answer(engine, state, rule=SMITE, choice=FREE_SMITE)
    assert state.creatures[enemy.id].hp == 77
    assert (
        state.current.spell_slots["1"] == 4 and state.current.resources[FREE_SMITE] == 0
    )
    assert has(state.current, SMITE_WARD)
    assert engine.context(state).armor_class(state.creatures[ally.id]) == ally.ac + 2
    state = use(engine, state, ATTACK, target_id=enemy.id, weapon_id="rapier").state
    assert state.creatures[enemy.id].hp == 66
    assert state.current.actions == state.current.paladin_attacks == 0
    with pytest.raises(ValueError):
        use(engine, state, ATTACK, target_id=enemy.id, weapon_id="rapier")


def test_divine_sense_returns_only_explicit_creature_types():
    state, actor, enemy, ally = paladin(3, "devotion")
    enemy.creature_type = "fiend"
    ally.creature_type = "unknown"
    outcome = use(CombatEngine(die), state, SENSE)
    scan = next(event for event in outcome.events if event["kind"] == "divine_sense")
    assert scan["owner"] == actor.id and [row["id"] for row in scan["subjects"]] == [
        enemy.id
    ]


def test_abjure_forbids_both_a_move_and_an_action_then_ends_on_damage():
    state, actor, enemy, _ = paladin(9)
    engine = CombatEngine(die)
    state = use(engine, state, ABJURE, targets=[enemy.id]).state
    assert has(state.creatures[enemy.id], ABJURE)
    state = advance(engine, state)
    state = use(engine, state, MOVE, path=[point(2)]).state
    while state.decision:
        state = answer(engine, state, accept=False)
    with pytest.raises(ValueError, match="弃绝众敌"):
        use(engine, state, "core.dodge")
    engine.context(state).damage(
        ActionFrame(id="damage", actor_id=actor.id), state.creatures[enemy.id], 1
    )
    assert not has(state.creatures[enemy.id], ABJURE)


def test_ancients_wrath_restrain_stops_movement_and_warding_resists_radiant():
    state, actor, enemy, ally = paladin(7, "ancients")
    engine = CombatEngine(die)
    state = use(engine, state, WRATH, targets=[enemy.id]).state
    assert (
        has(state.creatures[enemy.id], WRATH) and speed(state.creatures[enemy.id]) == 0
    )
    ctx = engine.context(state)
    ctx.damage(
        ActionFrame(id="damage", actor_id=enemy.id),
        state.creatures[ally.id],
        8,
        damage_type="radiant",
    )
    assert state.creatures[ally.id].hp == ally.hp - 4


def test_ancients_sentinel_uses_saved_decision_only_on_non_instant_death():
    state, actor, enemy, _ = paladin(15, "ancients")
    actor.hp, actor.max_hp, actor.ac = 1, 60, 10
    engine = CombatEngine(die)
    state = advance(engine, state)
    state = use(engine, state, ATTACK, target_id=actor.id, weapon_id="sword").state
    state = answer(engine, state, rule=SENTINEL)
    assert state.creatures[actor.id].hp == 46
    assert state.creatures[actor.id].resources[SENTINEL] == 0


def test_elder_quickened_spell_and_five_level_slot_refresh():
    state, actor, enemy, ally = paladin(20, "ancients", "spell.cure-wounds")
    ally.hp = 1
    engine = CombatEngine(die)
    state = use(engine, state, ELDER).state
    state = turn_to(engine, advance(engine, state), actor.id)
    state = use(
        engine, state, "spell.cure-wounds", quickened=True, slot=1, targets=[ally.id]
    ).state
    assert state.current.actions == 1 and state.current.bonus_actions == 0
    state = use(engine, state, RESET).state
    assert state.current.spell_slots["5"] == 1 and state.current.resources[ELDER] == 1


def test_devotion_sacred_weapon_changes_roll_and_light_then_nimbus_burns_on_turn_start():
    state, actor, enemy, _ = paladin(20, "devotion")
    enemy.ac = 21
    for tile in state.cells:
        tile.brightness = "dim"
    engine = CombatEngine(die)
    state = use(
        engine, state, SACRED, target_id=enemy.id, weapon_id="rapier", option="radiant"
    ).state
    state = answer(engine, state, rule=SMITE, accept=False)
    assert state.creatures[enemy.id].hp == 89
    assert brightness(state, enemy.location) == "bright"
    state = use(engine, state, NIMBUS).state
    state = advance(engine, state)
    assert state.creatures[enemy.id].hp == 79


def test_glorious_defense_counterattacks_without_spending_a_second_reaction():
    state, actor, enemy, _ = paladin(15, "glory")
    state = advance(CombatEngine(die), state)
    engine = CombatEngine(die)
    state = use(engine, state, ATTACK, target_id=actor.id, weapon_id="sword").state
    state = answer(engine, state, rule=DEFENSE)
    state = answer(engine, state, rule=DEFENSE + ".counter", choice="rapier")
    assert state.creatures[actor.id].hp == actor.hp
    assert state.creatures[actor.id].reactions == 0
    assert state.creatures[actor.id].resources[DEFENSE] == 3
    assert state.creatures[enemy.id].hp == 89


def test_glory_inspiring_smite_shares_the_rolled_temp_hp_pool():
    state, actor, enemy, ally = paladin(3, "glory")
    engine = CombatEngine(die)
    state = use(engine, state, ATTACK, target_id=enemy.id, weapon_id="rapier").state
    state = answer(engine, state, choice=FREE_SMITE, rule=SMITE)
    state = answer(engine, state, rule=INSPIRING)
    state = answer(engine, state, rule=INSPIRING + ".allocate", choice="5")
    state = answer(engine, state, rule=INSPIRING + ".allocate", accept=False)
    state = answer(engine, state, rule=INSPIRING + ".allocate", choice="6")
    assert (
        state.creatures[actor.id].temp_hp == 5 and state.creatures[ally.id].temp_hp == 6
    )
    assert state.current.resources[CHANNEL] == 2


def test_vengeance_vow_attacks_back_after_target_attacks_and_angel_flies():
    state, actor, enemy, ally = paladin(20, "vengeance")
    engine = CombatEngine(die)
    state = use(engine, state, VOW, target_id=enemy.id, weapon_id="rapier").state
    state = answer(engine, state, rule=SMITE, accept=False)
    state = use(engine, state, ANGEL).state
    assert flight_speed(state.current) == 60
    state = advance(engine, state)
    assert has(state.creatures[enemy.id], ANGEL_FEAR)
    state = use(engine, state, ATTACK, target_id=actor.id, weapon_id="sword").state
    state = answer(engine, state, rule=REVENGE, choice="rapier")
    assert state.creatures[actor.id].reactions == 0
    assert state.creatures[enemy.id].hp == 78


def test_relentless_opportunity_stops_departure_and_offers_half_speed_route():
    state, actor, enemy, ally = paladin(7, "vengeance")
    ally.location = point(4, 1)
    engine = CombatEngine(die)
    state = advance(engine, state)
    state = use(engine, state, MOVE, path=[point(2)]).state
    state = answer(engine, state, rule="core.opportunity_attack")
    state = answer(engine, state, rule=RELENTLESS)
    state = (
        answer(engine, state, choice="1,1", rule=RELENTLESS + ".move")
        if "1,1" in state.decision.target_ids
        else answer(
            engine,
            state,
            choice=state.decision.target_ids[0],
            rule=RELENTLESS + ".move",
        )
    )
    assert state.creatures[enemy.id].location == point(1) and has(
        state.creatures[enemy.id], STOP
    )
    assert state.creatures[actor.id].location != actor.location


def test_glory_athlete_jumps_over_a_gap_using_movement():
    state, actor, enemy, ally = paladin(7, "glory")
    enemy.location = point(4)
    tile = next(tile for tile in state.cells if tile.location == point(1))
    tile.surface = "gap"
    engine = CombatEngine(die)
    state = use(engine, state, ATHLETE).state
    state = use(engine, state, ATHLETE + ".jump", point=point(2)).state
    assert state.current.location == point(2) and state.current.movement == 30


def test_living_legend_converts_one_miss_and_rerolls_failed_save_with_reaction():
    state, actor, enemy, _ = paladin(20, "glory")
    enemy.feature = ["spell.hideous-laughter"]
    enemy.spell_slots["1"] = 1
    enemy.spell_dc = 20
    outcome = iter([1, 3, 20])
    engine = CombatEngine(lambda sides: next(outcome) if sides == 20 else 4)
    state = use(engine, state, LEGEND).state
    state = use(engine, state, ATTACK, target_id=enemy.id, weapon_id="rapier").state
    state = answer(engine, state, rule=LEGEND + ".hit")
    assert state.creatures[enemy.id].hp == 89
    state = advance(engine, state)
    state = use(
        engine, state, "spell.hideous-laughter", targets=[actor.id], slot=1
    ).state
    state = answer(engine, state, rule=LEGEND + ".save")
    assert state.creatures[actor.id].reactions == 0
    assert not any(
        e.definition_id == "spell.hideous_laughter.effect"
        for e in state.creatures[actor.id].buff
    )


def test_divine_smite_can_be_countered_without_losing_its_slot_or_weapon_hit():
    from app.combat_v2.spells.level_03.effects import COUNTER

    state, actor, enemy, _ = paladin(2)
    enemy.feature = [COUNTER]
    enemy.spell_slots["3"] = 1
    enemy.spell_dc = 15
    rolls = iter([17, 1])
    engine = CombatEngine(lambda sides: next(rolls) if sides == 20 else 4)
    state = use(engine, state, ATTACK, target_id=enemy.id, weapon_id="rapier").state
    state = answer(engine, state, rule=SMITE, choice="slot:1")
    state = answer(engine, state, rule=COUNTER)
    assert state.current.spell_slots["1"] == 4 and state.current.bonus_actions == 0
    assert (
        state.creatures[enemy.id].hp == 93
        and state.creatures[enemy.id].spell_slots["3"] == 0
    )


def test_protection_style_uses_a_shield_and_one_reaction_to_guard_an_ally():
    state, actor, enemy, ally = paladin(5)
    actor.fighting_styles = ["protection"]
    actor.shield_worn = True
    ally.location = point(0, 1)
    ally.ac = 14
    rolls = iter([18, 2])
    engine = CombatEngine(lambda _: next(rolls))
    state = advance(engine, state)
    state = use(engine, state, ATTACK, target_id=ally.id, weapon_id="sword").state
    state = answer(engine, state, rule="fighting-style.protection")
    assert (
        state.creatures[ally.id].hp == ally.hp
        and not state.creatures[actor.id].reactions
    )
