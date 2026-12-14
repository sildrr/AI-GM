"""Wizard class acceptance through executable combat commands and saved windows."""

import pytest

from app.combat_v2.actions import ATTACK, MOVE
from app.combat_v2.effects import has
from app.combat_v2.engine import Answer, CombatEngine
from app.combat_v2.geometry import brightness, sees_creature
from app.combat_v2.spells.level_03.effects import COUNTER
from app.combat_v2.state import BattleState, Weapon
from app.combat_v2.wizard import (
    ILLUSORY_REFRESH,
    ILLUSORY_SELF,
    MASTERY,
    OVERCHANNEL,
    PORTENT,
    PROJECT_WARD,
    THIRD_EYE,
    WARD_RESTORE,
    signature_pool,
)
from app.combat_v2.spells.level_03.fey import FEY_STEP
from app.combat_v2.spells.cantrips.attacks import FIRE_BOLT
from app.combat_v2.wizard import PHANTASMAL
from app.combat_v2.spell_summons import SUMMON_BEAST, SUMMON_FEY
from test_combat_v2 import FixedDice
from test_combat_v2_actions import advance, point, scene, use


def wizard(rank, school=None, *features):
    state, actor, enemy, ally = scene(*features)
    actor.classes = {"wizard": rank}
    actor.wizard_school = school
    actor.ability_scores["int"] = 18
    actor.spell_attack = 6
    actor.spell_dc = 14
    actor.spell_slots = {str(rank): 2 for rank in range(1, 7)}
    actor.spell_slot_maxima = {str(rank): 2 for rank in range(1, 7)}
    return state, actor, enemy, ally


def perform_decision(engine, state, accept=True, choice=None, controller=None):
    window = state.decision
    return engine.answer(
        state,
        controller or window.controller,
        Answer(
            window_id=window.id,
            accept=accept,
            target_id=choice,
            revision=state.revision,
        ),
    )


def next_round(engine, state):
    original = state.current.id
    for _ in state.order:
        state = advance(engine, state)
        if state.current.id == original:
            return state
    raise AssertionError("turn did not return")


def test_portent_is_a_saved_choice_and_replaces_advantage_without_a_roll():
    state, actor, enemy, ally = wizard(14, "diviner", FIRE_BOLT)
    actor.portent = [4, 20, 20]
    enemy.prone = True
    enemy.location = point(3)
    dice = FixedDice(*[(10, 2)] * 6)
    engine = CombatEngine(dice)
    outcome = use(engine, state, FIRE_BOLT, targets=[enemy.id])
    assert outcome.state.decision.rule_id == PORTENT
    assert outcome.state.decision.target_ids == ["0:4", "1:20", "2:20"]
    restored = BattleState.model_validate_json(outcome.state.model_dump_json())
    with pytest.raises(PermissionError):
        perform_decision(engine, restored, choice="1:20", controller=enemy.controller)
    with pytest.raises(ValueError):
        perform_decision(engine, restored, choice="9:20")
    result = perform_decision(engine, restored, choice="1:20")
    assert result.state.current.portent == [4, 20]
    assert result.state.current.reactions == 1
    assert result.state.creatures[enemy.id].hp == 8
    assert not any(e.get("sides") == 20 for e in result.events)
    assert not dice.rolls


def test_portent_uses_one_die_per_turn_in_multi_target_save():
    state, actor, enemy, ally = wizard(6, "diviner", "spell.shatter")
    actor.portent = [20, 1]
    actor.location, ally.location = point(0), point(5, 1)
    enemy.location = point(5)
    dice = FixedDice((8, 2), (8, 2), (8, 2), (20, 1))
    engine = CombatEngine(dice)
    pending = use(engine, state, "spell.shatter", point=enemy.location, slot=2).state
    assert pending.decision.subject_id == enemy.id
    result = perform_decision(engine, pending, choice="0:20")
    assert result.state.current.portent == [1]
    assert result.state.creatures[enemy.id].hp == 17
    assert result.state.creatures[ally.id].hp == 9
    assert not dice.rolls


