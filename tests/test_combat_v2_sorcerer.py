"""Sorcerer casting callbacks, persisted decisions, and subclass behavior."""

import pytest

from app.combat_v2.effects import LAUGHTER, has, flight_speed
from app.combat_v2.engine import CombatEngine
from app.combat_v2.metamagic import POINTS, INNATE
from app.combat_v2.sorcerer import (
    INNATE_ACTION,
    CREATE_SLOT,
    TO_POINTS,
    BASTION,
    BASTION_EFFECT,
    BEND,
    BALANCE,
    TRANCE,
    TIDES,
    PSIONIC,
    DRAGON,
    DRAGON_FREE,
    FLESH,
    IMPLOSION,
    WINGS,
)
from app.combat_v2.spells.level_05.dragon import BREATH
from app.combat_v2.spells.cantrips.attacks import BURST
from app.combat_v2.sorcerer_surge import HEAL as SURGE_HEAL
from app.combat_v2.spells.level_03.effects import COUNTER
from app.combat_v2.state import MetamagicChoice as Option
from test_combat_v2_actions import advance, point, scene, use
from test_combat_v2_warlock import answer, turn_to


def setup(rank, school=None, *spells):
    state, actor, target, ally = scene(*spells)
    actor.classes = {"sorcerer": rank}
    actor.sorcerer_subclass = school
    actor.sorcerer_spells = list(spells)
    actor.ability_scores["cha"] = 18
    actor.spell_modifier = 4
    actor.spell_dc = 15
    actor.spell_attack = 6
    actor.spell_slots = {str(key): 3 for key in range(1, 6)}
    actor.spell_slot_maxima = actor.spell_slots.copy()
    actor.resources = {POINTS: rank, INNATE_ACTION: 2}
    target.ac = 12
    target.hp = target.max_hp = 100
    return state, actor, target, ally


def die(sides):
    return 12 if sides == 20 else min(sides, 4)


def test_innate_careful_and_transmuted_combine_and_change_damage():
    state, actor, enemy, ally = setup(7, None, "spell.fireball")
    actor.metamagic = ["careful", "transmuted"]
    enemy.damage_resistances = ["cold"]
    engine = CombatEngine(die)
    state = use(engine, state, INNATE_ACTION).state
    assert has(state.current, INNATE)
    outcome = use(
        engine,
        state,
        "spell.fireball",
        slot=3,
        point=point(2, 1),
        metamagic=[
            Option(id="careful", targets=[actor.id, ally.id]),
            Option(id="transmuted", from_type="fire", to_type="cold"),
        ],
    )
    assert outcome.state.creatures[ally.id].hp == ally.hp
    assert outcome.state.current.hp == actor.hp
    assert outcome.state.creatures[enemy.id].hp == 84
    assert outcome.state.current.resources[POINTS] == 5
    saves = {row["target"]: row for row in outcome.events if row["kind"] == "save"}
    assert saves[enemy.id]["dc"] == 16 and saves[ally.id]["automatic"]


def test_twin_raises_effective_rank_but_pays_only_the_lower_slot():
    state, actor, enemy, ally = setup(5, None, "spell.hideous-laughter")
    actor.metamagic = ["twinned"]
    engine = CombatEngine(die)
    result = use(
        engine,
        state,
        "spell.hideous-laughter",
        slot=1,
        targets=[enemy.id, ally.id],
        metamagic=[Option(id="twinned")],
    )
    assert result.state.current.spell_slots["1"] == 2
    assert result.state.current.spell_slots["2"] == 3
    assert all(
        has(result.state.creatures[key], LAUGHTER) for key in (enemy.id, ally.id)
    )
    with pytest.raises(ValueError, match="重复"):
        use(
            engine,
            state,
            "spell.hideous-laughter",
            slot=1,
            targets=[enemy.id],
            metamagic=[Option(id="twinned"), Option(id="twinned")],
        )


