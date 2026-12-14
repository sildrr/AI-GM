"""Fourth-level protections through combat action and turn entry points."""

import pytest

from app.combat_v2.effects import drop_concentration, save
from app.combat_v2.engine import CombatEngine
from app.combat_v2.geometry import brightness
from app.combat_v2.spells.level_04.protection import LIFE, PURITY, SHIELD, STONE
from app.combat_v2.state import ActionFrame
from test_combat_v2_actions import advance, point, use
from test_combat_v2_level_one import attack, roll, setup as battle_setup


def setup(spell, **kwargs):
    state, caster, enemy, ally = battle_setup(spell, **kwargs)
    caster.classes = {"cleric" if spell in {LIFE, PURITY} else "wizard": 7}
    caster.spell_slots["4"] = 1
    return state, caster, enemy, ally


def test_stoneskin_halves_magical_slashing_until_concentration_ends():
    state, caster, enemy, ally = setup(STONE)
    ally.location = point(0, 1)
    enemy.weapons["sword"].magical = True
    engine = CombatEngine(roll)
    state = use(engine, state, STONE, slot=4, targets=[ally.id]).state
    state = advance(engine, state)
    state = attack(engine, state, ally.id).state
    assert state.creatures[ally.id].hp == 97
    frame = ActionFrame(id="damage", actor_id=enemy.id)
    context = engine.context(state)
    drop_concentration(context, frame, state.creatures[caster.id])
    context.damage(frame, state.creatures[ally.id], 7, damage_type="slashing")
    assert state.creatures[ally.id].hp == 90


@pytest.mark.parametrize("option, incoming", [("warm", "cold"), ("chill", "fire")])
def test_fire_shield_illuminates_resists_and_retaliates(option, incoming):
    state, caster, enemy, _ = setup(SHIELD)
    state.cells[0].brightness = "dark"
    enemy.weapons["sword"].damage_type = incoming
    engine = CombatEngine(roll)
    state = use(engine, state, SHIELD, slot=4, option=option).state
    assert not state.current.concentration
    assert brightness(state, caster.location) == "bright"
    state = attack(engine, advance(engine, state), caster.id).state
    assert state.creatures[caster.id].hp == 97
    assert state.creatures[enemy.id].hp == 92


def test_aura_of_life_resists_necrotic_and_heals_before_death_save():
    state, caster, enemy, ally = setup(LIFE)
    engine = CombatEngine(roll)
    state = use(engine, state, LIFE, slot=4).state
    context = engine.context(state)
    frame = ActionFrame(id="necrotic", actor_id=enemy.id)
    target = state.creatures[ally.id]
    context.damage(frame, target, 20, damage_type="necrotic")
    assert target.hp == 90
    target.hp = 0
    state = advance(engine, advance(engine, state))
    assert state.current.id == ally.id and state.current.hp == 1
    assert state.current.death_successes == state.current.death_failures == 0
    assert state.creatures[caster.id].concentration


def test_aura_of_purity_grants_advantage_only_for_relevant_saves_in_range():
    state, _, enemy, ally = setup(PURITY, large=True)
    state = use(CombatEngine(roll), state, PURITY, slot=4).state
    target = state.creatures[ally.id]
    target.saves["con"] = 0
    frame = ActionFrame(id="save", actor_id=enemy.id)
    dice = iter((5, 17, 5, 5))
    context = CombatEngine(lambda _sides: next(dice)).context(state)
    assert save(context, frame, target, "con", 15, condition="poisoned")
    assert not save(context, frame, target, "con", 15)
    target.location = point(10)
    assert not save(context, frame, target, "con", 15, condition="poisoned")


def test_aura_of_purity_applies_to_hold_person_through_cast_command():
    from app.combat_v2.effects import has

    state, _, enemy, ally = setup(PURITY)
    enemy.feature = ["spell.hold-person"]
    enemy.spell_slots["2"] = 1
    ally.creature_type = "humanoid"
    ally.saves["wis"] = 0
    dice = iter((5, 17))
    engine = CombatEngine(lambda sides: next(dice))
    state = use(engine, state, PURITY, slot=4).state
    state = advance(engine, state)
    outcome = use(engine, state, "spell.hold-person", slot=2, targets=[ally.id])
    assert any(event["kind"] == "save" and event["success"] for event in outcome.events)
    assert not has(outcome.state.creatures[ally.id], "condition.paralyzed")