def test_spell_mastery_and_signature_spells_have_different_payment_lifecycles():
    state, actor, enemy, ally = wizard(20)
    actor.mastered_spells = ["spell.mage-armor", "spell.see-invisibility"]
    actor.signature_spells = ["spell.haste", "spell.lightning-bolt"]
    actor.spell_slots = {}
    engine = CombatEngine(FixedDice())
    result = use(
        engine, state, "spell.mage-armor", slot=1, payment=MASTERY, targets=[actor.id]
    ).state
    assert result.current.spell_slots == {}
    assert engine.context(result).armor_class(result.current) >= 13
    result = next_round(engine, result)
    free = signature_pool("spell.haste")
    result = use(
        engine, result, "spell.haste", slot=3, payment=free, targets=[ally.id]
    ).state
    assert result.current.resources[free] == 0
    result = next_round(engine, result)
    assert "spell.haste" not in engine.valid_act(result, actor.id)
    assert "spell.lightning-bolt" in engine.valid_act(result, actor.id)


def test_evoker_cantrip_miss_and_successful_save_take_half_damage():
    state, actor, enemy, _ = wizard(10, "evoker", FIRE_BOLT, "spell.acid-splash")
    enemy.hp = enemy.max_hp = 40
    actor.location = point(0)
    enemy.location = point(5)
    dice = FixedDice((20, 1), (10, 3), (10, 5), (6, 3), (6, 5), (20, 20))
    engine = CombatEngine(dice)
    result = use(engine, state, FIRE_BOLT, targets=[enemy.id]).state
    assert result.creatures[enemy.id].hp == 34
    result = next_round(engine, result)
    outcome = use(engine, result, "spell.acid-splash", point=enemy.location)
    assert outcome.state.creatures[enemy.id].hp == 28
    assert not dice.rolls


def test_evoker_sculpt_makes_ally_safe_and_empowered_damage_is_shared():
    state, actor, enemy, ally = wizard(10, "evoker", "spell.shatter")
    enemy.location, ally.location = point(5), point(5, 1)
    dice = FixedDice((8, 2), (8, 3), (8, 4), (20, 3))
    outcome = use(
        CombatEngine(dice),
        state,
        "spell.shatter",
        targets=[],
        point=enemy.location,
        slot=2,
        protected=[ally.id],
    )
    assert outcome.state.creatures[enemy.id].hp == 7
    assert outcome.state.creatures[ally.id].hp == ally.hp
    assert not dice.rolls


def test_overchannel_maximizes_only_spell_damage_and_escalates_backlash():
    state, actor, enemy, ally = wizard(14, "evoker", "spell.magic-missile")
    actor.hp = actor.max_hp = 60
    actor.damage_resistances = ["necrotic"]
    actor.damage_immunities = ["necrotic"]
    enemy.hp = enemy.max_hp = 100
    dice = FixedDice((12, 2), (12, 4), (12, 1), (12, 2), (12, 3))
    engine = CombatEngine(dice)
    for i in range(3):
        if i:
            state = next_round(engine, state)
            state.current.spell_slots["1"] = 1
        outcome = use(
            engine,
            state,
            "spell.magic-missile",
            slot=1,
            overchannel=True,
            targets=[enemy.id] * 3,
        )
        state = outcome.state
        assert state.current.resources[OVERCHANNEL] == i + 1
        assert state.creatures[enemy.id].hp == 100 - 19 * (i + 1)
        assert any(e.get("maximized") for e in outcome.events)
        assert state.current.hp == [60, 54, 48][i]
    assert not dice.rolls


def test_ward_creation_absorption_and_bonus_action_recovery():
    state, actor, enemy, _ = wizard(6, "abjurer", "spell.mage-armor")
    actor.ac = 11
    actor.ability_scores["dex"] = 14
    enemy.weapons = {
        "sword": Weapon(
            id="sword", attack_bonus=7, damage_bonus=3, damage_type="slashing"
        )
    }
    dice = FixedDice((20, 16), (8, 7))
    engine = CombatEngine(dice)
    state = use(engine, state, "spell.mage-armor", slot=1, targets=[actor.id]).state
    assert state.current.arcane_ward_hp == 16
    assert engine.context(state).armor_class(state.current) == 15
    state = advance(engine, state)
    state = use(engine, state, ATTACK, target_id=actor.id, weapon_id="sword").state
    assert (
        state.creatures[actor.id].arcane_ward_hp == 6
        and state.creatures[actor.id].hp == actor.hp
    )
    state = advance(engine, advance(engine, state))
    outcome = use(engine, state, WARD_RESTORE, slot=2)
    assert outcome.state.current.arcane_ward_hp == 10
    assert outcome.state.current.bonus_actions == 0
    assert not dice.rolls


