"""Evard's Black Tentacles through the combat engine."""

from app.combat_v2.actions import step_cost
from app.combat_v2.effects import drop_concentration, has, speed
from app.combat_v2.engine import CombatEngine
from app.combat_v2.spells.level_04.tentacles import BOUND, ESCAPE, SPELL
from app.combat_v2.state import ActionFrame
from test_combat_v2_actions import advance, point, use
from test_combat_v2_level_one import roll, setup


def prepared(enemy_position):
    state, caster, enemy, _ = setup(SPELL, large=True)
    caster.spell_slots["4"] = 1
    enemy.location = enemy_position
    engine = CombatEngine(roll)
    state = use(engine, state, SPELL, slot=4, point=point(8)).state
    return engine, state, caster.id, enemy.id


def test_initial_hit_and_escape_then_end_of_turn_can_reapply():
    engine, state, _, enemy_id = prepared(point(8))
    enemy = state.creatures[enemy_id]
    assert enemy.hp == 88 and has(enemy, BOUND) and speed(enemy) == 0
    state = advance(engine, state)
    state.current.skills["athletics"] = 10
    state = use(engine, state, ESCAPE).state
    assert not has(state.current, BOUND)
    state = advance(engine, state)
    assert state.creatures[enemy_id].hp == 76 and has(state.creatures[enemy_id], BOUND)


def test_entry_is_difficult_and_saves_once_then_concentration_clears():
    engine, state, caster_id, enemy_id = prepared(point(5))
    state = advance(engine, state)
    assert step_cost(state, state.current, point(5), point(6), 0) == 10
    state = use(engine, state, "core.move", path=[point(6)]).state
    assert state.current.hp == 88 and has(state.current, BOUND)
    state = advance(engine, state)
    assert state.creatures[enemy_id].hp == 88
    caster = state.creatures[caster_id]
    drop_concentration(engine.context(state), ActionFrame(id="break", actor_id=caster_id), caster)
    assert not state.zones and not has(state.creatures[enemy_id], BOUND)
