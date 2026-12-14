"""Focused scenarios for the Fighter and its four subclasses."""

import pytest

from app.combat_v2.actions import MOVE
from app.combat_v2.effects import has
from app.combat_v2.engine import CombatEngine
from app.combat_v2.fighter import (
    CHARGE,
    HEROIC,
    INDOMITABLE,
    MIND,
    SHIFT,
    STRIKE,
    SURGE,
)
from app.combat_v2.fighter_maneuvers import HIT_WINDOW, RELENTLESS, SUPERIORITY, rule
from app.combat_v2.fighter_psi import (
    BULWARK,
    BONUS_ATTACK,
    COVER,
    ENERGY,
    FIELD,
    LEAP,
    LEAP_POOL,
    MASTER_POOL,
    MOVE as PSI_MOVE,
    MOVE_POOL,
    PSIONIC_STRIKE,
    THRUST,
)
from app.combat_v2.spells.level_05.telekinesis import CONTROL, HOLD, TELEKINESIS
from app.combat_v2.healing_features import SECOND_WIND
from app.combat_v2.state import BattleObject, BattleState, Hidden, Weapon
from test_combat_v2 import FixedDice
from test_combat_v2_actions import advance, point, scene, use
from test_combat_v2_warlock import answer


def setup(rank, branch=None, *spells):
    state, fighter, enemy, ally = scene(*spells)
    fighter.classes = {"fighter": rank}
    fighter.fighter_subclass = branch
    fighter.fighter_spells = list(spells)
    fighter.ability_scores = {"str": 18, "dex": 14, "int": 16, "con": 16}
    fighter.spell_attack = 7
    fighter.spell_dc = 15
    fighter.resources = {SECOND_WIND: 3, SURGE: 2, INDOMITABLE: 1}
    fighter.weapons = {
        "longsword": Weapon(
            id="longsword",
            attack_bonus=7,
            damage_sides=8,
            damage_bonus=4,
            damage_type="slashing",
        )
    }
    fighter.mastered_weapons = ["longsword"]
    enemy.hp = enemy.max_hp = 100
    enemy.ac = 12
    enemy.weapons = {
        "longsword": Weapon(
            id="longsword",
            attack_bonus=7,
            damage_sides=8,
            damage_bonus=3,
            damage_type="slashing",
        )
    }
    if branch == "battle-master":
        fighter.resources[SUPERIORITY] = 5
    if branch == "psi-warrior":
        fighter.resources.update(
            {ENERGY: 8, MOVE_POOL: 1, LEAP_POOL: 1, MASTER_POOL: 1, "psi.bulwark": 1}
        )
    return state, fighter, enemy, ally


def roll(sides):
    return 12 if sides == 20 else min(sides, 4)


def attack(engine, state, target, **kwargs):
    return use(
        engine, state, "core.attack", weapon_id="longsword", target_id=target, **kwargs
    )


def test_extra_attacks_and_once_per_turn_action_surge():
    state, unit, enemy, _ = setup(20, "champion")
    engine = CombatEngine(roll)
    for _ in range(4):
        state = attack(engine, state, enemy.id).state
    assert state.current.actions == state.current.fighter_attacks == 0
    state = use(engine, state, SURGE).state
    with pytest.raises(ValueError):
        use(engine, state, SURGE)
    for _ in range(4):
        state = attack(engine, state, enemy.id).state
    assert state.current.fighter_surge_actions == 0
    assert state.creatures[enemy.id].hp == 36


def test_surge_cannot_pay_for_spell_cast_but_can_pay_for_dash():
    state, unit, enemy, _ = setup(7, "eldritch-knight", "spell.magic-missile")
    engine = CombatEngine(roll)
    state = use(
        engine, state, "spell.magic-missile", slot=1, targets=[enemy.id] * 3
    ).state
    state = use(engine, state, SURGE).state
    with pytest.raises(ValueError, match="Spell unavailable"):
        use(engine, state, "spell.magic-missile", slot=1, targets=[enemy.id] * 3)
    assert use(engine, state, "core.dash").state.current.actions == 0


