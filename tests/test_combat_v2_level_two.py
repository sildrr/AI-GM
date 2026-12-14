"""Focused coverage for the newly registered second-level combat spells."""

import pytest

from app.combat_v2.effects import BLINDED, POISONED, disabled, has
from app.combat_v2.engine import CombatEngine
from app.combat_v2.geometry import brightness, sees_creature
from app.combat_v2.paladin import immune, restrained
from app.combat_v2.spells.level_02.attacks import (
    ACID,
    ACID_ARROW,
    BLADE_ATTACK,
    BLADE_DROP,
    BLADE_RECALL,
    DRAGON_BREATH,
    EXHALE,
    FLAME_BLADE,
    RAYS,
)
from app.combat_v2.spells.level_02.conditions import (
    CALM,
    COMPOSED,
    DEAFENED,
    ENFEEBLE,
    HOLD,
    MIND_SPIKE,
    PARALYZED,
    SENSES,
    TRACKED,
    WEAK,
    WEAK_ATTACK,
)
from app.combat_v2.spells.level_02.effects import BOND, VIGOR
from app.combat_v2.spells.level_02.illusions import BLUR
from app.combat_v2.spells.level_02.prayer import PRAYER
from app.combat_v2.spells.level_02.terrain import (
    ESCAPE,
    FLAMING,
    MOON_MOVE,
    MOONBEAM,
    RESTRAINED,
    ROLL_SPHERE,
    SPHERE,
    SPIKE_GROWTH,
    WEB,
)
from app.combat_v2.spells.level_02.weapon import MAGIC_WEAPON, SHINES, SHINING
from app.combat_v2.state import ActionFrame, BattleObject, BattleState, Effect
from test_combat_v2_actions import advance, point, use
from test_combat_v2_level_one import attack, setup
from test_combat_v2_warlock import answer

BARK = "spell.barkskin"
BOND_SPELL = "spell.warding-bond"
CONTINUAL = "spell.continual-flame"
DARK = "spell.darkvision"
PROTECT = "spell.protection-from-poison"


def prepare(*ids):
    state, caster, enemy, ally = setup(*ids, large=True)
    ally.location = point(0, 1)
    for unit in (caster, enemy, ally):
        unit.creature_type = "humanoid"
    caster.spell_slots.update({"2": 3, "3": 2})
    return state, caster, enemy, ally


def dice(sides):
    return 12 if sides == 20 else 4 if sides >= 4 else sides


def engine():
    return CombatEngine(dice)


def damage(state, target, amount, kind, source="wizard"):
    ctx = engine().context(state)
    ctx.damage(
        ActionFrame(id="test:damage", actor_id=source), target, amount, damage_type=kind
    )
    return ctx.events


def test_hold_person_restricts_humanoid_and_releases_after_repeat_save():
    e = engine()
    state, caster, enemy, _ = prepare(HOLD)
    enemy.creature_type = "beast"
    with pytest.raises(ValueError, match="类人"):
        use(e, state, HOLD, slot=2, targets=[enemy.id])
    enemy.creature_type = "humanoid"
    state = use(e, state, HOLD, slot=2, targets=[enemy.id]).state
    assert disabled(state.creatures[enemy.id])
    state = advance(e, state)
    state.current.saves["wis"] = 10
    state = advance(e, state)
    assert not has(state.creatures[enemy.id], PARALYZED)
    assert not state.creatures[caster.id].concentration


@pytest.mark.parametrize("choice, key", [("blinded", BLINDED), ("deafened", DEAFENED)])
def test_blindness_deafness_upcast_and_repeat_save(choice, key):
    e = engine()
    state, _, enemy, ally = prepare(SENSES)
    state = use(
        e, state, SENSES, slot=3, targets=[enemy.id, ally.id], option=choice
    ).state
    assert all(has(state.creatures[u.id], key) for u in (enemy, ally))
    assert not state.current.concentration
    state = advance(e, state)
    state.current.saves["con"] = 10
    state = advance(e, state)
    assert not has(state.creatures[enemy.id], key) and has(state.current, key)


