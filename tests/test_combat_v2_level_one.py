"""Focused coverage for the twenty-two newly implemented first-level spells."""

import pytest

from app.combat_v2.effects import POISONED, disabled, has, speed
from app.combat_v2.engine import CombatEngine
from app.combat_v2.geometry import sees_creature
from app.combat_v2.spells.level_01.areas import (
    ASLEEP,
    DROWSY,
    ENTANGLE,
    ENTANGLED,
    ESCAPE,
    FOG,
    HADAR,
    SLEEP,
    THUNDERWAVE,
    VINES,
    WAKE,
    WATER,
)
from app.combat_v2.spells.level_01.attacks import (
    AFRAID,
    BURNING,
    ICE,
    LINK,
    ORB,
    REBUKE,
    SEARING,
    SICKNESS,
    THUNDEROUS,
    WITCH,
    WRATHFUL,
    ZAP,
)
from app.combat_v2.spells.level_01.effects import (
    AGATHYS,
    BANE,
    BANED,
    FAVOR,
    FROST_ARMOR,
    HEROIC,
    HEROISM,
    LONGSTRIDER,
    NO_REACTIONS,
    RETREAT,
    RETREAT_DASH,
    SANCTUARY,
    WARD,
    WHISPERS,
)
from app.combat_v2.state import BattleObject, BattleState, HexCell, Weapon
from test_combat_v2 import FixedDice
from test_combat_v2_actions import advance, point, scene, use
from test_combat_v2_warlock import answer


def setup(*spells, large=False):
    state, caster, enemy, ally = scene(*spells)
    caster.classes = {"wizard": 4}
    caster.spell_dc = 15
    caster.spell_modifier = 3
    caster.spell_attack = 6
    caster.ac = 13
    for unit in (caster, enemy, ally):
        unit.weapons = {
            "sword": Weapon(
                id="sword",
                attack_bonus=5,
                damage_sides=8,
                damage_bonus=3,
                damage_type="slashing",
            )
        }
        unit.hp = unit.max_hp = 100
        unit.saves = {key: -8 for key in ("str", "dex", "con", "wis", "cha")}
    enemy.ac = ally.ac = 13
    enemy.spell_slots = {"1": 2}
    enemy.spell_dc = 13
    if large:
        state.cells = [
            HexCell(location=point(x, y)) for x in range(30) for y in range(8)
        ]
    return state, caster, enemy, ally


def roll(sides):
    return 12 if sides == 20 else min(sides, 4)


def attack(engine, state, target):
    return use(engine, state, "core.attack", target_id=target, weapon_id="sword")


def round_trip(engine, state):
    return advance(engine, advance(engine, advance(engine, state)))


def test_agathys_retaliates_on_hit_that_depletes_temporary_hp():
    state, caster, enemy, _ = setup(AGATHYS)
    engine = CombatEngine(roll)
    state = use(engine, state, AGATHYS, slot=1).state
    assert state.current.temp_hp == 5
    state = advance(engine, state)
    result = attack(engine, state, caster.id)
    assert result.state.creatures[enemy.id].hp == 95
    assert result.state.creatures[caster.id].hp == 98
    assert not has(result.state.creatures[caster.id], FROST_ARMOR)


def test_sanctuary_forces_retarget_and_ends_on_attack():
    state, caster, enemy, ally = setup(SANCTUARY)
    ally.location = point(0, 1)
    engine = CombatEngine(roll)
    state = use(engine, state, SANCTUARY, slot=1, targets=[caster.id]).state
    state = advance(engine, state)
    state = attack(engine, state, caster.id).state
    state = answer(engine, state, rule=SANCTUARY, choice=ally.id)
    assert state.creatures[caster.id].hp == 100 and state.creatures[ally.id].hp == 93
    state = advance(engine, advance(engine, state))
    state = attack(engine, state, enemy.id).state
    assert not has(state.current, WARD)