def test_distant_touch_has_30_feet_and_unlearned_options_are_rejected():
    state, actor, _, ally = setup(5, None, "spell.cure-wounds")
    ally.location = point(5)
    ally.hp = 1
    actor.metamagic = ["distant"]
    engine = CombatEngine(die)
    with pytest.raises(ValueError):
        use(engine, state, "spell.cure-wounds", slot=1, targets=[ally.id])
    with pytest.raises(ValueError, match="未学习"):
        use(
            engine,
            state,
            "spell.cure-wounds",
            slot=1,
            targets=[ally.id],
            metamagic=[Option(id="subtle")],
        )
    assert (
        use(
            engine,
            state,
            "spell.cure-wounds",
            slot=1,
            targets=[ally.id],
            metamagic=[Option(id="distant")],
        )
        .state.creatures[ally.id]
        .hp
        > 1
    )


def test_extended_heightened_and_apotheosis_persist_in_saving_throws():
    state, actor, enemy, _ = setup(20, None, "spell.hideous-laughter")
    actor.metamagic = ["extended", "heightened"]
    engine = CombatEngine(die)
    state = use(engine, state, INNATE_ACTION).state
    result = use(
        engine,
        state,
        "spell.hideous-laughter",
        slot=1,
        targets=[enemy.id],
        metamagic=[Option(id="extended"), Option(id="heightened", targets=[enemy.id])],
        free_metamagic="heightened",
    )
    assert len([e for e in result.events if e.get("purpose") == "save:wis"]) == 2
    assert result.state.current.resources[POINTS] == 19
    fx = next(
        e for e in result.state.creatures[enemy.id].buff if e.definition_id == LAUGHTER
    )
    assert fx.expires_round == result.state.round + 20
    assert (
        result.state.current.extended_concentration
        == result.state.current.concentration
    )


def test_quickened_leveled_cap_applies_even_after_a_cantrip():
    state, actor, enemy, ally = setup(
        5, None, "spell.sacred-flame", "spell.cure-wounds"
    )
    actor.metamagic = ["quickened"]
    engine = CombatEngine(die)
    state = use(
        engine,
        state,
        "spell.sacred-flame",
        targets=[enemy.id],
        metamagic=[Option(id="quickened")],
    ).state
    assert state.current.actions == 1 and not state.current.bonus_actions
    with pytest.raises(ValueError, match="本回合"):
        use(engine, state, "spell.cure-wounds", slot=1, targets=[actor.id])


def test_subtle_suppresses_counter_for_a_spell_without_costly_materials():
    state, actor, enemy, _ = setup(5, None, "spell.magic-missile")
    actor.metamagic = ["subtle"]
    enemy.feature = [COUNTER]
    enemy.spell_slots["3"] = 1
    engine = CombatEngine(die)
    assert (
        use(
            engine, state, "spell.magic-missile", slot=1, targets=[enemy.id] * 3
        ).state.decision.rule_id
        == COUNTER
    )
    result = use(
        engine,
        state,
        "spell.magic-missile",
        slot=1,
        targets=[enemy.id] * 3,
        metamagic=[Option(id="subtle")],
    )
    assert not result.state.decision and result.state.creatures[enemy.id].hp < enemy.hp
    assert result.state.current.resources[POINTS] == 4


def test_seeking_and_empowered_use_the_recorded_dice_and_charge_only_when_used():
    state, actor, enemy, _ = setup(3, None, "spell.fire-bolt")
    enemy.location = point(2)
    actor.metamagic = ["seeking", "empowered"]
    values = iter([1, 14, 2, 9])
    engine = CombatEngine(lambda _: next(values))
    state = use(
        engine,
        state,
        "spell.fire-bolt",
        targets=[enemy.id],
        metamagic=[Option(id="seeking"), Option(id="empowered")],
    ).state
    assert state.current.resources[POINTS] == 3
    state = answer(engine, state, rule="metamagic.seeking")
    state = answer(engine, state, rule="metamagic.empowered", choice="0")
    assert state.current.resources[POINTS] == 1
    assert state.creatures[enemy.id].hp == 91


