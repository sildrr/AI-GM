"""Rogue-only tests for the new features and their affected shared entry points."""

import pytest

from app.combat_v2.actions import OPPORTUNITY
from app.combat_v2.spells.level_02.areas import SILENCE_ZONE
from app.combat_v2.effects import POISONED, disabled, has, speed
from app.combat_v2.engine import CombatEngine
from app.combat_v2.geometry import invisible
from app.combat_v2.rogue import (
    AIM,
    CUNNING,
    DASH,
    DAZED,
    DODGE,
    KNOCKED,
    LUCK,
    POISON,
    SNEAK,
)
from app.combat_v2.rogue_paths import (
    BLADE,
    BLADE_BONUS,
    DICE,
    FAST,
    HAND,
    HOMING,
    REND,
    SPELL_THIEF,
    TELEPORT,
    VEIL,
    VERSATILE,
)
from app.combat_v2.state import BattleObject, Effect, Hidden, Weapon, Zone
from app.combat_v2.weapon_mastery import VEX
from test_combat_v2 import FixedDice
from test_combat_v2_actions import advance, point, scene, use
from test_combat_v2_warlock import answer


def setup(rank, branch=None, *spells):
    state, actor, enemy, ally = scene(*spells)
    actor.classes = {"rogue": rank}
    actor.rogue_subclass = branch
    actor.ability_scores = {"str": 10, "dex": 18, "int": 16}
    actor.rogue_thieves_tools = True
    actor.spell_dc = 16
    actor.spell_slots = {"1": 3, "2": 3, "3": 3}
    actor.spell_slot_maxima = actor.spell_slots.copy()
    actor.weapons = {
        "rapier": Weapon(
            id="rapier",
            finesse=True,
            attack_ability="dex",
            attack_bonus=8,
            damage_bonus=4,
            damage_sides=8,
            damage_type="piercing",
        )
    }
    enemy.hp = enemy.max_hp = 120
    enemy.ac = 15
    enemy.weapons = {
        "blade": Weapon(
            id="blade", mode="melee", attack_bonus=8, damage_sides=8, damage_bonus=3
        )
    }
    return state, actor, enemy, ally


def fixed(sides):
    return 12 if sides == 20 else min(sides, 4)


def attack(engine, state, target, weapon="rapier", **opts):
    return use(engine, state, "core.attack", target_id=target, weapon_id=weapon, **opts)


def test_steady_aim_grants_one_advantage_and_trip_spends_a_sneak_die():
    state, actor, enemy, ally = setup(5)
    ally.location = point(8)
    enemy.saves = {"dex": -6}
    dice = FixedDice((20, 5), (20, 16), (8, 4), (6, 4), (6, 4), (20, 5))
    engine = CombatEngine(dice)
    state = use(engine, state, AIM).state
    assert not state.current.movement
    state = attack(engine, state, enemy.id, cunning_strikes=["trip"]).state
    state = answer(engine, state, rule=SNEAK)
    assert state.creatures[enemy.id].hp == 104 and state.creatures[enemy.id].prone
    assert speed(state.current) == 0 and not dice.rolls


def test_cunning_dash_spends_bonus_and_steady_aim_checks_prior_movement():
    state, _, _, _ = setup(3)
    engine = CombatEngine(fixed)
    dashed = use(engine, state, DASH).state
    assert dashed.current.actions == 1 and dashed.current.movement == 60
    state = use(engine, state, "core.move", path=[point(0, 1)]).state
    with pytest.raises(ValueError, match="尚未移动"):
        use(engine, state, AIM)


