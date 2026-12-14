"""High-level restraints, damage, and removal with the normal cast command."""

import pytest

from app.combat_v2.effects import has
from app.combat_v2.engine import CombatEngine
from app.combat_v2.spells.level_02.conditions import PARALYZED
from app.combat_v2.spells.level_04.behavior import COMPELLED
from app.combat_v2.spells.level_05.effects import HOLD_MONSTER, RESTORE
from app.combat_v2.spells.level_06.effects import HARM, MAX_HP_LOSS
from app.combat_v2.state import BattleState, CastFrame
from test_combat_v2_actions import advance, point, use
from test_combat_v2_level_one import roll, setup
from test_combat_v2_warlock import turn_to


def test_hold_monster_upcast_and_end_of_turn_wisdom_saves():
    state, caster, enemy, ally = setup(HOLD_MONSTER)
    caster.spell_slots.update({"5": 1, "6": 1})
    enemy.creature_type = "construct"
    ally.creature_type = "beast"
    engine = CombatEngine(roll)
    with pytest.raises(ValueError):
        use(engine, state, HOLD_MONSTER, slot=5, targets=[enemy.id, ally.id])
    state = use(engine, state, HOLD_MONSTER, slot=6, targets=[enemy.id, ally.id]).state
    assert has(state.creatures[enemy.id], PARALYZED) and has(state.creatures[ally.id], PARALYZED)
    state = advance(engine, state)
    state.current.saves["wis"] = 20
    state = advance(engine, state)
    assert not has(state.creatures[enemy.id], PARALYZED)
    assert has(state.current, PARALYZED) and state.creatures[caster.id].concentration
    state.current.saves["wis"] = 20
    state = advance(engine, state)
    assert not has(state.creatures[ally.id], PARALYZED) and state.current.concentration is None


@pytest.mark.parametrize("passed", [False, True])
def test_harm_resisted_damage_and_greater_restoration(passed):
    state, caster, enemy, _ = setup(HARM, RESTORE)
    caster.spell_slots.update({"5": 1, "6": 1})
    enemy.damage_resistances = ["necrotic"]
    if passed:
        enemy.saves["con"] = 20
    engine = CombatEngine(roll)
    state = use(engine, state, HARM, slot=6, targets=[enemy.id]).state
    target = state.creatures[enemy.id]
    assert target.hp == (86 if passed else 72)
    assert target.max_hp == (100 if passed else 72)
    assert has(target, MAX_HP_LOSS) is not passed
    state = BattleState.model_validate_json(state.model_dump_json())
    state = turn_to(engine, advance(engine, state), caster.id)
    state = use(engine, state, RESTORE, slot=5, targets=[enemy.id], option="max-hp").state
    target = state.creatures[enemy.id]
    assert target.max_hp == 100 and not has(target, MAX_HP_LOSS)
    assert target.hp == (86 if passed else 72)


def test_greater_restoration_ends_charm_and_its_concentration():
    from app.combat_v2.effects import buff

    state, caster, enemy, ally = setup(RESTORE)
    caster.spell_slots["5"] = 1
    ally.location = point(0, 1)
    enemy.concentration = "charm"
    engine = CombatEngine(roll)
    charm = CastFrame(id="charm", actor_id=enemy.id, spell_id="spell.compulsion", slot=4)
    buff(engine.context(state), charm, ally, COMPELLED, seconds=60, concentration=True)
    with pytest.raises(ValueError):
        use(engine, state, RESTORE, slot=5, targets=[ally.id], option="poisoned")
    state = use(engine, state, RESTORE, slot=5, targets=[ally.id], option="charmed").state
    assert not has(state.creatures[ally.id], COMPELLED)
    assert state.creatures[enemy.id].concentration is None


def test_life_aura_prevents_harm_from_reducing_max_hp():
    from app.combat_v2.spells.level_04.protection import LIFE

    state, caster, enemy, ally = setup(LIFE, large=True)
    ally.location = point(0, 1)
    caster.spell_slots["4"] = 1
    enemy.feature = [HARM]
    enemy.spell_slots["6"] = 1
    engine = CombatEngine(roll)
    state = use(engine, state, LIFE, slot=4).state
    state = advance(engine, state)
    result = use(engine, state, HARM, slot=6, targets=[ally.id])
    assert result.state.creatures[ally.id].hp == 72
    assert result.state.creatures[ally.id].max_hp == 100
    assert not has(result.state.creatures[ally.id], MAX_HP_LOSS)
    assert not any(event["kind"] == "max_hp_reduced" for event in result.events)