def test_calm_suppresses_existing_fear_and_grants_immunity_until_ended():
    from app.combat_v2.effects import drop_concentration
    from app.combat_v2.paladin import FEAR, frightened

    e = engine()
    state, caster, enemy, ally = prepare(CALM)
    enemy.creature_type = "beast"
    ally.buff.append(Effect(instance_id="fear", definition_id=FEAR, source_id=enemy.id))
    assert frightened(state, ally)
    with pytest.raises(ValueError, match="只结算"):
        use(e, state, CALM, slot=2, point=point(1), allocations={ally.id: 1})
    state = use(e, state, CALM, slot=2, point=point(1)).state
    enemy, ally = state.creatures[enemy.id], state.creatures[ally.id]
    assert not has(enemy, COMPOSED) and has(ally, COMPOSED)
    assert all(immune(state, ally, condition) for condition in ("charmed", "frightened"))
    assert has(ally, FEAR) and not frightened(state, ally)
    drop_concentration(e.context(state), ActionFrame(id="end-calm", actor_id=caster.id), state.current)
    assert frightened(state, ally) and not immune(state, ally, "charmed")


def test_enfeeblement_failed_save_decreases_weapon_damage():
    e = engine()
    state, caster, enemy, _ = prepare(ENFEEBLE)
    state = use(e, state, ENFEEBLE, slot=2, targets=[enemy.id]).state
    assert has(state.creatures[enemy.id], WEAK)
    state = advance(e, state)
    state = attack(e, state, caster.id).state
    assert state.creatures[caster.id].hp == 97


def test_enfeeblement_passed_save_leaves_only_next_attack_penalty():
    e = engine()
    state, caster, enemy, _ = prepare(ENFEEBLE)
    enemy.saves["con"] = 10
    state = use(e, state, ENFEEBLE, slot=2, targets=[enemy.id]).state
    assert not state.current.concentration and has(
        state.creatures[enemy.id], WEAK_ATTACK
    )
    state = advance(e, state)
    state = attack(e, state, caster.id).state
    assert not has(state.current, WEAK_ATTACK)


def test_mind_spike_reveals_invisibility_only_to_its_caster():
    e = engine()
    state, caster, enemy, ally = prepare(MIND_SPIKE)
    state = use(e, state, MIND_SPIKE, slot=2, targets=[enemy.id]).state
    enemy = state.creatures[enemy.id]
    assert enemy.hp == 88 and has(enemy, TRACKED)
    enemy.buff.append(
        Effect(
            instance_id="invisible",
            definition_id="spell.invisibility.effect",
            source_id=enemy.id,
        )
    )
    assert sees_creature(state, state.current, enemy)
    assert not sees_creature(state, state.creatures[ally.id], enemy)


def test_continual_flame_follows_carried_object_and_can_be_covered():
    e = engine()
    state, _, enemy, ally = prepare(CONTINUAL)
    for cell in state.cells:
        cell.brightness = "dark"
    state.objects["lamp"] = BattleObject(
        id="lamp", name="灯", location=ally.location, carried_by=ally.id
    )
    state = use(e, state, CONTINUAL, slot=2, targets=["lamp"]).state
    state.creatures[ally.id].location = point(8)
    assert brightness(state, point(8)) == "bright"
    assert brightness(state, enemy.location) == "dim"
    state.objects["lamp"].covered = True
    assert brightness(state, point(8)) == "dark"


def test_darkvision_extends_natural_vision_to_150_feet():
    state, caster, _, _ = prepare(DARK)
    for cell in state.cells:
        cell.brightness = "dark"
    state.creatures["wizard"].location = point(29)
    state = use(engine(), state, DARK, slot=2, targets=[caster.id]).state
    assert sees_creature(state, state.current, state.creatures["wizard"])
    assert state.current.darkvision == caster.darkvision