def test_devious_daze_uses_one_category_on_next_turn_and_rejects_overpaying_dice():
    state, actor, enemy, _ = setup(14)
    enemy.saves = {"con": -7}
    engine = CombatEngine(fixed)
    with pytest.raises(ValueError, match="骰数"):
        attack(engine, state, enemy.id, cunning_strikes=["daze", "knockout"])
    state = attack(engine, state, enemy.id, cunning_strikes=["daze"]).state
    state = answer(engine, state, rule=SNEAK)
    state = advance(engine, state)
    assert state.current.id == enemy.id and has(state.current, DAZED)
    state = attack(engine, state, actor.id, weapon="blade").state
    state = answer(engine, state, rule=DODGE, accept=False)
    with pytest.raises(ValueError, match="恍惚"):
        use(engine, state, "core.move", path=[point(2)])
    state = advance(engine, state)
    assert not has(state.creatures[enemy.id], DAZED)


def test_knockout_ends_on_damage_and_a_nearby_hit_is_critical():
    state, actor, enemy, ally = setup(14)
    enemy.saves = {"con": -8}
    ally.weapons = {"blade": Weapon(id="blade", attack_bonus=6, damage_sides=6)}
    engine = CombatEngine(fixed)
    state = attack(engine, state, enemy.id, cunning_strikes=["knockout"]).state
    state = answer(engine, state, rule=SNEAK)
    assert disabled(state.creatures[enemy.id]) and has(
        state.creatures[enemy.id], KNOCKED
    )
    state = advance(engine, advance(engine, state))
    result = attack(engine, state, enemy.id, weapon="blade")
    assert not has(result.state.creatures[enemy.id], KNOCKED)
    assert any(
        event.get("critical") and event["kind"] == "final_hit"
        for event in result.events
    )


def test_uncanny_dodge_halves_visible_attack_once():
    state, actor, enemy, _ = setup(5)
    engine = CombatEngine(fixed)
    state = advance(engine, state)
    state = attack(engine, state, actor.id, "blade").state
    state = answer(engine, state, rule=DODGE)
    assert state.creatures[actor.id].hp == actor.hp - 3
    assert not state.creatures[actor.id].reactions


def test_stroke_of_luck_can_replace_failed_attack_with_natural_twenty():
    state, actor, enemy, ally = setup(20)
    ally.location = point(8)
    actor.resources[LUCK] = 1
    dice = FixedDice((20, 1), (8, 3), (8, 4))
    engine = CombatEngine(dice)
    state = attack(engine, state, enemy.id).state
    state = answer(engine, state, rule=LUCK)
    assert state.creatures[enemy.id].hp == 109 and state.current.resources[LUCK] == 0
    assert not dice.rolls


def test_assassin_first_turn_advantage_and_death_strike_double_total_damage():
    state, actor, enemy, _ = setup(17, "assassin")
    enemy.saves = {"con": -5}
    dice = FixedDice((20, 3), (20, 16), (8, 4), *((6, 2),) * 9, (20, 5))
    engine = CombatEngine(dice)
    state = attack(engine, state, enemy.id).state
    state = answer(engine, state, rule=SNEAK)
    assert state.creatures[enemy.id].hp == 34
    assert not dice.rolls


def test_assassin_poison_adds_damage_on_failed_repeated_saves_despite_resistance():
    state, actor, enemy, _ = setup(13, "assassin")
    actor.rogue_poisoner_kit = True
    enemy.damage_resistances = ["poison"]
    enemy.saves = {"con": -5}
    engine = CombatEngine(fixed)
    state = attack(engine, state, enemy.id, cunning_strikes=["poison"]).state
    state = answer(engine, state, rule=SNEAK)
    target = state.creatures[enemy.id]
    assert target.hp == 67 and has(target, POISONED)
    assert any(e.option == POISON for e in target.buff)
    state = advance(engine, advance(engine, state))
    assert state.creatures[enemy.id].hp == 59


def test_thief_can_unlock_as_bonus_action_using_reliable_talent_with_tools():
    state, actor, _, _ = setup(7, "thief")
    state.objects["door"] = BattleObject(
        id="door",
        name="锁门",
        location=point(0, 1),
        kind="door",
        condition="locked",
        interaction_dc=17,
    )
    dice = FixedDice((20, 1))
    state = use(
        CombatEngine(dice), state, FAST, targets=["door"], option="unlock"
    ).state
    assert state.objects["door"].condition == "closed"
    assert (
        state.current.actions == 1
        and not state.current.bonus_actions
        and not dice.rolls
    )


