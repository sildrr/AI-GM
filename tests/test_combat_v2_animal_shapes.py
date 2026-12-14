"""Per-target Animal Shapes, changing form, and ending it."""

import pytest

from app.combat_v2.engine import CombatEngine
from app.combat_v2.spells.level_08.animal_shapes import ANIMAL, CHANGE, END
from app.combat_v2.state import ActionFrame, BattleState
from test_combat_v2_actions import advance, use
from test_combat_v2_level_one import roll, setup
from test_combat_v2_warlock import turn_to


def test_animal_shapes_changes_per_target_and_does_not_replenish_temp_hp():
    state, caster, enemy, ally = setup(ANIMAL)
    ally.ability_scores = {"int": 15, "wis": 17, "cha": 14}
    caster.spell_slots["8"] = 1
    engine = CombatEngine(roll)
    with pytest.raises(ValueError):
        use(engine, state, ANIMAL, slot=8, targets=[ally.id], option="giant-ape")
    with pytest.raises(ValueError):
        use(engine, state, ANIMAL, slot=8, targets=[enemy.id], option="wolf")
    state = use(
        engine, state, ANIMAL, slot=8, targets=[ally.id], shape_choices={ally.id: "wolf"},
    ).state
    wolf = state.creatures[ally.id]
    assert wolf.temp_hp == 11 and wolf.ability_scores["int"] == 15
    assert state.current.concentration is None
    with pytest.raises(ValueError):
        use(engine, state, CHANGE, targets=[ally.id], option="giant-eagle")
    engine.context(state).damage(ActionFrame(id="hit", actor_id=enemy.id), wolf, 4)
    assert wolf.hp == ally.hp and wolf.temp_hp == 7 and wolf.beast_form
    state = BattleState.model_validate_json(state.model_dump_json())
    state = turn_to(engine, advance(engine, state), caster.id)
    state = use(engine, state, CHANGE, targets=[ally.id], option="giant-eagle").state
    eagle = state.creatures[ally.id]
    assert state.current.actions == 0 and state.current.spell_slots["8"] == 0
    assert eagle.beast_form.name == "giant-eagle"
    assert eagle.natural_flight == 80 and eagle.temp_hp == 7
    assert eagle.ability_scores["wis"] == 17


def test_animal_shapes_supports_different_forms_and_voluntary_reversion():
    state, caster, _, ally = setup(ANIMAL)
    caster.spell_slots["8"] = 1
    engine = CombatEngine(roll)
    state = use(
        engine, state, ANIMAL, slot=8, targets=[caster.id, ally.id],
        shape_choices={caster.id: "cat", ally.id: "brown-bear"},
    ).state
    assert state.current.beast_form.name == "cat"
    assert state.creatures[ally.id].beast_form.name == "brown-bear"
    state = turn_to(engine, advance(engine, state), caster.id)
    assert CHANGE in engine.valid_act(state, caster.id)
    state = use(engine, state, CHANGE, targets=[caster.id], option="wolf").state
    assert state.current.beast_form.name == "wolf"
    assert END in engine.valid_act(state, caster.id)
    state = use(engine, state, END).state
    assert state.current.bonus_actions == 0
    assert state.current.beast_form is None and state.current.temp_hp == 0
    assert state.current.weapons == caster.weapons
    assert state.creatures[ally.id].beast_form.name == "brown-bear"



def test_animal_shapes_requires_visible_targets_and_reverts_at_zero_temp_hp():
    state, caster, enemy, ally = setup(ANIMAL)
    caster.spell_slots["8"] = 1
    engine = CombatEngine(roll)
    for cell in state.cells:
        cell.brightness = "dark"
    with pytest.raises(ValueError):
        use(engine, state, ANIMAL, slot=8, targets=[ally.id], option="wolf")
    assert state.current.spell_slots["8"] == 1
    for cell in state.cells:
        cell.brightness = "bright"
    state = use(engine, state, ANIMAL, slot=8, targets=[ally.id], option="wolf").state
    state = BattleState.model_validate_json(state.model_dump_json())
    wolf = state.creatures[ally.id]
    engine.context(state).damage(ActionFrame(id="hit", actor_id=enemy.id), wolf, 13)
    assert wolf.hp == ally.hp - 2 and wolf.temp_hp == 0
    assert wolf.beast_form is None and wolf.weapons == ally.weapons
    state = turn_to(engine, advance(engine, state), caster.id)
    assert CHANGE not in engine.valid_act(state, caster.id)
