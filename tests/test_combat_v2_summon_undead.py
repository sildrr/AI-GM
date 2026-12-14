"""Undead Spirit placement, attacks, and concentration."""

import pytest

from app.combat_v2.effects import POISONED, drop_concentration, has
from app.combat_v2.engine import CombatEngine
from app.combat_v2.paladin import frightened
from app.combat_v2.spells.level_03.undead import FEAR, SUMMON_UNDEAD
from app.combat_v2.state import ActionFrame
from test_combat_v2_actions import advance, point, use
from test_combat_v2_level_one import roll, setup


def summon(form, rank=3):
    state, caster, enemy, ally = setup(SUMMON_UNDEAD, large=True)
    caster.spell_slots[str(rank)] = 1
    ally.location = point(0, 3)
    engine = CombatEngine(roll)
    outcome = use(engine, state, SUMMON_UNDEAD, slot=rank, point=point(1, 1), option=form)
    state = outcome.state
    spirit = state.creatures[state.order[1]]
    assert spirit.summoner == caster.id and spirit.controller == caster.controller
    assert spirit.ac == 11 + rank
    assert state.current.concentration == spirit.summon_cast
    return engine, state, spirit, enemy.id


def test_ghostly_frightens_until_end_of_targets_turn():
    engine, state, spirit, target_id = summon("ghostly")
    assert spirit.natural_flight == 40
    state = advance(engine, state)
    state = use(engine, state, "core.attack", target_id=target_id, weapon_id="ghostly").state
    target = state.creatures[target_id]
    assert target.hp == 90 and frightened(state, target) and has(target, FEAR)
    state = advance(engine, state)
    assert has(state.current, FEAR)
    state = advance(engine, state)
    assert not has(state.creatures[target_id], FEAR)


def test_putrid_aura_and_hit_paralyze_poisoned_target():
    engine, state, _, target_id = summon("putrid", 4)
    state = advance(engine, advance(engine, state))
    assert state.current.id == target_id and has(state.current, POISONED)
    state = advance(engine, advance(engine, state))
    state = advance(engine, state)
    state = use(engine, state, "core.attack", target_id=target_id, weapon_id="putrid").state
    assert has(state.creatures[target_id], "condition.paralyzed")
    state = advance(engine, advance(engine, state))
    assert not has(state.creatures[target_id], "condition.paralyzed")


def test_skeletal_scales_and_disappears_when_concentration_ends():
    engine, state, spirit, target_id = summon("skeletal", 4)
    assert spirit.hp == 30 and spirit.weapons["skeletal"].reach == 150
    caster = state.current
    state.creatures[target_id].location = point(8)
    state = advance(engine, state)
    for _ in range(2):
        state = use(engine, state, "core.attack", target_id=target_id, weapon_id="skeletal").state
    assert state.creatures[target_id].hp == 70
    frame = ActionFrame(id="break", actor_id=caster.id)
    drop_concentration(engine.context(state), frame, state.creatures[caster.id])
    assert state.creatures[spirit.id].hp == 0