def test_sanctuary_stops_direct_damage_spell_but_not_area_damage():
    state, caster, enemy, ally = setup(SANCTUARY)
    enemy.feature = ["spell.magic-missile", "spell.burning-hands"]
    engine = CombatEngine(roll)
    state = use(engine, state, SANCTUARY, slot=1, targets=[caster.id]).state
    state = advance(engine, state)
    state = use(
        engine, state, "spell.magic-missile", slot=1, targets=[caster.id] * 3
    ).state
    state = answer(engine, state, rule=SANCTUARY, accept=False)
    assert state.creatures[caster.id].hp == 100 and state.current.spell_slots["1"] == 1
    state = round_trip(engine, state)
    state = use(
        engine, state, "spell.burning-hands", slot=1, point=caster.location
    ).state
    assert state.creatures[caster.id].hp == 88 and has(state.creatures[caster.id], WARD)


def test_longstrider_affects_two_touch_targets_with_second_level_slot():
    state, caster, _, ally = setup(LONGSTRIDER)
    ally.location = point(0, 1)
    state = use(
        CombatEngine(roll), state, LONGSTRIDER, slot=2, targets=[caster.id, ally.id]
    ).state
    assert speed(state.current) == speed(state.creatures[ally.id]) == 40
    assert not state.current.concentration


def test_expeditious_retreat_dashes_immediately_and_again_next_turn():
    state, caster, _, _ = setup(RETREAT)
    engine = CombatEngine(roll)
    state = use(engine, state, RETREAT, slot=1).state
    assert state.current.movement == 60 and state.current.actions == 1
    state = round_trip(engine, state)
    state = use(engine, state, RETREAT_DASH).state
    assert state.current.movement == 60 and state.current.spell_slots["1"] == 2


def test_divine_favor_adds_radiant_damage_without_spending_concentration():
    state, caster, enemy, _ = setup(FAVOR)
    engine = CombatEngine(roll)
    state = use(engine, state, FAVOR, slot=1).state
    result = attack(engine, state, enemy.id)
    assert result.state.creatures[enemy.id].hp == 89
    assert any(e.get("parts", {}).get("radiant") == 4 for e in result.events)
    assert not result.state.current.concentration


def test_heroism_grants_start_of_turn_temp_hp_and_ends_with_concentration():
    from app.combat_v2.paladin import immune

    state, caster, _, ally = setup(HEROISM, FOG)
    ally.location = point(0, 1)
    engine = CombatEngine(roll)
    state = use(engine, state, HEROISM, slot=1, targets=[ally.id]).state
    assert immune(state, state.creatures[ally.id], "frightened")
    assert state.creatures[ally.id].temp_hp == 0
    state = advance(engine, advance(engine, state))
    assert state.current.temp_hp == 3
    state = advance(engine, state)
    state = use(engine, state, FOG, slot=1, point=point(5)).state
    assert state.creatures[ally.id].temp_hp == 0 and not has(
        state.creatures[ally.id], HEROIC
    )


def test_bane_penalizes_attack_and_save():
    from app.combat_v2.effects import save
    from app.combat_v2.state import ActionFrame

    state, caster, enemy, _ = setup(BANE)
    caster.ac = 15
    engine = CombatEngine(roll)
    state = use(engine, state, BANE, slot=1, targets=[enemy.id]).state
    assert has(state.creatures[enemy.id], BANED)
    state = advance(engine, state)
    result = attack(engine, state, caster.id)
    assert any(e["kind"] == "final_miss" and e["total"] == 13 for e in result.events)
    context = engine.context(result.state)
    unit = context.state.creatures[enemy.id]
    unit.saves["con"] = 0
    assert not save(
        context, ActionFrame(id="test", actor_id=caster.id), unit, "con", 10
    )


