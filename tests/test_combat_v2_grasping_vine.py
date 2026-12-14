"""Grasping Vine's attack, persistent origin, and restraints."""

import pytest

from app.combat_v2.effects import drop_concentration, has, speed
from app.combat_v2.engine import CombatEngine
from app.combat_v2.spells.level_04.vine import ESCAPE, GRAPPLE, ORIGIN, RELEASE, STRIKE, VINE
from app.combat_v2.state import ActionFrame, BattleState
from test_combat_v2_actions import advance, point, use
from test_combat_v2_level_one import roll, setup
from test_combat_v2_warlock import turn_to


def test_vine_upcast_holds_two_targets_and_releases_without_cost():
    state, caster, enemy, ally = setup(VINE)
    caster.spell_slots["5"] = 1
    enemy.location, ally.location = point(8), point(4, 2)
    engine = CombatEngine(roll)
    with pytest.raises(ValueError):
        use(engine, state, VINE, slot=5, point=point(1), targets=[enemy.id])
    state = use(engine, state, VINE, slot=5, point=point(4), targets=[enemy.id]).state
    target = state.creatures[enemy.id]
    assert target.hp == 84 and target.location == point(5)
    assert has(target, GRAPPLE) and speed(target) == 0
    assert state.current.bonus_actions == 0 and state.current.actions == 1
    state = BattleState.model_validate_json(state.model_dump_json())
    state = turn_to(engine, advance(engine, state), caster.id)
    state = use(engine, state, STRIKE, targets=[ally.id]).state
    assert has(state.creatures[enemy.id], GRAPPLE) and has(state.creatures[ally.id], GRAPPLE)
    state = use(engine, state, RELEASE, targets=[enemy.id]).state
    assert not has(state.creatures[enemy.id], GRAPPLE) and speed(state.creatures[enemy.id]) > 0
    assert state.current.actions == 1 and state.current.bonus_actions == 0
    drop_concentration(engine.context(state), ActionFrame(id="drop", actor_id=caster.id), state.current)
    assert not has(state.creatures[ally.id], GRAPPLE)
    assert not any(zone.effect.definition_id == ORIGIN for zone in state.zones)


def test_vine_escape_checks_the_dc_and_leaves_the_zone_active():
    state, caster, enemy, _ = setup(VINE)
    caster.spell_slots["4"] = 1
    caster.spell_dc = 12
    enemy.location = point(6)
    engine = CombatEngine(roll)
    state = use(engine, state, VINE, slot=4, point=point(3), targets=[enemy.id]).state
    state = advance(engine, state)
    with pytest.raises(ValueError):
        use(engine, state, ESCAPE, option="stealth", targets=[caster.id])
    state = use(engine, state, ESCAPE, option="athletics", targets=[caster.id]).state
    assert not has(state.current, GRAPPLE) and state.current.actions == 0
    assert state.creatures[caster.id].concentration


def test_vine_remains_after_initial_miss_without_moving_the_target():
    state, caster, enemy, _ = setup(VINE)
    caster.spell_slots["4"] = 1
    enemy.location = point(6)
    enemy.ac = 30
    result = use(
        CombatEngine(roll), state, VINE, slot=4, point=point(3), targets=[enemy.id]
    ).state
    target = result.creatures[enemy.id]
    assert target.location == enemy.location and target.hp == enemy.hp
    assert not has(target, GRAPPLE)
    assert any(zone.effect.definition_id == ORIGIN for zone in result.zones)
    assert result.current.concentration
