"""Cleric actions, typed targets, shared pools and cross-turn effects."""

import pytest

from app.combat_v2.actions import ATTACK
from app.combat_v2.cleric import (
    CHANNEL,
    CORONA,
    DAWN,
    DUPLICITY,
    DUPLICITY_END,
    FLARE,
    GUIDED,
    INTERVENTION,
    POTENT,
    PRESERVE,
    PRIEST,
    SPARK,
    STRIKE,
    TURN,
    TURNED,
    WAR_GOD,
    WISH,
    duplicate,
)
from app.combat_v2.spells.level_03.guardians import GUARD_SLOWED, GUARDIANS
from app.combat_v2.spells.level_02.weapon import WEAPON, WEAPON_MOVE
from app.combat_v2.spells.level_04.effects import WARD
from app.combat_v2.effects import disabled, has
from app.combat_v2.geometry import brightness
from app.combat_v2.state import BattleState
from app.combat_v2.engine import CombatEngine
from test_combat_v2_actions import advance, point, scene, use
from test_combat_v2_warlock import answer, turn_to


def cleric(rank, domain=None, *features):
    state, actor, enemy, ally = scene(*features)
    actor.classes = {"cleric": rank}
    actor.cleric_domain = domain
    actor.ability_scores["wis"] = 16
    actor.spell_modifier = 3
    actor.spell_dc = 16
    actor.spell_attack = 10
    actor.resources = {CHANNEL: 4, FLARE: 3, CORONA: 3, PRIEST: 3, INTERVENTION: 1}
    actor.spell_slots = {str(rank): 2 for rank in range(1, 10)}
    enemy.ac = 12
    enemy.hp = enemy.max_hp = 60
    enemy.weapons = {
        "blade": actor.weapons["rapier"].model_copy(
            update={"id": "blade", "attack_bonus": 5}
        )
    }
    return state, actor, enemy, ally


def test_turn_only_targets_undead_and_sear_preserves_turn_then_flees():
    state, actor, enemy, ally = cleric(5)
    ally.creature_type = "construct"
    enemy.creature_type = "undead"
    engine = CombatEngine(lambda sides: 12 if sides == 20 else 4)
    with pytest.raises(ValueError):
        use(engine, state, TURN, targets=[ally.id])
    state = use(engine, state, TURN, targets=[enemy.id], option="sear").state
    undead = state.creatures[enemy.id]
    assert undead.hp == 48 and has(undead, TURNED) and disabled(undead)
    assert state.current.resources[CHANNEL] == 3
    state = advance(engine, state)
    while state.decision:
        state = answer(engine, state, accept=False)
    assert state.current.location.x >= 5 and state.current.movement == 0


def test_positive_damage_ends_turn_effect_and_unknown_type_is_not_undead():
    state, actor, enemy, _ = cleric(2)
    engine = CombatEngine(lambda _: 3)
    with pytest.raises(ValueError):
        use(engine, state, TURN, targets=[enemy.id])
    enemy.creature_type = "undead"
    state = use(engine, state, TURN, targets=[enemy.id]).state
    from app.combat_v2.state import ActionFrame

    engine.context(state).damage(
        ActionFrame(id="injury", actor_id=actor.id), state.creatures[enemy.id], 1
    )
    assert not has(state.creatures[enemy.id], TURNED)
    archive = state.model_dump()
    archive["creatures"][enemy.id]["creature_type"] = "not-an-actual-type"
    with pytest.raises(ValueError):
        BattleState.model_validate(archive)


def test_life_divides_pool_and_maximizes_spell_healing_with_slotted_bonus():
    state, actor, _, ally = cleric(17, "life", "spell.cure-wounds")
    actor.hp = 2
    ally.hp = 1
    ally.location = point(0, 1)
    engine = CombatEngine(lambda _: 1)
    with pytest.raises(ValueError):
        use(engine, state, PRESERVE, targets=[ally.id], allocations={ally.id: 9})
    state = use(
        engine,
        state,
        PRESERVE,
        targets=[actor.id, ally.id],
        allocations={actor.id: 5, ally.id: 3},
    ).state
    assert state.current.hp == 7 and state.creatures[ally.id].hp == 4
    state = turn_to(engine, advance(engine, state), actor.id)
    outcome = use(engine, state, "spell.cure-wounds", slot=1, targets=[ally.id])
    assert outcome.state.creatures[ally.id].hp == ally.max_hp
    assert outcome.state.current.hp == 10
    assert [event["value"] for event in outcome.events if event.get("maximized")] == [
        8,
        8,
    ]


