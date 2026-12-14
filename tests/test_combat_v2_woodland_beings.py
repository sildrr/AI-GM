"""Movement, damage and Disengage from Conjure Woodland Beings."""

import pytest

from app.combat_v2.actions import MOVE
from app.combat_v2.effects import drop_concentration
from app.combat_v2.engine import CombatEngine
from app.combat_v2.spells.level_04.auras import WOODLAND, WOODLAND_DISENGAGE
from app.combat_v2.state import ActionFrame
from test_combat_v2_actions import advance, point, use
from test_combat_v2_level_one import roll, setup
from test_combat_v2_warlock import answer


def test_woodland_aura_enters_creature_space_and_shares_turn_limit():
    state, caster, enemy, ally = setup(WOODLAND)
    caster.spell_slots["5"] = 1
    enemy.location, ally.location = point(4), point(8)
    engine = CombatEngine(roll)
    state = use(engine, state, WOODLAND, slot=5).state
    state = use(engine, state, MOVE, path=[point(1), point(2), point(3)]).state
    assert state.decision.subject_id == enemy.id
    state = answer(engine, state, rule=WOODLAND)
    assert state.current.location == point(3) and state.creatures[enemy.id].hp == 76
    state = advance(engine, state)
    if state.decision:
        assert state.decision.subject_id == caster.id
        state = answer(engine, state, accept=False, rule=WOODLAND)
    assert state.current.id == enemy.id
    state.current.saves["wis"] = 20
    state = advance(engine, state)
    assert state.decision.subject_id == enemy.id
    state = answer(engine, state, rule=WOODLAND)
    assert state.creatures[enemy.id].hp == 64


def test_woodland_entry_and_bonus_disengage_require_active_concentration():
    state, caster, enemy, ally = setup(WOODLAND)
    caster.spell_slots["4"] = 1
    enemy.location, ally.location = point(4), point(8)
    engine = CombatEngine(roll)
    with pytest.raises(ValueError):
        use(engine, state, WOODLAND_DISENGAGE)
    state = use(engine, state, WOODLAND, slot=4).state
    state = use(engine, state, WOODLAND_DISENGAGE).state
    assert not state.current.bonus_actions and f"disengage:{caster.id}" in state.used_this_turn
    state = advance(engine, state)
    if state.decision:
        state = answer(engine, state, accept=False, rule=WOODLAND)
    state = use(engine, state, MOVE, path=[point(3), point(2), point(1)]).state
    assert state.decision.subject_id == enemy.id
    state = answer(engine, state, rule=WOODLAND)
    assert state.current.hp == 80
    drop_concentration(
        engine.context(state), ActionFrame(id="cleanup", actor_id=caster.id),
        state.creatures[caster.id],
    )
    state = advance(engine, state)
    assert state.decision is None
