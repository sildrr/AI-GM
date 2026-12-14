"""Acceptance scenarios for the Druid and its 2024 combat features."""

import pytest

from app.combat_v2.actions import ATTACK, MOVE, SEARCH
from app.combat_v2.druid import (
    ARCHDRUID_SLOT,
    COMPANION,
    LAND_AID,
    MOON_RESTORE,
    MOON_STEP,
    OMEN,
    RESURGENCE,
    RESURGENCE_SLOT,
    SEA_END,
    SEA_STRIKE,
    SEA_WRATH,
    STAR_ARCHER,
    STAR_FORM,
    STAR_SWITCH,
)
from app.combat_v2.druid_traits import (
    GUIDED,
    NATURAL_RECOVERY,
    SANCTUARY,
    STAR_MAP,
    WILD_SHAPE,
    immune_to,
)
from app.combat_v2.effects import GREASE, flight_speed, has
from app.combat_v2.engine import Answer, CombatEngine
from app.combat_v2.geometry import brightness
from app.combat_v2.spells.level_03.effects import COUNTER
from app.combat_v2.state import ActionFrame, BattleState, Effect, Hidden, Zone
from test_combat_v2 import FixedDice
from test_combat_v2_actions import advance, point, scene, use


def druid(rank, circle=None, *spells):
    state, actor, enemy, ally = scene(*spells)
    actor.classes = {"druid": rank}
    actor.druid_circle = circle
    actor.ability_scores["wis"] = 16
    actor.resources[WILD_SHAPE] = 2
    return state, actor, enemy, ally


def choose(engine, state, *, accept=True, target=None, controller=None):
    window = state.decision
    return engine.answer(
        state,
        controller or window.controller,
        Answer(
            window_id=window.id,
            accept=accept,
            target_id=target,
            revision=state.revision,
        ),
    )


def actor_turn(engine, state):
    for _ in state.order:
        state = advance(engine, state)
    return state


@pytest.mark.parametrize("slot", [0, 2])
def test_wild_companion_spends_chosen_payment_and_summons_fey(slot):
    state, actor, _, _ = druid(2)
    dice = FixedDice((20, 7))
    engine = CombatEngine(dice)
    result = use(engine, state, COMPANION, point=point(0, 1), slot=slot).state
    (fey,) = [unit for unit in result.creatures.values() if unit.familiar]
    assert fey.creature_type == "fey" and fey.initiative == 8
    assert fey.summoner == actor.id and result.current.id == actor.id
    assert fey.expires_on_summoner_long_rest
    assert result.current.actions == 0
    assert result.current.resources[WILD_SHAPE] == (2 if slot else 1)
    assert result.current.spell_slots["2"] == (1 if slot else 2)
    assert not dice.rolls


def test_wild_companion_can_be_countered_after_committing_its_cost():
    state, actor, enemy, _ = druid(2)
    enemy.feature = [COUNTER]
    enemy.spell_slots["3"] = 1
    dice = FixedDice((20, 1))
    engine = CombatEngine(dice)
    pending = use(engine, state, COMPANION, point=point(0, 1)).state
    result = choose(engine, pending).state
    assert len(result.creatures) == 3
    assert result.current.resources[WILD_SHAPE] == 1
    assert result.creatures[enemy.id].spell_slots["3"] == 0


def test_resurgence_and_archdruid_use_distinct_counters():
    state, actor, _, _ = druid(20)
    actor.resources[WILD_SHAPE] = 0
    dice = FixedDice((20, 20), (20, 10), (20, 5))
    engine = CombatEngine(dice)
    result = engine.roll_initiative(state, state.revision).state
    assert result.current.resources[WILD_SHAPE] == 1
    result = use(engine, result, ARCHDRUID_SLOT, slot=2).state
    assert result.current.spell_slots["2"] == 3
    result = use(engine, result, RESURGENCE, slot=3).state
    result = use(engine, result, RESURGENCE_SLOT).state
    assert result.current.spell_slots["1"] == 4
    assert result.current.actions == result.current.bonus_actions == 1
    for action in (RESURGENCE, RESURGENCE_SLOT, ARCHDRUID_SLOT):
        assert action not in engine.valid_act(result, actor.id)