def test_spark_healing_uses_wisdom_and_competes_for_channel():
    state, actor, _, ally = cleric(13, "life")
    ally.hp = 1
    engine = CombatEngine(lambda _: 2)
    state = use(engine, state, SPARK, targets=[ally.id], option="heal").state
    assert state.creatures[ally.id].hp == 10
    assert state.current.resources[CHANNEL] == 3


def test_light_flare_uses_reaction_and_gives_temp_hp_before_attack():
    state, actor, enemy, _ = cleric(6, "light")
    values = iter([3, 4, 18, 4])
    engine = CombatEngine(lambda _: next(values))
    state = advance(engine, state)
    state = use(engine, state, ATTACK, target_id=actor.id, weapon_id="blade").state
    state = answer(engine, state, rule=FLARE)
    state = answer(engine, state, rule=FLARE + ".temp_hp")
    assert state.creatures[actor.id].hp == actor.hp
    assert state.creatures[actor.id].temp_hp == 10
    assert state.creatures[actor.id].reactions == 0


def test_corona_lights_darkness_and_dawn_chooses_creatures():
    state, actor, enemy, ally = cleric(17, "light")
    for tile in state.cells:
        tile.brightness = "dark"
    engine = CombatEngine(lambda sides: 10 if sides == 20 else 4)
    state = use(engine, state, CORONA).state
    assert brightness(state, enemy.location) == "bright"
    state = turn_to(engine, advance(engine, state), actor.id)
    outcome = use(engine, state, DAWN, targets=[enemy.id])
    assert outcome.state.creatures[enemy.id].hp == 35
    assert outcome.state.creatures[ally.id].hp == ally.hp
    assert len([e for e in outcome.events if e.get("purpose") == "save:con"]) == 2


def test_war_takes_bonus_attack_and_a_self_guided_strike():
    state, actor, enemy, _ = cleric(14, "war")
    actor.cleric_blessing = STRIKE
    enemy.ac = 22
    engine = CombatEngine(lambda sides: 9 if sides == 20 else 4)
    state = use(engine, state, PRIEST, target_id=enemy.id, weapon_id="rapier").state
    state = answer(engine, state, rule=GUIDED)
    state = answer(engine, state, rule=STRIKE, choice="radiant")
    assert state.current.actions == 1 and state.current.reactions == 1
    assert state.current.resources[CHANNEL] == 3
    assert state.current.resources[PRIEST] == 2
    assert state.creatures[enemy.id].hp == 60 - 15


def test_war_gods_blessing_uses_channel_keeps_prior_concentration_and_spiritual_weapon():
    state, actor, enemy, ally = cleric(6, "war", WEAPON, "spell.bless")
    engine = CombatEngine(lambda sides: 14 if sides == 20 else 4)
    state = use(engine, state, "spell.bless", targets=[actor.id, ally.id], slot=1).state
    mark = state.current.concentration
    state = use(
        engine,
        state,
        WEAPON,
        payment=WAR_GOD,
        slot=2,
        point=point(2, 0),
        targets=[enemy.id],
    ).state
    assert state.current.concentration == mark
    assert state.current.spell_slots["2"] == 2 and state.current.resources[CHANNEL] == 3
    assert state.creatures[enemy.id].hp == 53
    state = turn_to(engine, advance(engine, state), actor.id)
    state = use(engine, state, WEAPON_MOVE, point=point(2, 0), targets=[enemy.id]).state
    assert state.creatures[enemy.id].hp == 46


def test_trickery_swap_and_shared_distraction_and_heal_on_dismissal():
    state, actor, enemy, ally = cleric(17, "trickery")
    actor.hp = 5
    engine = CombatEngine(lambda sides: 14 if sides == 20 else 3)
    state = use(engine, state, DUPLICITY, point=point(0, 1), option="swap").state
    assert state.current.location == point(0, 1)
    assert duplicate(state, state.current).center == point(0, 0)
    state = use(engine, state, DUPLICITY_END).state
    state = answer(engine, state, rule=DUPLICITY + ".heal", choice=actor.id)
    assert state.current.hp == 22 and state.current.actions == 1