def test_barkskin_raises_armor_floor_without_concentration():
    e = engine()
    state, _, _, ally = prepare(BARK)
    state = use(e, state, BARK, slot=2, targets=[ally.id]).state
    assert not state.current.concentration
    assert e.context(state).armor_class(state.creatures[ally.id]) == 17
    state.creatures[ally.id].ac = 19
    assert e.context(state).armor_class(state.creatures[ally.id]) == 19


def test_protection_from_poison_clears_condition_and_halves_poison_only():
    state, _, _, ally = prepare(PROTECT)
    ally.buff.append(
        Effect(instance_id="poison", definition_id=POISONED, source_id=ally.id)
    )
    state = use(engine(), state, PROTECT, slot=2, targets=[ally.id]).state
    ally = state.creatures[ally.id]
    assert not has(ally, POISONED)
    damage(state, ally, 10, "poison")
    damage(state, ally, 10, "acid")
    assert ally.hp == 85


def test_warding_bond_grants_ac_and_copies_post_resistance_damage():
    e = engine()
    state, caster, _, ally = prepare(BOND_SPELL)
    state = use(e, state, BOND_SPELL, slot=2, targets=[ally.id]).state
    ally = state.creatures[ally.id]
    assert e.context(state).armor_class(ally) == 14
    damage(state, ally, 20, "fire")
    assert ally.hp == state.creatures[caster.id].hp == 90
    state.current.location = point(25)
    damage(state, ally, 8, "acid")
    assert ally.hp == 82 and not has(ally, BOND)


def test_arcane_vigor_spends_hit_dice_and_uses_spell_modifier_once():
    state, caster, _, _ = prepare(VIGOR)
    caster.hp, caster.hit_dice = 65, 3
    state = use(engine(), state, VIGOR, slot=2, dice_count=2).state
    assert (state.current.hp, state.current.hit_dice, state.current.bonus_actions) == (
        76,
        1,
        0,
    )


def test_magic_weapon_upcast_modifies_hit_and_damage_without_mutating_weapon():
    e = engine()
    state, _, enemy, _ = prepare(MAGIC_WEAPON)
    state = use(e, state, MAGIC_WEAPON, slot=3, option="sword").state
    state = attack(e, state, enemy.id).state
    assert (
        state.creatures[enemy.id].hp == 91
        and state.current.weapons["sword"].attack_bonus == 5
    )
    assert state.current.concentration is None


@pytest.mark.parametrize("hit", [True, False])
def test_acid_arrow_miss_or_delayed_damage(hit):
    e = engine()
    state, _, enemy, _ = prepare(ACID_ARROW)
    enemy.ac = 13 if hit else 30
    state = use(e, state, ACID_ARROW, slot=3, targets=[enemy.id]).state
    assert state.creatures[enemy.id].hp == (80 if hit else 90)
    assert has(state.creatures[enemy.id], ACID) is hit
    state = advance(e, advance(e, state))
    assert state.creatures[enemy.id].hp == (68 if hit else 90)


def test_scorching_ray_individually_resolves_three_allocated_attacks():
    e = engine()
    state, _, enemy, ally = prepare(RAYS)
    result = use(e, state, RAYS, slot=2, targets=[enemy.id, enemy.id, ally.id])
    assert result.state.creatures[enemy.id].hp == 84
    assert result.state.creatures[ally.id].hp == 92
    assert sum(event["kind"] == "final_hit" for event in result.events) == 3


def test_blur_imposes_disadvantage_except_for_blindsight():
    from app.combat_v2.spells.level_02.illusions import blurred_against

    state, caster, enemy, _ = prepare("spell.blur")
    state = use(engine(), state, "spell.blur", slot=2).state
    assert has(state.current, BLUR) and blurred_against(
        state, state.creatures[enemy.id], state.current
    )
    state.creatures[enemy.id].blindsight = 10
    assert not blurred_against(state, state.creatures[enemy.id], state.current)