def test_primal_strike_uses_typed_damage_once_on_own_turn():
    state, actor, enemy, _ = druid(15)
    actor.druid_fury = "primal"
    actor.actions = 2
    enemy.damage_resistances = ["cold"]
    dice = FixedDice((20, 16), (8, 2), (8, 3), (8, 4), (20, 16), (8, 2))
    engine = CombatEngine(dice)
    attack = dict(target_id=enemy.id, weapon_id="rapier", primal_type="cold")
    hit = use(engine, state, ATTACK, **attack)
    damage = next(event for event in hit.events if event["kind"] == "damage")
    assert damage["parts"] == {"piercing": 5, "cold": 3}
    result = use(engine, hit.state, ATTACK, **attack).state
    assert result.creatures[enemy.id].hp == 7
    assert not dice.rolls


def test_potent_spellcasting_extends_druid_thorn_whip_and_adds_wisdom():
    state, actor, enemy, _ = druid(15)
    actor.druid_fury = "potent"
    actor.druid_spells = ["spell.thorn-whip"]
    enemy.location = point(9)
    dice = FixedDice((20, 17), (6, 1), (6, 2), (6, 3))
    result = use(CombatEngine(dice), state, "spell.thorn-whip", targets=[enemy.id])
    assert result.state.creatures[enemy.id].hp == 11
    assert not dice.rolls


def test_land_aid_uses_shared_damage_roll_but_independent_healing():
    state, actor, enemy, ally = druid(14, "land")
    ally.hp = 4
    dice = FixedDice(
        (6, 2),
        (6, 3),
        (6, 2),
        (6, 3),
        (20, 20),
        (6, 1),
        (6, 1),
        (6, 1),
        (6, 1),
    )
    engine = CombatEngine(dice)
    with pytest.raises(ValueError):
        use(engine, state, LAND_AID, point=point(10), targets=[enemy.id])
    hit = use(
        engine,
        state,
        LAND_AID,
        point=point(1),
        targets=[enemy.id],
        secondary_target_id=ally.id,
    )
    assert hit.state.creatures[enemy.id].hp == 15
    assert hit.state.creatures[ally.id].hp == 8
    assert hit.state.current.resources[WILD_SHAPE] == 1


def test_land_spells_and_natural_recovery_respect_terrain_base_rank_and_rest_count():
    state, actor, _, _ = druid(6, "land")
    actor.druid_land = "arid"
    actor.spell_slots = {}
    dice = FixedDice((6, 1), (6, 1), (6, 1), (20, 10))
    engine = CombatEngine(dice)
    assert "spell.burning-hands" in engine.valid_act(state, actor.id)
    assert "spell.lightning-bolt" not in engine.valid_act(state, actor.id)
    spell = dict(point=point(1), payment=NATURAL_RECOVERY)
    with pytest.raises(ValueError):
        use(engine, state, "spell.burning-hands", slot=2, **spell)
    result = use(engine, state, "spell.burning-hands", slot=1, **spell).state
    assert result.current.resources[NATURAL_RECOVERY] == 0
    assert not result.current.spell_slots
    assert "spell.burning-hands" not in engine.valid_act(
        actor_turn(engine, result), actor.id
    )


def test_sanctuary_applies_cover_and_shared_resistance_then_can_move():
    state, actor, enemy, ally = druid(14, "land")
    actor.druid_land = "arid"
    engine = CombatEngine(FixedDice((20, 11)))
    result = use(engine, state, SANCTUARY, point=ally.location).state
    ctx = engine.context(result)
    frame = ActionFrame(id="incoming", actor_id=enemy.id)
    defended = result.creatures[ally.id]
    assert ctx.armor_class(defended) == ally.ac + 2
    assert ctx.armor_class(result.creatures[enemy.id]) == enemy.ac
    assert immune_to(result.current, "poisoned") and not immune_to(defended, "poisoned")
    from app.combat_v2.effects import save

    assert save(ctx, frame, defended, "dex", 13)
    ctx.damage(frame, defended, 9, damage_type="fire")
    assert defended.hp == ally.hp - 4
    result = use(
        engine, result, "druid.land.nature_sanctuary.move", point=point(7)
    ).state
    assert (
        result.zones[0].center == point(7)
        and result.zones[0].effect.expires_round == 11
    )
    assert engine.context(result).armor_class(result.creatures[ally.id]) == ally.ac


