"""Execution of new fourth- and fifth-level area spells."""

from app.combat_v2.actions import step_cost
from app.combat_v2.effects import has
from app.combat_v2.engine import CombatEngine
from app.combat_v2.spells.level_04.areas import ACID, HAIL, ICE_STORM, VITRIOLIC
from test_combat_v2_actions import advance, point, use
from test_combat_v2_level_one import roll, setup


def test_ice_storm_scales_bludgeoning_and_hail_ends_on_casters_next_turn():
    state, caster, enemy, ally = setup(ICE_STORM, large=True)
    caster.spell_slots["5"] = 1
    enemy.location = point(7)
    enemy.damage_resistances = ["cold"]
    ally.location = point(7, 1)
    ally.altitude = 45
    engine = CombatEngine(roll)
    state = use(engine, state, ICE_STORM, slot=5, point=point(7)).state
    assert state.creatures[enemy.id].hp == 80
    assert state.creatures[ally.id].hp == 100
    assert state.zones[0].effect.definition_id == HAIL
    mover = state.creatures[enemy.id]
    assert step_cost(state, mover, point(7), point(8), 0) == 10
    for _ in range(3):
        state = advance(engine, state)
    assert state.zones
    state = advance(engine, state)
    assert not state.zones


def test_vitriolic_sphere_lingers_only_on_failed_save_and_does_not_scale_linger():
    state, caster, enemy, ally = setup(VITRIOLIC, large=True)
    caster.spell_slots["5"] = 1
    enemy.location = point(7)
    ally.location = point(7, 1)
    ally.saves["dex"] = 10
    engine = CombatEngine(roll)
    state = use(engine, state, VITRIOLIC, slot=5, point=enemy.location).state
    assert state.creatures[enemy.id].hp == 52
    assert state.creatures[ally.id].hp == 76
    assert not has(state.creatures[ally.id], ACID)
    state = advance(engine, advance(engine, state))
    assert state.creatures[enemy.id].hp == 32
    assert not has(state.creatures[enemy.id], ACID)


def test_flame_strike_upcasts_both_parts_and_halves_on_success():
    spell = "spell.flame-strike"
    state, caster, enemy, ally = setup(spell, large=True)
    caster.classes = {"cleric": 11}
    caster.spell_slots["6"] = 1
    enemy.location = point(7)
    ally.location = point(7, 1)
    ally.saves["dex"] = 10
    enemy.damage_immunities = ["fire"]
    state = use(CombatEngine(roll), state, spell, slot=6, point=point(7)).state
    assert state.creatures[enemy.id].hp == 76
    assert state.creatures[ally.id].hp == 76
    assert not state.zones
