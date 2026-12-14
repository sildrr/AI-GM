"""Targeted coverage for all eight weapon masteries and affected attack paths."""

import pytest

from app.combat_v2.actions import LIGHT_ATTACK, MOVE
from app.combat_v2.content import PRECISION, SUPERIORITY
from app.combat_v2.effects import SLOW
from app.combat_v2.engine import Answer, CombatEngine
from app.combat_v2.spells.level_01.effects import SHIELD
from app.combat_v2.state import BattleObject, BattleState, Creature, Weapon
from app.combat_v2.weapon_mastery import CLEAVE_WINDOW, SAP, VEX

from test_combat_v2 import FixedDice, answer, decline_sneak_attack
from test_combat_v2_actions import advance, point, scene, use
from test_combat_v2_concentration import next_round


def armed(base, **kwargs):
    state, actor, enemy, ally = scene()
    actor.ability_scores["str"] = 16
    actor.classes["fighter"] = 5
    actor.weapons = {
        "main": Weapon(
            id="main", base_id=base, attack_bonus=5, damage_bonus=3, **kwargs
        )
    }
    actor.mastered_weapons = [base]
    return state, actor, enemy, ally


def strike(
    engine, state, target="wizard", weapon="main", action="core.attack", **kwargs
):
    return use(engine, state, action, target_id=target, weapon_id=weapon, **kwargs)


def test_graze_waits_for_precision_and_shield_then_uses_only_ability_modifier():
    state, actor, enemy, _ = armed("greatsword")
    actor.feature = [PRECISION]
    actor.resources[SUPERIORITY] = 1
    actor.weapons["main"].damage_bonus = (
        8  # Includes a non-ability bonus that Graze ignores.
    )
    enemy.feature = [SHIELD]
    engine = CombatEngine(FixedDice((20, 8), (8, 3)))
    missed = strike(engine, state).state
    provisional = answer(engine, missed, "player").state
    assert provisional.creatures[enemy.id].hp == 20
    done = answer(engine, provisional, "dm")
    assert done.state.creatures[enemy.id].hp == 17
    assert [
        (e["damage_type"], e["amount"]) for e in done.events if e["kind"] == "damage"
    ] == [("slashing", 3)]
    assert done.state.current.resources[SUPERIORITY] == 0
    assert not engine.dice.rolls


def test_ordinary_weapon_training_does_not_grant_mastery_and_can_opt_out():
    state, actor, enemy, _ = armed("greatsword")
    actor.mastered_weapons.clear()
    engine = CombatEngine(FixedDice((20, 2), (20, 2)))
    with pytest.raises(ValueError, match="not been learned"):
        strike(engine, state, mastery=True)
    assert state.current.actions == 1
    assert strike(engine, state).state.creatures[enemy.id].hp == 20
    actor.mastered_weapons = ["greatsword"]
    assert strike(engine, state, mastery=False).state.creatures[enemy.id].hp == 20


def test_slow_does_not_stack_and_updates_the_path_budget_until_source_turn():
    state, actor, enemy, _ = armed("club", damage_sides=4)
    actor.actions = 2
    engine = CombatEngine(FixedDice((20, 16), (4, 2), (20, 16), (4, 2)))
    first = strike(engine, state).state
    second = strike(engine, first).state
    slowed = advance(engine, second)
    assert [effect.definition_id for effect in slowed.current.buff] == [SLOW]
    assert slowed.current.movement == 20
    with pytest.raises(ValueError, match="Insufficient movement"):
        use(engine, slowed, MOVE, path=[point(x) for x in (2, 3, 4, 5, 6)])
    restored = advance(engine, advance(engine, slowed))
    assert not restored.creatures[enemy.id].buff
    assert advance(engine, restored).current.movement == 30