def test_moon_forms_grant_ac_temp_hp_and_only_prepared_circle_spells_before_18():
    state, actor, _, _ = druid(6, "moon", "spell.thorn-whip")
    result = use(CombatEngine(FixedDice()), state, WILD_SHAPE).state
    assert result.current.ac == 16 and result.current.temp_hp == 18
    engine = CombatEngine(FixedDice((20, 10)))
    from app.combat_v2.effects import save

    assert save(
        engine.context(result),
        ActionFrame(id="save", actor_id=actor.id),
        result.current,
        "con",
        14,
    )
    possible = engine.valid_act(result, actor.id)
    assert "spell.cure-wounds" in possible and "spell.thorn-whip" not in possible
    result.current.classes["druid"] = 18
    assert "spell.thorn-whip" in engine.valid_act(result, actor.id)


def test_lunar_step_can_take_ally_uses_no_movement_and_arms_one_attack():
    state, actor, enemy, ally = druid(14, "moon")
    actor.resources[MOON_STEP] = 1
    enemy.location = point(5)
    ally.location = point(0, 1)
    dice = FixedDice((20, 2), (20, 17), (8, 3))
    engine = CombatEngine(dice)
    result = use(
        engine,
        state,
        MOON_STEP,
        point=point(4),
        targets=[ally.id],
        companion_point=point(4, 1),
    ).state
    assert result.current.location == point(4)
    assert result.creatures[ally.id].location == point(4, 1)
    assert result.current.movement == 30 and result.current.resources[MOON_STEP] == 0
    result = use(engine, result, ATTACK, target_id=enemy.id, weapon_id="rapier").state
    assert result.creatures[enemy.id].hp == 14
    result = use(engine, result, MOON_RESTORE, slot=2).state
    assert result.current.resources[MOON_STEP] == 1
    assert not dice.rolls


def test_lunar_form_can_make_the_wolf_bite_radiant_and_add_lunar_damage():
    state, actor, enemy, ally = druid(14, "moon")
    ally.location = point(8)
    enemy.hp = enemy.max_hp = 40
    enemy.damage_resistances = ["piercing"]
    dice = FixedDice((20, 17), (6, 3), (10, 5), (10, 4))
    engine = CombatEngine(dice)
    result = use(engine, state, WILD_SHAPE).state
    result = use(
        engine, result, ATTACK, target_id=enemy.id, weapon_id="bite", option="radiant"
    )
    damage = next(event for event in result.events if event["kind"] == "damage")
    assert damage["parts"] == {"radiant": 14}


def test_sea_aura_push_then_ally_can_use_casters_dc_and_loses_granted_flight():
    state, actor, enemy, ally = druid(14, "sea")
    actor.spell_dc = 17
    ally.location = point(2, 1)
    ally.spell_dc = 5
    dice = FixedDice((20, 15), (6, 2), (6, 3), (6, 4))
    engine = CombatEngine(dice)
    result = use(
        engine,
        state,
        SEA_WRATH,
        option="both",
        secondary_target_id=ally.id,
        targets=[enemy.id],
        point=point(2),
    ).state
    assert result.creatures[enemy.id].location == point(2)
    assert result.creatures[enemy.id].hp == 11
    assert result.current.resources[WILD_SHAPE] == 0
    ally = result.creatures[ally.id]
    ctx = engine.context(result)
    ctx.damage(
        ActionFrame(id="damage", actor_id=enemy.id), ally, 5, damage_type="thunder"
    )
    assert ally.hp == 13 and flight_speed(ally) == 30
    result = advance(engine, advance(engine, result))
    assert SEA_STRIKE in engine.valid_act(result, ally.id)
    result = use(engine, result, SEA_END).state
    assert (
        flight_speed(result.current) == 0
        and flight_speed(result.creatures[actor.id]) == 30
    )


