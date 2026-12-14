"""Fourth-level freedom of movement through the combat command interface."""

import pytest

from app.combat_v2.actions import MOVE, step_cost
from app.combat_v2.effects import buff, clear_matching, disabled, has, speed
from app.combat_v2.engine import CombatEngine
from app.combat_v2.monk import GRAPPLE
from app.combat_v2.spells.level_03.conditions import SLOW, SLOWED
from app.combat_v2.spells.level_04.freedom import EFFECT, ESCAPE, FREEDOM
from app.combat_v2.state import ActionFrame, CastFrame
from test_combat_v2_actions import advance, point, use
from test_combat_v2_level_one import roll, setup


def test_freedom_upcast_requires_willing_touch_targets_and_ignores_terrain():
    state, caster, enemy, ally = setup(FREEDOM)
    ally.location = point(0, 1)
    caster.spell_slots.update({"4": 1, "5": 1})
    engine = CombatEngine(roll)
    with pytest.raises(ValueError):
        use(engine, state, FREEDOM, slot=4, targets=[caster.id, ally.id])
    with pytest.raises(ValueError):
        use(engine, state, FREEDOM, slot=5, targets=[enemy.id])
    state = use(engine, state, FREEDOM, slot=5, targets=[caster.id, ally.id]).state
    assert state.current.spell_slots["5"] == 0
    assert all(has(state.creatures[unit.id], EFFECT) for unit in (caster, ally))
    assert state.current.concentration is None
    for cell in state.cells:
        if cell.location == point(0, 1):
            cell.surface = "difficult"
        elif cell.location == point(0, 2):
            cell.surface = "water"
    assert step_cost(state, state.creatures[ally.id], point(0, 1), point(0, 2), 0) == 5
    state.creatures[ally.id].location = point(1, 2)
    assert step_cost(state, state.current, point(0), point(0, 1), 0) == 5


def test_freedom_prevents_spell_paralysis_and_preserves_slow_nonmovement_effects():
    state, caster, enemy, _ = setup(FREEDOM)
    caster.spell_slots["4"] = 1
    enemy.feature = ["spell.hold-person"]
    enemy.spell_slots["2"] = 1
    enemy.spell_dc = 25
    caster.creature_type = "humanoid"
    engine = CombatEngine(roll)
    state = use(engine, state, FREEDOM, slot=4, targets=[caster.id]).state
    state = advance(engine, state)
    result = use(engine, state, "spell.hold-person", slot=2, targets=[caster.id])
    caster = result.state.creatures[caster.id]
    assert any(event["kind"] == "buff_blocked" for event in result.events)
    assert not disabled(caster)
    context = engine.context(result.state)
    frame = CastFrame(id="slow", actor_id=enemy.id, spell_id=SLOW, slot=3)
    buff(context, frame, caster, SLOWED, seconds=60)
    assert has(caster, SLOWED) and speed(caster) == caster.speed
    clear_matching(context, frame, caster, lambda effect: effect.definition_id == EFFECT)
    assert speed(caster) == caster.speed // 2


def test_freedom_escapes_physical_grapple_for_five_feet_without_action_or_roll():
    state, caster, enemy, _ = setup(FREEDOM)
    caster.spell_slots["4"] = 1
    enemy.classes = {"monk": 1}
    engine = CombatEngine(lambda _sides: pytest.fail("escape must not roll"))
    frame = ActionFrame(id="grapple", actor_id=enemy.id)
    buff(engine.context(state), frame, caster, GRAPPLE, dc=15)
    state = use(engine, state, FREEDOM, slot=4, targets=[caster.id]).state
    assert state.current.movement == 0 and state.current.actions == 0
    with pytest.raises(ValueError):
        use(engine, state, ESCAPE, targets=[caster.id])
    state = use(engine, state, ESCAPE, targets=[enemy.id]).state
    assert state.current.actions == 0 and state.current.movement_spent == 5
    assert not has(state.current, GRAPPLE)
    state = use(engine, state, MOVE, path=[point(0, 1)]).state
    assert state.current.movement_spent == 10
