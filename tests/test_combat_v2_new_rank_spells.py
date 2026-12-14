"""Execution tests for newly connected spells."""

import pytest

from app.combat_v2.effects import BLINDED, POISONED, buff, drop_concentration, has
from app.combat_v2.engine import CombatEngine
from app.combat_v2.spells.level_03.support import ENERGY, MANTLE, VITALITY
from app.combat_v2.state import ActionFrame
from test_combat_v2_actions import advance, point, use
from test_combat_v2_level_one import attack, roll, setup
from test_combat_v2_warlock import answer, turn_to


def test_energy_resistance_matches_damage_and_ends_with_concentration():
    state, caster, enemy, ally = setup(ENERGY)
    ally.location = point(0, 1)
    engine = CombatEngine(roll)
    with pytest.raises(ValueError):
        use(engine, state, ENERGY, slot=3, targets=[ally.id], option="psychic")
    state = use(engine, state, ENERGY, slot=3, targets=[ally.id], option="fire").state
    context = engine.context(state)
    frame = ActionFrame(id="energy-test", actor_id=enemy.id)
    target = state.creatures[ally.id]
    context.damage(frame, target, 12, damage_type="fire")
    context.damage(frame, target, 12, damage_type="cold")
    assert target.hp == 82
    drop_concentration(context, frame, state.creatures[caster.id])
    context.damage(frame, target, 12, damage_type="fire")
    assert target.hp == 70


def test_vitality_heals_on_cast_and_offers_next_turn_healing():
    state, caster, _, ally = setup(VITALITY)
    ally.hp = 60
    engine = CombatEngine(roll)
    state = use(engine, state, VITALITY, slot=3, targets=[ally.id]).state
    assert state.creatures[ally.id].hp == 68
    for _ in state.order:
        state = advance(engine, state)
    state = answer(engine, state, choice=ally.id, rule=VITALITY)
    assert state.current.id == caster.id
    assert state.creatures[ally.id].hp == 76
    assert state.current.spell_slots["3"] == 1


def test_crusaders_mantle_adds_radiant_to_allied_weapon_hit():
    state, _, enemy, ally = setup(MANTLE)
    ally.location = point(1, 1)
    engine = CombatEngine(roll)
    state = use(engine, state, MANTLE, slot=3).state
    state = turn_to(engine, state, ally.id)
    result = attack(engine, state, enemy.id)
    assert result.state.creatures[enemy.id].hp == 89


@pytest.mark.parametrize("slot, expected", [(6, 32), (7, 40)])
def test_circle_of_death_dice_scale_and_successful_save_halves_damage(slot, expected):
    spell = "spell.circle-of-death"
    state, _, enemy, ally = setup(spell, large=True)
    state.current.classes = {"wizard": 13}
    state.current.spell_slots[str(slot)] = 1
    ally.saves["con"] = 10
    result = use(CombatEngine(roll), state, spell, slot=slot, point=point(2))
    assert result.state.creatures[enemy.id].hp == 100 - expected
    assert result.state.creatures[ally.id].hp == 100 - expected // 2
    assert result.state.current.spell_slots[str(slot)] == 0


def test_fortify_requires_full_allocation_and_keeps_higher_temporary_hp():
    spell = "spell.power-word-fortify"
    state, caster, _, ally = setup(spell)
    caster.classes = {"cleric": 13}
    caster.spell_slots["7"] = 1
    ally.temp_hp = 70
    engine = CombatEngine(roll)
    with pytest.raises(ValueError, match="总量"):
        use(engine, state, spell, slot=7, targets=[ally.id], allocations={ally.id: 119})
    result = use(
        engine, state, spell, slot=7, targets=[caster.id, ally.id],
        allocations={caster.id: 80, ally.id: 40},
    ).state
    assert result.current.temp_hp == 80
    assert result.creatures[ally.id].temp_hp == 70


def test_mass_heal_checks_allocation_and_cleanses_selected_targets():
    spell = "spell.mass-heal"
    state, caster, _, ally = setup(spell)
    caster.classes = {"cleric": 17}
    caster.spell_slots["9"] = 1
    caster.hp = 50
    ally.hp = 10
    engine = CombatEngine(roll)
    frame = ActionFrame(id="mass-heal-test", actor_id=caster.id)
    for condition in (BLINDED, POISONED):
        buff(engine.context(state), frame, ally, condition)
    with pytest.raises(ValueError, match="总量"):
        use(engine, state, spell, slot=9, targets=[ally.id], allocations={ally.id: 701})
    result = use(
        engine, state, spell, slot=9, targets=[caster.id, ally.id],
        allocations={caster.id: 70, ally.id: 30},
    ).state
    target = result.creatures[ally.id]
    assert result.current.hp == 100 and target.hp == 40
    assert not has(target, BLINDED) and not has(target, POISONED)


def test_registered_third_and_higher_level_spells_have_class_lists():
    from app.character_loadout import spells
    from app.combat_v2.content import REGISTRY
    from app.combat_v2.scope import BATTLE_SPELLS
    from app.combat_v2.spells.catalog import TRIGGERED_SPELL_RANKS

    registered = set(REGISTRY.actions) | set(REGISTRY.rules) | set(REGISTRY.decisions) | set(TRIGGERED_SPELL_RANKS)
    missing = [
        key for key, row in spells().items()
        if key in BATTLE_SPELLS and row["level"] >= 3 and "spell." + key in registered and not row["classes"]
    ]
    assert not missing


@pytest.mark.parametrize(
    "cls, level, key, rank",
    [
        ("wizard", 5, "summon-undead", 3),
        ("warlock", 5, "hunger-of-hadar", 3),
        ("paladin", 9, "blinding-smite", 3),
        ("wizard", 7, "summon-construct", 4),
        ("cleric", 5, "aura-of-vitality", 3),
        ("ranger", 9, "elemental-weapon", 3),
        ("bard", 13, "power-word-fortify", 7),
    ],
)
def test_newly_classified_spells_can_be_learned_and_prepared(cls, level, key, rank):
    from app.character_loadout import cast_options, learn, prepare

    sheet = {
        "class_id": cls, "level": level,
        "slots": {str(rank): {"max": 1, "remaining": 1}},
        "rest_preparation": "rest",
    }
    character = {"id": "pc", "name": "施法者", "dnd": sheet}
    learn(character, [key])
    prepare({"events": []}, character, "rest", [key])
    spell = next(row for row in cast_options(sheet) if row["id"] == key)
    assert spell["ready"] and spell["scope"] == "battle" and spell["slots"] == [rank]
