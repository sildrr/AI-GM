"""Focused acceptance scenarios for the Monk and its four traditions."""

import pytest

from app.combat_v2.effects import has, speed
from app.combat_v2.actions import EVASION
from app.combat_v2.engine import CombatEngine
from app.combat_v2.geometry import invisible, visible
from app.combat_v2.monk import (
    CONTROL,
    DEFLECT,
    ESCAPE,
    FLURRY,
    FOCUS,
    GRAPPLE,
    METABOLISM,
    PATIENT,
    REDIRECT,
    STAGGER,
    STUNNING,
    UNARMED,
)
from app.combat_v2.monk_subclasses import (
    ADDLE,
    ATTUNEMENT,
    BURST,
    CLOAK,
    DARKNESS,
    FLEET,
    HEALING_FLURRY,
    HARM,
    MOVE_DARKNESS,
    PALM,
    PALM_RELEASE,
    SHADOW_ADVANTAGE,
    SHADOW_STEP,
    ULTIMATE,
    WHOLENESS,
)
from app.combat_v2.state import Weapon
from test_combat_v2 import FixedDice
from test_combat_v2_actions import advance, point, scene, use
from test_combat_v2_warlock import answer


def setup(rank, tradition=None):
    state, monk, enemy, ally = scene()
    monk.classes = {"monk": rank}
    monk.feature = []
    monk.weapons = {}
    monk.saves = {}
    monk.monk_subclass = tradition
    monk.ability_scores = {
        "str": 10,
        "dex": 18,
        "con": 12,
        "int": 10,
        "wis": 16,
        "cha": 10,
    }
    monk.resources = {FOCUS: rank}
    enemy.hp = enemy.max_hp = 120
    enemy.weapons["blade"] = Weapon(
        id="blade",
        attack_bonus=8,
        damage_dice=1,
        damage_sides=8,
        damage_type="slashing",
    )
    ally.hp, ally.max_hp = 1, 30
    ally.location = point(0, 1)
    return state, monk, enemy, ally


def fixed(sides):
    return 14 if sides == 20 else min(4, sides)


def test_flurry_uses_martial_arts_and_paused_stunning_strike_does_not_double_spend():
    state, monk, enemy, _ = setup(10)
    dice = FixedDice(
        (20, 15), (20, 20), (8, 4), (20, 10), (20, 15), (8, 4), (20, 15), (8, 4)
    )
    engine = CombatEngine(dice)
    state = use(engine, state, FLURRY, targets=[enemy.id] * 3).state
    state = answer(engine, state, rule=STUNNING)
    assert state.creatures[enemy.id].hp == 96
    assert state.current.resources[FOCUS] == 8 and not state.current.bonus_actions
    assert has(state.creatures[enemy.id], STAGGER)
    assert not dice.rolls


def test_extra_attack_haste_and_enhanced_patient_defense_have_separate_budgets():
    state, monk, enemy, _ = setup(10)
    monk.resources[FOCUS] = 1
    monk.haste_action = 1
    engine = CombatEngine(fixed)
    state = use(engine, state, PATIENT, payment=FOCUS).state
    assert has(state.current, EVASION) and state.current.temp_hp == 8
    attack = dict(target_id=enemy.id, weapon_id="unarmed", option="force")
    state = use(engine, state, "core.attack", use_haste=True, **attack).state
    assert state.current.actions and not state.current.monk_attacks
    state = use(engine, state, "core.attack", **attack).state
    assert not state.current.actions and state.current.monk_attacks
    state = use(engine, state, "core.attack", **attack).state
    assert not state.current.monk_attacks and state.creatures[enemy.id].hp == 96