def test_font_preserves_created_slots_separately_from_normal_maxima():
    state, actor, _, _ = setup(6)
    engine = CombatEngine(die)
    state = use(engine, state, CREATE_SLOT, slot=2).state
    assert state.current.spell_slots["2"] == 4 and state.current.created_slots["2"] == 1
    state = use(engine, state, TO_POINTS, slot=2).state
    assert state.current.spell_slots["2"] == 3 and state.current.created_slots["2"] == 0
    assert state.current.resources[POINTS] == 5


def test_clockwork_bastion_dice_paid_and_spent_by_the_recipient():
    state, actor, enemy, ally = setup(6, "clockwork")
    enemy.weapons["blade"] = actor.weapons["rapier"].model_copy(
        update={"id": "blade", "attack_bonus": 8}
    )
    engine = CombatEngine(die)
    state = use(engine, state, BASTION, targets=[actor.id], dice_count=2).state
    state = advance(engine, state)
    state = use(
        engine, state, "core.attack", target_id=actor.id, weapon_id="blade"
    ).state
    state = answer(engine, state, rule=BASTION, choice="2")
    assert state.creatures[actor.id].hp == actor.hp and not has(
        state.creatures[actor.id], BASTION_EFFECT
    )


def test_aberrant_psionic_summon_pays_points_and_keeps_normal_slots():
    state, actor, enemy, ally = setup(7, "aberrant", "spell.summon-aberration")
    engine = CombatEngine(die)
    state = use(
        engine,
        state,
        "spell.summon-aberration",
        slot=4,
        payment=PSIONIC,
        option="mind-flayer",
        point=point(0, 1),
    ).state
    assert state.current.spell_slots["4"] == 3 and state.current.resources[POINTS] == 3
    assert any(
        c.summon_spell == "spell.summon-aberration" for c in state.creatures.values()
    )


def test_draconic_wings_and_independent_dragon_companion():
    state, actor, enemy, ally = setup(18, "draconic", DRAGON)
    actor.resources.update({WINGS: 1, DRAGON_FREE: 1})
    actor.concentration = "existing"
    engine = CombatEngine(die)
    state = use(engine, state, WINGS).state
    assert flight_speed(state.current) == 60
    state = use(
        engine,
        state,
        DRAGON,
        slot=5,
        payment=DRAGON_FREE,
        option="companion:fire",
        point=point(0, 1),
    ).state
    spirit = next(c for c in state.creatures.values() if c.summon_spell == DRAGON)
    assert (
        spirit.creature_type == "dragon"
        and spirit.summon_expires_round == state.round + 10
    )
    assert (
        state.current.spell_slots["5"] == 3
        and state.current.concentration == "existing"
    )
    state = advance(engine, state)
    state = use(engine, state, BREATH, point=point(3, 1)).state
    assert state.current.summon_attacks == 2


def test_wild_magic_tides_forces_surge_when_cast_with_slot():
    state, actor, enemy, ally = setup(3, "wild", "spell.magic-missile")
    actor.resources[TIDES] = 0
    engine = CombatEngine(lambda sides: 9 if sides == 100 else die(sides))
    outcome = use(engine, state, "spell.magic-missile", slot=1, targets=[enemy.id] * 3)
    assert has(outcome.state.current, SURGE_HEAL)
    assert outcome.state.current.resources[TIDES] == 1
    assert any(
        e["kind"] == "wild_magic_surge" and e["result"] == 9 for e in outcome.events
    )


