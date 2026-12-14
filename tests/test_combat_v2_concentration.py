"""Clock and concentration tests through combat commands."""

import pytest

from app.combat_v2.effects import BLESS, FLY, HASTE, LETHARGY, LIGHT
from app.combat_v2.engine import CombatEngine
from app.combat_v2.state import BattleObject, BattleState, Weapon

from test_combat_v2 import FixedDice, decline_sneak_attack
from test_combat_v2_actions import advance, point, scene, use, use_attack


def next_round(engine, state):
    for _ in state.order:
        state = advance(engine, state)
    return state


def test_bless_adds_to_attack_and_its_own_concentration_save_then_clears_all_targets():
    state, caster, enemy, ally = scene("spell.bless")
    state.creatures[enemy.id].weapons = {"rapier": Weapon(id="rapier", attack_bonus=7)}
    dice = FixedDice(
        (20, 11), (8, 4), (20, 7), (4, 3), (20, 11), (8, 4), (20, 5), (4, 1), (20, 8)
    )
    engine = CombatEngine(dice)
    blessed = use(
        engine, state, "spell.bless", slot=1, targets=[caster.id, ally.id]
    ).state
    blessed = BattleState.model_validate_json(blessed.model_dump_json())
    assert blessed.current.buff[0].expires_round == 11
    assert (
        blessed.creatures[ally.id].buff[0].concentration_id
        == blessed.current.concentration
    )

    enemy_turn = advance(engine, blessed)
    survived = use_attack(engine, enemy_turn, target=caster.id)
    con_save = next(row for row in survived.events if row["kind"] == "save")
    assert con_save["success"] and con_save["total"] == 10
    assert survived.state.creatures[ally.id].buff[0].definition_id == BLESS

    enemy_turn = next_round(engine, survived.state)
    interrupted = use_attack(engine, enemy_turn, target=caster.id)
    assert interrupted.state.creatures[caster.id].concentration is None
    assert not interrupted.state.creatures[caster.id].buff
    assert not interrupted.state.creatures[ally.id].buff
    back_to_caster = advance(engine, advance(engine, interrupted.state))
    miss = use_attack(engine, back_to_caster)
    assert miss.events[-1]["kind"] == "final_miss"
    assert not dice.rolls


def test_bless_attack_bonus_applies_before_initial_hit():
    state, caster, enemy, _ = scene("spell.bless")
    engine = CombatEngine(FixedDice((20, 8), (4, 2), (8, 4)))
    buffed = use(engine, state, "spell.bless", slot=1, targets=[caster.id]).state
    result = use_attack(engine, next_round(engine, buffed))
    assert [row["total"] for row in result.events if row["kind"] == "initial_hit"] == [
        15
    ]
    settled = decline_sneak_attack(engine, result.state)
    assert settled.state.creatures[enemy.id].hp == 13


def test_same_caster_replaces_bless_with_haste_and_haste_with_bless():
    state, caster, _, ally = scene("spell.bless", "spell.haste")
    engine = CombatEngine(FixedDice())
    blessed = use(
        engine, state, "spell.bless", slot=1, targets=[caster.id, ally.id]
    ).state
    hasted = use(
        engine, next_round(engine, blessed), "spell.haste", slot=3, targets=[ally.id]
    ).state
    assert not hasted.current.buff
    assert [buff.definition_id for buff in hasted.creatures[ally.id].buff] == [HASTE]
    later = use(
        engine, next_round(engine, hasted), "spell.bless", slot=1, targets=[ally.id]
    ).state
    assert {buff.definition_id for buff in later.creatures[ally.id].buff} == {
        BLESS,
        LETHARGY,
    }
    assert later.current.concentration != hasted.current.concentration


def test_different_casters_can_maintain_bless_and_haste_on_same_target():
    state, caster, enemy, ally = scene("spell.bless")
    ally.feature = ["spell.haste"]
    ally.spell_slots = {"3": 1}
    enemy.weapons = {"rapier": Weapon(id="rapier", attack_bonus=10)}
    engine = CombatEngine(FixedDice((20, 12), (8, 4), (20, 3)))
    blessed = use(engine, state, "spell.bless", slot=1, targets=[ally.id]).state
    hasted = use(
        engine,
        advance(engine, advance(engine, blessed)),
        "spell.haste",
        slot=3,
        targets=[ally.id],
    ).state
    assert {buff.definition_id for buff in hasted.current.buff} == {BLESS, HASTE}
    enemy_turn = advance(engine, advance(engine, hasted))
    result = use_attack(engine, enemy_turn, target=caster.id).state
    assert {buff.definition_id for buff in result.creatures[ally.id].buff} == {HASTE}
    assert result.creatures[ally.id].concentration == hasted.current.concentration


@pytest.mark.parametrize(
    "spell, slot, key", [("spell.bless", 1, BLESS), ("spell.haste", 3, HASTE)]
)
def test_one_minute_effect_lasts_ten_full_rounds(spell, slot, key):
    state, _, _, ally = scene(spell)
    engine = CombatEngine(FixedDice())
    result = use(engine, state, spell, slot=slot, targets=[ally.id]).state
    for _ in range(9):
        result = next_round(engine, result)
    assert result.round == 10 and result.creatures[ally.id].buff[0].definition_id == key
    result = next_round(engine, result)
    assert result.round == 11 and result.current.concentration is None
    assert key not in {buff.definition_id for buff in result.creatures[ally.id].buff}


def test_ten_minute_and_hour_effects_stay_on_board_but_fly_can_lose_concentration():
    state, _, enemy, _ = scene("spell.fly", "spell.light", "spell.bless")
    state.objects["lamp"] = BattleObject(id="lamp", name="灯", location=point(0, 1))
    engine = CombatEngine(FixedDice())
    lit = use(engine, state, "spell.light", targets=["lamp"]).state
    flying = use(
        engine, next_round(engine, lit), "spell.fly", slot=3, targets=["fighter"]
    ).state
    assert flying.current.buff[0].expires_round is None
    assert flying.objects["lamp"].light[0].expires_round is None
    flying = BattleState.model_validate_json(flying.model_dump_json())
    for _ in range(610):
        flying = next_round(engine, flying)
    assert flying.current.buff[0].definition_id == FLY and flying.current.concentration
    assert flying.objects["lamp"].light[0].definition_id == LIGHT
    replaced = use(engine, flying, "spell.bless", slot=1, targets=["fighter"]).state
    assert [effect.definition_id for effect in replaced.current.buff] == [BLESS]
    assert replaced.objects["lamp"].light[0].definition_id == LIGHT