def test_vex_only_affects_next_attack_by_same_source_against_marked_target():
    state, actor, enemy, ally = armed("rapier")
    actor.actions = 2
    ally.weapons = {"main": Weapon(id="main", attack_bonus=4)}
    engine = CombatEngine(
        FixedDice((20, 15), (8, 2), (20, 2), (20, 2), (20, 16), (8, 2))
    )
    marked = decline_sneak_attack(engine, strike(engine, state).state).state
    assert marked.creatures[enemy.id].buff[0].definition_id == VEX
    ally_turn = advance(engine, advance(engine, marked))
    missed = strike(engine, ally_turn).state
    assert missed.creatures[enemy.id].buff[0].definition_id == VEX
    later = advance(engine, missed)
    done = strike(engine, later, mastery=False)
    settled = decline_sneak_attack(engine, done.state).state
    assert settled.creatures[enemy.id].hp == 10
    assert not settled.creatures[enemy.id].buff and not engine.dice.rolls


def test_sap_disadvantages_next_attack_and_is_consumed_even_on_miss():
    state, actor, enemy, _ = armed("longsword")
    enemy.weapons = {"main": Weapon(id="main", attack_bonus=5)}
    engine = CombatEngine(FixedDice((20, 15), (8, 2), (20, 19), (20, 2)))
    marked = strike(engine, state).state
    assert marked.creatures[enemy.id].buff[0].definition_id == SAP
    done = strike(engine, advance(engine, marked), target=actor.id)
    assert done.state.creatures[actor.id].hp == 30
    assert not done.state.current.buff and not engine.dice.rolls


@pytest.mark.parametrize("roll,prone", [(13, True), (14, False)])
def test_topple_uses_constitution_dc_from_actual_attack_ability_and_proficiency(
    roll, prone
):
    state, actor, enemy, _ = armed("quarterstaff", attack_ability="dex")
    actor.ability_scores.update(str=10, dex=16)
    engine = CombatEngine(FixedDice((20, 15), (8, 2), (20, roll)))
    done = strike(engine, state)
    assert next(row for row in done.events if row["kind"] == "save")["dc"] == 14
    assert done.state.creatures[enemy.id].prone is prone


@pytest.mark.parametrize(
    "size,block,distance,result",
    [
        (3, False, 10, 3),
        (4, False, 10, 1),
        (2, True, 10, 2),
        (2, False, 5, 2),
        (2, False, 0, 1),
    ],
)
def test_push_is_straight_bounded_and_has_no_opportunity_or_movement_cost(
    size, block, distance, result
):
    state, actor, enemy, ally = armed("greatclub")
    enemy.size = size
    ally.location = point(1, 1)
    ally.weapons = {"rapier": Weapon(id="rapier")}
    if block:
        state.objects["wall"] = BattleObject(
            id="wall", name="墙", location=point(3), blocks_movement=True
        )
    engine = CombatEngine(FixedDice((20, 15), (8, 2)))
    done = strike(engine, state, push_distance=distance).state
    assert done.creatures[enemy.id].location == point(result)
    assert done.creatures[enemy.id].movement == enemy.movement
    assert done.creatures[ally.id].reactions == 1 and done.pending is None


def test_cleave_window_restores_and_hits_second_target_once_with_its_own_roll():
    state, actor, enemy, ally = armed("greataxe", damage_sides=12)
    actor.actions = 2
    ally.side = "enemies"
    ally.location = point(0, 1)
    state.creatures["far"] = Creature(
        id="far",
        name="远处",
        controller="dm",
        side="enemies",
        location=point(3),
        hp=20,
        max_hp=20,
        ac=12,
    )
    state.order.append("far")
    engine = CombatEngine(
        FixedDice((20, 15), (12, 2), (20, 17), (12, 4), (20, 16), (12, 2))
    )
    first = strike(engine, state).state
    assert first.creatures[enemy.id].hp == 15
    assert first.pending.window.rule_id == CLEAVE_WINDOW
    assert first.pending.window.target_ids == [ally.id]
    restored = BattleState.model_validate_json(first.model_dump_json())
    window = restored.pending.window
    with pytest.raises(ValueError, match="eligible"):
        engine.answer(
            restored,
            "player",
            Answer(
                window_id=window.id,
                accept=True,
                target_id="far",
                revision=restored.revision,
            ),
        )
    done = engine.answer(
        restored,
        "player",
        Answer(
            window_id=window.id,
            accept=True,
            target_id=ally.id,
            revision=restored.revision,
        ),
    ).state
    assert done.creatures[enemy.id].hp == 15
    assert (
        done.creatures[ally.id].hp == 11
    )  # No positive STR modifier on the follow-up.
    assert done.current.actions == 1 and done.pending is None
    assert strike(engine, done).state.pending is None
    assert not engine.dice.rolls