def test_failed_surge_d20_spends_the_opportunity_and_exile_skips_one_turn():
    from app.combat_v2.sorcerer_surge import SURGE

    state, actor, enemy, _ = setup(3, "wild", "spell.magic-missile")
    actor.resources[TIDES] = 1
    engine = CombatEngine(die)
    state = use(
        engine, state, "spell.magic-missile", slot=1, targets=[enemy.id] * 3
    ).state
    assert state.decision.rule_id == SURGE
    state = answer(engine, state, rule=SURGE)
    assert f"{SURGE}:{actor.id}" in state.used_this_turn

    state, actor, enemy, _ = setup(3, "wild", "spell.magic-missile")
    actor.resources[TIDES] = 0
    engine = CombatEngine(lambda sides: 25 if sides == 100 else die(sides))
    state = use(
        engine, state, "spell.magic-missile", slot=1, targets=[enemy.id] * 3
    ).state
    assert state.current.banished
    state = advance(engine, advance(engine, advance(engine, state)))
    assert state.current.id == enemy.id and not state.creatures[actor.id].banished


def test_restore_balance_uses_reaction_and_clockwork_trance_floors_tests():
    from app.combat_v2.state import BattleState

    state, actor, enemy, _ = setup(14, "clockwork", "spell.fire-bolt")
    enemy.location = point(2)
    actor.resources.update({BALANCE: 2, TRANCE: 1})
    engine = CombatEngine(lambda sides: 1 if sides == 20 else die(sides))
    state = use(engine, state, INNATE_ACTION).state
    state = use(engine, state, "spell.fire-bolt", targets=[enemy.id]).state
    assert state.decision.rule_id == BALANCE
    state = BattleState.model_validate_json(state.model_dump_json())
    state = answer(engine, state, rule=BALANCE)
    assert state.current.resources[BALANCE] == 1 and state.current.reactions == 0
    state = turn_to(engine, advance(engine, state), actor.id)
    state = use(engine, state, TRANCE).state
    state = use(engine, state, "spell.fire-bolt", targets=[enemy.id]).state
    if state.decision:
        state = answer(engine, state, accept=False, rule=BALANCE)
    assert state.creatures[enemy.id].hp < 100


def test_sorcerous_burst_explodes_and_implosion_pulls_toward_origin():
    state, actor, enemy, _ = setup(11, None, BURST)
    enemy.location = point(2)
    values = iter([15, 8, 3, 4, 5])
    result = use(
        CombatEngine(lambda _: next(values)),
        state,
        BURST,
        option="cold",
        targets=[enemy.id],
    )
    assert result.state.creatures[enemy.id].hp == 80

    state, actor, enemy, _ = setup(18, "aberrant")
    actor.resources[IMPLOSION] = 1
    enemy.location = point(4)
    engine = CombatEngine(lambda sides: 1 if sides == 20 else die(sides))
    result = use(engine, state, IMPLOSION, point=point(7))
    assert result.state.current.location == point(7)
    assert result.state.creatures[enemy.id].location == actor.location
    assert result.state.creatures[enemy.id].hp == 88


def test_draconic_hp_and_temporary_slots_round_trip_without_refilling():
    from app import dnd2024 as dnd
    from app.combat_v2.party import creature_from_sheet, settle_party
    from app.party_resources import recover

    state, actor, _, _ = setup(6, "draconic")
    pc = dict(
        id=actor.id, name="龙族术士", hp=22, max_hp=30, ac=11, conditions=[], mode="ai"
    )
    sheet = pc["dnd"] = dnd.make_sheet(pc, "sorcerer")
    sheet.update(
        level=6,
        subclass="draconic",
        slots=dnd.slots("sorcerer", 6),
        sorcerer_created_slots={"1": 1},
        sorcerer_metamagic=["distant", "subtle"],
    )
    unit = creature_from_sheet(pc, point(0))
    assert (unit.hp, unit.max_hp) == (28, 36)
    assert unit.spell_slots["1"] == sheet["slots"]["1"]["remaining"] + 1
    assert unit.metamagic == ["distant", "subtle"]
    unit.hp = 3
    unit.resources[POINTS] = 1
    state.creatures[pc["id"]] = unit
    room = {"characters": [pc], "events": []}
    settle_party(room, state)
    unit = creature_from_sheet(pc, point(0))
    assert (unit.hp, unit.max_hp) == (3, 36) and unit.created_slots == {"1": 1}
    recover(room, pc, "short")
    assert sheet["resources"][POINTS] == 4
    recover(room, pc, "short")
    assert sheet["resources"][POINTS] == 4
    recover(room, pc, "long")
    assert "sorcerer_created_slots" not in sheet