def test_projected_ward_resumes_after_typed_resistance_before_temporary_hp():
    state, actor, enemy, ally = wizard(6, "abjurer")
    actor.arcane_ward_hp = 4
    ally.location = point(2)
    ally.damage_resistances = ["slashing"]
    ally.temp_hp = 2
    enemy.weapons = {
        "sword": Weapon(
            id="sword", attack_bonus=5, damage_bonus=7, damage_type="slashing"
        )
    }
    dice = FixedDice((20, 15), (8, 7))
    engine = CombatEngine(dice)
    pending = use(
        engine, advance(engine, state), ATTACK, target_id=ally.id, weapon_id="sword"
    ).state
    assert pending.decision.rule_id == PROJECT_WARD
    assert (
        pending.creatures[ally.id].temp_hp == 2
        and pending.creatures[actor.id].arcane_ward_hp == 4
    )
    result = perform_decision(
        engine, BattleState.model_validate_json(pending.model_dump_json())
    )
    assert result.state.creatures[ally.id].hp == ally.hp - 1
    assert result.state.creatures[actor.id].arcane_ward_hp == 0
    assert result.state.creatures[actor.id].reactions == 0
    assert not dice.rolls


@pytest.mark.parametrize("save_roll, remaining", [(20, 2), (2, 1)])
def test_spell_breaker_counterspell_is_prepared_and_only_spends_if_successful(
    save_roll, remaining
):
    state, actor, enemy, _ = wizard(10, "abjurer")
    enemy.feature = ["spell.magic-missile"]
    enemy.spell_slots = {"1": 1}
    dice = FixedDice((20, save_roll), *((4, 2),) if save_roll == 20 else ())
    engine = CombatEngine(dice)
    pending = use(
        engine,
        advance(engine, state),
        "spell.magic-missile",
        slot=1,
        targets=[actor.id] * 3,
    ).state
    assert pending.decision.rule_id == COUNTER
    result = perform_decision(engine, pending).state
    assert result.creatures[actor.id].spell_slots["3"] == remaining
    assert result.creatures[actor.id].arcane_ward_hp == (None if remaining == 2 else 24)


def test_spell_resistance_only_applies_to_spell_saves_and_typed_damage():
    state, actor, enemy, _ = wizard(14, "abjurer")
    enemy.feature = ["spell.burning-hands"]
    engine = CombatEngine(FixedDice((6, 4), (6, 4), (6, 4), (20, 2), (20, 20)))
    pending = use(
        engine,
        advance(engine, state),
        "spell.burning-hands",
        point=actor.location,
        slot=1,
    ).state
    hit = perform_decision(engine, pending, accept=False)
    assert hit.state.creatures[actor.id].hp == actor.hp - 3


def test_expert_divination_recovers_lower_rank_and_third_eye_requires_casting():
    state, actor, enemy, _ = wizard(10, "diviner")
    actor.spell_slots["1"] = 1
    from app.combat_v2.state import Effect
    from app.combat_v2.wizard import GREATER_INVISIBLE

    enemy.buff.append(
        Effect(instance_id="ghost", source_id=enemy.id, definition_id=GREATER_INVISIBLE)
    )
    engine = CombatEngine(FixedDice())
    state = use(engine, state, THIRD_EYE, option="see_invisibility").state
    assert not sees_creature(state, state.current, state.creatures[enemy.id])
    with pytest.raises(ValueError):
        use(
            engine,
            state,
            "spell.see-invisibility",
            slot=2,
            payment=THIRD_EYE,
            recover_slot=1,
        )
    state = use(engine, state, "spell.see-invisibility", slot=2, recover_slot=1).state
    assert state.current.spell_slots["1"] == 2
    assert state.current.spell_slots["2"] == 1
    assert sees_creature(state, state.current, state.creatures[enemy.id])


def test_third_eye_darkvision_extends_sight_in_darkness():
    state, actor, enemy, _ = wizard(10, "diviner")
    for cell in state.cells:
        cell.brightness = "dark"
    engine = CombatEngine(FixedDice())
    assert not sees_creature(state, actor, enemy)
    state = use(engine, state, THIRD_EYE, option="darkvision").state
    assert sees_creature(state, state.current, state.creatures[enemy.id])


