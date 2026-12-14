"""Beacon of Hope's effects on saves and rolled healing."""

from app.combat_v2.effects import drop_concentration, resolve_death_save, save
from app.combat_v2.engine import CombatEngine
from app.combat_v2.spells.level_03.support import HOPE
from app.combat_v2.state import ActionFrame
from test_combat_v2_actions import advance, point, use
from test_combat_v2_level_one import roll, setup


def test_beacon_maximizes_rolled_healing_until_concentration_ends():
    state, caster, _, ally = setup(HOPE)
    ally.feature = ["spell.cure-wounds"]
    ally.spell_slots["1"] = 2
    ally.location = point(0, 1)
    ally.hp = 30
    engine = CombatEngine(roll)
    state = use(engine, state, HOPE, slot=3, targets=[ally.id]).state
    state = advance(engine, advance(engine, state))
    result = use(engine, state, "spell.cure-wounds", slot=1, targets=[ally.id])
    assert result.state.current.hp == 49
    state = result.state
    caster = state.creatures[caster.id]
    drop_concentration(
        engine.context(state), ActionFrame(id="break", actor_id=caster.id), caster
    )
    for _ in state.order:
        state = advance(engine, state)
    state = use(engine, state, "spell.cure-wounds", slot=1, targets=[ally.id]).state
    assert state.current.hp == 60


def test_beacon_grants_advantage_on_wisdom_and_death_saves():
    state, caster, enemy, ally = setup(HOPE)
    state = use(CombatEngine(roll), state, HOPE, slot=3, targets=[ally.id]).state
    target = state.creatures[ally.id]
    target.saves["wis"] = 0
    dice = iter((4, 17, 3, 15))
    context = CombatEngine(lambda sides: next(dice)).context(state)
    assert save(context, ActionFrame(id="save", actor_id=enemy.id), target, "wis", 15)
    target.hp = 0
    resolve_death_save(context, ActionFrame(id="death", actor_id=caster.id), target)
    assert target.death_successes == 1 and target.death_failures == 0