def test_elemental_affinity_applies_to_the_shared_area_roll():
    state, actor, enemy, ally = setup(6, "draconic", "spell.fireball")
    actor.sorcerer_affinity = "fire"
    ally.hp = ally.max_hp = 100
    state = use(
        CombatEngine(die), state, "spell.fireball", slot=3, point=point(2, 1)
    ).state
    assert state.creatures[enemy.id].hp == state.creatures[ally.id].hp == 64
    assert state.current.hp == actor.hp - 18


def test_bend_luck_changes_another_creatures_attack_after_its_roll():
    state, actor, enemy, _ = setup(6, "wild")
    actor.ac = 14
    enemy.weapons["blade"] = actor.weapons["rapier"].model_copy(
        update={"id": "blade", "attack_bonus": 3}
    )
    engine = CombatEngine(die)
    state = advance(engine, state)
    state = use(
        engine, state, "core.attack", target_id=actor.id, weapon_id="blade"
    ).state
    assert state.decision.rule_id == BEND
    state = answer(engine, state, rule=BEND, choice="subtract")
    assert state.creatures[actor.id].hp == actor.hp
    assert state.creatures[actor.id].resources[POINTS] == 5


def test_revelation_in_flesh_swimming_uses_twice_speed_only_in_water():
    state, actor, enemy, _ = setup(14, "aberrant")
    enemy.location = point(11, 2)
    path = [point(x) for x in range(1, 8)]
    for cell in state.cells:
        if cell.location in path:
            cell.surface = "water"
    engine = CombatEngine(die)
    state = use(engine, state, FLESH, option="swim").state
    assert state.current.movement == actor.speed * 2
    state = use(engine, state, "core.move", path=path).state
    assert state.current.location == point(7)
    with pytest.raises(ValueError, match="movement for this mode"):
        use(engine, state, "core.move", path=[point(8)])


def test_controlled_chaos_rerolls_both_dice_before_offering_the_choice():
    from app.combat_v2.sorcerer_surge import SURGE
    from test_combat_v2 import FixedDice

    state, actor, enemy, _ = setup(14, "wild", "spell.magic-missile")
    actor.resources[TIDES] = 0
    dice = FixedDice((4, 2), (100, 5), (100, 17), (100, 9), (100, 8), (100, 53))
    engine = CombatEngine(dice)
    result = use(engine, state, "spell.magic-missile", slot=1, targets=[enemy.id] * 3)
    assert result.state.decision.target_ids == ["9", "53"]
    state = answer(engine, result.state, rule=SURGE + ".choose-roll", choice="53")
    assert state.current.actions == 1
    assert not dice.rolls


def test_tamed_surge_omits_reroll_rows_and_recovery_six_is_rerolled():
    from app.combat_v2.sorcerer import TAMED
    from test_combat_v2 import FixedDice

    state, actor, enemy, _ = setup(18, "wild", "spell.magic-missile")
    actor.resources[TAMED] = 1
    state = use(
        CombatEngine(die), state, "spell.magic-missile", slot=1, targets=[enemy.id] * 3
    ).state
    assert state.decision.rule_id == TAMED
    assert {"5", "17", "97"}.isdisjoint(state.decision.target_ids)
    assert {"61", "65"} <= set(state.decision.target_ids)

    state, actor, enemy, _ = setup(3, "wild", "spell.magic-missile")
    actor.resources.update({TIDES: 0, POINTS: 0})
    dice = FixedDice((4, 1), (100, 97), (6, 6), (6, 5))
    outcome = use(
        CombatEngine(dice), state, "spell.magic-missile", slot=1, targets=[enemy.id] * 3
    )
    assert outcome.state.current.resources[POINTS] == 3
    assert not dice.rolls


