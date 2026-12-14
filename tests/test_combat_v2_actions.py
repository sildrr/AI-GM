"""End-to-end combat kernel coverage for movement, shapes and spell handlers."""

import pytest

from app.combat_v2.effects import FLY, HASTE, LAUGHTER, LETHARGY, drop_concentration
from app.combat_v2.engine import Act, CombatEngine
from app.combat_v2.forms import REVERT, WILD_SHAPE
from app.combat_v2.geometry import brightness, visible
from app.combat_v2.actions import MOVE, OPPORTUNITY
from app.combat_v2.spells.level_03.effects import COUNTER
from app.combat_v2.spells.level_01.effects import MISSILE_SHIELD
from app.combat_v2.state import BattleObject, BattleState, HexCell, Position, Weapon
from test_combat_v2 import FixedDice, answer, battlefield, decline_sneak_attack


def point(x, y=0):
    return Position(x=x, y=y)


def scene(*features):
    state = battlefield()
    state.cells = [HexCell(location=point(x, y)) for x in range(12) for y in range(3)]
    actor, target, ally = [
        state.creatures[key] for key in ("fighter", "wizard", "ally")
    ]
    actor.feature = list(features)
    actor.spell_attack = 5
    actor.spell_slots = {"1": 3, "2": 2, "3": 2}
    target.feature.clear()
    return state, actor, target, ally


def use(engine, state, action, **kwargs):
    actor = state.current
    return engine.act(
        state,
        state.controller_for(actor),
        Act(action_id=action, actor_id=actor.id, revision=state.revision, **kwargs),
    )


def advance(engine, state):
    return engine.end_turn(state, state.controller_for(state.current), state.revision).state


def use_attack(engine, state, target="wizard", weapon="rapier"):
    return use(engine, state, "core.attack", target_id=target, weapon_id=weapon)


@pytest.mark.parametrize("hp, reaches_end", [(30, True), (5, False)])
def test_opportunity_attack_pauses_before_leaving_and_can_stop_move(hp, reaches_end):
    state, actor, target, _ = scene()
    actor.hp = hp
    target.weapons = {"sword": Weapon(id="sword", attack_bonus=5, damage_bonus=1)}
    dice = FixedDice((20, 15), (8, 5))
    engine = CombatEngine(dice)
    first = use(engine, state, MOVE, path=[point(0, 1), point(0, 2)])
    assert first.state.pending.window.rule_id == OPPORTUNITY
    assert first.state.current.location == point(0, 1)
    assert first.state.current.movement == 25
    restored = BattleState.model_validate_json(first.state.model_dump_json())
    result = answer(engine, restored, "dm")
    assert result.state.pending is None
    assert result.state.current.location == (
        point(0, 2) if reaches_end else point(0, 1)
    )
    assert result.state.creatures["wizard"].reactions == 0
    assert result.state.creatures["wizard"].actions == 1
    assert not dice.rolls


def test_nested_shield_window_returns_to_same_move():
    from app.combat_v2.spells.level_01.effects import SHIELD

    state, actor, target, _ = scene(SHIELD)
    target.weapons = {"sword": Weapon(id="sword", attack_bonus=4)}
    engine = CombatEngine(FixedDice((20, 13)))
    moving = use(engine, state, MOVE, path=[point(0, 1), point(0, 2)]).state
    reaction = answer(engine, moving, "dm").state
    assert reaction.pending.window.rule_id == SHIELD and reaction.pending.parent
    restored = BattleState.model_validate_json(reaction.model_dump_json())
    done = answer(engine, restored, "player").state
    assert done.current.location == point(0, 2) and done.current.hp == 30
    assert done.current.spell_slots["1"] == 2


def test_wolf_has_its_own_weapon_and_reverts_without_resetting_hp():
    state, actor, target, _ = scene(WILD_SHAPE, "spell.thorn-whip")
    actor.classes = {"druid": 2}
    actor.resources[WILD_SHAPE] = 2
    actor.hp = 18
    engine = CombatEngine(FixedDice((20, 9), (20, 16), (6, 3)))
    wolf = use(engine, state, WILD_SHAPE).state
    assert wolf.current.id == actor.id and wolf.current.hp == 18
    assert wolf.current.temp_hp == 2 and wolf.current.speed == 40
    assert wolf.current.resources[WILD_SHAPE] == 1 and not wolf.current.bonus_actions
    assert "spell.thorn-whip" not in engine.valid_act(wolf, actor.id)
    hit = use_attack(engine, wolf, weapon="bite").state
    assert hit.creatures[target.id].prone and hit.creatures[target.id].hp == 15
    hit = advance(engine, advance(engine, advance(engine, hit)))
    normal = use(engine, hit, REVERT).state
    assert normal.current.hp == 18 and "rapier" in normal.current.weapons
    assert normal.current.ac == actor.ac and normal.current.speed == 30