def test_tactical_shift_heals_and_moves_without_opportunity():
    state, unit, enemy, _ = setup(5)
    unit.hp = 15
    engine = CombatEngine(roll)
    state = use(engine, state, SECOND_WIND).state
    state = answer(engine, state, rule=SHIFT, choice="0,2")
    assert state.decision is None
    assert state.current.hp == 24 and state.current.location == point(0, 2)
    assert state.current.movement_spent == 0


@pytest.mark.parametrize("dc,remaining", [(15, 2), (25, 3)])
def test_tactical_mind_preserves_second_wind_if_check_remains_failed(dc, remaining):
    state, unit, enemy, _ = setup(2)
    enemy.hidden = Hidden(dc=dc, from_ids=[unit.id])
    engine = CombatEngine(roll)
    state = use(engine, state, "core.search_hidden", target_id=enemy.id).state
    state = answer(engine, state, rule=MIND)
    assert state.current.resources[SECOND_WIND] == remaining


def test_indomitable_rerolls_and_adds_fighter_level():
    state, unit, enemy, _ = setup(9)
    enemy.feature = ["spell.burning-hands"]
    enemy.spell_slots = {"1": 1}
    enemy.spell_dc = 21
    engine = CombatEngine(roll)
    state = advance(engine, state)
    state = use(engine, state, "spell.burning-hands", slot=1, point=unit.location).state
    state = answer(engine, state, rule=INDOMITABLE)
    assert state.creatures[unit.id].hp == unit.hp - 6
    assert state.creatures[unit.id].resources[INDOMITABLE] == 0


def test_tactical_master_replaces_mastery_and_studied_attacks_has_advantage():
    state, unit, enemy, _ = setup(13)
    enemy.ac = 30
    dice = FixedDice((20, 8), (20, 7), (20, 19), (8, 4))
    engine = CombatEngine(dice)
    state = attack(engine, state, enemy.id).state
    state.creatures[enemy.id].ac = 16
    state = attack(engine, state, enemy.id, mastery_override="push").state
    assert state.creatures[enemy.id].location == point(3)


def test_champion_critical_on_eighteen_and_athlete_relocation():
    from app.combat_v2.fighter import ATHLETE

    state, unit, enemy, _ = setup(15, "champion")
    enemy.ac = 40
    engine = CombatEngine(FixedDice((20, 18), (8, 4), (8, 4)))
    state = attack(engine, state, enemy.id).state
    state = answer(engine, state, rule=ATHLETE, choice="0,2")
    assert state.current.location == point(0, 2)
    assert state.creatures[enemy.id].hp == 88


def test_survivor_recovers_from_death_save_eighteen():
    state, unit, enemy, _ = setup(18, "champion")
    unit.hp = 0
    engine = CombatEngine(FixedDice((20, 7), (20, 18)))
    state = advance(engine, advance(engine, advance(engine, state)))
    state = answer(engine, state, rule=HEROIC, accept=False)
    state = answer(engine, state, rule=HEROIC, accept=False)
    assert state.current.hp == 1


def test_eldritch_knight_can_replace_attacks_but_cannot_replace_twice():
    state, unit, enemy, _ = setup(
        18, "eldritch-knight", "spell.fire-bolt", "spell.magic-missile"
    )
    engine = CombatEngine(roll)
    state = use(
        engine,
        state,
        "spell.magic-missile",
        slot=1,
        targets=[enemy.id] * 3,
        replace_attack=True,
    ).state
    assert state.current.actions == 0 and state.current.fighter_attacks == 1
    with pytest.raises(ValueError):
        use(engine, state, "spell.fire-bolt", targets=[enemy.id], replace_attack=True)
    state = attack(engine, state, enemy.id).state
    assert state.current.fighter_attacks == 0 and state.current.spell_slots["1"] == 2


def test_arcane_charge_before_or_after_surge_action():
    state, unit, enemy, _ = setup(15, "eldritch-knight")
    engine = CombatEngine(roll)
    early = use(engine, state, SURGE, point=point(3)).state
    assert early.current.location == point(3) and not early.current.fighter_charge_ready
    late = use(engine, state, SURGE).state
    late = use(engine, late, "core.dash").state
    late = use(engine, late, CHARGE, point=point(3)).state
    assert late.current.location == point(3)