def test_illusory_self_negates_critical_and_can_be_recharged_by_a_slot():
    state, actor, enemy, _ = wizard(10, "illusionist")
    enemy.weapons = {"sword": Weapon(id="sword", attack_bonus=3)}
    dice = FixedDice((20, 20))
    engine = CombatEngine(dice)
    pending = use(
        engine, advance(engine, state), ATTACK, target_id=actor.id, weapon_id="sword"
    ).state
    assert pending.decision.rule_id == ILLUSORY_SELF
    outcome = perform_decision(engine, BattleState.model_validate_json(pending.model_dump_json()))
    assert any(event["kind"] == "final_miss" for event in outcome.events)
    result = outcome.state
    assert result.creatures[actor.id].hp == actor.hp
    assert result.creatures[actor.id].resources[ILLUSORY_SELF] == 0
    result = advance(engine, advance(engine, result))
    result = use(engine, result, ILLUSORY_REFRESH, slot=2).state
    assert result.current.actions == result.current.bonus_actions == 1
    assert result.current.resources[ILLUSORY_SELF] == 1
    assert not dice.rolls


@pytest.mark.parametrize(
    "spell,choice,rank,expected_hp",
    [(SUMMON_BEAST, "air", 2, 10), (SUMMON_FEY, "fuming", 3, 15)],
)
def test_free_phantasmal_summons_have_half_hp_and_vanish_after_concentration(
    spell,
    choice,
    rank,
    expected_hp,
):
    state, actor, enemy, ally = wizard(6, "illusionist", "spell.haste")
    engine = CombatEngine(FixedDice())
    free = f"{PHANTASMAL}:{spell}"
    state = use(
        engine, state, spell, slot=rank, payment=free, point=point(0, 1), option=choice
    ).state
    spirit = next(c for c in state.creatures.values() if c.summon_cast)
    assert spirit.hp == spirit.max_hp == expected_hp
    assert (
        state.current.spell_slots[str(rank)] == 2 and not state.current.resources[free]
    )
    assert state.order.index(spirit.id) == state.order.index(actor.id) + 1
    state = next_round(engine, state)
    state = use(engine, state, "spell.haste", slot=3, targets=[ally.id]).state
    assert state.creatures[spirit.id].hp == 0
    assert advance(engine, state).current.id == enemy.id


def test_fey_step_tricksy_creates_magic_darkness_for_one_round():
    state, actor, _, _ = wizard(6, "illusionist")
    engine = CombatEngine(FixedDice())
    state = use(
        engine,
        state,
        SUMMON_FEY,
        slot=3,
        point=point(0, 1),
        option="phantasmal:tricksy",
    ).state
    state = advance(engine, state)
    destination = point(3, 1)
    state = use(
        engine, state, FEY_STEP, point=destination, companion_point=point(4, 1)
    ).state
    assert brightness(state, point(4, 1)) == "dark"
    state = next_round(engine, state)
    assert brightness(state, point(4, 1)) == "dark"
    state = advance(engine, state)
    assert brightness(state, point(4, 1)) == "bright"


def test_signature_counterspell_is_free_even_without_slotted_cast_budget():
    state, actor, enemy, _ = wizard(20)
    actor.signature_spells = [COUNTER, "spell.haste"]
    actor.spell_slots["3"] = 0
    enemy.feature = ["spell.magic-missile"]
    enemy.spell_slots = {"1": 1}
    engine = CombatEngine(FixedDice((20, 2)))
    pending = use(
        engine,
        advance(engine, state),
        "spell.magic-missile",
        slot=1,
        targets=[actor.id] * 3,
    ).state
    free = signature_pool(COUNTER)
    assert pending.decision.target_ids == [free]
    result = perform_decision(engine, pending, choice=free)
    assert result.state.creatures[actor.id].resources[free] == 0
    assert result.state.creatures[actor.id].spell_slots["3"] == 0
    assert any(event["kind"] == "countered" for event in result.events)


