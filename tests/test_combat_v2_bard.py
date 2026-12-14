"""Bard-specific acceptance tests, including changed shared entry points."""

import pytest

from app.combat_v2.bard import (
    COUNTERCHARM,
    CUTTING,
    FONT,
    INSPIRATION,
    INSPIRED,
    PEERLESS,
    VALOR_DEFENSE,
    VALOR_OFFENSE,
)
from app.combat_v2.bard_colleges import (
    AGILE,
    BATTLE_MAGIC,
    BEGUILING,
    CANTRIP,
    CHARMED,
    EVASION,
    MAJESTIC,
    MAJESTY,
    MANTLE,
    MOVEMENT,
    TANDEM,
    UNBREAKABLE,
    UNBROKEN,
)
from app.combat_v2.spells.level_01.command import COMMAND, COMMANDED
from app.combat_v2.spells.level_02.illusions import DUPLICATES, MIRROR
from app.combat_v2.spells.level_09.words import HEAL, KILL
from app.combat_v2.spells.cantrips.effects import MOCKERY, MOCKED
from app.combat_v2.spells.level_02.areas import SILENCE
from app.combat_v2.effects import has
from app.combat_v2.engine import CombatEngine
from app.combat_v2.state import Weapon
from test_combat_v2 import FixedDice
from test_combat_v2_actions import advance, point, scene, use
from test_combat_v2_warlock import answer


def setup(rank, college=None, *spells):
    state, unit, enemy, ally = scene(*spells)
    unit.classes = {"bard": rank}
    unit.bard_college = college
    unit.ability_scores = {"str": 10, "dex": 16, "wis": 12, "cha": 18}
    unit.resources = {INSPIRATION: 4}
    unit.spell_dc = 15
    unit.spell_slots = {str(i): 3 for i in range(1, 10)}
    unit.spell_slot_maxima = unit.spell_slots.copy()
    enemy.hp = enemy.max_hp = 120
    enemy.ac = 15
    enemy.weapons = {
        "blade": Weapon(
            id="blade", attack_bonus=6, damage_sides=8, damage_type="slashing"
        )
    }
    ally.weapons = {
        "rapier": Weapon(
            id="rapier", attack_bonus=3, damage_sides=6, damage_type="piercing"
        )
    }
    return state, unit, enemy, ally


def fixed(sides):
    return 10 if sides == 20 else min(4, sides)


def attack(engine, state, target, weapon="rapier", **options):
    return use(
        engine, state, "core.attack", target_id=target, weapon_id=weapon, **options
    )


def test_inspiration_is_stored_on_ally_then_consumed_after_failed_attack():
    state, unit, enemy, ally = setup(5)
    dice = FixedDice((20, 10), (8, 4), (6, 3))
    engine = CombatEngine(dice)
    state = use(engine, state, INSPIRATION, targets=[ally.id]).state
    assert state.current.resources[INSPIRATION] == 3 and has(
        state.creatures[ally.id], INSPIRED
    )
    state = advance(engine, advance(engine, state))
    state = attack(engine, state, enemy.id).state
    state = answer(engine, state, rule=INSPIRED)
    assert state.creatures[enemy.id].hp == 117 and not has(state.current, INSPIRED)
    assert not dice.rolls


def test_font_spends_a_real_spell_slot_and_recovers_a_use_without_action():
    state, unit, _, _ = setup(5)
    unit.resources[INSPIRATION] = 2
    state = use(CombatEngine(fixed), state, FONT, slot=2).state
    assert state.current.resources[INSPIRATION] == 3
    assert (
        state.current.spell_slots["2"] == 2
        and state.current.actions
        and state.current.bonus_actions
    )


def test_countercharm_rerolls_a_failed_fear_save_with_advantage():
    from app.combat_v2.barbarian_paths import INTIMIDATE, INTIMIDATED

    state, unit, enemy, ally = setup(7)
    enemy.classes = {"barbarian": 14}
    enemy.barbarian_subclass = "berserker"
    enemy.resources[INTIMIDATE] = 1
    dice = FixedDice((20, 4), (20, 3), (20, 20))
    engine = CombatEngine(dice)
    state = advance(engine, state)
    state = use(engine, state, INTIMIDATE, targets=[ally.id]).state
    state = answer(engine, state, rule=COUNTERCHARM)
    assert not has(state.creatures[ally.id], INTIMIDATED)
    assert not state.creatures[unit.id].reactions and not dice.rolls


def test_valor_inspiration_can_turn_incoming_hit_into_miss():
    state, unit, enemy, ally = setup(5, "college-of-valor")
    dice = FixedDice((20, 9), (8, 4))
    engine = CombatEngine(dice)
    state = use(engine, state, INSPIRATION, targets=[ally.id]).state
    state = advance(engine, state)
    state = attack(engine, state, ally.id, weapon="blade").state
    state = answer(engine, state, rule=VALOR_DEFENSE)
    saved = state.creatures[ally.id]
    assert saved.hp == ally.hp and not saved.reactions and not has(saved, INSPIRED)
    assert not dice.rolls