def test_flame_blade_drop_recall_and_attack_actions():
    e = engine()
    state, _, enemy, _ = prepare(FLAME_BLADE)
    state = use(e, state, FLAME_BLADE, slot=2).state
    state = use(e, state, BLADE_DROP).state
    assert BLADE_ATTACK not in e.valid_act(state, state.current.id)
    state = advance(e, advance(e, advance(e, state)))
    state = use(e, state, BLADE_RECALL).state
    state = use(e, state, BLADE_ATTACK, targets=[enemy.id]).state
    assert state.creatures[enemy.id].hp == 85


def test_dragon_breath_adds_action_for_original_target():
    e = engine()
    state, _, enemy, ally = prepare(DRAGON_BREATH)
    enemy.location = point(2, 1)
    state = use(e, state, DRAGON_BREATH, slot=2, targets=[ally.id], option="cold").state
    state = advance(e, advance(e, state))
    state = use(e, state, EXHALE, point=enemy.location).state
    assert state.creatures[enemy.id].hp == 88 and not state.current.actions


def test_shining_smite_uses_bonus_and_produces_concentrated_light():
    e = engine()
    state, caster, enemy, _ = prepare(SHINING)
    state = attack(e, state, enemy.id).state
    assert state.decision.rule_id == SHINING
    state = answer(e, state, rule=SHINING, choice="2")
    assert state.creatures[enemy.id].hp == 85 and has(state.creatures[enemy.id], SHINES)
    assert state.current.concentration and not state.current.bonus_actions
    assert state.current.spell_slots["2"] == 2


def test_flaming_sphere_moves_and_hits_creature_then_triggers_at_turn_end():
    e = engine()
    state, _, enemy, _ = prepare(SPHERE)
    enemy.location = point(4)
    state = use(e, state, SPHERE, slot=2, point=point(3)).state
    state = use(e, state, ROLL_SPHERE, path=[point(4)]).state
    assert (
        state.zones[0].effect.definition_id == FLAMING
        and state.creatures[enemy.id].hp == 92
    )
    state = advance(e, advance(e, state))
    assert state.creatures[enemy.id].hp == 84


def test_spike_growth_damages_each_traversed_ground_hex():
    e = engine()
    state, _, enemy, _ = prepare(SPIKE_GROWTH)
    enemy.location = point(6)
    state = use(e, state, SPIKE_GROWTH, slot=2, point=point(8)).state
    state = advance(e, state)
    state = use(e, state, "core.move", path=[point(7), point(8)]).state
    assert state.current.hp == 84 and state.current.movement == 10


def test_moonbeam_hits_on_appearance_and_can_move_next_turn():
    e = engine()
    state, _, enemy, ally = prepare(MOONBEAM)
    enemy.location = point(5)
    ally.location = point(11)
    state = use(e, state, MOONBEAM, slot=2, point=point(5)).state
    assert state.creatures[enemy.id].hp == 92
    assert MOON_MOVE not in e.valid_act(state, state.current.id)
    state = advance(e, advance(e, advance(e, state)))
    state = use(e, state, MOON_MOVE, point=point(11)).state
    assert state.creatures[ally.id].hp == 92


def test_web_saves_on_start_and_can_escape_without_ending_zone():
    e = engine()
    state, _, enemy, _ = prepare(WEB)
    enemy.location = point(4)
    state = use(e, state, WEB, slot=2, point=point(4)).state
    assert not restrained(state.creatures[enemy.id])
    state = advance(e, state)
    assert has(state.current, RESTRAINED)
    state.current.skills["athletics"] = 10
    state = use(e, state, ESCAPE).state
    assert not restrained(state.current) and state.zones