def test_dissonant_whispers_spends_reaction_to_retreat():
    state, caster, enemy, _ = setup(WHISPERS)
    engine = CombatEngine(roll)
    state = use(engine, state, WHISPERS, slot=1, targets=[enemy.id]).state
    if state.decision:
        state = answer(engine, state, rule="core.opportunity_attack", accept=False)
    assert state.creatures[enemy.id].hp == 88
    assert (
        state.creatures[enemy.id].reactions == 0
        and state.creatures[enemy.id].location.x > 1
    )


def test_arms_of_hadar_blocks_reactions_until_targets_turn():
    state, caster, enemy, _ = setup(HADAR)
    engine = CombatEngine(roll)
    state = use(engine, state, HADAR, slot=1).state
    assert state.current.hp == 100 and state.creatures[enemy.id].hp == 92
    assert (
        has(state.creatures[enemy.id], NO_REACTIONS)
        and not state.creatures[enemy.id].reactions
    )
    state = advance(engine, state)
    assert not has(state.current, NO_REACTIONS) and state.current.reactions == 1


def test_entangle_is_difficult_terrain_after_restrained_target_escapes():
    state, caster, enemy, ally = setup(ENTANGLE)
    enemy.skills = {"athletics": 4}
    engine = CombatEngine(roll)
    state = use(engine, state, ENTANGLE, slot=1, point=point(2)).state
    assert has(state.creatures[enemy.id], ENTANGLED) and not speed(
        state.creatures[enemy.id]
    )
    state = advance(engine, state)
    state = use(engine, state, ESCAPE).state
    assert not has(state.current, ENTANGLED) and any(
        z.effect.definition_id == VINES for z in state.zones
    )


def test_thunderwave_pushes_creatures_and_unfixed_objects_away():
    state, caster, enemy, ally = setup(THUNDERWAVE)
    ally.location = point(1, 2)
    state.objects["box"] = BattleObject(id="box", name="木箱", location=point(2, 1))
    state.objects["fixed"] = BattleObject(
        id="fixed", name="固定桩", location=point(2), anchored=True
    )
    state = use(CombatEngine(roll), state, THUNDERWAVE, slot=1, point=point(3)).state
    assert state.creatures[enemy.id].hp == 92 and state.creatures[
        enemy.id
    ].location == point(3)
    assert state.objects["box"].location != point(2, 1)
    assert state.objects["fixed"].location == point(2)


def test_sleep_requires_two_failed_saves_and_can_be_interrupted_by_waking():
    state, caster, enemy, ally = setup(SLEEP)
    engine = CombatEngine(roll)
    state = use(
        engine, state, SLEEP, slot=1, point=enemy.location, targets=[enemy.id]
    ).state
    assert has(state.creatures[enemy.id], DROWSY) and not has(
        state.creatures[enemy.id], ASLEEP
    )
    state = advance(engine, advance(engine, state))
    assert has(state.creatures[enemy.id], ASLEEP) and disabled(
        state.creatures[enemy.id]
    )
    state = use(engine, state, WAKE, targets=[enemy.id]).state
    assert not disabled(state.creatures[enemy.id]) and state.creatures[enemy.id].prone
    assert not state.creatures[caster.id].concentration


def test_sleep_skips_sleep_immune_creatures_and_damage_wakes_remaining_targets():
    state, caster, enemy, ally = setup(SLEEP)
    ally.sleep_immune = True
    engine = CombatEngine(roll)
    state = use(
        engine, state, SLEEP, slot=1, point=enemy.location, targets=[enemy.id, ally.id]
    ).state
    assert has(state.creatures[enemy.id], DROWSY) and not disabled(
        state.creatures[ally.id]
    )
    state = round_trip(engine, state)
    state = attack(engine, state, enemy.id).state
    assert not disabled(state.creatures[enemy.id])