def test_aquatic_affinity_removes_the_extra_swimming_cost():
    state, _, _, _ = druid(6, "sea")
    next(cell for cell in state.cells if cell.location == point(0, 1)).surface = "water"
    engine = CombatEngine(FixedDice())
    result = use(engine, state, MOVE, path=[point(0, 1)]).state
    assert result.current.movement_spent == 5


def test_star_map_casts_guiding_bolt_without_slot_and_marks_only_one_attack():
    state, actor, enemy, _ = druid(3, "stars")
    actor.star_map_held = True
    actor.resources[STAR_MAP] = 1
    dice = FixedDice(
        (20, 17), (20, 14), (6, 1), (6, 1), (6, 1), (6, 1), (20, 1), (20, 14), (8, 2)
    )
    engine = CombatEngine(dice)
    result = use(
        engine,
        state,
        "spell.guiding-bolt",
        slot=1,
        payment=STAR_MAP,
        targets=[enemy.id],
    ).state
    assert (
        result.current.spell_slots["1"] == 3 and not result.current.resources[STAR_MAP]
    )
    assert has(result.creatures[enemy.id], GUIDED)
    result = use(
        engine,
        actor_turn(engine, result),
        ATTACK,
        target_id=enemy.id,
        weapon_id="rapier",
    ).state
    assert not has(result.creatures[enemy.id], GUIDED)
    assert result.creatures[enemy.id].hp == 11


def test_starry_archer_lights_board_then_can_switch_to_chalice_and_heal():
    state, actor, enemy, ally = druid(10, "stars", "spell.healing-word")
    for cell in state.cells:
        cell.brightness = "dark"
    actor.darkvision = 30
    enemy.darkvision = 30
    ally.hp = 3
    dice = FixedDice((20, 18), (20, 15), (8, 2), (8, 3), (4, 1), (4, 1), (8, 1), (8, 2))
    engine = CombatEngine(dice)
    result = use(engine, state, STAR_FORM, option="archer", targets=[enemy.id]).state
    assert (
        brightness(result, point(1)) == "bright"
        and brightness(result, point(3)) == "dim"
    )
    assert result.creatures[enemy.id].hp == 12
    result = actor_turn(engine, result)
    assert result.decision.rule_id == STAR_SWITCH
    result = choose(engine, result, target="chalice").state
    assert STAR_ARCHER not in engine.valid_act(result, actor.id)
    result = use(
        engine,
        result,
        "spell.healing-word",
        targets=[ally.id],
        secondary_target_id=ally.id,
        slot=1,
    ).state
    assert result.creatures[ally.id].hp == 14


def test_dragon_has_flight_resistance_and_floor_for_concentration_only():
    state, actor, enemy, _ = druid(14, "stars", "spell.bless")
    actor.concentration = "active"
    dice = FixedDice((20, 2), (20, 2))
    engine = CombatEngine(dice)
    result = use(engine, state, STAR_FORM, option="dragon").state
    assert flight_speed(result.current) == 20
    ctx = engine.context(result)
    frame = ActionFrame(id="incoming", actor_id=enemy.id)
    ctx.damage(frame, result.current, 15, damage_type="slashing")
    assert result.current.hp == 23 and result.current.concentration == "active"
    from app.combat_v2.effects import save

    assert not save(ctx, frame, result.current, "con", 10)