def test_deflect_redirect_uses_reaction_and_focus_with_ranged_reach():
    state, monk, enemy, _ = setup(3)
    enemy.location = point(4)
    enemy.weapons["blade"] = enemy.weapons["blade"].model_copy(
        update={"mode": "ranged", "reach": 60}
    )
    dice = FixedDice((20, 17), (8, 4), (10, 2), (20, 2), (6, 3), (6, 2))
    engine = CombatEngine(dice)
    state = advance(engine, state)
    state = use(
        engine, state, "core.attack", target_id=monk.id, weapon_id="blade"
    ).state
    state = answer(engine, state, rule=DEFLECT)
    state = answer(engine, state, rule=REDIRECT, choice=enemy.id)
    assert state.creatures[monk.id].hp == monk.hp
    assert not state.creatures[monk.id].reactions
    assert state.creatures[monk.id].resources[FOCUS] == 2
    assert state.creatures[enemy.id].hp == 111 and not dice.rolls


def test_initiative_can_restore_full_focus_or_the_level_15_minimum():
    state, monk, _, _ = setup(15)
    monk.resources.update({FOCUS: 0, METABOLISM: 1})
    monk.hp = 5
    engine = CombatEngine(fixed)
    first = engine.roll_initiative(state, state.revision).state
    declined = answer(engine, first, accept=False, rule=METABOLISM)
    assert declined.creatures[monk.id].resources[FOCUS] == 4
    used = answer(engine, first, rule=METABOLISM)
    assert used.creatures[monk.id].resources[FOCUS] == 15
    assert used.creatures[monk.id].hp == 24


def test_grapple_removes_movement_and_can_be_escaped():
    state, monk, enemy, _ = setup(3)
    dice = FixedDice((20, 4), (20, 20))
    engine = CombatEngine(dice)
    state = use(
        engine, state, CONTROL, monk_strikes=[{"target": enemy.id, "mode": "grapple"}]
    ).state
    assert (
        has(state.creatures[enemy.id], GRAPPLE)
        and speed(state.creatures[enemy.id]) == 0
    )
    state = advance(engine, state)
    state = use(engine, state, ESCAPE, targets=[monk.id], option="acrobatics").state
    assert speed(state.current) == 30 and not has(state.current, GRAPPLE)


def test_elements_attunement_reaches_15_feet_and_elemental_burst_uses_shared_area_save():
    state, monk, enemy, ally = setup(11, "warrior-of-the-elements")
    enemy.location = point(3)
    ally.location = point(11)
    engine = CombatEngine(fixed)
    state = advance(engine, advance(engine, advance(engine, state)))
    state = answer(engine, state, rule=ATTUNEMENT)
    state = use(
        engine,
        state,
        UNARMED,
        monk_strikes=[{"target": enemy.id, "damage_type": "fire"}],
    ).state
    state = answer(engine, state, accept=False, rule=STUNNING)
    state = answer(engine, state, accept=False, rule="monk.elements.elemental_strike")
    assert state.creatures[enemy.id].hp == 112
    assert speed(state.current) == 50
    state = use(engine, state, BURST, point=point(3), option="lightning").state
    assert state.creatures[enemy.id].hp == 100
    assert state.current.resources[FOCUS] == 8


def test_mercy_can_replace_multiple_flurry_strikes_and_remove_one_condition_each():
    from app.combat_v2.state import Effect

    state, monk, enemy, ally = setup(11, "warrior-of-mercy")
    monk.resources[HEALING_FLURRY] = 3
    ally.buff.append(
        Effect(
            instance_id="poison", definition_id="condition.poisoned", source_id=enemy.id
        )
    )
    state = use(
        CombatEngine(fixed),
        state,
        FLURRY,
        monk_strikes=[
            {"target": ally.id, "mode": "heal", "condition": "poisoned"},
            {"target": ally.id, "mode": "heal"},
        ],
    ).state
    assert state.creatures[ally.id].hp == 15
    assert not has(state.creatures[ally.id], "condition.poisoned")
    assert state.current.resources[FOCUS] == 10
    assert state.current.resources[HEALING_FLURRY] == 2