def test_thief_reflexes_inserts_a_second_opening_turn_in_initiative_order():
    state, actor, enemy, ally = setup(17, "thief")
    actor.initiative, enemy.initiative, ally.initiative = 20, 12, 7
    engine = CombatEngine(fixed)
    state = use(engine, state, DASH).state
    state = advance(engine, state)
    assert state.current.id == enemy.id and not state.opening_bonus
    state = advance(engine, state)
    assert state.round == 1 and state.current.id == actor.id and state.opening_bonus
    assert state.current.bonus_actions and state.current.actions
    state = advance(engine, state)
    assert state.current.id == ally.id
    state = advance(engine, state)
    assert state.round == 2 and state.current.id == actor.id and not state.opening_bonus


def test_trickster_hand_gives_a_second_trip_target_for_one_die():
    state, actor, enemy, second = setup(13, "arcane-trickster")
    second.side = "enemies"
    enemy.saves = {"dex": -7}
    second.saves = {"dex": -7}
    engine = CombatEngine(fixed)
    state = use(engine, state, HAND, point=second.location).state
    state = advance(engine, advance(engine, advance(engine, state)))
    state = use(engine, state, AIM).state
    state = attack(engine, state, enemy.id, cunning_strikes=["trip"]).state
    state = answer(engine, state, rule=SNEAK)
    state = answer(engine, state, rule=VERSATILE, choice=second.id)
    assert state.creatures[enemy.id].prone and state.creatures[second.id].prone


def test_trickster_hand_cannot_be_cast_in_silence():
    state, actor, enemy, _ = setup(3, "arcane-trickster")
    state.zones.append(
        Zone(
            center=actor.location,
            cells=[actor.location],
            effect=Effect(
                instance_id="quiet", definition_id=SILENCE_ZONE, source_id=enemy.id
            ),
        )
    )
    with pytest.raises(ValueError, match="不能施展法师之手"):
        use(CombatEngine(fixed), state, HAND, point=actor.location)


def test_cunning_withdraw_moves_out_of_reach_without_provoking():
    state, actor, enemy, _ = setup(5)
    engine = CombatEngine(fixed)
    state = attack(engine, state, enemy.id, cunning_strikes=["withdraw"]).state
    state = answer(engine, state, rule=SNEAK)
    state = answer(engine, state, rule=CUNNING + ".withdraw", choice="0,2")
    assert state.pending is None and state.current.location == point(0, 2)
    assert state.creatures[enemy.id].reactions == 1


def test_spell_thief_negates_only_the_rogue_and_lets_it_cast_the_taken_spell():
    state, actor, enemy, ally = setup(17, "arcane-trickster")
    actor.resources[SPELL_THIEF] = 1
    enemy.feature = ["spell.magic-missile"]
    enemy.spell_slots = {"1": 2}
    enemy.saves = {"int": -7}
    engine = CombatEngine(fixed)
    state = advance(engine, state)
    state = use(
        engine,
        state,
        "spell.magic-missile",
        slot=1,
        targets=[actor.id, ally.id, ally.id],
    ).state
    state = answer(engine, state, rule=SPELL_THIEF)
    assert state.creatures[actor.id].hp == actor.hp and state.creatures[ally.id].hp == 5
    assert "spell.magic-missile" in state.creatures[actor.id].rogue_stolen_spells
    assert "spell.magic-missile" in state.current.rogue_blocked_spells
    state = advance(engine, advance(engine, state))
    state = use(
        engine, state, "spell.magic-missile", slot=1, targets=[enemy.id] * 3
    ).state
    assert state.creatures[enemy.id].hp == 105