def test_battle_master_trip_uses_d10_and_one_slot_per_attack():
    state, unit, enemy, _ = setup(10, "battle-master")
    unit.fighter_maneuvers = ["trip_attack", "precision_attack"]
    enemy.saves["str"] = -10
    engine = CombatEngine(FixedDice((20, 12), (8, 4), (10, 6), (20, 10)))
    state = attack(engine, state, enemy.id).state
    state = answer(
        engine,
        BattleState.model_validate_json(state.model_dump_json()),
        rule=HIT_WINDOW,
        choice="trip_attack",
    )
    assert state.creatures[enemy.id].prone and state.creatures[enemy.id].hp == 86
    assert state.current.resources[SUPERIORITY] == 4


def test_relentless_supplies_one_free_d8_without_dice():
    state, unit, enemy, _ = setup(18, "battle-master")
    unit.fighter_maneuvers = ["trip_attack"]
    unit.resources[SUPERIORITY] = 0
    enemy.saves["str"] = -10
    engine = CombatEngine(roll)
    state = attack(engine, state, enemy.id).state
    state = answer(engine, state, rule=HIT_WINDOW, choice="trip_attack")
    assert state.current.resources[SUPERIORITY] == 0
    assert state.creatures[enemy.id].hp == 88
    state = attack(engine, state, enemy.id).state
    assert state.decision is None and state.creatures[enemy.id].hp == 80


def test_psi_protective_field_rolls_and_spends_reaction():
    state, unit, enemy, _ = setup(7, "psi-warrior")
    engine = CombatEngine(roll)
    state = advance(engine, state)
    state = attack(engine, state, unit.id).state
    state = answer(engine, state, rule=FIELD)
    assert state.creatures[unit.id].hp == unit.hp
    assert (
        state.creatures[unit.id].reactions == 0
        and state.creatures[unit.id].resources[ENERGY] == 7
    )


def test_psionic_strike_and_thrust_after_a_hit():
    state, unit, enemy, _ = setup(7, "psi-warrior")
    enemy.saves["str"] = -10
    engine = CombatEngine(roll)
    state = attack(engine, state, enemy.id).state
    state = answer(engine, state, rule=FIELD, accept=False)
    state = answer(engine, state, rule=PSIONIC_STRIKE)
    state = answer(engine, state, rule=FIELD, accept=False)
    state = answer(engine, state, rule=THRUST, choice="prone")
    assert state.creatures[enemy.id].prone and state.creatures[enemy.id].hp == 85


def test_telekinesis_holds_a_target_and_free_cast_enables_bonus_attack():
    state, unit, enemy, _ = setup(18, "psi-warrior")
    unit.spell_ability = "int"
    enemy.saves["str"] = -10
    engine = CombatEngine(roll)
    state = use(
        engine,
        state,
        TELEKINESIS,
        slot=5,
        payment=MASTER_POOL,
        targets=[enemy.id],
        point=enemy.location,
    ).state
    assert state.current.concentration and has(state.creatures[enemy.id], HOLD)
    assert state.current.resources[MASTER_POOL] == 0
    # Skip the optional Psionic Strike so this proves the weapon action cost.
    state = use(
        engine, state, BONUS_ATTACK, weapon_id="longsword", target_id=enemy.id
    ).state
    state = answer(engine, state, rule=FIELD, accept=False)
    state = answer(engine, state, rule=PSIONIC_STRIKE, accept=False)
    assert state.current.bonus_actions == 0 and state.creatures[enemy.id].hp == 92


def test_heroic_warrior_awards_inspiration_and_spends_it_to_reroll():
    state, unit, enemy, _ = setup(10, "champion")
    engine = CombatEngine(FixedDice((20, 2), (20, 17), (8, 4)))
    state = advance(engine, advance(engine, advance(engine, state)))
    assert state.current.heroic_inspiration
    state = attack(engine, state, enemy.id).state
    state = answer(engine, state, rule=HEROIC)
    assert not state.current.heroic_inspiration and state.creatures[enemy.id].hp == 92


