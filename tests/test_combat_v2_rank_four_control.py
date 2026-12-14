"""Fourth-level nightmare and on-hit control spells."""

from app.combat_v2.d20 import test as roll_test
from app.combat_v2.effects import disabled, has
from app.combat_v2.engine import CombatEngine
from app.combat_v2.spells.level_04.control import KILLER, NIGHTMARE, STAGGERING
from app.combat_v2.state import ActionFrame
from test_combat_v2_actions import advance, use
from test_combat_v2_level_one import attack, roll, setup
from test_combat_v2_warlock import answer


def test_phantasmal_killer_repeats_damage_until_target_saves():
    state, caster, enemy, _ = setup(KILLER)
    caster.spell_slots["5"] = 1
    engine = CombatEngine(roll)
    state = use(engine, state, KILLER, slot=5, targets=[enemy.id]).state
    target = state.creatures[enemy.id]
    assert target.hp == 80 and has(target, NIGHTMARE)
    rolls = iter((17, 5))
    result, _ = roll_test(
        CombatEngine(lambda sides: next(rolls)).context(state),
        ActionFrame(id="check", actor_id=target.id), target, "check:athletics",
    )
    assert result == 5
    state = advance(engine, advance(engine, state))
    assert state.creatures[enemy.id].hp == 60
    state = advance(engine, advance(engine, state))
    state.current.saves["wis"] = 10
    state = advance(engine, state)
    assert not has(state.creatures[enemy.id], NIGHTMARE)
    assert state.creatures[enemy.id].hp == 60
    assert state.creatures[caster.id].concentration is None


def test_phantasmal_killer_initial_save_succeeds_for_half_without_nightmare():
    state, caster, enemy, _ = setup(KILLER)
    caster.spell_slots["4"] = 1
    enemy.saves["wis"] = 12
    result = use(CombatEngine(roll), state, KILLER, slot=4, targets=[enemy.id]).state
    assert result.creatures[enemy.id].hp == 92
    assert not has(result.creatures[enemy.id], NIGHTMARE)
    assert result.current.concentration is None


def test_staggering_smite_stuns_until_casters_next_turn_ends():
    state, caster, enemy, _ = setup(STAGGERING)
    caster.spell_slots["4"] = 1
    engine = CombatEngine(roll)
    state = attack(engine, state, enemy.id).state
    state = answer(engine, state, choice="4", rule=STAGGERING)
    target = state.creatures[enemy.id]
    assert target.hp == 77 and disabled(target)
    assert state.current.bonus_actions == 0 and state.current.spell_slots["4"] == 0
    for _ in state.order:
        state = advance(engine, state)
    assert disabled(state.creatures[enemy.id])
    state = advance(engine, state)
    assert not disabled(state.creatures[enemy.id])
