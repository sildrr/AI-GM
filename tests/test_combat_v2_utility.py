"""Integration coverage for the remaining section 3.1 actions."""

import pytest

from app.combat_v2.engine import CombatEngine
from app.combat_v2.geometry import open_cell, sees_creature
from app.combat_v2.actions import MOVE
from app.combat_v2.state import (
    BattleObject,
    BattleState,
    Creature,
    ObjectTransition,
    Weapon,
)
from app.combat_v2.actions import (
    ATTACK_HELP,
    DISENGAGE,
    DODGE,
    EVASION,
    HELP,
    HIDE,
    SEARCH,
    UTILIZE,
)

from test_combat_v2 import FixedDice, decline_sneak_attack
from test_combat_v2_actions import advance, point, scene, use, use_attack
from test_combat_v2_concentration import next_round


def test_disengage_prevents_opportunity_on_every_step_only_for_this_turn():
    state, _, enemy, _ = scene()
    enemy.weapons = {"sword": Weapon(id="sword")}
    engine = CombatEngine(FixedDice())
    disengaged = use(engine, state, DISENGAGE).state
    result = use(engine, disengaged, MOVE, path=[point(0, 1), point(0, 2)])
    assert result.state.pending is None
    assert result.state.current.actions == 0 and result.state.current.movement == 20
    assert result.state.creatures[enemy.id].reactions == 1
    assert not next_round(engine, result.state).used_this_turn


def test_dodge_changes_visible_attack_and_dexterity_save_and_expires():
    state, actor, enemy, _ = scene()
    enemy.feature = ["spell.grease"]
    enemy.spell_slots["1"] = 1
    enemy.weapons = {"rapier": Weapon(id="rapier", attack_bonus=5)}
    engine = CombatEngine(FixedDice((20, 17), (20, 2)))
    guarded = use(engine, state, DODGE).state
    assert (
        guarded.current.actions == 0
        and guarded.current.buff[0].definition_id == EVASION
    )
    hit = use_attack(engine, advance(engine, guarded), target=actor.id)
    assert hit.events[-1]["kind"] == "final_miss"
    assert not advance(engine, advance(engine, hit.state)).current.buff

    engine = CombatEngine(FixedDice((20, 1), (20, 18), (20, 18)))
    guarded = use(engine, state, DODGE).state
    treated = use(
        engine, advance(engine, guarded), "spell.grease", slot=1, point=actor.location
    )
    assert not treated.state.creatures[actor.id].prone
    assert [row["total"] for row in treated.events if row["kind"] == "save"] == [18, 18]


def test_dodge_does_not_cancel_unseen_attack_and_attack_breaks_hiding():
    state, actor, enemy, _ = scene()
    next(cell for cell in state.cells if cell.location == actor.location).brightness = (
        "dark"
    )
    engine = CombatEngine(FixedDice((20, 16), (20, 2), (20, 15), (8, 4)))
    hidden = use(engine, state, HIDE).state
    assert not sees_creature(hidden, hidden.creatures[enemy.id], hidden.current)
    guarded = use(engine, advance(engine, hidden), DODGE).state
    ours = advance(engine, advance(engine, guarded))
    result = use_attack(engine, ours)
    assert any(event.get("reason") == "attack" for event in result.events)
    settled = decline_sneak_attack(engine, result.state).state
    assert settled.creatures[enemy.id].hp == 13
    assert settled.current.hidden is None


def test_hide_requires_cover_and_observers_find_individually_after_restore():
    state, actor, first, ally = scene()
    state.creatures["second"] = Creature(
        id="second",
        name="第二名敌人",
        controller="dm",
        side="enemies",
        location=point(2),
        hp=15,
        max_hp=15,
        ac=12,
    )
    state.order.append("second")
    engine = CombatEngine(FixedDice((20, 14), (20, 17), (20, 10)))
    with pytest.raises(ValueError, match="sight"):
        use(engine, state, HIDE)
    next(cell for cell in state.cells if cell.location == actor.location).brightness = (
        "dark"
    )
    actor.skills["stealth"] = 2
    hidden = use(engine, state, HIDE).state
    assert hidden.current.hidden.dc == 16
    restored = BattleState.model_validate_json(hidden.model_dump_json())
    found = use(engine, advance(engine, restored), SEARCH, target_id=actor.id).state
    assert found.creatures[actor.id].hidden.from_ids == ["second"]
    second_turn = advance(engine, advance(engine, found))
    missed = use(engine, second_turn, SEARCH, target_id=actor.id).state
    assert missed.creatures[actor.id].hidden.from_ids == ["second"]