def test_magical_ambush_uses_invisibility_at_start_of_cast():
    state, actor, enemy, _ = setup(9, "arcane-trickster", "spell.vicious-mockery")
    actor.hidden = Hidden(dc=15, from_ids=[enemy.id])
    enemy.saves = {"wis": 0}
    dice = FixedDice((20, 20), (20, 3), (6, 3), (6, 3))
    state = use(
        CombatEngine(dice), state, "spell.vicious-mockery", targets=[enemy.id]
    ).state
    assert state.creatures[enemy.id].hp == 114 and not dice.rolls


def test_soulknife_homing_spends_only_on_success_and_bonus_blade_uses_d4():
    state, actor, enemy, _ = setup(9, "soulknife")
    actor.resources[DICE] = 2
    dice = FixedDice((20, 3), (8, 5), (6, 3), (20, 8), (20, 16), (4, 2))
    engine = CombatEngine(dice)
    state = attack(engine, state, enemy.id, BLADE).state
    state = answer(engine, state, rule=HOMING)
    state = answer(engine, state, rule=SNEAK, accept=False)
    assert has(state.creatures[enemy.id], VEX)
    state = use(engine, state, BLADE_BONUS, target_id=enemy.id, weapon_id=BLADE).state
    state = answer(engine, state, rule=SNEAK, accept=False)
    assert state.creatures[enemy.id].hp == 107 and state.current.resources[DICE] == 1
    assert not dice.rolls


def test_soulknife_teleport_roll_sets_range_and_veil_ends_on_damage():
    state, actor, enemy, _ = setup(13, "soulknife")
    actor.resources.update({DICE: 2, VEIL: 1})
    dice = FixedDice((10, 1))
    engine = CombatEngine(dice)
    state = use(engine, state, TELEPORT).state
    assert "2,0" in state.decision.target_ids and "3,0" not in state.decision.target_ids
    state = answer(engine, state, rule=TELEPORT, choice="2,0")
    assert state.current.resources[DICE] == 1
    engine = CombatEngine(fixed)
    state = use(engine, state, VEIL).state
    assert invisible(state.current)
    state = advance(engine, advance(engine, advance(engine, state)))
    state = attack(engine, state, enemy.id, BLADE).state
    state = answer(engine, state, rule=SNEAK, accept=False)
    assert not invisible(state.current)


def test_rogue_evasion_zeroes_successful_dexterity_half_damage():
    state, actor, enemy, ally = setup(7)
    enemy.feature = ["spell.fireball"]
    enemy.spell_dc = 16
    enemy.spell_slots = {"3": 1}
    engine = CombatEngine(fixed)
    state = advance(engine, state)
    state = use(engine, state, "spell.fireball", slot=3, point=actor.location).state
    assert state.creatures[actor.id].hp == actor.hp
    assert state.creatures[ally.id].hp == 0


def test_soulknife_opportunity_attack_can_use_blade_alongside_equipped_weapons():
    state, actor, enemy, _ = setup(3, "soulknife")
    engine = CombatEngine(fixed)
    state = advance(engine, state)
    state = use(engine, state, "core.move", path=[point(2)]).state
    assert state.decision.rule_id == OPPORTUNITY and BLADE in state.decision.target_ids
    state = answer(engine, state, rule=OPPORTUNITY, choice=BLADE)
    state = answer(engine, state, rule=SNEAK, accept=False)
    assert state.current.location == point(2) and state.current.hp == 112
    assert not state.creatures[actor.id].reactions


def test_psychic_blade_long_range_uses_disadvantage():
    from app.combat_v2.rogue_paths import BLADE_THROW
    from app.combat_v2.state import HexCell

    state, actor, enemy, ally = setup(3, "soulknife")
    enemy.location = point(15)
    ally.location = point(8)
    state.cells.extend(HexCell(location=point(x)) for x in range(12, 18))
    dice = FixedDice((20, 19), (20, 3))
    result = attack(CombatEngine(dice), state, enemy.id, BLADE_THROW)
    assert any(e["kind"] == "final_miss" for e in result.events)
    assert result.state.creatures[enemy.id].hp == 120 and not dice.rolls


