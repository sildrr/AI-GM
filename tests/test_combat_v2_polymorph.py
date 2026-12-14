"""Reversible combat statistics and temporary hit points from Polymorph."""

import pytest

from app.combat_v2.druid_traits import can_cast
from app.combat_v2.effects import drop_concentration
from app.combat_v2.engine import CombatEngine
from app.combat_v2.spells.level_04.polymorph import POLYMORPH
from app.combat_v2.state import ActionFrame, BattleState
from test_combat_v2_actions import advance, use
from test_combat_v2_level_one import roll, setup


def scene():
    state, caster, target, ally = setup(POLYMORPH)
    caster.spell_slots["4"] = 1
    target.challenge_rating = 1
    target.spell_slots["1"] = 2
    target.feature = ["spell.magic-missile", "spell.shield"]
    target.classes = {"wizard": 3}
    target.armor_worn = True
    ally.hp = 100
    return state, caster, target


def test_polymorph_limits_cr_and_restores_after_damage_exhausts_temp_hp():
    state, caster, target = scene()
    engine = CombatEngine(roll)
    with pytest.raises(ValueError):
        use(engine, state, POLYMORPH, slot=4, targets=[target.id], option="giant-ape")
    state = use(engine, state, POLYMORPH, slot=4, targets=[target.id], option="wolf").state
    state = BattleState.model_validate_json(state.model_dump_json())
    state = advance(engine, state)
    wolf = state.current
    assert wolf.id == target.id and wolf.controller == target.controller
    assert wolf.creature_type == target.creature_type and wolf.side == target.side
    assert wolf.temp_hp == 11 and wolf.hp == target.hp and wolf.max_hp == target.max_hp
    assert set(wolf.weapons) == {"bite"} and not wolf.armor_worn
    assert wolf.spell_slots["1"] == 2 and not can_cast(wolf, "spell.shield")
    assert "spell.magic-missile" not in engine.valid_act(state, wolf.id)
    with pytest.raises(ValueError):
        use(engine, state, "spell.magic-missile", slot=1, targets=[caster.id])
    engine.context(state).damage(ActionFrame(id="hit", actor_id=caster.id), wolf, 15)
    assert wolf.hp == target.hp - 4 and not wolf.temp_hp and not wolf.beast_form
    assert wolf.classes == target.classes and wolf.feature == target.feature
    assert wolf.ac == target.ac and wolf.weapons == target.weapons and wolf.armor_worn
    assert state.creatures[caster.id].concentration is None


def test_polymorph_concentration_end_clears_only_shape_temp_hp():
    state, caster, target = scene()
    engine = CombatEngine(roll)
    state = use(engine, state, POLYMORPH, slot=4, targets=[target.id], option="giant-eagle").state
    eagle = state.creatures[target.id]
    assert eagle.natural_flight == 80 and eagle.temp_hp == 26
    drop_concentration(engine.context(state), ActionFrame(id="drop", actor_id=caster.id), state.current)
    assert eagle.natural_flight == target.natural_flight and eagle.temp_hp == 0
    assert eagle.beast_form is None and eagle.spell_slots == target.spell_slots


def test_polymorph_successful_save_leaves_original_form():
    state, caster, target = scene()
    target.saves["wis"] = 20
    state = use(CombatEngine(roll), state, POLYMORPH, slot=4, targets=[target.id]).state
    assert state.creatures[target.id].beast_form is None
    assert state.current.spell_slots["4"] == 0 and state.current.concentration is None