def test_paid_phantasmal_fey_uses_2024_fey_blade_and_multiattack():
    state, actor, enemy, ally = wizard(10, "illusionist")
    enemy.hp = enemy.max_hp = 90
    dice = FixedDice((20, 12), (20, 15), (6, 3), (6, 4), (20, 16), (6, 2), (6, 3))
    engine = CombatEngine(dice)
    state = use(
        engine, state, SUMMON_FEY, slot=4, point=point(0, 1), option="phantasmal:fuming"
    ).state
    state = advance(engine, state)
    assert state.current.hp == 40 and state.current.natural_flight == 30
    assert state.current.summon_illusory and state.current.ac == 16
    state = use(engine, state, FEY_STEP, point=point(2)).state
    for _ in range(2):
        outcome = use(engine, state, ATTACK, target_id=enemy.id, weapon_id="fey-blade")
        assert (
            next(row for row in outcome.events if row["kind"] == "damage")[
                "damage_type"
            ]
            == "force"
        )
        state = outcome.state
    assert state.creatures[enemy.id].hp == 64
    assert ATTACK not in engine.valid_act(state, state.current.id)
    assert not dice.rolls


def test_illusive_fey_charm_ends_when_the_creature_takes_damage():
    from app.combat_v2.state import ActionFrame
    from app.combat_v2.spells.level_03.fey import FEY_CHARM

    state, actor, enemy, _ = wizard(6, "illusionist")
    enemy.weapons = {"sword": Weapon(id="sword")}
    engine = CombatEngine(FixedDice((20, 2)))
    state = use(
        engine, state, SUMMON_FEY, slot=3, point=point(0, 1), option="mirthful"
    ).state
    spirit = advance(engine, state)
    state = use(engine, spirit, FEY_STEP, point=point(2), targets=[enemy.id]).state
    state = advance(engine, state)
    assert has(state.current, FEY_CHARM)
    for key in (actor.id, spirit.current.id):
        with pytest.raises(ValueError):
            use(engine, state, ATTACK, target_id=key, weapon_id="sword")
    engine.context(state).damage(
        ActionFrame(id="hazard", actor_id=actor.id),
        state.current,
        1,
        damage_type="fire",
    )
    assert not has(state.current, FEY_CHARM)
    assert ATTACK in engine.valid_act(state, enemy.id)


def test_wizard_sheet_preserves_spent_resources_and_rerolls_portent_only_on_long_rest(
    monkeypatch,
):
    from app import dnd2024 as dnd, party_resources, rules
    from app.combat_v2.party import creature_from_sheet, settle_party
    from app.playtest_scenarios import build_table_playtest

    room = build_table_playtest("owner", "demo")
    c = room["characters"][1]
    s = c["dnd"]
    s.update(
        level=20,
        subclass="diviner",
        slots=dnd.slots("wizard", 20),
        wizard_portent=[4],
        wizard_mastered_spells=["see-invisibility", "magic-missile"],
        wizard_signature_spells=["lightning-bolt", "haste"],
    )
    unit = creature_from_sheet(c, point(0))
    assert unit.portent == [4] and "spell.see-invisibility" in unit.mastered_spells
    unit.portent.clear()
    free = signature_pool("spell.haste")
    unit.resources[free] = 0
    settle_party(room, type("Completed", (), {"creatures": {unit.id: unit}})())
    assert s["resources"][free] == 0 and s["wizard_portent"] == []
    party_resources.recover(room, c, "short")
    assert free not in s["resources"] and s["wizard_portent"] == []
    monkeypatch.setattr(rules, "roll", lambda _notation: {"total": 17})
    party_resources.recover(room, c, "long")
    assert s["wizard_portent"] == [17, 17, 17]


def test_signature_fireball_free_cast_still_supports_sculpt_and_empowerment():
    state, actor, enemy, ally = wizard(20, "evoker")
    actor.signature_spells = ["spell.fireball", COUNTER]
    actor.spell_slots["3"] = 0
    enemy.location, ally.location = point(8), point(8, 1)
    enemy.hp = enemy.max_hp = 50
    dice = FixedDice(*[(6, 3)] * 8, (20, 2))
    engine = CombatEngine(dice)
    free = signature_pool("spell.fireball")
    outcome = use(
        engine,
        state,
        "spell.fireball",
        slot=3,
        payment=free,
        point=enemy.location,
        protected=[ally.id],
    )
    assert outcome.state.creatures[enemy.id].hp == 22
    assert outcome.state.creatures[ally.id].hp == ally.hp
    assert outcome.state.current.spell_slots["3"] == 0
    assert outcome.state.current.resources[free] == 0
    assert not dice.rolls
