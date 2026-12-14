"""Control spells that direct a creature's turn."""

import pytest

from app.combat_v2.effects import has
from app.combat_v2.engine import CombatEngine
from app.combat_v2.spells.level_04.behavior import COMPELLED, COMPULSION, CONFUSED, CONFUSION, DIRECT
from app.combat_v2.state import BattleState
from test_combat_v2_actions import advance, point, use
from test_combat_v2_level_one import roll, setup


def test_compulsion_direction_survives_save_and_moves_before_repeat_save():
    state, caster, enemy, ally = setup(COMPULSION)
    caster.spell_slots["4"] = 1
    enemy.location, ally.location = point(3, 1), point(1)
    engine = CombatEngine(roll)
    with pytest.raises(ValueError):
        use(engine, state, DIRECT, point=point(6))
    state = use(engine, state, COMPULSION, slot=4, targets=[enemy.id]).state
    assert has(state.creatures[enemy.id], COMPELLED)
    state = use(engine, state, DIRECT, point=point(6)).state
    assert state.current.bonus_actions == 0
    state = BattleState.model_validate_json(state.model_dump_json())
    state.creatures[enemy.id].saves["wis"] = 20
    state = advance(engine, state)
    assert state.current.id == enemy.id and state.current.location.x > 3
    assert state.current.actions == 1 and state.current.movement == 0
    assert not has(state.current, COMPELLED) and state.creatures[caster.id].concentration is None


@pytest.mark.parametrize("behavior", [1, 5, 7, 9])
def test_confusion_turn_table_and_end_of_turn_save(behavior):
    state, caster, enemy, ally = setup(CONFUSION)
    caster.spell_slots["5"] = 1
    enemy.location, ally.location = point(5), point(4)
    ally.side = enemy.side
    ally.saves["wis"] = 20
    engine = CombatEngine(lambda sides: behavior if sides == 10 else 2 if sides == 4 else roll(sides))
    state = use(engine, state, CONFUSION, slot=5, point=point(8)).state
    assert has(state.creatures[enemy.id], CONFUSED)
    assert not has(state.creatures[ally.id], CONFUSED)
    state = advance(engine, state)
    assert state.current.bonus_actions == 0 and state.current.reactions == 0
    if behavior == 1:
        assert state.current.location.x > 5
    else:
        assert state.current.location == point(5)
    if behavior == 7:
        assert state.creatures[ally.id].hp < ally.hp
    else:
        assert state.creatures[ally.id].hp == ally.hp
    assert state.current.actions == int(behavior == 9)
    assert (state.current.movement > 0) == (behavior == 9)
    state.current.saves["wis"] = 20
    state = advance(engine, state)
    assert not has(state.creatures[enemy.id], CONFUSED)
