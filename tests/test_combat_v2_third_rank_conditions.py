"""Third-level curses and action restrictions."""

import pytest

from app.combat_v2.effects import has, speed
from app.combat_v2.engine import CombatEngine
from app.combat_v2.spells.level_03.conditions import CURSE, CURSED, SLOW, SLOWED
from test_combat_v2_actions import advance, point, use
from test_combat_v2_level_one import attack, roll, setup
from test_combat_v2_warlock import turn_to


def test_upcast_curse_adds_damage_without_replacing_concentration():
    state, caster, enemy, _ = setup(CURSE, "spell.bless")
    caster.classes = {"cleric": 9}
    caster.spell_slots["5"] = 1
    engine = CombatEngine(roll)
    state = use(engine, state, "spell.bless", slot=1, targets=[caster.id]).state
    concentration = state.current.concentration
    state = turn_to(engine, advance(engine, state), caster.id)
    state = use(engine, state, CURSE, slot=5, targets=[enemy.id], option="damage").state
    assert state.current.concentration == concentration
    assert has(state.creatures[enemy.id], CURSED)
    state = turn_to(engine, advance(engine, state), caster.id)
    state = attack(engine, state, enemy.id).state
    assert state.creatures[enemy.id].hp == 89


def test_slow_limits_attack_and_clears_on_successful_repeat_save():
    state, caster, enemy, _ = setup(SLOW, large=True)
    caster.classes = {"wizard": 5}
    caster.saves["con"] = 10
    enemy.classes = {"fighter": 5}
    engine = CombatEngine(roll)
    state = use(engine, state, SLOW, slot=3, point=point(1), targets=[enemy.id]).state
    state = advance(engine, state)
    assert has(state.current, SLOWED) and speed(state.current) == 15
    assert state.current.reactions == 0
    state = attack(engine, state, caster.id).state
    with pytest.raises(ValueError, match="只能|一次"):
        attack(engine, state, caster.id)
    state.current.saves["wis"] = 10
    state = advance(engine, state)
    assert not has(state.creatures[enemy.id], SLOWED)
    assert state.creatures[caster.id].concentration is None


def test_slow_failed_somatic_spell_spends_action_and_slot():
    state, _, enemy, _ = setup(SLOW)
    enemy.feature = ["spell.magic-missile"]
    engine = CombatEngine(lambda sides: 1 if sides == 4 else roll(sides))
    state = use(engine, state, SLOW, slot=3, point=point(1), targets=[enemy.id]).state
    state = advance(engine, state)
    result = use(engine, state, "spell.magic-missile", slot=1, targets=["fighter"] * 3)
    assert any(event["kind"] == "spell_failed" for event in result.events)
    assert result.state.current.actions == 0
    assert result.state.current.spell_slots["1"] == 1
    assert result.state.creatures["fighter"].hp == 100