def test_fog_blocks_sight_and_destroy_water_removes_the_affected_fog():
    state, caster, enemy, ally = setup(FOG, WATER, large=True)
    enemy.location = point(4)
    engine = CombatEngine(roll)
    state = use(engine, state, FOG, slot=1, point=point(2)).state
    assert not sees_creature(state, state.current, state.creatures[enemy.id])
    state = round_trip(engine, state)
    state = use(engine, state, WATER, slot=3, option="clear-fog", point=point(2)).state
    assert sees_creature(state, state.current, state.creatures[enemy.id])
    assert not state.zones and not state.current.concentration


def test_create_destroy_water_tracks_capacity_and_rain_extinguishes_exposed_fire():
    state, caster, _, _ = setup(WATER)
    state.objects["bin"] = BattleObject(
        id="bin",
        name="箱子",
        kind="container",
        condition="open",
        location=point(1),
        water_capacity_gallons=12,
    )
    state.objects["fire"] = BattleObject(
        id="fire", name="火堆", location=point(2), burning=True
    )
    state.objects["hidden"] = BattleObject(
        id="hidden", name="遮盖火源", location=point(2, 1), burning=True, covered=True
    )
    engine = CombatEngine(roll)
    state = use(engine, state, WATER, slot=2, option="create", targets=["bin"]).state
    assert state.objects["bin"].water_gallons == 12
    state = round_trip(engine, state)
    state = use(engine, state, WATER, slot=1, option="destroy", targets=["bin"]).state
    assert state.objects["bin"].water_gallons == 2
    state = round_trip(engine, state)
    state = use(engine, state, WATER, slot=1, option="rain", point=point(2)).state
    assert not state.objects["fire"].burning and state.objects["hidden"].burning


def test_ice_knife_explodes_after_miss_and_rolls_no_piercing_damage():
    state, caster, enemy, ally = setup(ICE)
    enemy.ac = 30
    engine = CombatEngine(roll)
    result = use(engine, state, ICE, slot=2, targets=[enemy.id])
    assert (
        result.state.creatures[enemy.id].hp == 88
        and result.state.creatures[ally.id].hp == 88
    )
    assert not any(e.get("damage_type") == "piercing" for e in result.events)


def test_chromatic_orb_only_jumps_once_from_first_level_slot():
    state, caster, enemy, ally = setup(ORB)
    engine = CombatEngine(roll)
    state = use(engine, state, ORB, slot=1, targets=[enemy.id], option="cold").state
    assert state.decision.rule_id == ORB
    state = answer(
        engine,
        BattleState.model_validate_json(state.model_dump_json()),
        rule=ORB,
        choice=ally.id,
    )
    assert (
        state.decision is None
        and state.creatures[enemy.id].hp == state.creatures[ally.id].hp == 88
    )
    assert state.current.spell_slots["1"] == 2


def test_witch_bolt_miss_still_creates_link_and_out_of_range_breaks_it():
    state, caster, enemy, _ = setup(WITCH, large=True)
    enemy.ac = 30
    enemy.location = point(12)
    engine = CombatEngine(roll)
    state = use(engine, state, WITCH, slot=1, targets=[enemy.id]).state
    assert has(state.creatures[enemy.id], LINK) and state.creatures[enemy.id].hp == 100
    with pytest.raises(ValueError, match="巫术箭"):
        use(engine, state, ZAP)
    state = round_trip(engine, state)
    state = use(engine, state, ZAP).state
    assert state.creatures[enemy.id].hp == 96
    state = advance(engine, state)
    state = use(engine, state, "core.move", path=[point(13)]).state
    assert not state.creatures[caster.id].concentration and not has(state.current, LINK)


def test_ray_of_sickness_poison_lasts_until_next_caster_turn_end():
    state, caster, enemy, _ = setup(SICKNESS)
    engine = CombatEngine(roll)
    state = use(engine, state, SICKNESS, slot=2, targets=[enemy.id]).state
    assert state.creatures[enemy.id].hp == 88 and has(
        state.creatures[enemy.id], POISONED
    )
    state = round_trip(engine, state)
    assert has(state.creatures[enemy.id], POISONED)
    state = advance(engine, state)
    assert not has(state.creatures[enemy.id], POISONED)