def test_wild_surge_ignition_deals_initial_damage_and_burns_once_per_round():
    from app.combat_v2.sorcerer_surge import IGNITION
    from app.combat_v2.state import BattleObject, BattleState

    state, actor, enemy, ally = setup(3, "wild", "spell.magic-missile")
    actor.resources[TIDES] = 0
    ally.location = point(9, 2)
    for key, location, hp, carrier in [
        ("nearby", point(0, 1), 7, None),
        ("later", point(3, 1), 12, None),
        ("carried", point(0, 1), 10, ally.id),
        ("without_hp", point(0, 1), None, None),
    ]:
        state.objects[key] = BattleObject(
            id=key, name=key, location=location, hp=hp, max_hp=hp, carried_by=carrier
        )
    engine = CombatEngine(lambda sides: 61 if sides == 100 else die(sides))
    result = use(engine, state, "spell.magic-missile", slot=1, targets=[enemy.id] * 3)
    state = result.state
    assert state.current.buff[-1].expires_round == state.round + 10
    assert has(state.current, IGNITION)
    assert state.objects["nearby"].hp == 3 and state.objects["nearby"].burning
    assert state.objects["later"].hp == 12 and not state.objects["later"].burning
    assert state.objects["carried"].hp == 10 and not state.objects["carried"].burning
    assert not state.objects["without_hp"].burning
    assert state.creatures[ally.id].hp == ally.hp

    state = use(
        engine, state, "core.move", path=[point(0, 1), point(1, 1), point(2, 1)]
    ).state
    assert state.objects["later"].hp == 8 and state.objects["later"].burning
    state = BattleState.model_validate_json(state.model_dump_json())
    state = advance(engine, advance(engine, state))
    assert state.objects["nearby"].hp == 3 and state.objects["later"].hp == 8
    state = advance(engine, state)
    assert state.objects["nearby"].condition == "destroyed"
    assert not state.objects["nearby"].burning and state.objects["later"].hp == 4


def test_wild_surge_revival_consumes_once_on_damage_that_would_reduce_hp_to_zero():
    from app.combat_v2.sorcerer_surge import REVIVAL
    from app.combat_v2.state import BattleState

    state, actor, enemy, _ = setup(3, "wild", "spell.magic-missile")
    actor.resources[TIDES] = 0
    actor.hp = 8
    enemy.weapons["blade"] = actor.weapons["rapier"].model_copy(
        update={"id": "blade", "attack_bonus": 9, "damage_bonus": 100}
    )
    engine = CombatEngine(lambda sides: 65 if sides == 100 else die(sides))
    state = use(
        engine, state, "spell.magic-missile", slot=1, targets=[enemy.id] * 3
    ).state
    assert has(state.current, REVIVAL)
    state = BattleState.model_validate_json(state.model_dump_json())
    state = advance(engine, state)
    result = use(engine, state, "core.attack", target_id=actor.id, weapon_id="blade")
    revived = result.state.creatures[actor.id]
    assert revived.hp == revived.max_hp
    assert not revived.dead and not has(revived, REVIVAL)
    assert any(
        row["kind"] == "heal" and row.get("rule_id") == REVIVAL for row in result.events
    )

    state = turn_to(engine, advance(engine, result.state), enemy.id)
    result = use(engine, state, "core.attack", target_id=actor.id, weapon_id="blade")
    assert (
        result.state.creatures[actor.id].dead
        and not result.state.creatures[actor.id].hp
    )