def test_web_ignition_round_trip_and_departure_release():
    e = engine()
    state, _, enemy, _ = prepare(WEB)
    enemy.location = point(4)
    state = use(e, state, WEB, slot=2, point=point(4)).state
    damage(state, state.creatures[enemy.id], 2, "fire")
    state = BattleState.model_validate_json(state.model_dump_json())
    state = advance(e, state)
    assert state.current.hp == 90 and state.zones[0].burning_cells


def test_prayer_of_healing_continuation_slots_targets_and_repeat_limit():
    e = engine()
    state, caster, enemy, ally = prepare(PRAYER)
    enemy.location = point(20)
    ally.hp = 70
    ally.classes = {"warlock": 3}
    ally.spell_slots = {"2": 0}
    ally.spell_slot_maxima = {"2": 2}
    state = use(e, state, PRAYER, slot=2, targets=[ally.id]).state
    assert state.current.spell_slots["2"] == 3
    state.current.ritual.rounds = 99
    state = advance(e, advance(e, advance(e, state)))
    state = use(e, state, PRAYER, slot=2, targets=[ally.id]).state
    assert state.current.spell_slots["2"] == 2 and not state.current.concentration
    assert (
        state.creatures[ally.id].hp == 78 and state.creatures[ally.id].prayer_received
    )
    assert state.creatures[ally.id].spell_slots["2"] == 2
    state = advance(e, advance(e, advance(e, state)))
    with pytest.raises(ValueError, match="长休"):
        use(e, state, PRAYER, slot=2, targets=[ally.id])


def test_scorching_ray_resumes_shield_window_before_later_rays():
    from app.combat_v2.spells.level_01.effects import SHIELD

    e = engine()
    state, caster, enemy, ally = prepare(RAYS)
    enemy.feature = [SHIELD]
    enemy.ac = 14
    state = use(e, state, RAYS, slot=2, targets=[enemy.id, ally.id, enemy.id]).state
    assert state.decision.rule_id == SHIELD
    assert state.creatures[ally.id].hp == 100
    restored = BattleState.model_validate_json(state.model_dump_json())
    state = answer(e, restored, rule=SHIELD)
    assert state.creatures[enemy.id].hp == 100 and state.creatures[ally.id].hp == 92
    assert state.creatures[caster.id].spell_slots["2"] == 2 and not state.decision


def test_prayer_drops_recipient_that_leaves_range_even_if_returning():
    e = engine()
    state, caster, enemy, ally = prepare(PRAYER)
    enemy.reactions = 0
    ally.location = point(6)
    state = use(e, state, PRAYER, slot=2, targets=[ally.id]).state
    state = advance(e, advance(e, state))
    state = use(e, state, "core.move", path=[point(7), point(6)]).state
    assert state.creatures[caster.id].ritual is None
    assert state.creatures[caster.id].concentration is None
    assert not state.current.prayer_received


def test_spikes_search_discovers_zone_hidden_when_cast():
    e = engine()
    state, _, enemy, ally = prepare(SPIKE_GROWTH)
    enemy.location = point(6)
    for cell in state.cells:
        cell.brightness = "dark"
    state = use(e, state, SPIKE_GROWTH, slot=2, point=point(8)).state
    assert enemy.id not in state.zones[0].known_to
    state = advance(e, state)
    state.current.darkvision = 60
    state.current.skills["survival"] = 10
    state = use(e, state, "spell.spike-growth.search", option="survival").state
    assert enemy.id in state.zones[0].known_to and not state.current.actions


def test_web_lit_on_later_initiative_still_burns_during_earlier_next_turn():
    e = engine()
    state, caster, enemy, ally = prepare(WEB)
    caster.location = point(1)
    enemy.location = point(2, 1)
    ally.location = point(3)
    state = use(e, state, WEB, slot=2, point=point(2)).state
    state = advance(e, advance(e, state))
    state.creatures[caster.id].saves["con"] = 10
    damage(state, state.creatures[caster.id], 2, "fire", ally.id)
    state = advance(e, state)
    assert state.current.hp == 90
    state = advance(e, advance(e, state))
    assert not state.zones[0].burning_cells and point(1) not in state.zones[0].cells