def test_light_changes_visibility_and_respects_opaque_cover():
    state, actor, target, _ = scene("spell.light")
    for cell in state.cells:
        cell.brightness = "dark"
    state.objects["lantern"] = BattleObject(
        id="lantern", name="灯", location=point(0, 1)
    )
    assert not visible(state, actor, target.location)
    result = use(CombatEngine(FixedDice()), state, "spell.light", targets=["lantern"])
    assert brightness(result.state, point(1)) == "bright"
    assert visible(result.state, result.state.current, target.location)
    assert brightness(result.state, point(6)) == "dim"
    result.state.objects["lantern"].covered = True
    assert brightness(result.state, point(1)) == "dark"


def test_thorn_whip_pulls_toward_caster_without_opportunity_attack():
    state, actor, target, ally = scene("spell.thorn-whip")
    target.location = point(4)
    ally.side = "party"
    ally.location = point(4, 1)
    ally.weapons = {"sword": Weapon(id="sword")}
    engine = CombatEngine(FixedDice((20, 15), (6, 4)))
    result = use(engine, state, "spell.thorn-whip", targets=[target.id], point=point(2))
    victim = result.state.creatures[target.id]
    assert (victim.location, victim.hp) == (point(2), 16)
    assert (
        result.state.pending is None and result.state.creatures[ally.id].reactions == 1
    )
    assert len([row for row in result.events if row["kind"] == "forced_move"]) == 2


def test_magic_missile_allocates_darts_and_shield_only_protects_its_owner():
    from app.combat_v2.spells.level_01.effects import SHIELD

    state, _, target, ally = scene("spell.magic-missile")
    target.feature = [SHIELD]
    engine = CombatEngine(FixedDice((4, 3)))
    cast = use(
        engine,
        state,
        "spell.magic-missile",
        slot=1,
        targets=[target.id, target.id, ally.id],
    )
    assert cast.state.pending.window.rule_id == MISSILE_SHIELD
    done = answer(engine, cast.state, target.controller).state
    assert done.creatures[target.id].hp == 20 and done.creatures[ally.id].hp == 11
    assert done.current.spell_slots["1"] == 2


def test_laughter_controls_then_ends_after_save():
    state, actor, target, _ = scene("spell.hideous-laughter")
    engine = CombatEngine(FixedDice((20, 4), (20, 17)))
    result = use(engine, state, "spell.hideous-laughter", slot=1, targets=[target.id])
    victim = result.state.creatures[target.id]
    assert victim.prone and victim.buff[0].definition_id == LAUGHTER
    active = advance(engine, result.state)
    assert engine.valid_act(active, target.id) == []
    done = advance(engine, active)
    assert not done.creatures[target.id].buff and done.creatures[target.id].prone


def test_grease_changes_cost_and_checks_on_entry_and_turn_end():
    state, actor, target, _ = scene("spell.grease")
    target.location = point(5)
    state.creatures["ally"].location = point(6)
    engine = CombatEngine(FixedDice((20, 15), (20, 2)))
    cast = use(engine, state, "spell.grease", slot=1, point=point(2))
    assert point(1) in cast.state.zones[0].cells
    moved = use(engine, cast.state, MOVE, path=[point(1), point(2)])
    assert moved.state.current.movement == 10 and not moved.state.current.prone
    assert len([event for event in moved.events if event["kind"] == "save"]) == 1
    assert advance(engine, moved.state).creatures[actor.id].prone


def test_find_familiar_requires_long_cast_and_registers_independent_initiative():
    state, actor, _, _ = scene("spell.find-familiar")
    engine = CombatEngine(FixedDice((20, 10)))
    cast = use(engine, state, "spell.find-familiar", slot=1, point=point(0, 1)).state
    assert cast.current.ritual.rounds == 1 and len(cast.creatures) == 3
    assert cast.current.spell_slots["1"] == 3
    done = cast
    for _ in range(599):
        for _ in range(3):
            done = advance(engine, done)
        done = use(engine, done, "spell.find-familiar", slot=1, point=point(0, 1)).state
    assert done.round == 600
    familiar = next(unit for unit in done.creatures.values() if unit.familiar)
    assert familiar.initiative == 11 and familiar.controller == actor.controller
    assert familiar.id in done.order and done.current.id == actor.id
    assert done.current.spell_slots["1"] == 2


