"""Control, allegiance and reactions for both Dominate spells."""

import pytest

from app.combat_v2.domination import DOMINATED, MONSTER, MONSTER_DOMINATED, PERSON
from app.combat_v2.effects import drop_concentration, has
from app.combat_v2.engine import Act, Answer, CombatEngine
from app.combat_v2.state import ActionFrame, BattleState
from test_combat_v2_actions import advance, point, use
from test_combat_v2_level_one import attack, roll, setup
from test_combat_v2_warlock import answer


def play_person():
    state, caster, enemy, ally = setup(PERSON)
    caster.spell_slots["5"] = 1
    enemy.creature_type = "humanoid"
    ally.side = enemy.side
    engine = CombatEngine(roll)
    state = use(engine, state, PERSON, slot=5, targets=[enemy.id]).state
    return engine, state, caster, enemy, ally


def test_player_uses_full_turn_and_takes_over_after_save_round_trip():
    engine, state, caster, enemy, ally = play_person()
    state = BattleState.model_validate_json(state.model_dump_json())
    assert has(state.creatures[enemy.id], DOMINATED)
    state = advance(engine, state)
    assert state.current.id == enemy.id
    assert state.current.controller == enemy.controller
    assert state.controller_for(state.current) == caster.controller
    assert set(engine.valid_act(state, enemy.id)) >= {"core.attack", "core.move"}
    strike = Act(
        action_id="core.attack",
        actor_id=enemy.id,
        target_id=ally.id,
        weapon_id="sword",
        revision=state.revision,
    )
    with pytest.raises(PermissionError):
        engine.act(state, enemy.controller, strike)
    with pytest.raises(PermissionError):
        engine.end_turn(state, enemy.controller, state.revision)
    with pytest.raises(ValueError):
        attack(engine, state, caster.id)
    state = engine.act(state, caster.controller, strike).state
    assert state.creatures[ally.id].hp == 93 and not state.current.actions
    state = use(engine, state, "core.move", path=[point(2)]).state
    assert state.current.location == point(2)
    state.current.saves["wis"] = 10
    state = advance(engine, state)
    state = attack(engine, state, enemy.id).state
    assert not has(state.creatures[enemy.id], DOMINATED)
    assert state.creatures[caster.id].concentration is None
    assert state.controller_for(state.creatures[enemy.id]) == enemy.controller
    assert state.allied(state.creatures[enemy.id], state.current)


def test_reaction_belongs_to_current_controller_and_uses_target_budget():
    engine, state, caster, enemy, ally = play_person()
    state = advance(engine, advance(engine, state))
    state = use(engine, state, "core.move", path=[point(2, 1), point(3, 1)]).state
    window = state.decision
    assert window.rule_id == "core.opportunity_attack"
    assert window.owner_id == enemy.id and window.controller == caster.controller
    with pytest.raises(PermissionError):
        engine.answer(
            state,
            enemy.controller,
            Answer(
                window_id=window.id,
                revision=state.revision,
                accept=True,
            ),
        )
    state = answer(engine, state)
    assert state.current.id == ally.id
    assert state.current.hp == 93 and state.current.location == point(3, 1)
    assert state.creatures[enemy.id].reactions == 0
    assert state.creatures[caster.id].reactions == 1


def test_dm_dominates_player_monster_and_loses_control_when_concentration_ends():
    state, player, enemy, ally = setup()
    enemy.feature.extend([PERSON, MONSTER])
    enemy.spell_slots.update({"5": 1, "8": 1})
    enemy.spell_dc = 15
    player.creature_type = "beast"
    ally.location = point(0, 1)
    engine = CombatEngine(roll)
    state = advance(engine, state)
    with pytest.raises(ValueError, match="类人"):
        use(engine, state, PERSON, slot=5, targets=[player.id])
    state = use(engine, state, MONSTER, slot=8, targets=[player.id]).state
    assert has(state.creatures[player.id], MONSTER_DOMINATED)
    state = advance(engine, advance(engine, state))
    assert state.current.id == player.id
    assert state.controller_for(state.current) == enemy.controller
    state = attack(engine, state, ally.id).state
    assert state.creatures[ally.id].hp == 93
    drop_concentration(
        engine.context(state),
        ActionFrame(id="break", actor_id=enemy.id),
        state.creatures[enemy.id],
    )
    assert not has(state.current, MONSTER_DOMINATED)
    assert state.controller_for(state.current) == player.controller
    assert state.allied(state.current, state.creatures[ally.id])
    with pytest.raises(PermissionError):
        engine.end_turn(state, enemy.controller, state.revision)
    assert advance(engine, state).current.id == enemy.id


def test_expiration_returns_control_to_original_owner():
    engine, state, caster, enemy, _ = play_person()
    for _ in range(len(state.order) * 10):
        state = advance(engine, state)
    assert state.round == 11 and state.current.id == caster.id
    assert not has(state.creatures[enemy.id], DOMINATED)
    assert state.controller_for(state.creatures[enemy.id]) == enemy.controller


def test_greater_restoration_ends_monster_domination():
    from app.combat_v2.spells.level_05.effects import RESTORE

    state, caster, enemy, ally = setup(MONSTER)
    caster.spell_slots["8"] = 1
    ally.feature.append(RESTORE)
    ally.spell_slots["5"] = 1
    engine = CombatEngine(roll)
    state = use(engine, state, MONSTER, slot=8, targets=[enemy.id]).state
    state = advance(engine, advance(engine, state))
    state = use(
        engine, state, RESTORE, slot=5, targets=[enemy.id], option="charmed"
    ).state
    assert state.controller_for(state.creatures[enemy.id]) == enemy.controller
    assert state.creatures[caster.id].concentration is None
