"""Acceptance cases for the first set of straightforward battle actions."""

import pytest

from app.combat_v2.spells.level_01.effects import SHIELD
from app.combat_v2.effects import BLESS
from app.combat_v2.engine import CombatEngine
from app.combat_v2.healing_features import HEALING_LIGHT, SECOND_WIND
from app.combat_v2.actions import MOVE, OPPORTUNITY
from app.combat_v2.spells.level_01.effects import SHIELD_OF_FAITH
from app.combat_v2.state import BattleState, Weapon

from test_combat_v2 import FixedDice, answer
from test_combat_v2_actions import advance, point, scene, use, use_attack
from test_combat_v2_concentration import next_round

DASH = "core.dash"


def test_dash_extends_real_path_still_triggers_opportunity_and_resets():
    state, _, target, _ = scene()
    target.weapons = {"sword": Weapon(id="sword")}
    engine = CombatEngine(FixedDice())
    path = [point(0, 1), point(0, 2), *[point(x, 2) for x in range(1, 6)]]
    with pytest.raises(ValueError, match="Insufficient movement"):
        use(engine, state, MOVE, path=path)
    dashed = use(engine, state, DASH).state
    assert dashed.current.movement == 60 and dashed.current.actions == 0
    paused = use(engine, dashed, MOVE, path=path).state
    assert paused.pending.window.rule_id == OPPORTUNITY
    done = answer(
        engine,
        BattleState.model_validate_json(paused.model_dump_json()),
        "dm",
        accept=False,
    ).state
    assert done.current.location == point(5, 2) and done.current.movement == 25
    next_turn = next_round(engine, done)
    assert next_turn.current.movement == 30 and next_turn.current.dashes == 0


def test_haste_dash_preserves_regular_action_and_cannot_pay_for_a_spell():
    state, _, enemy, _ = scene("spell.haste", "spell.cure-wounds")
    state.current.hp = 10
    engine = CombatEngine(FixedDice((8, 4), (8, 3)))
    fast = use(engine, state, "spell.haste", slot=3, targets=["fighter"]).state
    fast = next_round(engine, fast)
    with pytest.raises(ValueError, match="Haste cannot"):
        use(
            engine,
            fast,
            "spell.cure-wounds",
            slot=1,
            targets=["fighter"],
            use_haste=True,
        )
    dashed = use(engine, fast, DASH, use_haste=True).state
    assert dashed.current.actions == 1 and not dashed.current.haste_action
    assert dashed.current.movement == 120
    healed = use(engine, dashed, "spell.cure-wounds", slot=1, targets=["fighter"]).state
    assert (
        healed.current.hp == 20
        and healed.current.concentration == fast.current.concentration
    )
    assert healed.current.actions == 0 and healed.current.movement == 120


def test_second_wind_uses_bonus_and_resource_but_no_slot():
    state, actor, _, _ = scene(SECOND_WIND)
    actor.hp = 24
    actor.resources[SECOND_WIND] = 1
    engine = CombatEngine(FixedDice((10, 6)))
    with pytest.raises(ValueError, match="only heal the actor"):
        use(engine, state, SECOND_WIND, targets=["ally"])
    done = use(engine, state, SECOND_WIND).state
    assert done.current.hp == 30 and done.current.bonus_actions == 0
    assert done.current.resources[SECOND_WIND] == 0 and done.current.actions == 1
    assert done.current.spell_slots == state.current.spell_slots
    assert SECOND_WIND not in engine.valid_act(next_round(engine, done), actor.id)


def test_healing_light_checks_charisma_pool_and_visibility_before_spending():
    state, actor, _, ally = scene(HEALING_LIGHT)
    actor.classes = {"warlock": 3}
    actor.ability_scores["cha"] = 14
    actor.resources[HEALING_LIGHT] = 3
    ally.hp = 2
    engine = CombatEngine(FixedDice((6, 4), (6, 5), (6, 1)))
    before = state.model_dump()
    with pytest.raises(ValueError, match="Too many"):
        use(engine, state, HEALING_LIGHT, targets=[ally.id], dice_count=3)
    assert state.model_dump() == before
    done = use(engine, state, HEALING_LIGHT, targets=[ally.id], dice_count=2).state
    assert (
        done.creatures[ally.id].hp == 11 and done.current.resources[HEALING_LIGHT] == 1
    )
    assert (
        done.current.bonus_actions == 0
        and done.current.spell_slots == actor.spell_slots
    )
    done = next_round(engine, done)
    with pytest.raises(ValueError, match="Too many"):
        use(engine, done, HEALING_LIGHT, targets=[ally.id], dice_count=2)
    for cell in done.cells:
        cell.brightness = "dark"
    with pytest.raises(ValueError, match="unavailable"):
        use(engine, done, HEALING_LIGHT, targets=[ally.id])
    done.current.hp -= 2
    assert use(engine, done, HEALING_LIGHT, targets=[actor.id]).state.current.hp == 29


