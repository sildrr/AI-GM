"""Fourth-level offensive auras and their combat outcomes."""

from app.combat_v2.actions import step_cost
from app.combat_v2.effects import BLINDED, has
from app.combat_v2.engine import CombatEngine
from app.combat_v2.geometry import brightness
from app.combat_v2.spells.level_04.auras import ELEMENTALS, MOON
from test_combat_v2_actions import advance, point, use
from test_combat_v2_level_one import attack, roll, setup
from test_combat_v2_warlock import answer, turn_to


def test_minor_elementals_upcast_damage_selection_and_difficult_ground():
    state, caster, enemy, ally = setup(ELEMENTALS)
    caster.spell_slots["5"] = 1
    enemy.damage_immunities = ["acid"]
    engine = CombatEngine(roll)
    state = use(engine, state, ELEMENTALS, slot=5).state
    assert step_cost(state, state.creatures[enemy.id], point(1), point(2), 0) == 10
    assert step_cost(state, state.creatures[ally.id], point(1, 1), point(0, 1), 0) == 5
    state = turn_to(engine, advance(engine, state), caster.id)
    state = attack(engine, state, enemy.id).state
    state = answer(engine, state, choice="fire", rule=ELEMENTALS)
    assert state.creatures[enemy.id].hp == 81


def test_fount_illuminates_resists_and_can_blind_damage_source():
    state, caster, enemy, _ = setup(MOON)
    caster.spell_slots["4"] = 1
    caster.saves["con"] = 10
    state.cells[0].brightness = "dark"
    enemy.weapons["sword"].damage_type = "radiant"
    engine = CombatEngine(roll)
    state = use(engine, state, MOON, slot=4).state
    assert brightness(state, state.current.location) == "bright"
    state = attack(engine, advance(engine, state), caster.id).state
    state = answer(engine, state, rule=MOON)
    assert state.creatures[caster.id].hp == 97
    assert state.creatures[caster.id].reactions == 0
    assert has(state.creatures[enemy.id], BLINDED)
    state = turn_to(engine, advance(engine, state), caster.id)
    state = attack(engine, state, enemy.id).state
    assert state.creatures[enemy.id].hp == 85
    state = advance(engine, state)
    assert not has(state.creatures[enemy.id], BLINDED)