def test_valor_inspiration_can_add_damage_instead():
    state, unit, enemy, ally = setup(3, "valor")
    dice = FixedDice((20, 17), (6, 3), (6, 4))
    engine = CombatEngine(dice)
    state = use(engine, state, INSPIRATION, targets=[ally.id]).state
    state = advance(engine, advance(engine, state))
    state = attack(engine, state, enemy.id).state
    state = answer(engine, state, rule=VALOR_OFFENSE)
    assert state.creatures[enemy.id].hp == 113 and not has(state.current, INSPIRED)


def test_valor_can_replace_either_attack_with_cantrip_and_keep_bonus_weapon_attack():
    state, unit, enemy, _ = setup(14, "valor", MOCKERY)
    enemy.saves = {"wis": -4}
    engine = CombatEngine(lambda sides: 15 if sides == 20 else fixed(sides))
    state = use(engine, state, MOCKERY, targets=[enemy.id], payment=CANTRIP).state
    assert not state.current.actions and state.current.bard_attacks == 1
    assert state.current.bard_used_cantrip and has(state.creatures[enemy.id], MOCKED)
    assert state.current.spell_slots == unit.spell_slots
    with pytest.raises(ValueError):
        use(engine, state, MOCKERY, targets=[enemy.id], payment=CANTRIP)
    state = use(
        engine, state, BATTLE_MAGIC, target_id=enemy.id, weapon_id="rapier"
    ).state
    assert not state.current.bonus_actions and state.current.bard_attacks == 1
    state = attack(engine, state, enemy.id).state
    assert not state.current.bard_attacks
    assert state.creatures[enemy.id].hp == 94


def test_dance_spending_inspiration_opens_an_unarmed_strike_without_another_bonus_action():
    state, unit, enemy, ally = setup(5, "dance")
    engine = CombatEngine(lambda sides: 15 if sides == 20 else fixed(sides))
    state = use(engine, state, INSPIRATION, targets=[ally.id]).state
    state = answer(engine, state, rule=AGILE, choice=enemy.id)
    assert state.creatures[enemy.id].hp == 113 and has(
        state.creatures[ally.id], INSPIRED
    )
    assert state.current.actions == 1 and not state.current.bonus_actions
    assert state.current.resources[INSPIRATION] == 3


def test_tandem_footwork_bonus_applies_to_dancer_and_nearby_ally_only():
    state, unit, enemy, ally = setup(6, "dance")
    dice = FixedDice((8, 6), (20, 10), (20, 10), (20, 10))
    engine = CombatEngine(dice)
    state = engine.roll_initiative(state, state.revision).state
    state = answer(engine, state, rule=TANDEM)
    assert (
        state.creatures[unit.id].initiative == 19
        and state.creatures[ally.id].initiative == 16
    )
    assert state.creatures[enemy.id].initiative == 10 and not dice.rolls


def test_dance_evasion_can_extend_to_an_adjacent_target_of_the_same_effect():
    state, unit, enemy, ally = setup(14, "dance")
    ally.location = point(0, 1)
    enemy.feature = ["spell.fireball"]
    enemy.spell_slots = {"3": 1}
    enemy.spell_dc = 8
    engine = CombatEngine(fixed)
    state = advance(engine, state)
    state = use(engine, state, "spell.fireball", point=point(0), slot=3).state
    state = answer(engine, state, rule=EVASION, choice=None)
    assert state.creatures[unit.id].hp == unit.hp
    assert state.creatures[ally.id].hp == ally.hp


def test_glamour_prepared_mirror_spell_can_charm_then_majesty_forces_a_failed_command():
    state, unit, enemy, _ = setup(6, "glamour", MIRROR)
    unit.resources.update({BEGUILING: 1, MAJESTY: 1})
    enemy.saves = {"wis": -6}
    engine = CombatEngine(fixed)
    state = use(engine, state, MIRROR, slot=2).state
    state = answer(engine, state, rule=BEGUILING, choice=enemy.id)
    state = answer(engine, state, rule=BEGUILING, choice="charmed")
    assert has(state.current, DUPLICATES) and has(state.creatures[enemy.id], CHARMED)
    outcome = use(
        engine,
        state,
        COMMAND,
        slot=1,
        option="grovel",
        payment=MAJESTY,
        targets=[enemy.id],
    )
    assert any(
        event.get("automatic") and event["kind"] == "save" for event in outcome.events
    )
    state = outcome.state
    assert has(state.current, MAJESTIC) and state.current.concentration
    assert state.current.spell_slots["1"] == 3 and not state.current.resources[MAJESTY]
    state = advance(engine, state)
    assert state.current.id == enemy.id and state.current.prone
    assert not state.current.actions and not has(state.current, COMMANDED)


