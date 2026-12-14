"""Combat outcomes for the three third-level hazard zones."""

import pytest

from app.combat_v2.actions import step_cost
from app.combat_v2.effects import POISONED, drop_concentration, has
from app.combat_v2.engine import CombatEngine
from app.combat_v2.geometry import brightness, sees_creature
from app.combat_v2.spells.level_03.hazards import HADAR, SLEET, STINK
from app.combat_v2.state import ActionFrame, BattleObject
from test_combat_v2_actions import advance, point, use
from test_combat_v2_level_one import roll, setup


def test_hadar_blocks_light_and_applies_distinct_start_and_end_damage():
    state, caster, enemy, _ = setup(HADAR, large=True)
    enemy.location = point(8)
    caster.classes = {"warlock": 7}
    caster.spell_slots["4"] = 1
    engine = CombatEngine(roll)
    state = use(engine, state, HADAR, slot=4, point=enemy.location, option="acid").state
    assert brightness(state, enemy.location) == "dark"
    assert not sees_creature(state, state.current, state.creatures[enemy.id])
    state = advance(engine, state)
    assert state.current.hp == 92
    state = advance(engine, state)
    assert state.creatures[enemy.id].hp == 80
    context = engine.context(state)
    source = state.creatures[caster.id]
    drop_concentration(context, ActionFrame(id="break", actor_id=source.id), source)
    assert not state.zones
    assert brightness(state, enemy.location) != "dark"


@pytest.mark.parametrize("immune", [False, True])
def test_stinking_cloud_bars_actions_only_on_failed_nonimmune_turn(immune):
    state, _, enemy, _ = setup(STINK, large=True)
    enemy.location = point(8)
    if immune:
        enemy.condition_immunities = ["poisoned"]
    engine = CombatEngine(roll)
    state = use(engine, state, STINK, slot=3, point=enemy.location).state
    assert not sees_creature(state, state.current, state.creatures[enemy.id])
    state = advance(engine, state)
    assert has(state.current, POISONED) is not immune
    if immune:
        assert use(engine, state, "core.dash").state.current.actions == 0
    else:
        with pytest.raises(ValueError, match="臭云术"):
            use(engine, state, "core.dash")
        assert state.current.reactions == 1
    state = advance(engine, state)
    assert not has(state.creatures[enemy.id], POISONED)


def test_sleet_extinguishes_fire_and_knocks_down_first_entrant():
    state, _, enemy, _ = setup(SLEET, large=True)
    enemy.location = point(3)
    state.objects["fire"] = BattleObject(
        id="fire", name="明火", location=point(9), burning=True,
    )
    engine = CombatEngine(roll)
    state = use(engine, state, SLEET, slot=3, point=point(8)).state
    assert not state.objects["fire"].burning
    state = advance(engine, state)
    assert not state.current.prone
    state.current.concentration = "previous-spell"
    assert step_cost(state, state.current, point(3), point(4), 0) == 10
    state = use(engine, state, "core.move", path=[point(4)]).state
    assert state.current.prone and state.current.concentration is None