def test_rend_mind_stuns_then_repeats_a_wisdom_save_on_targets_turn_end():
    state, actor, enemy, _ = setup(17, "soulknife")
    actor.resources[REND] = 1
    enemy.saves = {"wis": -4}
    engine = CombatEngine(fixed)
    state = attack(engine, state, enemy.id, BLADE).state
    state = answer(engine, state, rule=SNEAK)
    state = answer(engine, state, rule=REND)
    assert (
        has(state.creatures[enemy.id], "condition.stunned")
        and state.current.resources[REND] == 0
    )
    state = advance(engine, state)
    state.current.saves["wis"] = 10
    state = advance(engine, state)
    assert not has(state.creatures[enemy.id], "condition.stunned")


def test_spell_thief_negates_shared_area_damage_for_only_one_creature():
    state, actor, enemy, ally = setup(17, "arcane-trickster")
    actor.resources[SPELL_THIEF] = 1
    enemy.feature = ["spell.fireball"]
    enemy.spell_slots = {"3": 1}
    enemy.spell_dc = 16
    enemy.saves = {"int": -8}
    engine = CombatEngine(fixed)
    state = advance(engine, state)
    state = use(engine, state, "spell.fireball", slot=3, point=actor.location).state
    state = answer(engine, state, rule=SPELL_THIEF)
    assert state.creatures[actor.id].hp == actor.hp and state.creatures[ally.id].hp == 0
    assert state.creatures[actor.id].rogue_stolen_spells == ["spell.fireball"]


def test_stolen_grease_protection_persists_across_zone_triggers():
    state, actor, enemy, ally = setup(17, "arcane-trickster")
    actor.resources[SPELL_THIEF] = 1
    actor.saves = {"dex": -8}
    enemy.feature = ["spell.grease"]
    enemy.spell_slots = {"1": 1}
    enemy.spell_dc = 19
    enemy.saves = {"int": -8}
    engine = CombatEngine(fixed)
    state = advance(engine, state)
    state = use(engine, state, "spell.grease", slot=1, point=actor.location).state
    state = answer(engine, state, rule=SPELL_THIEF)
    assert not state.creatures[actor.id].prone and actor.id in state.zones[-1].protected
    state = advance(engine, advance(engine, state))
    state = advance(engine, state)
    assert not state.creatures[actor.id].prone


def test_rogue_sheet_supplies_tools_and_real_trickster_slot_progression():
    from app import dnd2024 as dnd
    from app.character_loadout import learn
    from app.combat_v2.party import creature_from_sheet

    pc = dict(
        id="trickster", name="诡术师", hp=20, max_hp=30, ac=14, conditions=[], mode="ai"
    )
    sheet = pc["dnd"] = dnd.make_sheet(pc, "rogue")
    sheet.update(
        level=17,
        subclass="arcane-trickster",
        weapons=["rapier"],
        slots=dnd.slots("rogue", 17, "arcane-trickster"),
        inventory=[
            {"name": "盗贼工具", "quantity": 1},
            {"name": "毒药工具", "quantity": 1},
        ],
    )
    learn(pc, ["magic-missile"])
    sheet["prepared"] = ["magic-missile"]
    unit = creature_from_sheet(pc, point(0))
    assert (
        unit.rogue_subclass == "arcane-trickster"
        and unit.rogue_thieves_tools
        and unit.rogue_poisoner_kit
    )
    assert unit.spell_slots == {"1": 4, "2": 3, "3": 3}
    assert unit.resources[SPELL_THIEF] == 1 and "spell.magic-missile" in unit.feature
    assert unit.saves["wis"] == 6 + (unit.ability_scores["wis"] - 10) // 2
    assert (
        unit.weapons["rapier"].attack_bonus
        == 6 + (unit.ability_scores["dex"] - 10) // 2
    )
