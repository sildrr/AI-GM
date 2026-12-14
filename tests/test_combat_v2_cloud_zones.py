"""Persistent cloud placement, movement, visibility, and exposure."""

import pytest

from app.combat_v2.actions import MOVE, step_cost
from app.combat_v2.cloud_zones import CLOUDKILL, INCENDIARY, PLAGUE, plague_obscures
from app.combat_v2.effects import drop_concentration
from app.combat_v2.engine import CombatEngine
from app.combat_v2.geometry import visible
from app.combat_v2.state import ActionFrame, BattleState
from test_combat_v2_actions import advance, point, use
from test_combat_v2_level_one import roll, setup
from test_combat_v2_warlock import turn_to


def test_cloudkill_drifts_and_can_expose_one_target_once_per_turn():
    state, caster, enemy, ally = setup(CLOUDKILL, large=True)
    caster.spell_slots["6"] = 1
    enemy.location, ally.location = point(10), point(0, 1)
    engine = CombatEngine(roll)
    state = use(engine, state, CLOUDKILL, slot=6, point=point(5)).state
    assert state.creatures[enemy.id].hp == 100
    assert not visible(state, state.current, point(5))
    state = turn_to(engine, advance(engine, state), caster.id)
    assert state.zones[0].center == point(7)
    assert state.creatures[enemy.id].hp == 76
    drop_concentration(engine.context(state), ActionFrame(id="drop", actor_id=caster.id), state.current)
    assert not state.zones and visible(state, state.current, point(5))


def test_insect_plague_triggers_on_creation_and_entry_without_double_damage_at_turn_end():
    state, caster, enemy, ally = setup(PLAGUE, large=True)
    caster.spell_slots["6"] = 1
    enemy.location, ally.location = point(10), point(5, 1)
    ally.saves["con"] = 20
    engine = CombatEngine(roll)
    state = use(engine, state, PLAGUE, slot=6, point=point(5)).state
    assert state.creatures[ally.id].hp == 90
    state = advance(engine, state)
    assert step_cost(state, state.current, point(10), point(9), 0) == 10
    state = use(engine, state, MOVE, path=[point(9)]).state
    assert plague_obscures(state, point(9), 0)
    assert state.current.hp == 80
    state = advance(engine, state)
    assert state.creatures[enemy.id].hp == 80
    assert state.zones[0].center == point(5)


def test_incendiary_cloud_preserves_direction_in_save_and_uses_dexterity():
    state, caster, enemy, ally = setup(INCENDIARY, large=True)
    caster.spell_slots["8"] = 1
    enemy.location, ally.location = point(10), point(0, 1)
    enemy.saves["dex"] = 20
    engine = CombatEngine(roll)
    with pytest.raises(ValueError):
        use(engine, state, INCENDIARY, slot=8, point=point(5), companion_point=point(4))
    state = use(
        engine, state, INCENDIARY, slot=8, point=point(5), companion_point=point(8)
    ).state
    assert state.zones[0].effect.expires_round == state.round + 10
    state = BattleState.model_validate_json(state.model_dump_json())
    state.creatures[caster.id].location = point(12, 2)
    state = turn_to(engine, advance(engine, state), caster.id)
    assert state.zones[0].center == point(7)
    assert state.creatures[enemy.id].hp == 80
