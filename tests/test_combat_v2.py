"""Acceptance tests for the independent combat kernel."""

import pytest

from app.combat_v2.actions import ATTACK
from app.combat_v2.content import (
    CRITICAL,
    PRECISION,
    SNEAK,
    SUPERIORITY,
)
from app.combat_v2.engine import Act, Answer, CombatEngine
from app.combat_v2.spells.level_01.effects import SHIELD, SHIELD_BUFF
from app.combat_v2.state import BattleState, Creature, HexCell, Position, Weapon


class FixedDice:
    def __init__(self, *rolls):
        self.rolls = list(rolls)

    def __call__(self, sides):
        expected, result = self.rolls.pop(0)
        assert sides == expected
        return result


def battlefield():
    positions = [Position(x=0, y=0), Position(x=1, y=0), Position(x=1, y=1)]
    left, right, nearby = positions
    fighter = Creature(
        id="fighter",
        name="战斗大师",
        controller="player",
        side="party",
        location=left,
        hp=30,
        max_hp=30,
        ac=16,
        classes={"fighter": 3, "rogue": 1},
        feature=[PRECISION, SNEAK],
        resources={SUPERIORITY: 2},
        weapons={
            "rapier": Weapon(id="rapier", finesse=True, attack_bonus=5, damage_bonus=3)
        },
    )
    wizard = Creature(
        id="wizard",
        name="法师",
        controller="dm",
        side="enemies",
        location=right,
        hp=20,
        max_hp=20,
        ac=15,
        feature=[SHIELD],
        spell_slots={"1": 2},
    )
    ally = Creature(
        id="ally",
        name="盟友",
        controller="ally",
        side="party",
        location=nearby,
        hp=15,
        max_hp=15,
        ac=13,
    )
    units = (fighter, wizard, ally)
    return BattleState(
        id="acceptance",
        order=[unit.id for unit in units],
        creatures={unit.id: unit for unit in units},
        cells=[HexCell(location=position) for position in positions],
    )


def attack(engine, state):
    return engine.act(
        state,
        "player",
        Act(
            action_id=ATTACK,
            actor_id="fighter",
            target_id="wizard",
            weapon_id="rapier",
            revision=state.revision,
        ),
    )


def answer(engine, state, controller, accept=True):
    return engine.answer(
        state,
        controller,
        Answer(
            window_id=state.pending.window.id, accept=accept, revision=state.revision
        ),
    )


def decline_sneak_attack(engine, state):
    window = state.decision
    assert window and window.rule_id == SNEAK
    return answer(engine, state, window.controller, accept=False)


def test_precision_then_shield_ends_in_miss_and_survives_json_resume():
    dice = FixedDice((20, 8), (8, 3))
    engine = CombatEngine(dice)
    before = battlefield()
    assert ATTACK in engine.valid_act(before, "fighter")
    first = attack(engine, before)
    assert first.state.pending.window.rule_id == PRECISION
    assert first.state.pending.frame.total == 13
    assert before.creatures["fighter"].actions == 1
    assert engine.valid_act(first.state, "fighter") == []

    restored = BattleState.model_validate_json(first.state.model_dump_json())
    with pytest.raises(PermissionError):
        answer(CombatEngine(dice), restored, "dm")
    precise = answer(CombatEngine(dice), restored, "player")
    assert precise.state.pending.window.rule_id == SHIELD
    assert precise.state.pending.frame.total == 16
    assert precise.state.pending.frame.id == first.state.pending.frame.id
    assert precise.state.creatures["fighter"].resources[SUPERIORITY] == 1

    restored = BattleState.model_validate_json(precise.state.model_dump_json())
    reply = Answer(
        window_id=restored.pending.window.id, accept=True, revision=restored.revision
    )
    final = CombatEngine(dice).answer(restored, "dm", reply)
    with pytest.raises(ValueError, match="revision"):
        engine.answer(final.state, "dm", reply)
    assert final.state.pending is None
    fighter, wizard = (final.state.creatures[key] for key in ("fighter", "wizard"))
    assert fighter.actions == 0 and fighter.resources[SUPERIORITY] == 1
    assert wizard.reactions == 0 and wizard.spell_slots == {"1": 1}
    assert wizard.hp == 20 and wizard.buff[0].definition_id == SHIELD_BUFF
    assert f"{SNEAK}:fighter" not in final.state.used_this_turn
    events = first.events + precise.events + final.events
    assert [
        (event["sides"], event["value"]) for event in events if event["kind"] == "roll"
    ] == [(20, 8), (8, 3)]
    assert [
        (event["rule_id"], event["hit"])
        for event in events
        if event["kind"] == "attack_rejudged"
    ] == [
        (PRECISION, True),
        (SHIELD, False),
    ]
    assert events[-1]["kind"] == "final_miss"
    assert not any(
        event.get("rule_id") == SNEAK or event["kind"] == "damage" for event in events
    )
    assert not dice.rolls

    assert engine.context(final.state).armor_class(wizard) == 20
    next_turn = engine.end_turn(final.state, "player", final.state.revision)
    assert engine.context(next_turn.state).armor_class(next_turn.state.current) == 15


def test_declining_shield_opens_sneak_only_after_final_hit():
    dice = FixedDice((20, 8), (8, 3), (8, 4), (6, 2))
    engine = CombatEngine(dice)
    strike = attack(engine, battlefield())
    precise = answer(engine, strike.state, "player")
    final_hit = answer(engine, precise.state, "dm", accept=False)
    assert final_hit.state.pending.window.rule_id == SNEAK
    assert final_hit.events[-1]["kind"] == "final_hit"
    done = answer(engine, final_hit.state, "player")
    assert done.state.creatures["wizard"].hp == 11
    assert done.state.creatures["wizard"].spell_slots["1"] == 2
    assert done.state.creatures["wizard"].reactions == 1
    assert not dice.rolls


def test_champion_uses_registered_modifier_on_the_same_attack():
    dice = FixedDice((20, 19), (8, 1), (8, 2))
    engine = CombatEngine(dice)
    state = battlefield()
    state.current.feature = [CRITICAL]
    state.creatures["wizard"].feature = []
    state.creatures["wizard"].ac = 30
    result = attack(engine, state)
    assert next(event for event in result.events if event["kind"] == "final_hit")[
        "critical"
    ]
    settled = decline_sneak_attack(engine, result.state)
    assert settled.state.creatures["wizard"].hp == 14
    assert not dice.rolls


def test_invalid_target_and_pending_command_preserve_state():
    dice = FixedDice((20, 8))
    engine = CombatEngine(dice)
    state = battlefield()
    before = state.model_dump()
    with pytest.raises(ValueError, match="legal target"):
        engine.act(
            state,
            "player",
            Act(
                action_id=ATTACK,
                actor_id="fighter",
                target_id="ally",
                weapon_id="rapier",
                revision=0,
            ),
        )
    assert state.model_dump() == before
    first = attack(engine, state)
    with pytest.raises(ValueError, match="pending"):
        attack(engine, first.state)
    declined = answer(engine, first.state, "player", accept=False)
    assert declined.events[-1]["kind"] == "final_miss"
    assert declined.state.creatures["fighter"].resources[SUPERIORITY] == 2