def test_eldritch_strike_imposes_disadvantage_on_one_spell_save():
    state, unit, enemy, _ = setup(10, "eldritch-knight", "spell.burning-hands")
    engine = CombatEngine(roll)
    state = attack(engine, state, enemy.id).state
    assert has(state.creatures[enemy.id], STRIKE)
    for _ in range(3):
        state = advance(engine, state)
    result = use(engine, state, "spell.burning-hands", slot=1, point=enemy.location)
    assert len([e for e in result.events if e.get("sides") == 20]) == 2
    assert not has(result.state.creatures[enemy.id], STRIKE)


def test_commanders_strike_spends_one_attack_and_ally_reaction():
    state, unit, enemy, ally = setup(5, "battle-master")
    unit.fighter_maneuvers = ["commanders_strike"]
    ally.weapons = {"sabre": Weapon(id="sabre", attack_bonus=7, damage_sides=8)}
    engine = CombatEngine(roll)
    state = use(
        engine,
        state,
        rule("commanders_strike"),
        targets=[ally.id],
        secondary_target_id=enemy.id,
    ).state
    state = answer(engine, state, rule=rule("commanders_strike"), choice="sabre")
    assert state.current.fighter_attacks == 1 and state.current.bonus_actions == 1
    assert (
        state.creatures[ally.id].reactions == 0 and state.creatures[enemy.id].hp == 92
    )


def test_bait_and_switch_voluntary_swap_and_armor_duration():
    state, unit, enemy, ally = setup(7, "battle-master")
    unit.fighter_maneuvers = ["bait_and_switch"]
    ally.location = point(0, 1)
    engine = CombatEngine(roll)
    state = use(
        engine, state, rule("bait_and_switch"), targets=[ally.id], option="ally"
    ).state
    state = answer(engine, state, rule=rule("bait_and_switch"))
    assert (
        state.current.location == ally.location
        and state.creatures[ally.id].location == unit.location
    )
    assert state.current.movement == 25
    assert engine.context(state).armor_class(state.creatures[ally.id]) == ally.ac + 4
    state = advance(engine, advance(engine, advance(engine, state)))
    assert engine.context(state).armor_class(state.creatures[ally.id]) == ally.ac


@pytest.mark.parametrize(
    "maneuver, armor, choice, expected_hp",
    [
        ("parry", 12, "str", 30),
        ("riposte", 25, "longsword", 30),
    ],
)
def test_battle_master_reactions_pay_own_dice(maneuver, armor, choice, expected_hp):
    state, unit, enemy, _ = setup(7, "battle-master")
    unit.fighter_maneuvers = [maneuver]
    unit.ac = armor
    engine = CombatEngine(roll)
    state = advance(engine, state)
    state = attack(engine, state, unit.id).state
    state = answer(engine, state, rule=rule(maneuver), choice=choice)
    assert state.creatures[unit.id].hp == expected_hp
    assert state.creatures[unit.id].reactions == 0
    assert state.creatures[unit.id].resources[SUPERIORITY] == 4
    if maneuver == "riposte":
        assert state.creatures[enemy.id].hp == 88


def test_disarming_attack_records_weapon_on_map_and_owner_can_pick_it_up():
    from app.combat_v2.fighter_maneuvers import PICK_UP

    state, unit, enemy, _ = setup(5, "battle-master")
    unit.fighter_maneuvers = ["disarming_attack"]
    enemy.saves = {"str": -10}
    engine = CombatEngine(roll)
    state = attack(engine, state, enemy.id).state
    state = answer(engine, state, rule=HIT_WINDOW, choice="disarming_attack")
    state = answer(engine, state, rule=rule("disarming_attack"), choice="longsword")
    assert state.creatures[enemy.id].fighter_unavailable_weapons == ["longsword"]
    state = advance(engine, state)
    state = use(engine, state, PICK_UP, targets=[f"{enemy.id}:dropped:longsword"]).state
    assert not state.current.fighter_unavailable_weapons and not state.objects
    assert state.current.actions == 1