def test_hide_visibility_refreshes_when_door_opens():
    state, actor, enemy, _ = scene()
    enemy.location = point(2)
    door = BattleObject(
        id="door",
        name="门",
        location=point(1),
        kind="door",
        condition="closed",
        blocks_movement=True,
        blocks_sight=True,
    )
    state.objects[door.id] = door
    engine = CombatEngine(FixedDice((20, 17)))
    hidden = use(engine, state, HIDE).state
    assert hidden.current.hidden
    opened = use(
        engine, advance(engine, hidden), UTILIZE, target_id=door.id, interaction="open"
    )
    assert opened.state.creatures[actor.id].hidden is None
    assert sees_creature(
        opened.state, opened.state.current, opened.state.creatures[actor.id]
    )
    assert open_cell(opened.state, door.location)
    assert any(event.get("reason") == "seen" for event in opened.events)


def test_help_attack_benefits_ally_once():
    state, _, enemy, ally = scene()
    ally.weapons = {"rapier": Weapon(id="rapier", attack_bonus=4)}
    engine = CombatEngine(FixedDice((20, 3), (20, 16), (8, 2)))
    supported = use(engine, state, HELP, target_id=enemy.id).state
    assert supported.creatures[enemy.id].buff[0].definition_id == ATTACK_HELP
    ally_turn = advance(engine, advance(engine, supported))
    hit = use_attack(engine, ally_turn)
    assert hit.state.creatures[enemy.id].hp == 18
    assert not hit.state.creatures[enemy.id].buff


def test_help_skill_requires_proficiency_and_is_consumed_by_matching_check():
    state, actor, enemy, ally = scene()
    enemy.location, ally.location = point(3), point(0, 1)
    next(cell for cell in state.cells if cell.location == ally.location).brightness = (
        "dark"
    )
    engine = CombatEngine(FixedDice((20, 2), (20, 17)))
    with pytest.raises(ValueError, match="proficiency"):
        use(engine, state, HELP, target_id=ally.id, skill="stealth")
    actor.skills["stealth"] = 3
    supported = use(engine, state, HELP, target_id=ally.id, skill="stealth").state
    hidden = use(engine, advance(engine, advance(engine, supported)), HIDE).state
    assert hidden.current.hidden.dc == 17 and not hidden.current.buff


def test_utilize_uses_only_registered_transitions_and_checks_reach():
    state, _, _, _ = scene()
    state.objects["lever"] = BattleObject(
        id="lever",
        name="拉杆",
        location=point(0, 1),
        kind="mechanism",
        condition="idle",
        interactions={"pull": ObjectTransition(from_state="idle", to_state="active")},
    )
    state.objects["locked"] = BattleObject(
        id="locked", name="锁门", location=point(1), kind="door", condition="locked"
    )
    engine = CombatEngine(FixedDice())
    before = state.model_dump()
    for target, interaction in (("locked", "open"), ("lever", "destroy")):
        with pytest.raises(ValueError, match="unavailable"):
            use(engine, state, UTILIZE, target_id=target, interaction=interaction)
    assert state.model_dump() == before
    result = use(engine, state, UTILIZE, target_id="lever", interaction="pull")
    assert result.state.objects["lever"].condition == "active"
    assert result.state.current.actions == 0


@pytest.mark.parametrize("action", [DISENGAGE, HIDE, UTILIZE])
def test_haste_can_pay_for_supported_new_actions_but_not_dodge_or_help(action):
    state, _, enemy, _ = scene("spell.haste")
    state.objects["door"] = BattleObject(
        id="door", name="门", location=point(0, 1), kind="door", condition="closed"
    )
    next(
        cell for cell in state.cells if cell.location == state.current.location
    ).brightness = "dark"
    engine = CombatEngine(FixedDice(*([(20, 18)] if action == HIDE else [])))
    hastened = use(engine, state, "spell.haste", slot=3, targets=["fighter"]).state
    fresh = next_round(engine, hastened)
    for forbidden in (DODGE, HELP):
        with pytest.raises(ValueError, match="Haste cannot"):
            use(engine, fresh, forbidden, use_haste=True, target_id=enemy.id)
    kwargs = {"target_id": "door", "interaction": "open"} if action == UTILIZE else {}
    result = use(engine, fresh, action, use_haste=True, **kwargs).state
    assert result.current.actions == 1 and result.current.haste_action == 0


def test_verbal_spell_reveals_hidden_caster():
    state, actor, _, _ = scene("spell.bless")
    next(cell for cell in state.cells if cell.location == actor.location).brightness = (
        "dark"
    )
    engine = CombatEngine(FixedDice((20, 17)))
    hidden = use(engine, state, HIDE).state
    active = next_round(engine, hidden)
    assert active.current.hidden
    result = use(engine, active, "spell.bless", slot=1, targets=[actor.id])
    assert result.state.current.hidden is None
    assert any(event.get("reason") == "verbal_spell" for event in result.events)