def test_divine_intervention_shares_pool_and_wish_sets_recovery_counter():
    state, actor, _, ally = cleric(20, "war")
    ally.hp = 1
    engine = CombatEngine(lambda _: 3)
    state = use(
        engine,
        state,
        "spell.healing-word",
        targets=[ally.id],
        slot=1,
        payment=INTERVENTION,
    ).state
    assert state.current.actions == 0 and state.current.bonus_actions == 1
    assert (
        state.current.resources[INTERVENTION] == 0
        and state.current.spell_slots["1"] == 2
    )
    state, actor, _, _ = cleric(20, "war")
    state = use(engine, state, "spell.false-life", slot=1, payment=WISH).state
    assert (
        state.current.cleric_wish_lockout == 6
        and state.current.resources[INTERVENTION] == 0
    )


def test_guardians_slow_and_only_damage_once_per_turn():
    state, actor, enemy, ally = cleric(5, "life", GUARDIANS)
    engine = CombatEngine(lambda sides: 8 if sides == 20 else 4)
    state = use(engine, state, GUARDIANS, targets=[ally.id], slot=3).state
    assert has(state.creatures[enemy.id], GUARD_SLOWED)
    assert not has(state.creatures[ally.id], GUARD_SLOWED)
    state = advance(engine, state)
    hp = state.creatures[enemy.id].hp
    state = advance(engine, state)
    assert state.creatures[enemy.id].hp == hp - 12


def test_death_ward_then_revivify_uses_a_confirmed_recent_death():
    state, actor, enemy, ally = cleric(7, "life", "spell.death-ward", "spell.revivify")
    ally.location = point(0, 1)
    ally.hp = 5
    engine = CombatEngine(lambda _: 8)
    state = use(engine, state, "spell.death-ward", slot=4, targets=[ally.id]).state
    from app.combat_v2.state import ActionFrame

    ctx = engine.context(state)
    target = state.creatures[ally.id]
    impact = ActionFrame(id="damage", actor_id=enemy.id)
    ctx.damage(impact, target, 30, damage_type="slashing")
    assert target.hp == 1 and not target.dead and not has(target, WARD)
    ctx.damage(impact, target, 30, damage_type="slashing")
    assert target.dead and target.died_round == state.round
    state = turn_to(engine, advance(engine, state), actor.id)
    state = use(engine, state, "spell.revivify", slot=3, targets=[ally.id]).state
    assert state.creatures[ally.id].hp == 1 and not state.creatures[ally.id].dead


def test_potent_cantrip_and_divine_spark_use_different_sources():
    state, actor, enemy, ally = cleric(14, "life", "spell.sacred-flame")
    actor.cleric_blessing = POTENT
    engine = CombatEngine(lambda sides: 10 if sides == 20 else 4)
    state = use(engine, state, "spell.sacred-flame", targets=[enemy.id]).state
    state = answer(engine, state, rule=POTENT, choice=ally.id)
    assert state.creatures[enemy.id].hp == 45
    assert state.creatures[ally.id].temp_hp == 6


def test_duplicate_projects_touch_spell_without_sharing_senses():
    state, actor, enemy, ally = cleric(6, "trickery", "spell.cure-wounds")
    ally.location = point(4, 0)
    ally.hp = 1
    engine = CombatEngine(lambda _: 3)
    state = use(engine, state, DUPLICITY, point=point(3, 0)).state
    with pytest.raises(ValueError):
        use(engine, state, "spell.cure-wounds", targets=[ally.id], slot=1)
    state = use(
        engine,
        state,
        "spell.cure-wounds",
        through_duplicate=True,
        targets=[ally.id],
        slot=1,
    ).state
    assert state.creatures[ally.id].hp == 10


def test_dawn_clears_magical_darkness_and_ends_its_concentration():
    from app.combat_v2.state import Effect, Zone
    from app.combat_v2.spells.level_02.areas import MAGICAL_DARKNESS

    state, actor, enemy, ally = cleric(6, "light")
    enemy.concentration = "darkness"
    state.zones.append(
        Zone(
            effect=Effect(
                instance_id="darkness",
                definition_id=MAGICAL_DARKNESS,
                source_id=enemy.id,
                spell_id="spell.darkness",
                spell_rank=2,
                concentration_id="darkness",
            ),
            center=point(1, 0),
            cells=[],
        )
    )
    assert brightness(state, actor.location) == "dark"
    state = use(CombatEngine(lambda _: 2), state, DAWN).state
    assert not state.zones and state.creatures[enemy.id].concentration is None
    assert brightness(state, actor.location) == "bright"