def test_mirror_redirects_an_attack_without_applying_hit_or_miss_damage():
    state, unit, enemy, _ = setup(3, None, MIRROR)
    dice = FixedDice((20, 15), (6, 1), (6, 3), (6, 1))
    engine = CombatEngine(dice)
    state = advance(engine, use(engine, state, MIRROR, slot=2).state)
    state = attack(engine, state, unit.id, weapon="blade").state
    assert state.creatures[unit.id].hp == unit.hp
    assert state.creatures[unit.id].buff[-1].option == "2" and not dice.rolls


def test_cutting_words_can_reduce_a_hit_to_miss_or_reduce_the_rolled_damage():
    for aim, wanted_hp in ((9, 15), (16, 15)):
        state, unit, enemy, ally = setup(6, "lore")
        dice = FixedDice((20, aim), (8, 4), *((8, 4),) if aim == 16 else ())
        engine = CombatEngine(dice)
        state = advance(engine, state)
        state = attack(engine, state, ally.id, "blade").state
        if aim == 16:
            state = answer(engine, state, accept=False, rule=CUTTING)
        state = answer(engine, state, rule=CUTTING)
        assert state.creatures[ally.id].hp == wanted_hp
        assert (
            state.creatures[unit.id].resources[INSPIRATION] == 3
            and not state.creatures[unit.id].reactions
        )
        assert not dice.rolls


@pytest.mark.parametrize("natural, spent", [(10, 1), (6, 0)])
def test_peerless_skill_refunds_the_die_if_the_attack_still_misses(natural, spent):
    state, unit, enemy, _ = setup(14, "lore")
    unit.weapons["rapier"].attack_bonus = 3
    dice = FixedDice((20, natural), (10, 3), *((8, 4),) if spent else ())
    engine = CombatEngine(dice)
    state = attack(engine, state, enemy.id).state
    state = answer(engine, state, rule=PEERLESS)
    assert state.current.resources[INSPIRATION] == 4 - spent and not dice.rolls


def test_creation_words_allow_two_targets_and_apply_existing_word_kill_per_target():
    state, unit, enemy, ally = setup(20, None, KILL, HEAL)
    enemy.hp = 90
    ally.hp = 1
    engine = CombatEngine(fixed)
    state = use(engine, state, HEAL, slot=9, targets=[unit.id, ally.id]).state
    assert state.creatures[ally.id].hp == ally.max_hp
    state = advance(engine, advance(engine, advance(engine, state)))
    state = use(engine, state, KILL, slot=9, targets=[enemy.id, ally.id]).state
    assert state.creatures[enemy.id].dead and state.creatures[ally.id].dead


def test_inspiring_movement_spends_bard_use_and_offers_ally_a_safe_route():
    state, unit, enemy, ally = setup(6, "dance")
    engine = CombatEngine(fixed)
    state = advance(engine, state)
    state = advance(engine, state)
    state = answer(engine, state, rule=MOVEMENT)
    assert state.decision.purpose == "destination"
    state = answer(engine, state, rule=MOVEMENT, choice="0,1")
    assert state.decision.purpose == "choose-ally"
    state = answer(engine, state, rule=MOVEMENT, choice=ally.id)
    destination = state.decision.target_ids[0]
    state = answer(engine, state, rule=MOVEMENT, choice=destination)
    if state.decision:
        state = answer(engine, state, rule=AGILE, accept=False)
    coords = tuple(map(int, destination.split(",")))
    assert state.current.id == ally.id and state.current.location == point(*coords)
    assert state.creatures[unit.id].location == point(0, 1)
    assert state.creatures[unit.id].resources[INSPIRATION] == 3
    assert not state.creatures[unit.id].reactions and not state.decision


def test_mantle_grants_one_shared_temp_hp_roll_and_offers_reaction_move():
    from app.combat_v2.state import BattleState

    state, unit, _, ally = setup(5, "glamour")
    dice = FixedDice((8, 6))
    engine = CombatEngine(dice)
    state = use(engine, state, MANTLE, targets=[ally.id]).state
    state = BattleState.model_validate_json(state.model_dump_json())
    state = answer(engine, state, rule=MANTLE, choice="0,1")
    assert state.creatures[ally.id].location == point(0, 1)
    assert (
        state.creatures[ally.id].temp_hp == 12
        and not state.creatures[ally.id].reactions
    )
    assert state.current.resources[INSPIRATION] == 3 and not dice.rolls