def test_psi_leap_expires_and_move_can_reposition_unfixed_object():
    from app.combat_v2.effects import flight_speed

    state, unit, enemy, _ = setup(7, "psi-warrior")
    state.objects["barrel"] = BattleObject(
        id="barrel", name="木桶", location=point(2), blocks_movement=True
    )
    engine = CombatEngine(roll)
    state = use(engine, state, PSI_MOVE, targets=["barrel"], point=point(3)).state
    assert (
        state.objects["barrel"].location == point(3)
        and state.current.resources[MOVE_POOL] == 0
    )
    state = use(engine, state, LEAP).state
    assert flight_speed(state.current) == 60
    state = advance(engine, state)
    assert flight_speed(state.creatures[unit.id]) == 0


def test_psi_guarded_mind_and_bulwark_ends_when_its_source_is_incapacitated():
    from app.combat_v2.fighter_psi import MIND as GUARDED, BULWARK_POOL
    from app.combat_v2.state import Effect

    state, unit, enemy, ally = setup(15, "psi-warrior")
    engine = CombatEngine(roll)
    state = use(engine, state, BULWARK, targets=[unit.id, ally.id]).state
    assert (
        has(state.creatures[ally.id], COVER)
        and state.current.resources[BULWARK_POOL] == 0
    )
    assert engine.context(state).armor_class(state.creatures[ally.id]) == ally.ac + 2
    state.current.incapacitated = True
    assert engine.context(state).armor_class(state.creatures[ally.id]) == ally.ac
    state.current.incapacitated = False
    state.current.buff.append(
        Effect(
            instance_id="fear", definition_id="condition.frightened", source_id=enemy.id
        )
    )
    state = advance(engine, advance(engine, advance(engine, state)))
    state = answer(engine, state, rule=GUARDED)
    assert not has(state.current, "condition.frightened")
    assert state.current.resources[ENERGY] == 7


def test_telekinesis_can_maintain_lift_then_release_on_target_change():
    state, unit, enemy, ally = setup(18, "psi-warrior")
    enemy.saves = {"str": -10}
    ally.saves = {"str": -10}
    engine = CombatEngine(roll)
    state = use(
        engine,
        state,
        TELEKINESIS,
        slot=5,
        payment=MASTER_POOL,
        targets=[enemy.id],
        point=enemy.location,
        altitude=15,
    ).state
    assert state.creatures[enemy.id].altitude == 15
    state = advance(engine, advance(engine, advance(engine, state)))
    state = use(engine, state, CONTROL, targets=[ally.id], point=ally.location).state
    state = answer(engine, state, rule=FIELD, accept=False)
    assert not has(state.creatures[enemy.id], HOLD)
    assert state.creatures[enemy.id].altitude == 0
    assert has(state.creatures[ally.id], HOLD)


def test_fighter_sheet_uses_authoritative_maneuvers_slot_tables_and_resource_counts():
    from app import dnd2024 as dnd
    from app.combat_v2.party import creature_from_sheet, settle_party

    character = dict(
        id="fighter", name="战士", hp=20, max_hp=30, ac=15, conditions=[], mode="ai"
    )
    sheet = character["dnd"] = dnd.make_sheet(character, "fighter")
    sheet.update(
        level=11,
        subclass="battle-master",
        battle_master=dict(
            maneuvers=["riposte", "trip_attack"], student=dict(skill="history")
        ),
    )
    sheet["resources"]["superiority"] = 3
    unit = creature_from_sheet(character, point(0))
    assert (
        unit.fighter_maneuvers == ["riposte", "trip_attack"]
        and "history" in unit.skill_proficiencies
    )
    assert unit.resources[SUPERIORITY] == 3 and unit.resources[INDOMITABLE] == 1
    state, _, enemy, ally = setup(11)
    state.creatures[unit.id] = unit
    unit.resources[SUPERIORITY] = 2
    settle_party({"characters": [character]}, state)
    assert sheet["resources"]["superiority"] == 2
    sheet.update(
        subclass="eldritch-knight",
        level=18,
        slots={},
        eldritch_spellcasting=dict(cantrips=["fire-bolt"], prepared=["magic-missile"]),
    )
    unit = creature_from_sheet(character, point(0))
    assert unit.fighter_spells == ["spell.fire-bolt", "spell.magic-missile"]
    assert unit.spell_slots == {"1": 4, "2": 3, "3": 3}