@pytest.mark.parametrize("save_roll, interrupted", [(4, True), (18, False)])
def test_counterspell_consumes_reaction_and_keeps_original_slot_on_failure(
    save_roll, interrupted
):
    state, actor, enemy, ally = scene("spell.healing-word")
    ally.hp = 1
    enemy.feature = [COUNTER]
    enemy.spell_slots = {"3": 1}
    rolls = [(20, save_roll)] + ([] if interrupted else [(4, 2), (4, 3)])
    engine = CombatEngine(FixedDice(*rolls))
    started = use(engine, state, "spell.healing-word", slot=1, targets=[ally.id])
    assert started.state.pending.window.rule_id == COUNTER
    restored = BattleState.model_validate_json(started.state.model_dump_json())
    ended = answer(engine, restored, "dm").state
    assert ended.creatures[ally.id].hp == (1 if interrupted else 9)
    assert ended.current.spell_slots["1"] == (3 if interrupted else 2)
    assert ended.current.actions == 1 and ended.current.bonus_actions == 0
    assert (
        ended.creatures[enemy.id].reactions
        == ended.creatures[enemy.id].spell_slots["3"]
        == 0
    )


def test_fly_can_cross_blocked_difficult_ground_and_falls_on_concentration_loss():
    state, _, _, _ = scene("spell.fly")
    state.objects["box"] = BattleObject(
        id="box", name="箱子", location=point(0, 1), blocks_movement=True, height=5
    )
    for cell in state.cells:
        if cell.location == point(0, 1):
            cell.surface = "difficult"
    engine = CombatEngine(FixedDice((6, 3)))
    flying = use(engine, state, "spell.fly", slot=3, targets=["fighter"]).state
    assert flying.current.movement == 60 and flying.current.buff[0].definition_id == FLY
    moved = use(
        engine, flying, MOVE, path=[point(0, 1), point(0, 2)], altitude=10
    ).state
    assert moved.current.altitude == 10 and moved.current.movement == 45
    from app.combat_v2.state import ActionFrame

    drop_concentration(
        engine.context(moved), ActionFrame(id="test", actor_id="fighter"), moved.current
    )
    assert (
        moved.current.altitude == 0 and moved.current.hp == 27 and moved.current.prone
    )


def test_haste_extra_action_can_attack_but_cannot_cast_and_expires_into_lethargy():
    state, _, _, _ = scene("spell.haste", "spell.thorn-whip")
    engine = CombatEngine(FixedDice((20, 14), (8, 4)))
    fast = use(engine, state, "spell.haste", slot=3, targets=["fighter"]).state
    assert fast.current.buff[0].definition_id == HASTE
    assert fast.current.movement == 60 and fast.current.haste_action == 1
    assert engine.context(fast).armor_class(fast.current) == 18
    with pytest.raises(ValueError, match="unavailable"):
        use(engine, fast, "spell.thorn-whip", targets=["wizard"])
    attacked = decline_sneak_attack(engine, use_attack(engine, fast).state).state
    assert not attacked.current.haste_action and attacked.creatures["wizard"].hp == 13
    from app.combat_v2.state import ActionFrame

    drop_concentration(
        engine.context(attacked),
        ActionFrame(id="test", actor_id="fighter"),
        attacked.current,
    )
    assert attacked.current.buff[0].definition_id == LETHARGY
    assert (
        attacked.current.movement == 0 and engine.valid_act(attacked, "fighter") == []
    )


def test_long_cast_stops_if_not_maintained():
    state, actor, _, _ = scene("spell.find-familiar")
    engine = CombatEngine(FixedDice())
    cast = use(engine, state, "spell.find-familiar", slot=1, point=point(0, 1)).state
    for _ in range(4):
        cast = advance(engine, cast)
    caster = cast.creatures[actor.id]
    assert caster.ritual is None and caster.concentration is None
    assert caster.spell_slots["1"] == 3


def test_cannot_walk_using_flying_speed():
    state, _, target, ally = scene("spell.fly")
    target.location, ally.location = point(10), point(11)
    engine = CombatEngine(FixedDice())
    flying = use(engine, state, "spell.fly", slot=3, targets=["fighter"]).state
    path = [point(x) for x in range(1, 8)]
    with pytest.raises(ValueError, match="movement for this mode"):
        use(engine, flying, MOVE, path=path)
    assert use(
        engine, flying, MOVE, path=path, altitude=5
    ).state.current.location == point(7)


def test_prone_stand_costs_half_speed():
    state, actor, _, _ = scene()
    actor.prone = True
    ready = use(CombatEngine(FixedDice()), state, "core.stand").state.current
    assert not ready.prone and ready.movement == 15 and ready.movement_spent == 15
