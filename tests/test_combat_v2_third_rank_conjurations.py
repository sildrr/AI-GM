"""Execution and continuation of the third-level conjuration spells."""

import pytest

from app.combat_v2.effects import drop_concentration, save
from app.combat_v2.engine import CombatEngine
from app.combat_v2.spells.level_03.conjurations import ANIMALS, BOLT, LIGHTNING, MOVE_PACK
from app.combat_v2.state import ActionFrame, BattleState
from test_combat_v2_actions import advance, point, use
from test_combat_v2_level_one import roll, setup
from test_combat_v2_warlock import answer, turn_to


def test_call_lightning_preserves_storm_and_upcast_on_subsequent_bolt():
    state, caster, enemy, _ = setup(LIGHTNING, large=True)
    caster.classes = {"druid": 7}
    caster.spell_slots["4"] = 2
    enemy.location = point(7)
    state.stormy = True
    engine = CombatEngine(roll)
    with pytest.raises(ValueError, match="风暴云"):
        use(engine, state, LIGHTNING, slot=4, point=enemy.location, altitude=0)
    state = use(engine, state, LIGHTNING, slot=4, point=enemy.location).state
    assert state.creatures[enemy.id].hp == 80
    assert state.current.spell_slots["4"] == 1
    state = BattleState.model_validate_json(state.model_dump_json())
    state = turn_to(engine, advance(engine, state), caster.id)
    state = use(engine, state, BOLT, point=enemy.location).state
    assert state.creatures[enemy.id].hp == 60
    assert state.current.spell_slots["4"] == 1 and state.current.actions == 0
    source = state.current
    drop_concentration(engine.context(state), ActionFrame(id="drop", actor_id=source.id), source)
    assert not state.zones


def test_pack_movement_prompts_only_after_moving_and_resumes_once():
    state, caster, enemy, _ = setup(ANIMALS, large=True)
    caster.classes = {"druid": 5}
    enemy.location = point(8)
    engine = CombatEngine(roll)
    state = use(engine, state, ANIMALS, slot=3, point=point(5)).state
    with pytest.raises(ValueError, match="本回合移动"):
        use(engine, state, MOVE_PACK, point=point(6))
    state = use(engine, state, "core.move", path=[point(0, 1)]).state
    state = use(engine, state, MOVE_PACK, point=point(6)).state
    assert state.decision.subject_id == enemy.id
    state = answer(engine, state, rule=ANIMALS)
    assert state.creatures[enemy.id].hp == 88 and state.zones[0].center == point(6)
    with pytest.raises(ValueError, match="一次"):
        use(engine, state, MOVE_PACK, point=point(7))
    state = advance(engine, state)
    state = advance(engine, state)
    assert state.decision.subject_id == enemy.id
    state = answer(engine, state, accept=False, rule=ANIMALS)
    assert state.creatures[enemy.id].hp == 88


def test_pack_grants_strength_save_advantage_to_its_caster():
    state, caster, enemy, _ = setup(ANIMALS)
    engine = CombatEngine(roll)
    state = use(engine, state, ANIMALS, slot=3, point=point(0, 1)).state
    caster = state.creatures[caster.id]
    caster.saves["str"] = 0
    rolls = iter([5, 16])
    context = CombatEngine(lambda _sides: next(rolls)).context(state)
    assert save(context, ActionFrame(id="save", actor_id=enemy.id), caster, "str", 15)