@pytest.mark.parametrize("died_round", [None, 1])
def test_ultimate_mercy_revives_without_checking_the_time_of_death(died_round):
    state, monk, _, ally = setup(17, "mercy")
    monk.resources[ULTIMATE] = 1
    state.round = 15000
    ally.hp, ally.dead, ally.died_round = 0, True, died_round
    state = use(CombatEngine(fixed), state, ULTIMATE, targets=[ally.id]).state
    assert state.creatures[ally.id].hp == 19 and not state.creatures[ally.id].dead
    assert (
        state.current.resources[FOCUS] == 12 and state.current.resources[ULTIMATE] == 0
    )


def test_shadow_darkness_has_caster_specific_vision_and_moves_at_start_of_turn():
    state, monk, enemy, _ = setup(6, "warrior-of-shadow")
    engine = CombatEngine(fixed)
    state = use(engine, state, DARKNESS, point=point(1)).state
    assert state.current.concentration
    assert visible(state, state.current, point(1))
    assert not visible(state, state.creatures[enemy.id], point(1, 1))
    state = use(engine, state, SHADOW_STEP, point=point(2)).state
    assert has(state.current, SHADOW_ADVANTAGE) and state.current.location == point(2)
    state = advance(engine, advance(engine, advance(engine, state)))
    state = answer(engine, state, rule=MOVE_DARKNESS, choice="7,0")
    assert state.zones[-1].center == point(7)


def test_shadow_cloak_persists_on_a_flurry_and_waives_focus():
    state, monk, enemy, _ = setup(17, "shadow")
    for cell in state.cells:
        cell.brightness = "dim"
    monk.resources[FOCUS] = 3
    engine = CombatEngine(fixed)
    state = use(engine, state, CLOAK).state
    assert invisible(state.current)
    state = use(engine, state, FLURRY, targets=[enemy.id]).state
    assert invisible(state.current) and not state.current.resources[FOCUS]
    assert state.creatures[enemy.id].hp == 112


def test_open_hand_has_techniques_fleet_step_and_quivering_palm():
    state, monk, enemy, _ = setup(17, "warrior-of-the-open-hand")
    monk.resources[WHOLENESS] = 2
    engine = CombatEngine(fixed)
    state = use(
        engine,
        state,
        FLURRY,
        monk_strikes=[
            {"target": enemy.id, "technique": "addle"},
        ],
    ).state
    state = answer(engine, state, accept=False, rule=STUNNING)
    state = answer(engine, state, rule=PALM)
    state = answer(engine, state, rule=FLEET, choice="free")
    assert has(state.creatures[enemy.id], PALM) and has(
        state.creatures[enemy.id], ADDLE
    )
    assert state.current.movement == 110 and state.current.resources[FOCUS] == 12
    state = use(engine, state, PALM_RELEASE, targets=[enemy.id]).state
    assert state.creatures[enemy.id].hp == 72 and state.current.monk_attacks == 1
    assert not has(state.creatures[enemy.id], PALM)
    assert state.current.resources[FOCUS] == 12


def test_dexterity_half_on_success_supports_evasion():
    state, caster, enemy, ally = scene("spell.burning-hands")
    enemy.classes = {"monk": 7}
    enemy.hp = enemy.max_hp = 40
    caster.spell_dc = 10
    engine = CombatEngine(fixed)
    state = use(engine, state, "spell.burning-hands", point=point(2), slot=1).state
    assert state.creatures[enemy.id].hp == 40


def test_mercy_flurry_can_spend_long_rest_pool_for_harm_without_spending_extra_focus():
    state, monk, enemy, _ = setup(11, "mercy")
    monk.resources[HEALING_FLURRY] = 2
    engine = CombatEngine(fixed)
    state = use(engine, state, FLURRY, targets=[enemy.id]).state
    state = answer(engine, state, accept=False, rule=STUNNING)
    state = answer(engine, state, rule=HARM, choice="free")
    state = answer(engine, state, rule=HARM)
    assert state.creatures[enemy.id].hp == 105
    assert has(state.creatures[enemy.id], "condition.poisoned")
    assert (
        state.current.resources[FOCUS] == 10
        and state.current.resources[HEALING_FLURRY] == 1
    )


