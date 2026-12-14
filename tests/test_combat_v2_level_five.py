"""End-to-end coverage for the remaining fifth-rank combat spells."""

import pytest

from app.combat_v2.effects import drop_concentration, has, speed
from app.combat_v2.engine import CombatEngine
from app.combat_v2.spells.level_01.effects import SHIELD
from app.combat_v2.spells.level_02.areas import blocks_verbal
from app.combat_v2.spells.level_05 import celestial, control, hand, strikes, zones
from app.combat_v2.state import ActionFrame
from test_combat_v2_actions import advance, point, use
from test_combat_v2_level_one import attack, roll, setup
from test_combat_v2_warlock import answer


def scene(*features):
    state, caster, enemy, ally = setup(*features, large=True)
    caster.spell_slots["5"] = 2
    return CombatEngine(roll), state, caster, enemy, ally


def test_banishing_smite_on_a_melee_hit_and_returns_when_concentration_ends():
    engine, state, caster, enemy, _ = scene(strikes.BANISHING)
    enemy.hp = 60
    state = attack(engine, state, enemy.id).state
    state = answer(engine, state, choice="5", rule=strikes.BANISHING)
    assert state.creatures[enemy.id].hp == 33
    assert state.creatures[enemy.id].banished
    assert state.current.bonus_actions == 0 and state.current.spell_slots["5"] == 1
    drop_concentration(
        engine.context(state), ActionFrame(id="drop", actor_id=caster.id), state.current
    )
    assert not state.creatures[enemy.id].banished


def test_steel_wind_strike_resumes_after_shield_then_teleports():
    engine, state, caster, enemy, ally = scene(strikes.STEEL)
    enemy.ac = 16
    enemy.feature.append(SHIELD)
    state = use(
        engine,
        state,
        strikes.STEEL,
        slot=5,
        targets=[enemy.id, ally.id],
        point=point(2),
    ).state
    assert state.decision.rule_id == SHIELD
    assert state.current.location == caster.location
    state = answer(engine, state, rule=SHIELD)
    assert state.creatures[enemy.id].hp == 100
    assert state.creatures[ally.id].hp == 76
    assert state.current.location == point(2) and state.current.spell_slots["5"] == 1


def test_circle_of_power_protects_successful_spell_saves_only_inside_aura():
    engine, state, caster, enemy, ally = scene(control.CIRCLE)
    enemy.feature.append("spell.fireball")
    enemy.spell_slots["3"] = 1
    ally.location = point(7, 1)
    caster.saves["dex"] = ally.saves["dex"] = 10
    state = use(engine, state, control.CIRCLE, slot=5).state
    state = advance(engine, state)
    state = use(engine, state, "spell.fireball", slot=3, point=point(4, 1)).state
    assert state.creatures[caster.id].hp == 100
    assert state.creatures[ally.id].hp == 84
    assert (
        control.save_damage(
            engine.context(state), state.creatures[caster.id], False, 20
        )
        == 20
    )


def test_bigby_hand_grapple_crush_and_destruction():
    engine, state, caster, enemy, ally = scene(hand.HAND)
    enemy.weapons["sword"].attack_bonus = 12
    enemy.weapons["sword"].damage_bonus = 100
    state = use(
        engine,
        state,
        hand.HAND,
        slot=5,
        option="grapple",
        targets=[enemy.id],
        point=point(2),
    ).state
    key = next(iter(state.objects))
    assert state.objects[key].hp == caster.max_hp and state.objects[key].ac == 20
    assert speed(state.creatures[enemy.id]) == 0
    with pytest.raises(ValueError):
        use(engine, state, hand.COMMAND, option="crush", targets=[enemy.id])
    for _ in state.order:
        state = advance(engine, state)
    state = use(engine, state, hand.COMMAND, option="crush", targets=[enemy.id]).state
    assert state.creatures[enemy.id].hp == 81 and state.current.bonus_actions == 0
    state = advance(engine, state)
    state = use(engine, state, hand.HIT_OBJECT, option="sword", targets=[key]).state
    assert key not in state.objects
    assert state.creatures[caster.id].concentration is None
    assert speed(state.creatures[enemy.id]) == 30


def test_elemental_start_exposure_and_repeated_save():
    engine, state, _, enemy, _ = scene(zones.ELEMENTAL)
    state = use(
        engine, state, zones.ELEMENTAL, slot=5, option="fire", point=point(2)
    ).state
    state = advance(engine, state)
    state = answer(engine, state, rule=zones.ELEMENTAL)
    assert state.current.hp == 68 and has(state.current, zones.BOUND)
    for _ in state.order:
        state = advance(engine, state)
    assert state.current.id == enemy.id and state.current.hp == 52
    state.current.saves["dex"] = 10
    for _ in state.order:
        state = advance(engine, state)
    assert not has(state.current, zones.BOUND) and state.current.hp == 52