def test_unbreakable_majesty_blocks_only_first_hit_by_the_same_attacker_in_a_turn():
    state, unit, enemy, _ = setup(14, "glamour")
    unit.resources[UNBREAKABLE] = 1
    enemy.classes = {"barbarian": 5}
    dice = FixedDice((20, 20), (20, 2), (20, 20), (8, 4), (8, 4))
    engine = CombatEngine(dice)
    state = use(engine, state, UNBREAKABLE).state
    state = advance(engine, state)
    state = attack(engine, state, unit.id, weapon="blade", reckless=False).state
    assert state.creatures[unit.id].hp == unit.hp
    assert has(state.creatures[unit.id], UNBROKEN)
    state = attack(engine, state, unit.id, weapon="blade", reckless=False).state
    assert state.creatures[unit.id].hp == unit.hp - 8 and not dice.rolls


def test_silence_blocks_verbal_casts_and_delivers_thunder_immunity():
    state, unit, enemy, _ = setup(6, None, SILENCE, "spell.healing-word")
    enemy.location = point(5)
    enemy.spell_slots = {"2": 1}
    enemy.feature = ["spell.shatter"]
    engine = CombatEngine(fixed)
    state = use(engine, state, SILENCE, slot=2, point=unit.location).state
    state = advance(engine, state)
    state = use(engine, state, "spell.shatter", slot=2, point=unit.location).state
    assert state.creatures[unit.id].hp == unit.hp
    state = advance(engine, advance(engine, state))
    with pytest.raises(ValueError, match="声音成分"):
        use(engine, state, "spell.healing-word", slot=1, targets=[unit.id])


def test_cutting_words_reduces_the_shared_area_roll_before_each_save():
    state, unit, enemy, ally = setup(7, "lore")
    enemy.location = point(5)
    enemy.feature = ["spell.fireball"]
    enemy.spell_slots = {"3": 1}
    enemy.spell_dc = 18
    dice = FixedDice(*([(6, 3)] * 8), (8, 4), (20, 3), (20, 20))
    engine = CombatEngine(dice)
    state = advance(engine, state)
    state = use(engine, state, "spell.fireball", slot=3, point=unit.location).state
    state = answer(engine, state, rule=CUTTING)
    assert state.creatures[unit.id].hp == unit.hp - 20
    assert state.creatures[ally.id].hp == ally.hp - 10 and not dice.rolls


def test_command_drop_suspends_held_weapons_through_next_turn_and_then_restores_access():
    from app.combat_v2.actions import combat_weapons

    state, unit, enemy, _ = setup(3, None, COMMAND)
    engine = CombatEngine(fixed)
    state = use(engine, state, COMMAND, slot=1, targets=[enemy.id], option="drop").state
    state = advance(engine, state)
    assert not state.current.actions and not combat_weapons(state.current)
    assert "blade" in state.current.weapons
    state = advance(engine, advance(engine, advance(engine, state)))
    assert state.current.id == enemy.id and "blade" in combat_weapons(state.current)


def test_bard_sheet_restores_pools_and_projects_magical_discoveries_and_valor_training():
    from app import dnd2024 as dnd
    from app.character_loadout import fixed_spells, learn, validate
    from app.combat_v2.party import creature_from_sheet, settle_party
    from app.party_resources import recover

    state, unit, _, _ = setup(6, "lore")
    pc = dict(
        id=unit.id, name="吟游诗人", hp=22, max_hp=30, ac=12, conditions=[], mode="ai"
    )
    s = pc["dnd"] = dnd.make_sheet(pc, "bard")
    s.update(
        level=6,
        subclass="college-of-lore",
        slots=dnd.slots("bard", 6),
        bard_discoveries=["fireball", "guiding-bolt"],
        bard_lore_skills=["arcana"],
    )
    validate(s)
    actor = creature_from_sheet(pc, point(0))
    assert actor.bard_college == "lore"
    assert {"spell.fireball", "spell.guiding-bolt"} <= set(actor.feature)
    assert "arcana" in actor.skill_proficiencies
    actor.resources[INSPIRATION] = 0
    state.creatures[unit.id] = actor
    room = {"characters": [pc], "events": []}
    settle_party(room, state)
    recover(room, pc, "short")
    assert creature_from_sheet(pc, point(0)).resources[INSPIRATION] > 0
    with pytest.raises(ValueError):
        learn(pc, ["fireball"])
    s.update(level=10)
    learn(pc, ["fireball"])
    assert "fireball" in s["known_spells"]
    s.update(level=20, subclass="college-of-valor", weapons=["greatsword"])
    actor = creature_from_sheet(pc, point(0))
    assert {"power-word-heal", "power-word-kill"} <= fixed_spells(s)
    assert (
        actor.weapons["greatsword"].attack_bonus
        == 6 + (actor.ability_scores["str"] - 10) // 2
    )