def test_tactical_master_cannot_override_an_unlearned_weapon():
    state, unit, enemy, _ = setup(9)
    unit.mastered_weapons = []
    with pytest.raises(ValueError, match="战术主宰"):
        attack(CombatEngine(roll), state, enemy.id, mastery_override="sap")


def test_maneuvering_attack_only_exempts_primary_target_from_opportunity_attack():
    state, unit, enemy, ally = setup(10, "battle-master")
    unit.fighter_maneuvers = ["maneuvering_attack"]
    ally.location = point(0, 1)
    guard = enemy.model_copy(update={"id": "guard", "location": point(0, 2)})
    state.creatures[guard.id] = guard
    state.order.append(guard.id)
    engine = CombatEngine(roll)
    state = attack(engine, state, enemy.id).state
    state = answer(engine, state, rule=HIT_WINDOW, choice="maneuvering_attack")
    state = answer(engine, state, rule=rule("maneuvering_attack"), choice=ally.id)
    state = answer(engine, state, rule=rule("maneuvering_attack"))
    state = answer(engine, state, rule=rule("maneuvering_attack"), choice="2,1")
    assert state.decision.rule_id == "core.opportunity_attack"
    assert state.decision.owner_id == guard.id
    state = answer(engine, state, rule="core.opportunity_attack", accept=False)
    assert state.creatures[ally.id].location == point(2, 1)
    assert state.creatures[enemy.id].reactions == 1


def test_lunging_attack_dashes_then_adds_die_after_straight_approach():
    state, unit, enemy, _ = setup(7, "battle-master")
    unit.fighter_maneuvers = ["lunging_attack", "trip_attack"]
    enemy.location = point(2)
    engine = CombatEngine(roll)
    state = use(engine, state, rule("lunging_attack")).state
    assert state.current.movement == 60
    state = use(engine, state, MOVE, path=[point(1)]).state
    state = attack(engine, state, enemy.id).state
    assert not state.decision and state.creatures[enemy.id].hp == 88


def test_ambush_roll_counts_towards_initiative():
    state, unit, enemy, _ = setup(7, "battle-master")
    unit.fighter_maneuvers = ["ambush"]
    engine = CombatEngine(roll)
    state = engine.roll_initiative(state, state.revision).state
    state = answer(engine, state, rule=rule("ambush"))
    assert state.current.initiative == 18 and state.current.resources[SUPERIORITY] == 4


def test_willing_target_can_decline_psi_movement_without_spending_resources():
    state, unit, enemy, ally = setup(7, "psi-warrior")
    engine = CombatEngine(roll)
    state = use(engine, state, PSI_MOVE, targets=[ally.id], point=point(2, 1)).state
    state = answer(engine, state, rule=PSI_MOVE, accept=False)
    assert state.creatures[ally.id].location == ally.location
    assert state.current.actions == 1 and state.current.resources[MOVE_POOL] == 1


def test_bonded_weapon_is_not_disarmed_and_can_be_recalled_if_unavailable():
    from app.combat_v2.fighter import BOND

    state, unit, enemy, _ = setup(7, "battle-master")
    unit.fighter_maneuvers = ["disarming_attack"]
    enemy.classes = {"fighter": 7}
    enemy.fighter_subclass = "eldritch-knight"
    enemy.fighter_bonds = ["longsword"]
    enemy.saves = {"str": -10}
    engine = CombatEngine(roll)
    state = attack(engine, state, enemy.id).state
    state = answer(engine, state, rule=HIT_WINDOW, choice="disarming_attack")
    assert not state.decision and not state.objects
    state = advance(engine, state)
    state.current.fighter_unavailable_weapons = ["longsword"]
    state = use(engine, state, BOND, option="longsword").state
    assert (
        not state.current.fighter_unavailable_weapons
        and not state.current.bonus_actions
    )


@pytest.mark.parametrize("armor, expected_lost", [(17, 0), (12, 3)])
def test_wow_warding_rechecks_ac_and_provides_nonstacking_resistance(
    armor, expected_lost
):
    from app.combat_v2.fighter_expansion_maneuvers import WARDING

    state, unit, enemy, ally = setup(7, "battle-master")
    unit.fighter_maneuvers = ["warding_maneuver"]
    ally.location = point(0, 1)
    ally.ac = armor
    ally.damage_resistances = ["slashing"]
    engine = CombatEngine(roll)
    state = advance(engine, state)
    state = attack(engine, state, ally.id).state
    state = answer(engine, state, rule=WARDING)
    assert state.creatures[ally.id].hp == ally.hp - expected_lost
    assert state.creatures[unit.id].reactions == 0
    assert state.creatures[unit.id].resources[SUPERIORITY] == 4