def test_jallarzi_blocks_verbal_casting_and_triggers_at_end_of_turn():
    engine, state, _, enemy, _ = scene(zones.JALLARZI)
    enemy.location = point(5)
    enemy.feature.append("spell.magic-missile")
    state = use(engine, state, zones.JALLARZI, slot=5, point=point(5)).state
    assert state.creatures[enemy.id].hp == 84
    assert zones.blinded(state, state.creatures[enemy.id])
    state = advance(engine, state)
    assert blocks_verbal(state, state.current)
    with pytest.raises(ValueError):
        use(engine, state, "spell.magic-missile", slot=1, targets=["fighter"])
    state = advance(engine, state)
    assert state.creatures[enemy.id].hp == 68


@pytest.mark.parametrize("form, ac", [("avenger", 16), ("defender", 18)])
def test_celestial_forms_heal_once_and_dismiss_with_concentration(form, ac):
    engine, state, caster, _, _ = scene(celestial.CELESTIAL)
    caster.hp = 55
    state = use(
        engine, state, celestial.CELESTIAL, slot=5, option=form, point=point(0, 1)
    ).state
    state = advance(engine, state)
    spirit = state.current
    assert (
        spirit.creature_type == "celestial"
        and spirit.ac == ac
        and spirit.natural_flight == 40
    )
    state = use(engine, state, celestial.HEAL, targets=[caster.id]).state
    assert (
        state.creatures[caster.id].hp == 68
        and state.current.resources[celestial.HEAL] == 0
    )
    drop_concentration(
        engine.context(state),
        ActionFrame(id="drop", actor_id=caster.id),
        state.creatures[caster.id],
    )
    assert state.creatures[spirit.id].hp == 0


def test_regal_presence_offers_damage_and_push_separately():
    engine, state, _, enemy, ally = scene(zones.YOLANDE)
    ally.location = point(7)
    state = use(engine, state, zones.YOLANDE, slot=5).state
    state = advance(engine, state)
    state = advance(engine, state)
    assert state.decision.purpose == "presence-save"
    state = answer(engine, state, rule=zones.YOLANDE)
    assert state.decision.purpose == "presence-push"
    state = answer(engine, state, rule=zones.YOLANDE)
    assert state.creatures[enemy.id].hp == 84 and state.creatures[enemy.id].prone
    assert state.creatures[enemy.id].location == point(3)


def test_defender_mace_offers_temporary_hp_and_allows_two_attacks():
    engine, state, caster, enemy, _ = scene(celestial.CELESTIAL)
    state = use(
        engine, state, celestial.CELESTIAL, slot=5, option="defender", point=point(0, 1)
    ).state
    state = advance(engine, state)
    state = use(
        engine, state, "core.attack", target_id=enemy.id, weapon_id="radiant-mace"
    ).state
    assert state.decision.rule_id == celestial.BLESSING
    state = answer(engine, state, rule=celestial.BLESSING, choice=caster.id)
    assert state.creatures[caster.id].temp_hp == 4
    state = use(
        engine, state, "core.attack", target_id=enemy.id, weapon_id="radiant-mace"
    ).state
    state = answer(engine, state, accept=False, rule=celestial.BLESSING)
    assert state.creatures[enemy.id].hp == 76


def test_all_fifth_rank_spells_in_the_combat_scope_have_runtime_entries():
    from app.character_loadout import spells
    from app.combat_v2.content import REGISTRY
    from app.combat_v2.scope import BATTLE_SPELL_ALIASES, BATTLE_SPELLS
    from app.combat_v2.spells.catalog import TRIGGERED_SPELL_RANKS

    ids = {
        BATTLE_SPELL_ALIASES.get(key, key)
        for key, spell in spells().items()
        if key in BATTLE_SPELLS and spell["level"] == 5
    }
    assert len(ids) == 22
    assert {
        "spell." + key for key in ids
    } <= REGISTRY.actions.keys() | TRIGGERED_SPELL_RANKS.keys()


def test_sculpt_spells_protects_only_selected_creatures_from_storm_damage():
    engine, state, caster, enemy, ally = scene(zones.JALLARZI)
    caster.classes["wizard"] = 6
    caster.wizard_school = "evoker"
    enemy.location, ally.location = point(5), point(5, 1)
    state = use(
        engine, state, zones.JALLARZI, slot=5, point=point(5), protected=[ally.id]
    ).state
    assert state.creatures[enemy.id].hp == 84
    assert state.creatures[ally.id].hp == 100
    assert blocks_verbal(state, state.creatures[ally.id])


def test_bigby_interposing_hand_grants_cover_and_makes_its_cell_difficult():
    engine, state, caster, enemy, _ = scene(hand.HAND)
    enemy.location = point(4)
    state = use(engine, state, hand.HAND, slot=5, point=point(2)).state
    caster, enemy = state.creatures[caster.id], state.creatures[enemy.id]
    assert engine.context(state).armor_class(caster, enemy) == caster.ac + 2
    assert hand.difficult(state, enemy, point(2))
    assert not hand.difficult(state, caster, point(2))
