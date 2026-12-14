"""Warlock behavior across attack hooks, spell payment and patron turn events."""

import pytest

from app.combat_v2.actions import ATTACK
from app.combat_v2.engine import Answer, CombatEngine
from app.combat_v2.effects import BLINDED, has
from app.combat_v2.state import BattleState
from app.combat_v2.warlock import (
    AGONIZING,
    ARCANUM,
    BLADE,
    CHAIN,
    CHAIN_FREE,
    CUNNING,
    DEVOURING,
    FUNNEL,
    INVESTMENT,
    LIFE,
    LIFE_HEAL,
    REPEL,
    SMITE,
    SMITE_PRONE,
    SPEAR,
    THIRSTING,
)
from app.combat_v2.warlock_patrons import (
    BEGUILING,
    ESCAPE,
    FEY_STEP,
    HURL,
    LUCK,
    RESET,
    TETHER,
    VENGEANCE,
)
from app.combat_v2.spells.level_01.hex import HEX
from app.combat_v2.spells.level_02.step import MISTY
from app.combat_v2.spells.level_04.effects import ABERRATION
from app.combat_v2.spells.cantrips.attacks import ELDRITCH_BLAST
from test_combat_v2_actions import advance, point, scene, use


def warlock(rank, patron=None, *features):
    state, actor, enemy, ally = scene(*features)
    actor.classes = {"warlock": rank}
    actor.warlock_patron = patron
    actor.ability_scores["cha"] = 18
    actor.spell_dc = 16
    actor.hit_dice = 5
    actor.spell_slots = {str(min(5, (rank + 1) // 2)): 2}
    actor.spell_slot_maxima = actor.spell_slots.copy()
    enemy.ac = 10
    enemy.hp = enemy.max_hp = 200
    return state, actor, enemy, ally


def answer(engine, state, accept=True, choice=None, rule=None):
    window = state.decision
    if rule:
        assert window.rule_id == rule
    state = BattleState.model_validate_json(state.model_dump_json())
    return engine.answer(
        state,
        window.controller,
        Answer(
            window_id=window.id,
            revision=state.revision,
            accept=accept,
            target_id=choice,
        ),
    ).state


def roll(sides):
    return 15 if sides == 20 else 4 if sides >= 4 else sides


def turn_to(engine, state, actor):
    for _ in range(len(state.order) + 1):
        if state.current.id == actor:
            return state
        state = advance(engine, state)
    raise AssertionError("Turn never reached actor")


def test_pact_weapon_charisma_three_attacks_and_optional_smite_and_lifedrinker():
    state, actor, enemy, _ = warlock(12)
    actor.invocations = {id: [] for id in (BLADE, THIRSTING, DEVOURING, SMITE, LIFE)}
    actor.hp = 8
    engine = CombatEngine(roll)
    state = use(engine, state, BLADE, option="rapier").state
    for number in range(3):
        state = use(
            engine,
            state,
            ATTACK,
            target_id=enemy.id,
            weapon_id="pact:rapier",
            option="radiant",
        ).state
        if number == 0:
            state = answer(engine, state, rule=SMITE)
            state = answer(engine, state, rule=SMITE_PRONE)
            state = answer(engine, state, choice="necrotic", rule=LIFE)
            state = answer(engine, state, rule=LIFE_HEAL)
    assert state.creatures[enemy.id].hp == 200 - 3 * 8 - 24 - 4
    assert state.creatures[enemy.id].prone
    assert state.current.actions == state.current.pact_attacks == 0
    assert state.current.spell_slots["5"] == 1 and state.current.hit_dice == 4
    with pytest.raises(ValueError):
        use(engine, state, ATTACK, target_id=enemy.id, weapon_id="pact:rapier")


def test_eldritch_blast_bears_invocations_on_every_separate_beam():
    state, actor, enemy, _ = warlock(5, "great-old-one", ELDRITCH_BLAST)
    enemy.location = point(3)
    actor.invocations = {key: [ELDRITCH_BLAST] for key in (AGONIZING, REPEL, SPEAR)}
    enemy.damage_resistances = ["force"]
    engine = CombatEngine(roll)
    state = use(
        engine, state, ELDRITCH_BLAST, targets=[enemy.id, enemy.id], psychic_damage=True
    ).state
    state = answer(engine, state, choice="10", rule=REPEL)
    state = answer(engine, state, accept=False, rule=REPEL)
    assert state.creatures[enemy.id].location == point(5)
    assert state.creatures[enemy.id].hp == 184 and state.current.actions == 0


def test_archfey_reacts_to_attack_and_can_reset_with_pact_slot():
    state, actor, enemy, _ = warlock(10, "archfey", MISTY)
    actor.resources.update({BEGUILING: 1, FEY_STEP: 1})
    actor.ac = 10
    enemy.weapons["sword"] = actor.weapons["rapier"].model_copy(
        update={"id": "sword", "attack_bonus": 10}
    )
    engine = CombatEngine(lambda sides: 11 if sides == 20 else 6)
    state = use(
        engine,
        state,
        MISTY,
        payment=FEY_STEP,
        slot=2,
        point=point(0, 1),
        option="refresh",
    ).state
    assert state.current.temp_hp == 6 and state.current.spell_slots["5"] == 2
    state = advance(engine, state)
    state.creatures[enemy.id].location = point(1, 1)
    state = use(engine, state, ATTACK, target_id=actor.id, weapon_id="sword").state
    state = answer(engine, state, rule=BEGUILING)
    state = answer(engine, state, rule=BEGUILING + ".retaliate")
    assert state.creatures[actor.id].resources[BEGUILING] == 0
    assert state.creatures[actor.id].reactions == 0
    state = turn_to(engine, state, actor.id)
    state = use(engine, state, RESET, option=BEGUILING).state
    assert state.current.resources[BEGUILING] == 1 and state.current.actions == 1
    assert state.current.spell_slots["5"] == 1


def test_fiend_exile_returns_and_dark_luck_runs_after_failed_save():
    state, actor, enemy, ally = warlock(14, "fiend")
    actor.resources.update({HURL: 1, LUCK: 1})
    engine = CombatEngine(lambda sides: 12 if sides == 20 else 4)
    state = use(engine, state, ATTACK, target_id=enemy.id, weapon_id="rapier").state
    state = answer(engine, state, rule=HURL)
    assert state.creatures[enemy.id].banished
    assert state.creatures[enemy.id].hp < 168
    state = advance(engine, state)
    assert state.current.id != enemy.id
    state = turn_to(engine, state, actor.id)
    state = advance(engine, state)
    assert not state.creatures[enemy.id].banished

    state, actor, enemy, _ = warlock(6, "fiend")
    actor.resources[LUCK] = 1
    actor.saves["wis"] = 0
    enemy.feature = ["spell.hideous-laughter"]
    enemy.spell_dc = 13
    engine = CombatEngine(lambda sides: 9 if sides == 20 else 4)
    state = advance(engine, state)
    state = use(
        engine, state, "spell.hideous-laughter", slot=1, targets=[actor.id]
    ).state
    assert state.creatures[actor.id].resources[LUCK] == 1
    state = answer(engine, state, rule=LUCK)
    assert state.creatures[actor.id].resources[LUCK] == 0
    assert not state.creatures[actor.id].buff


def test_great_old_one_hex_maluses_and_independent_thrall():
    state, actor, enemy, _ = warlock(14, "great-old-one", HEX, ABERRATION)
    actor.resources[TETHER] = 1
    engine = CombatEngine(roll)
    state = use(engine, state, HEX, slot=5, targets=[enemy.id], option="wis").state
    mark = state.current.concentration
    state = turn_to(engine, advance(engine, state), actor.id)
    state = use(engine, state, TETHER, targets=[enemy.id]).state
    assert has(state.creatures[enemy.id], TETHER)
    state = use(
        engine,
        state,
        ABERRATION,
        slot=5,
        option="thrall:beholderkin",
        point=point(2, 1),
    ).state
    aberration = next(
        u for u in state.creatures.values() if u.summon_spell == ABERRATION
    )
    assert (
        aberration.temp_hp == 18 and aberration.summon_expires_round == state.round + 10
    )
    assert state.current.concentration == mark


def test_celestial_offers_vengeance_before_d20_and_uses_selective_damage():
    state, actor, enemy, ally = warlock(14, "celestial")
    actor.resources[VENGEANCE] = 1
    ally.hp = 0
    ally.prone = True
    ally.side = actor.side = "party"
    engine = CombatEngine(roll)
    state = advance(engine, advance(engine, state))
    assert state.creatures[ally.id].hp == 0
    state = answer(engine, state, rule=VENGEANCE)
    state = answer(engine, state, rule=VENGEANCE + ".stand")
    while state.decision:
        state = answer(
            engine,
            state,
            accept=state.decision.subject_id == enemy.id,
            rule=VENGEANCE + ".target",
        )
    assert state.creatures[ally.id].hp == ally.max_hp // 2
    assert state.creatures[enemy.id].hp == 188 and has(
        state.creatures[enemy.id], BLINDED
    )
    assert state.creatures[actor.id].reactions == 1


def test_chain_familiar_and_funnel_spends_hit_dice_while_arcanum_is_separate():
    state, actor, enemy, _ = warlock(15, "fiend")
    actor.invocations = {key: [] for key in (CHAIN, INVESTMENT, FUNNEL)}
    key = "spell.power-word-stun"
    actor.arcanum = [key]
    actor.resources[ARCANUM + key] = 1
    engine = CombatEngine(roll)
    state = use(
        engine,
        state,
        "spell.find-familiar",
        payment=CHAIN_FREE,
        slot=1,
        option="imp:swim",
        point=point(0, 1),
    ).state
    familiar = next(u for u in state.creatures.values() if u.familiar)
    assert familiar.creature_type == "fiend" and familiar.swim_speed == 40
    state = use(engine, state, FUNNEL, targets=[familiar.id], dice_count=2).state
    assert state.creatures[familiar.id].temp_hp == 16 and state.current.hit_dice == 3
    state = turn_to(engine, advance(engine, state), actor.id)
    state = use(
        engine, state, key, slot=8, payment=ARCANUM + key, targets=[enemy.id]
    ).state
    assert state.current.resources[ARCANUM + key] == 0
    assert state.current.spell_slots["5"] == 2


def test_magical_cunning_maintains_ten_rounds_and_master_restores_all_slots():
    state, actor, _, _ = warlock(20)
    actor.resources[CUNNING] = 1
    actor.spell_slots = {"5": 0}
    actor.spell_slot_maxima = {"5": 4}
    engine = CombatEngine(roll)
    for turn in range(10):
        state = use(engine, state, CUNNING).state
        if turn < 9:
            assert state.current.spell_slots["5"] == 0
            assert state.current.resources[CUNNING] == 1
            state = turn_to(engine, advance(engine, state), actor.id)
    assert state.current.spell_slots["5"] == 4
    assert state.current.resources[CUNNING] == 0
    assert state.current.ritual is state.current.concentration is None


def test_archfey_escape_can_select_step_without_spending_a_pact_slot():
    from app.combat_v2.warlock_patrons import DISAPPEAR

    state, actor, enemy, _ = warlock(6, "archfey")
    actor.resources[FEY_STEP] = 1
    enemy.weapons["sword"] = actor.weapons["rapier"].model_copy(
        update={"id": "sword", "attack_bonus": 10}
    )
    engine = CombatEngine(roll)
    state = advance(engine, state)
    state = use(engine, state, ATTACK, weapon_id="sword", target_id=actor.id).state
    state = answer(engine, state, rule=ESCAPE, choice="0,1")
    state = answer(engine, state, rule=ESCAPE + ".step", choice="disappear")
    actor = state.creatures[actor.id]
    assert actor.location == point(0, 1) and actor.spell_slots["3"] == 2
    assert has(actor, DISAPPEAR) and actor.resources[FEY_STEP] == actor.reactions == 0


def test_at_will_darkvision_and_maximum_temp_hp():
    from app.combat_v2.geometry import visible
    from app.combat_v2.warlock import DEVIL, VIGOR

    state, actor, enemy, _ = warlock(5, None, "spell.darkness")
    actor.invocations = {DEVIL: [], VIGOR: []}
    enemy.darkvision = 120
    engine = CombatEngine(roll)
    state = use(engine, state, "spell.false-life", slot=1, payment=VIGOR).state
    assert state.current.temp_hp == 12 and state.current.spell_slots["3"] == 2
    state = turn_to(engine, advance(engine, state), actor.id)
    state = use(engine, state, "spell.darkness", slot=3, point=point(2, 0)).state
    spot = point(2, 0)
    assert visible(state, state.current, spot)
    assert not visible(state, state.creatures[enemy.id], spot)


def test_book_holder_prevents_one_drop_to_zero_and_writer_pays_action():
    from app.combat_v2.warlock import PROTECTORS, PROTECTOR_PAGE, TOME

    state, actor, enemy, ally = warlock(9)
    actor.invocations = {PROTECTORS: [], TOME: []}
    actor.resources[PROTECTORS] = 1
    ally.location = point(0, 1)
    ally.hp = 1
    enemy.weapons["sword"] = actor.weapons["rapier"].model_copy(
        update={"id": "sword", "attack_bonus": 10}
    )
    engine = CombatEngine(roll)
    state = turn_to(engine, advance(engine, state), ally.id)
    state = use(engine, state, PROTECTOR_PAGE, option="write", targets=[actor.id]).state
    assert state.current.actions == 0
    state = turn_to(engine, state, enemy.id)
    state = use(engine, state, ATTACK, weapon_id="sword", target_id=ally.id).state
    assert state.creatures[ally.id].hp == 1
    assert state.creatures[actor.id].resources[PROTECTORS] == 0


@pytest.mark.parametrize("form", ["mind-flayer", "slaad"])
def test_2024_aberration_forms_resolve_at_start_of_the_summons_turn(form):
    state, actor, enemy, ally = warlock(14, "great-old-one", ABERRATION)
    ally.location = point(5, 1)
    enemy.location = point(2, 1)
    engine = CombatEngine(roll)
    state = use(engine, state, ABERRATION, slot=5, option=form, point=point(1, 1)).state
    spirit = next(u for u in state.creatures.values() if u.summon_spell == ABERRATION)
    spirit.hp -= 10
    state = advance(engine, state)
    assert state.current.id == spirit.id
    if form == "mind-flayer":
        assert state.creatures[enemy.id].hp == 192
        assert state.current.weapons["aberrant-strike"].damage_sides == 8
    else:
        assert state.current.hp == spirit.max_hp - 5
        assert state.creatures[enemy.id].hp == 200