def test_omen_can_pause_a_save_after_dice_and_resume_from_serialized_state():
    state, actor, enemy, _ = druid(6, "land")
    omen = state.creatures["ally"]
    omen.classes = {"druid": 6}
    omen.druid_circle = "stars"
    omen.star_omen = "woe"
    omen.resources[OMEN] = 1
    dice = FixedDice((6, 6), (6, 4), (6, 3), (20, 15))
    engine = CombatEngine(dice)
    paused = use(engine, state, LAND_AID, point=point(1), targets=[enemy.id]).state
    assert paused.decision.rule_id == OMEN and paused.decision.purpose == "save:con"
    assert paused.current.actions == 1 and paused.creatures[enemy.id].hp == 20
    assert dice.rolls == [(6, 3), (20, 15)]
    restored = BattleState.model_validate_json(paused.model_dump_json())
    with pytest.raises(PermissionError):
        choose(engine, restored, controller=actor.controller)
    outcome = choose(engine, restored)
    assert outcome.state.creatures[enemy.id].hp == 10
    assert outcome.state.creatures[omen.id].reactions == 0
    assert (
        sum(event.get("purpose") == "lands_aid_damage" for event in outcome.events) == 2
    )
    assert not dice.rolls


def test_omen_after_existing_counterspell_window_restores_parent_then_saves():
    state, actor, enemy, ally = druid(6, "stars", "spell.bless")
    actor.star_omen, actor.resources[OMEN] = "weal", 1
    enemy.feature = [COUNTER]
    enemy.spell_slots["3"] = 1
    dice = FixedDice((6, 4), (20, 11))
    engine = CombatEngine(dice)
    pending = use(engine, state, "spell.bless", targets=[ally.id], slot=1).state
    assert pending.decision.rule_id == COUNTER
    pending = choose(engine, pending).state
    assert (
        pending.decision.rule_id == OMEN and pending.pending.window.rule_id == COUNTER
    )
    result = choose(
        engine, BattleState.model_validate_json(pending.model_dump_json())
    ).state
    assert not result.decision and result.current.concentration
    assert result.creatures[enemy.id].reactions == 0
    assert not dice.rolls


def test_omen_on_turn_transition_waits_for_answer_without_advancing_twice():
    state, actor, _, ally = druid(6, "stars")
    actor.star_omen, actor.resources[OMEN] = "weal", 1
    state.zones = [
        Zone(
            effect=Effect(
                instance_id="grease", source_id=ally.id, definition_id=GREASE, dc=13
            ),
            cells=[actor.location],
            center=actor.location,
        )
    ]
    dice = FixedDice((20, 4))
    engine = CombatEngine(dice)
    pending = advance(engine, state)
    assert pending.current.id == actor.id and pending.decision.rule_id == OMEN
    result = choose(engine, pending, accept=False).state
    assert result.turn_index == 1 and result.creatures[actor.id].prone
    assert result.creatures[actor.id].reactions == 1


def test_oceanic_gift_can_apply_both_opening_strikes_with_independent_targets():
    state, actor, enemy, ally = druid(14, "sea")
    ally.location = point(4)
    second = enemy.model_copy(deep=True, update={"id": "second", "location": point(5)})
    state.creatures[second.id] = second
    state.order.append(second.id)
    dice = FixedDice((20, 1), (6, 1), (6, 1), (6, 1), (20, 1), (6, 2), (6, 2), (6, 2))
    result = use(
        CombatEngine(dice),
        state,
        SEA_WRATH,
        option="both",
        secondary_target_id=ally.id,
        targets=[enemy.id, second.id],
    ).state
    assert result.creatures[enemy.id].hp == 17
    assert result.creatures[second.id].hp == 14
    assert result.current.resources[WILD_SHAPE] == 0
    assert not dice.rolls


def test_ward_prevents_condition_but_keeps_damage_and_condition_separate():
    from app.combat_v2.effects import POISONED, buff

    state, actor, _, enemy = druid(10, "land")
    actor.druid_land = "polar"
    ctx = CombatEngine(FixedDice()).context(state)
    frame = ActionFrame(id="poison", actor_id=enemy.id)
    buff(ctx, frame, actor, POISONED)
    assert not has(actor, POISONED)
    assert ctx.events[-1]["kind"] == "condition_immune"
    ctx.damage(frame, actor, 5, damage_type="poison")
    ctx.damage(frame, actor, 5, damage_type="cold")
    assert actor.hp == 23