def test_monk_sheet_projects_subclass_spells_and_high_level_stats_and_restores_focus():
    from app import dnd2024 as dnd
    from app.character_loadout import fixed_spells
    from app.combat_v2.party import creature_from_sheet, settle_party
    from app.party_resources import recover

    state, actor, _, _ = setup(20, "shadow")
    pc = dict(
        id=actor.id, name="暗影武僧", hp=22, max_hp=30, ac=11, conditions=[], mode="ai"
    )
    sheet = pc["dnd"] = dnd.make_sheet(pc, "monk")
    sheet.update(level=20, subclass="warrior-of-shadow")
    assert "minor-illusion" in fixed_spells(sheet)
    unit = creature_from_sheet(pc, point(0))
    assert unit.monk_subclass == "shadow" and unit.resources[FOCUS] == 20
    assert unit.ability_scores["dex"] == min(25, sheet["abilities"]["dex"] + 4)
    assert unit.saves["wis"] == (unit.ability_scores["wis"] - 10) // 2 + 6
    unit.resources[FOCUS] = 3
    unit.resources[METABOLISM] = 0
    state.creatures[actor.id] = unit
    room = {"characters": [pc], "events": []}
    settle_party(room, state)
    recover(room, pc, "short")
    assert sheet["resources"][FOCUS] == 20
    assert not sheet["resources"][METABOLISM]
    recover(room, pc, "long")
    assert sheet["resources"][METABOLISM] == 1


def test_monk_drags_a_grappled_creature_without_spending_the_targets_movement():
    state, monk, enemy, ally = setup(3)
    ally.location = point(6)
    dice = FixedDice((20, 3))
    engine = CombatEngine(dice)
    state = use(
        engine, state, CONTROL, monk_strikes=[{"target": enemy.id, "mode": "grapple"}]
    ).state
    start = state.current.movement
    state = use(engine, state, "core.move", path=[point(0, 1)]).state
    assert state.current.movement == start - 10
    assert state.creatures[enemy.id].location == monk.location
    assert has(state.creatures[enemy.id], GRAPPLE)
    assert state.creatures[enemy.id].movement == 0
    assert not state.decision


@pytest.mark.parametrize("rank, offered", [(12, False), (13, True)])
def test_deflect_energy_extends_to_non_physical_attacks(rank, offered):
    state, monk, enemy, _ = setup(rank)
    monk.resources[FOCUS] = 0
    enemy.weapons["blade"].damage_type = "fire"
    engine = CombatEngine(fixed)
    state = advance(engine, state)
    state = use(
        engine, state, "core.attack", target_id=monk.id, weapon_id="blade"
    ).state
    if offered:
        state = answer(engine, state, rule=DEFLECT)
    assert not state.decision
    assert state.creatures[monk.id].hp == monk.hp - (0 if offered else 4)


def test_quivering_palm_can_wait_then_use_an_existing_extra_attack():
    from app.combat_v2.state import BattleState

    state, monk, enemy, _ = setup(17, "open-hand")
    monk.resources[FOCUS] = 4
    engine = CombatEngine(fixed)
    state = use(
        engine, state, "core.attack", target_id=enemy.id, weapon_id="unarmed"
    ).state
    state = answer(engine, state, accept=False, rule=STUNNING)
    state = answer(engine, state, rule=PALM)
    assert state.creatures[enemy.id].buff[-1].expires_round is None

    state.round += 15000
    state = advance(engine, advance(engine, advance(engine, state)))
    state = BattleState.model_validate_json(state.model_dump_json())
    assert has(state.creatures[enemy.id], PALM)
    state = use(
        engine, state, "core.attack", target_id=enemy.id, weapon_id="unarmed"
    ).state
    assert not state.current.actions and state.current.monk_attacks
    state = use(engine, state, PALM_RELEASE, targets=[enemy.id]).state
    assert state.creatures[enemy.id].hp == 64
    assert not has(state.creatures[enemy.id], PALM)
    assert not state.current.actions and not state.current.monk_attacks
