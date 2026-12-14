"""Execution of third-level weapon and hit-triggered spells."""

import pytest

from app.combat_v2.actions import combat_weapons
from app.combat_v2.effects import BLINDED
from app.combat_v2.engine import CombatEngine
from app.combat_v2.spells.level_03.weapons import BLINDING, DRAIN, ELEMENTAL, VAMPIRIC
from test_combat_v2_actions import advance, use
from test_combat_v2_level_one import attack, roll, setup
from test_combat_v2_warlock import answer, turn_to


def test_elemental_weapon_upcast_changes_attack_and_adds_typed_damage():
    state, caster, enemy, _ = setup(ELEMENTAL)
    caster.classes = {"druid": 9}
    caster.spell_slots["5"] = 1
    enemy.ac = 19
    engine = CombatEngine(roll)
    state = use(
        engine, state, ELEMENTAL, slot=5, option="fire", secondary_target_id="sword"
    ).state
    weapon = combat_weapons(state.current)["sword"]
    assert weapon.magical and weapon.attack_bonus == 7 and weapon.damage_bonus == 3
    state = turn_to(engine, advance(engine, state), caster.id)
    enemy = state.creatures[enemy.id]
    enemy.damage_resistances = ["fire"]
    state = attack(engine, state, enemy.id).state
    assert state.creatures[enemy.id].hp == 89


def test_elemental_weapon_rejects_magical_weapon_without_spending_slot():
    state, caster, _, _ = setup(ELEMENTAL)
    caster.weapons["sword"].magical = True
    with pytest.raises(ValueError, match="非魔法武器"):
        use(
            CombatEngine(roll), state, ELEMENTAL, slot=3, option="fire",
            secondary_target_id="sword",
        )
    assert caster.actions == 1 and caster.spell_slots["3"] == 2


def test_vampiric_touch_heals_from_damage_after_resistance_and_repeats():
    state, caster, enemy, _ = setup(VAMPIRIC)
    caster.hp = 50
    caster.classes = {"wizard": 5}
    enemy.damage_resistances = ["necrotic"]
    engine = CombatEngine(roll)
    state = use(engine, state, VAMPIRIC, slot=3, targets=[enemy.id]).state
    assert state.current.hp == 53 and state.creatures[enemy.id].hp == 94
    state = turn_to(engine, advance(engine, state), caster.id)
    state = use(engine, state, DRAIN, targets=[enemy.id]).state
    assert state.current.hp == 56 and state.creatures[enemy.id].hp == 88
    assert state.current.spell_slots["3"] == 1


def test_blinding_smite_prompts_on_hit_and_allows_end_turn_save():
    state, caster, enemy, _ = setup(BLINDING)
    caster.classes = {"paladin": 9}
    engine = CombatEngine(roll)
    state = attack(engine, state, enemy.id).state
    state = answer(engine, state, accept=False, rule="spell.divine-smite")
    state = answer(engine, state, choice="3", rule=BLINDING)
    defender = state.creatures[enemy.id]
    assert defender.hp == 81
    assert any(effect.definition_id == BLINDED for effect in defender.buff)
    assert state.current.bonus_actions == 0 and state.current.spell_slots["3"] == 1
    state = advance(engine, state)
    state.current.saves["con"] = 10
    state = advance(engine, state)
    assert not any(effect.definition_id == BLINDED for effect in state.creatures[enemy.id].buff)