def test_second_level_catalog_and_srd_acid_arrow_alias():
    from pathlib import Path

    from app.character_loadout import spells
    from app.combat_v2.content import REGISTRY
    from app.combat_v2.scope import BATTLE_SPELL_ALIASES
    from app.combat_v2.spells.catalog import TRIGGERED_SPELL_RANKS

    docs = Path(__file__).resolve().parent.parent / "docs/战斗框架.md"
    names = docs.read_text().split("（3）二环\n", 1)[1].split("\n\n", 1)[0].split("、")
    rows = spells()
    keys = {s["name_zh"]: key for key, s in rows.items() if s["level"] == 2}
    keys.update({"人类定身术": "hold-person", "次级复原术": "lesser-restoration"})
    assert len(names) == 35
    for name in names:
        key = "spell." + keys[name]
        assert key in REGISTRY.actions or key in TRIGGERED_SPELL_RANKS
    assert BATTLE_SPELL_ALIASES["acid-arrow"] == ACID_ARROW.removeprefix("spell.")
    assert set(rows["arcane-vigor"]["classes"]) == {"sorcerer", "wizard"}


def test_moonbeam_reverts_wild_shape_and_locks_it_until_leaving():
    from app.combat_v2.forms import WILD_SHAPE
    from app.combat_v2.spells.level_02.terrain import MOON_LOCK

    e = engine()
    state, caster, enemy, _ = prepare(WILD_SHAPE)
    caster.classes = {"druid": 2}
    caster.resources[WILD_SHAPE] = 2
    enemy.location = point(6)
    enemy.feature = [MOONBEAM]
    enemy.spell_slots["2"] = 1
    state = use(e, state, WILD_SHAPE).state
    assert state.current.form
    state = advance(e, state)
    state = use(e, state, MOONBEAM, slot=2, point=caster.location).state
    assert not state.creatures[caster.id].form and has(
        state.creatures[caster.id], MOON_LOCK
    )
    state = advance(e, advance(e, state))
    assert WILD_SHAPE not in e.valid_act(state, caster.id)
    state = use(e, state, "core.move", path=[point(1), point(2)]).state
    assert WILD_SHAPE in e.valid_act(state, caster.id)


def test_divine_intervention_completes_prayer_without_spending_hit_dice():
    from app.combat_v2.cleric import INTERVENTION

    state, caster, _, ally = prepare(PRAYER)
    caster.classes = {"cleric": 10}
    caster.resources[INTERVENTION] = 1
    ally.hp = 65
    ally.hit_dice = 2
    with pytest.raises(ValueError, match="固定短休资源"):
        use(engine(), state, PRAYER, slot=2, targets=[ally.id], payment=INTERVENTION,
            allocations={ally.id: 1})
    state = use(
        engine(),
        state,
        PRAYER,
        slot=2,
        targets=[ally.id],
        payment=INTERVENTION,
    ).state
    assert state.current.resources[INTERVENTION] == 0
    assert state.current.spell_slots["2"] == 3 and state.current.ritual is None
    assert state.creatures[ally.id].hp == 73 and state.creatures[ally.id].hit_dice == 2



def test_web_uses_fixed_ground_layer_without_anchor_rules():
    from app.combat_v2.spells.level_02.terrain import terrain_difficult, web_obscures

    state, _, _, _ = prepare(WEB)
    location = point(4)
    state.objects["anchor"] = BattleObject(id="anchor", name="锚点", location=location, anchored=True)
    state = use(engine(), state, WEB, slot=2, point=location).state
    assert terrain_difficult(state, location, 0) and web_obscures(state, location, 0)
    assert not terrain_difficult(state, location, 10) and not web_obscures(state, location, 10)