def test_wow_heroic_leap_rolls_damage_at_landing_and_obeys_maximum_range():
    state, unit, enemy, _ = setup(7, "battle-master")
    unit.fighter_maneuvers = ["heroic_leap"]
    enemy.saves["str"] = -10
    engine = CombatEngine(roll)
    with pytest.raises(ValueError, match="英勇飞跃"):
        use(engine, state, rule("heroic_leap"), point=point(8))
    result = use(engine, state, rule("heroic_leap"), point=point(0, 1))
    assert result.state.current.location == point(0, 1)
    assert result.state.creatures[enemy.id].hp == 96


def test_wow_battle_shout_adds_die_on_first_ally_melee_hit():
    state, unit, enemy, ally = setup(7, "battle-master")
    unit.fighter_maneuvers = ["battle_shout"]
    ally.weapons = {"longsword": Weapon(id="longsword", attack_bonus=7, damage_sides=8)}
    engine = CombatEngine(roll)
    state = use(engine, state, rule("battle_shout")).state
    state = advance(engine, advance(engine, state))
    state = attack(engine, state, enemy.id).state
    assert state.creatures[enemy.id].hp == 92


def test_wow_demoralizing_shout_reduces_hit_against_an_ally():
    state, unit, enemy, ally = setup(7, "battle-master")
    unit.fighter_maneuvers = ["demoralizing_shout"]
    engine = CombatEngine(roll)
    state = use(engine, state, rule("demoralizing_shout")).state
    state = advance(engine, state)
    state = attack(engine, state, ally.id).state
    assert state.creatures[ally.id].hp == ally.hp - 3


def test_wow_mortal_strike_prevents_healing_until_end_of_next_turn():
    state, unit, enemy, _ = setup(7, "battle-master")
    unit.fighter_maneuvers = ["mortal_strike"]
    enemy.feature = ["spell.cure-wounds"]
    enemy.spell_slots = {"1": 2}
    engine = CombatEngine(roll)
    state = attack(engine, state, enemy.id).state
    state = answer(engine, state, rule=HIT_WINDOW, choice="mortal_strike")
    assert state.creatures[enemy.id].hp == 88
    state = advance(engine, state)
    state = use(engine, state, "spell.cure-wounds", slot=1, targets=[enemy.id]).state
    assert state.current.hp == 88
    state = advance(engine, advance(engine, advance(engine, state)))
    state = use(engine, state, "spell.cure-wounds", slot=1, targets=[enemy.id]).state
    assert state.current.hp > 88


def test_fighter_short_rest_recovers_surge_and_one_psionic_die():
    from app import dnd2024 as dnd
    from app.combat_v2.party import creature_from_sheet

    character = dict(
        id="fighter", name="灵能武士", hp=20, max_hp=30, ac=15, conditions=[], mode="ai"
    )
    sheet = character["dnd"] = dnd.make_sheet(character, "fighter")
    sheet.update(level=7, subclass="psi-warrior")
    sheet["resources"].update(action_surge=0, psi_energy=2, psi_leap=0)
    dnd.rest({"characters": [character]}, character, "short")
    unit = creature_from_sheet(character, point(0))
    assert unit.resources[SURGE] == 1
    assert unit.resources[ENERGY] == 3
    assert unit.resources[LEAP_POOL] == 1


def test_telekinesis_can_start_without_a_target_but_control_needs_one():
    state, unit, _, _ = setup(18, "psi-warrior")
    engine = CombatEngine(roll)
    state = use(engine, state, TELEKINESIS, slot=5, payment=MASTER_POOL).state
    assert state.current.concentration
    state = advance(engine, advance(engine, advance(engine, state)))
    with pytest.raises(ValueError, match="请选择"):
        use(engine, state, CONTROL)