def test_cure_wounds_uses_touch_and_upcast_dice():
    state, actor, enemy, ally = scene("spell.cure-wounds")
    ally.location = point(3)
    enemy.hp = 1
    for cell in state.cells:
        cell.brightness = "dark"
    engine = CombatEngine(FixedDice((8, 2), (8, 3), (8, 2), (8, 3)))
    with pytest.raises(ValueError, match="out of range"):
        use(engine, state, "spell.cure-wounds", slot=2, targets=[ally.id])
    done = use(engine, state, "spell.cure-wounds", slot=2, targets=[enemy.id]).state
    assert done.creatures[enemy.id].hp == 14
    assert done.current.spell_slots["2"] == 1 and done.current.actions == 0


def test_mass_healing_word_upcasts_and_heals_several_distinct_targets():
    state, actor, enemy, ally = scene("spell.mass-healing-word")
    actor.spell_slots["4"] = 1
    actor.hp = ally.hp = enemy.hp = 1
    engine = CombatEngine(FixedDice((4, 2), (4, 3), (4, 1)))
    with pytest.raises(ValueError, match="target count"):
        use(
            engine, state, "spell.mass-healing-word", slot=4, targets=[ally.id, ally.id]
        )
    done = use(
        engine,
        state,
        "spell.mass-healing-word",
        slot=4,
        targets=[actor.id, ally.id, enemy.id],
    ).state
    assert [done.creatures[key].hp for key in (actor.id, ally.id, enemy.id)] == [
        10,
        10,
        10,
    ]
    assert done.current.spell_slots["4"] == 0
    assert done.current.bonus_actions == 0 and done.current.actions == 1


@pytest.mark.parametrize("existing,expected", [(4, 14), (20, 20)])
def test_false_life_upcasts_without_stacking_temp_hp(existing, expected):
    state, actor, _, _ = scene("spell.false-life")
    actor.temp_hp = existing
    engine = CombatEngine(FixedDice((4, 2), (4, 3)))
    with pytest.raises(ValueError, match="caster"):
        use(engine, state, "spell.false-life", slot=2, targets=["ally"])
    done = use(engine, state, "spell.false-life", slot=2).state
    assert done.current.temp_hp == expected and done.current.hp == actor.hp
    assert done.current.spell_slots["2"] == 1 and done.current.concentration is None


def test_shield_of_faith_stacks_with_shield_and_cleans_up_separately():
    state, _, enemy, _ = scene("spell.shield-of-faith", "spell.bless")
    enemy.feature = [SHIELD]
    engine = CombatEngine(FixedDice((20, 13)))
    faith = use(
        engine, state, "spell.shield-of-faith", slot=1, targets=[enemy.id]
    ).state
    ward = faith.creatures[enemy.id].buff[0]
    assert ward.definition_id == SHIELD_OF_FAITH and ward.expires_round is None
    assert engine.context(faith).armor_class(faith.creatures[enemy.id]) == 17
    attack = use_attack(engine, next_round(engine, faith)).state
    stopped = answer(engine, attack, enemy.controller).state
    assert engine.context(stopped).armor_class(stopped.creatures[enemy.id]) == 22
    assert stopped.creatures[enemy.id].hp == enemy.hp
    turn = advance(engine, stopped)
    assert engine.context(turn).armor_class(turn.creatures[enemy.id]) == 17
    turn = advance(engine, advance(engine, turn))
    blessed = use(engine, turn, "spell.bless", slot=1, targets=[enemy.id]).state
    assert engine.context(blessed).armor_class(blessed.creatures[enemy.id]) == 15
    assert [effect.definition_id for effect in blessed.creatures[enemy.id].buff] == [
        BLESS
    ]
