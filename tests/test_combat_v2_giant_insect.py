"""Giant Insect forms, multiattack, and timed effects."""

import pytest

from app.combat_v2.effects import POISONED, drop_concentration, has, speed
from app.combat_v2.engine import CombatEngine
from app.combat_v2.spells.level_04.insects import INSECT, SPEW, WEB, WEB_BOLT
from app.combat_v2.state import ActionFrame
from test_combat_v2_actions import advance, point, use
from test_combat_v2_level_one import roll, setup
from test_combat_v2_warlock import turn_to


def summon(form, rank):
    state, caster, enemy, ally = setup(INSECT)
    caster.spell_slots[str(rank)] = 1
    enemy.location, ally.location = point(3), point(0, 2)
    engine = CombatEngine(roll)
    with pytest.raises(ValueError):
        use(engine, state, INSECT, slot=rank, point=enemy.location, option=form)
    state = use(engine, state, INSECT, slot=rank, point=point(1), option=form).state
    state = advance(engine, state)
    assert state.current.summoner == caster.id
    assert state.current.initiative == caster.initiative
    return engine, state, caster.id, enemy.id


def test_wasp_does_three_mixed_damage_attacks_when_cast_at_sixth_level():
    engine, state, _, enemy = summon("wasp", 6)
    assert state.current.hp == 50 and state.current.ac == 17
    assert state.current.natural_flight == 40 and state.current.climb_speed == 40
    state.creatures[enemy].damage_immunities = ["poison"]
    for _ in range(3):
        state = use(engine, state, "core.attack", target_id=enemy, weapon_id="poison-jab").state
    assert state.creatures[enemy].hp == 61
    with pytest.raises(ValueError):
        use(engine, state, "core.attack", target_id=enemy, weapon_id="poison-jab")


def test_spider_web_expires_at_start_of_its_next_turn():
    engine, state, _, enemy = summon("spider", 4)
    spider = state.current.id
    state = use(engine, state, "core.attack", target_id=enemy, weapon_id=WEB_BOLT).state
    assert has(state.creatures[enemy], WEB) and speed(state.creatures[enemy]) == 0
    state = turn_to(engine, advance(engine, state), spider)
    assert not has(state.creatures[enemy], WEB) and speed(state.creatures[enemy]) == 30


def test_centipede_spends_bonus_action_and_concentration_cleanup_removes_venom():
    engine, state, caster, enemy = summon("centipede", 4)
    state = use(engine, state, SPEW, targets=[enemy]).state
    assert state.current.bonus_actions == 0 and state.current.actions == 1
    assert has(state.creatures[enemy], POISONED)
    drop_concentration(
        engine.context(state), ActionFrame(id="cleanup", actor_id=caster), state.creatures[caster]
    )
    assert not has(state.creatures[enemy], POISONED) and not state.current.hp