def test_dragon_uses_wisdom_check_floor_when_searching_for_hidden_enemy():
    state, actor, enemy, _ = druid(6, "stars")
    enemy.hidden = Hidden(dc=13, from_ids=[actor.id])
    for cell in state.cells:
        cell.brightness = "dark"
    from app.combat_v2.geometry import visible

    enemy.location = point(5)
    dice = FixedDice((20, 2))
    engine = CombatEngine(dice)
    result = use(engine, state, STAR_FORM, option="dragon").state
    assert not visible(result, result.current, enemy.location)
    outcome = use(engine, result, SEARCH, target_id=enemy.id)
    check = next(event for event in outcome.events if event["kind"] == "check")
    assert check["total"] == 13 and check["success"]


def test_omen_precedes_attack_d20_and_keeps_natural_one_a_miss():
    state, actor, enemy, _ = druid(6, "stars")
    actor.star_omen, actor.resources[OMEN] = "weal", 1
    actor.weapons["rapier"].attack_bonus = 20
    dice = FixedDice((6, 3), (20, 1))
    engine = CombatEngine(dice)
    pending = use(engine, state, ATTACK, target_id=enemy.id, weapon_id="rapier").state
    assert pending.decision.purpose == "attack" and pending.current.actions == 1
    assert dice.rolls == [(6, 3), (20, 1)]
    outcome = choose(engine, pending)
    assert outcome.state.creatures[enemy.id].hp == 20
    assert not dice.rolls


def test_same_command_can_pause_twice_and_keeps_prior_dice_and_answers():
    state, actor, enemy, ally = druid(6, "stars")
    for unit in (actor, ally):
        unit.classes = {"druid": 6}
        unit.druid_circle = "stars"
        unit.star_omen, unit.resources[OMEN] = "weal", 1
    dice = FixedDice((6, 2), (20, 9), (8, 2))
    engine = CombatEngine(dice)
    result = use(engine, state, ATTACK, target_id=enemy.id, weapon_id="rapier").state
    assert result.decision.owner_id == actor.id
    result = choose(engine, result, accept=True).state
    assert result.decision.owner_id == ally.id and result.revision == 2
    with pytest.raises(ValueError):
        engine.answer(
            result,
            ally.controller,
            Answer(window_id=result.decision.id, accept=False, revision=1),
        )
    restored = BattleState.model_validate_json(result.model_dump_json())
    outcome = choose(engine, restored, accept=False)
    assert outcome.state.revision == 3 and outcome.state.creatures[enemy.id].hp == 15
    assert (
        outcome.state.current.reactions == 0
        and outcome.state.creatures[ally.id].reactions == 1
    )
    assert not dice.rolls


def test_granted_sea_aura_uses_druid_spell_dc_on_ally_turn():
    state, actor, enemy, ally = druid(14, "sea")
    actor.spell_dc = 19
    ally.spell_dc = 5
    dice = FixedDice((20, 12), (6, 2), (6, 2), (6, 2))
    engine = CombatEngine(dice)
    granted = use(engine, state, SEA_WRATH, option="ally", secondary_target_id=ally.id)
    assert not flight_speed(granted.state.current)
    result = advance(engine, advance(engine, granted.state))
    hit = use(engine, result, SEA_STRIKE, targets=[enemy.id])
    assert hit.state.creatures[enemy.id].hp == 14
    assert flight_speed(hit.state.current) == 30 and not dice.rolls


def test_sea_push_passes_a_downed_unit_without_an_opportunity_attack():
    state, actor, enemy, ally = druid(6, "sea")
    ally.location, ally.hp = point(2), 0
    engine = CombatEngine(FixedDice((20, 2), (6, 1), (6, 1), (6, 1)))
    outcome = use(engine, state, SEA_WRATH, targets=[enemy.id], point=point(3))
    assert outcome.state.creatures[enemy.id].location == point(3)
    assert outcome.state.decision is None
    assert [
        event["location"]["x"]
        for event in outcome.events
        if event["kind"] == "forced_move"
    ] == [2, 3]