@pytest.mark.parametrize(
    "spell, expected_hp", [(SEARING, 89), (WRATHFUL, 89), (THUNDEROUS, 85)]
)
def test_smites_spend_bonus_and_slot_and_apply_typed_effect(spell, expected_hp):
    state, caster, enemy, _ = setup(spell)
    engine = CombatEngine(roll)
    state = attack(engine, state, enemy.id).state
    state = answer(engine, state, rule=spell, choice="1")
    assert state.creatures[enemy.id].hp == expected_hp
    assert state.current.bonus_actions == 0 and state.current.spell_slots["1"] == 2
    if spell == SEARING:
        assert has(state.creatures[enemy.id], BURNING)
        assert advance(engine, state).current.hp == 85
    if spell == WRATHFUL:
        assert has(state.creatures[enemy.id], AFRAID)
    if spell == THUNDEROUS:
        assert state.creatures[enemy.id].prone and state.creatures[
            enemy.id
        ].location == point(3)


def test_hellish_rebuke_is_offered_after_damage_and_uses_reaction():
    state, caster, enemy, _ = setup(REBUKE)
    engine = CombatEngine(roll)
    state = advance(engine, state)
    state = attack(engine, state, caster.id).state
    state = answer(engine, state, rule=REBUKE, choice="2")
    assert (
        state.creatures[caster.id].hp == 93
        and state.creatures[caster.id].reactions == 0
    )
    assert state.creatures[caster.id].spell_slots["2"] == 1
    assert state.creatures[enemy.id].hp == 88


def test_orb_redirect_leaves_first_level_bounce_available():
    state, caster, enemy, ally = setup(ORB)
    ward_caster = enemy.model_copy(
        deep=True, update={"id": "ward-caster", "location": point(2, 1)}
    )
    ward_caster.feature = [SANCTUARY]
    state.creatures[ward_caster.id] = ward_caster
    state.order.insert(0, ward_caster.id)
    engine = CombatEngine(roll)
    state = use(engine, state, SANCTUARY, slot=1, targets=[enemy.id]).state
    state = advance(engine, state)
    state = use(engine, state, ORB, slot=1, targets=[enemy.id], option="cold").state
    state = answer(engine, state, rule=SANCTUARY, choice=ally.id)
    assert state.decision.rule_id == ORB
    state = answer(engine, state, rule=ORB, choice=ward_caster.id)
    assert state.decision is None
    assert state.creatures[enemy.id].hp == 100
    assert state.creatures[ally.id].hp == state.creatures[ward_caster.id].hp == 88


def test_sanctuary_ends_when_recipient_casts_shield():
    state, caster, _, _ = setup(SANCTUARY, "spell.shield")
    engine = CombatEngine(roll)
    state = use(engine, state, SANCTUARY, slot=1, targets=[caster.id]).state
    state = advance(engine, state)
    state.current.saves["wis"] = 10
    state = attack(engine, state, caster.id).state
    assert has(state.creatures[caster.id], WARD)
    state = answer(engine, state, rule="spell.shield")
    assert not has(state.creatures[caster.id], WARD)


def test_first_level_phb_list_entries_are_available_to_their_classes():
    from app.character_loadout import spells

    catalog = spells()
    assert catalog["sanctuary"]["name_zh"] == "庇护术"
    assert set(catalog["armor-of-agathys"]["classes"]) == {"warlock"}
    assert set(catalog["arms-of-hadar"]["classes"]) == {"warlock"}
    assert set(catalog["thunderous-smite"]["classes"]) == {"paladin"}
    assert set(catalog["wrathful-smite"]["classes"]) == {"paladin"}
    assert set(catalog["witch-bolt"]["classes"]) == {"sorcerer", "warlock", "wizard"}