def test_nick_requires_different_light_instance_and_is_free_only_once():
    state, actor, enemy, _ = armed("dagger", damage_sides=4)
    actor.weapons["main"].instance_id = "first-dagger"
    actor.weapons["off"] = actor.weapons["main"].model_copy(update={"id": "off", "instance_id": "second-dagger"})
    actor.hand_weapons = {"main_hand": "main", "off_hand": "off"}
    engine = CombatEngine(FixedDice((20, 3), (20, 15), (4, 2)))
    assert LIGHT_ATTACK not in engine.valid_act(state, actor.id)
    first = strike(engine, state).state
    with pytest.raises(ValueError, match="different Light weapon"):
        strike(engine, first, action=LIGHT_ATTACK)
    done = strike(engine, first, action=LIGHT_ATTACK, weapon="off").state
    assert done.decision.rule_id == "rogue.sneak_attack"
    done = answer(engine, done, actor.controller, False).state
    assert done.creatures[enemy.id].hp == 18
    assert done.current.actions == 0 and done.current.bonus_actions == 1
    with pytest.raises(ValueError, match="already used"):
        strike(engine, done, action=LIGHT_ATTACK, weapon="off")


@pytest.mark.parametrize("knows_nick,haste_starter", [(False, False), (True, True)])
def test_light_extra_uses_bonus_without_nick_or_after_haste_attack(
    knows_nick, haste_starter
):
    state, actor, enemy, _ = armed("dagger", damage_sides=4)
    actor.weapons["off"] = actor.weapons["main"].model_copy(update={"id": "off"})
    if not knows_nick:
        actor.mastered_weapons.clear()
    if haste_starter:
        actor.haste_action = 1
    engine = CombatEngine(FixedDice((20, 3), (20, 15), (4, 2)))
    first = strike(engine, state, use_haste=haste_starter).state
    done = strike(engine, first, action=LIGHT_ATTACK, weapon="off").state
    assert done.decision.rule_id == "rogue.sneak_attack"
    done = answer(engine, done, actor.controller, False).state
    assert done.current.bonus_actions == 0
    assert done.creatures[enemy.id].hp == 18


def test_cleave_from_opportunity_attack_returns_to_interrupted_movement():
    state, actor, enemy, ally = armed("greataxe", damage_sides=12)
    ally.side = "enemies"
    ally.location = point(0, 1)
    state.turn_index = 1
    engine = CombatEngine(FixedDice((20, 15), (12, 2), (20, 17), (12, 4)))
    leaving = use(engine, state, MOVE, path=[point(2)]).state
    hit = answer(engine, leaving, actor.controller).state
    assert hit.pending.window.rule_id == CLEAVE_WINDOW and hit.pending.parent
    window = hit.pending.window
    finished = engine.answer(
        hit,
        actor.controller,
        Answer(
            window_id=window.id, accept=True, target_id=ally.id, revision=hit.revision
        ),
    ).state
    assert finished.pending is None and finished.current.location == point(2)
    assert finished.creatures[actor.id].reactions == 0
    assert finished.creatures[ally.id].hp == 11


def test_cleave_decline_finishes_original_without_rerolling_or_spending_an_extra_action():
    state, actor, enemy, ally = armed("greataxe", damage_sides=12)
    ally.side = "enemies"
    ally.location = point(0, 1)
    engine = CombatEngine(FixedDice((20, 15), (12, 2)))
    first = strike(engine, state).state
    result = answer(engine, first, actor.controller, accept=False).state
    assert result.creatures[enemy.id].hp == 15
    assert result.creatures[ally.id].hp == ally.hp
    assert result.pending is None and result.current.actions == 0
    assert f"cleave:{actor.id}" not in result.used_this_turn
