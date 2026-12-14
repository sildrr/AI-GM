"""Scoped acceptance coverage for the last seventeen high-rank spells."""

import pytest

from app.combat_v2 import effects
from app.combat_v2.engine import CombatEngine
from app.combat_v2.geometry import brightness
from app.combat_v2.spells.level_07 import (
    areas as seven,
    conjurations as conj,
    effects as words,
    prismatic as spray,
)
from app.combat_v2.spells.level_08 import (
    compulsion,
    effects as eight,
    protection,
    terrain,
)
from app.combat_v2.spells.level_09 import effects as nine, prismatic as wall
from app.combat_v2.state import ActionFrame, BattleObject, BattleState, Ritual
from test_combat_v2_actions import advance, point, use
from test_combat_v2_level_one import attack, roll, setup
from test_combat_v2_warlock import answer


def scene(*spells):
    state, caster, enemy, ally = setup(*spells, large=True)
    caster.spell_slots.update({"7": 2, "8": 2, "9": 2})
    return CombatEngine(roll), state, caster, enemy, ally


def cycle(engine, state):
    for _ in state.order:
        state = advance(engine, state)
    return state


def test_fire_storm_rejects_disjoint_cubes_and_resolves_overlap_once():
    engine, state, _, enemy, ally = scene(seven.STORM)
    state.objects["oil"] = BattleObject(
        id="oil", name="oil", location=point(2), hp=3, flammable=True
    )
    with pytest.raises(ValueError):
        use(engine, state, seven.STORM, slot=7, area_points=[point(1), point(9)])
    state = use(
        engine, state, seven.STORM, slot=7, area_points=[point(1), point(2)]
    ).state
    assert state.creatures[enemy.id].hp == 72
    assert state.objects["oil"].burning


def test_delayed_fireball_charges_then_detonates_once():
    engine, state, caster, enemy, _ = scene(seven.DELAYED)
    caster.location = point(0, 1)
    enemy.location = point(5)
    state = use(engine, state, seven.DELAYED, slot=7, point=point(5)).state
    assert state.zones[0].damage_dice == 12
    state = cycle(engine, state)
    assert state.zones[0].damage_dice == 13 and state.creatures[enemy.id].hp == 100
    state = use(engine, state, seven.RELEASE).state
    assert not state.zones and state.creatures[enemy.id].hp == 48


def test_divine_word_uses_hit_point_thresholds_and_exiles_otherworldly_creatures():
    engine, state, _, enemy, ally = scene(words.DIVINE)
    enemy.hp = 29
    ally.creature_type = "elemental"
    state = use(engine, state, words.DIVINE, slot=7, targets=[enemy.id, ally.id]).state
    assert effects.has(state.creatures[enemy.id], "condition.stunned")
    assert state.creatures[ally.id].banished and not state.current.bonus_actions


def test_regeneration_consumes_slot_at_completion_and_heals_at_start():
    engine, state, caster, enemy, ally = scene(words.REGEN)
    ally.location = point(0, 1)
    ally.hp = 40
    for tick in range(10):
        state = use(engine, state, words.REGEN, slot=7, targets=[ally.id]).state
        if tick < 9:
            assert (
                state.current.spell_slots["7"] == 2
                and state.current.ritual.rounds == tick + 1
            )
            state = cycle(engine, state)
    assert state.creatures[ally.id].hp == 71 and state.current.spell_slots["7"] == 1
    state = advance(engine, advance(engine, state))
    assert state.current.hp == 72


def test_prismatic_spray_indigo_petrifies_after_three_failed_saves():
    _, state, caster, enemy, ally = scene(spray.SPRAY)
    enemy.location = point(4)
    ally.location = point(0, 5)
    engine = CombatEngine(lambda sides: 6 if sides == 8 else roll(sides))
    state = use(engine, state, spray.SPRAY, slot=7, point=point(8)).state
    assert effects.has(state.creatures[enemy.id], spray.INDIGO)
    for _ in range(3):
        state = cycle(engine, state)
    assert effects.has(state.creatures[enemy.id], spray.PETRIFIED)


def test_spectral_sword_can_make_another_attack_as_a_bonus_action():
    engine, state, _, enemy, _ = scene(conj.SWORD)
    state = use(
        engine, state, conj.SWORD, slot=7, point=point(2), targets=[enemy.id]
    ).state
    assert state.creatures[enemy.id].hp == 81
    state = cycle(engine, state)
    state = use(engine, state, conj.STRIKE, point=point(0, 1), targets=[enemy.id]).state
    assert state.creatures[enemy.id].hp == 62 and state.current.bonus_actions == 0


def test_conjure_celestial_offers_healing_or_damage_and_emits_bright_light():
    engine, state, caster, enemy, ally = scene(conj.HEAVEN)
    enemy.location = point(6)
    ally.location = point(7)
    ally.hp = 40
    for cell in state.cells:
        if cell.location in (enemy.location, ally.location):
            cell.brightness = "dark"
    state = use(engine, state, conj.HEAVEN, slot=7, point=point(6)).state
    assert state.decision.subject_id == enemy.id
    state = answer(engine, state, rule=conj.HEAVEN, choice="sear")
    state = answer(engine, state, rule=conj.HEAVEN, choice="heal")
    assert state.creatures[enemy.id].hp == 76 and state.creatures[ally.id].hp == 59
    assert brightness(state, point(6)) == "bright"


def test_antimagic_suppresses_existing_buffs_and_casting_until_leaving():
    engine, state, caster, enemy, ally = scene(protection.ANTIMAGIC)
    enemy.feature.append("spell.magic-missile")
    # An existing spell from outside the future aura.
    from app.combat_v2.state import CastFrame

    effects.buff(
        engine.context(state),
        CastFrame(
            id="darkvision", actor_id=enemy.id, spell_id="spell.darkvision", slot=2
        ),
        enemy,
        "spell.darkvision.effect",
    )
    state = use(engine, state, protection.ANTIMAGIC, slot=8).state
    assert not effects.has(state.creatures[enemy.id], "spell.darkvision.effect")
    state = advance(engine, state)
    with pytest.raises(ValueError, match="反魔法"):
        use(engine, state, "spell.magic-missile", slot=1, targets=[caster.id] * 3)
    state = use(engine, state, "core.move", path=[point(2), point(3)]).state
    while state.decision:
        state = answer(engine, state, accept=False, rule="core.opportunity_attack")
    assert effects.has(state.current, "spell.darkvision.effect")
    state = use(
        engine, state, "spell.magic-missile", slot=1, targets=[caster.id] * 3
    ).state
    assert state.creatures[caster.id].hp == 100


def test_befuddlement_blocks_spell_casting_and_heal_restores_it():
    engine, state, caster, enemy, ally = scene(eight.BEFUDDLE)
    enemy.feature.append("spell.magic-missile")
    enemy.saves["int"] = -6
    ally.feature.append("spell.heal")
    ally.spell_slots["6"] = 1
    state = use(engine, state, eight.BEFUDDLE, slot=8, targets=[enemy.id]).state
    assert state.creatures[enemy.id].hp == 60
    state = advance(engine, state)
    with pytest.raises(ValueError, match="摧心"):
        use(engine, state, "spell.magic-missile", slot=1, targets=[caster.id] * 3)
    state = advance(engine, state)
    state = use(engine, state, "spell.heal", slot=6, targets=[enemy.id]).state
    assert not effects.has(state.creatures[enemy.id], eight.BLOCKED)


def test_glibness_can_replace_only_charisma_checks():
    from app.combat_v2.actions import skill_check
    from app.combat_v2.d20 import TestJournal

    engine, state, caster, _, _ = scene(eight.GLIB)
    state = use(engine, state, eight.GLIB, slot=8).state
    ctx = engine.context(state, TestJournal(answers=[True]))
    frame = ActionFrame(id="check", actor_id=caster.id)
    assert skill_check(ctx, frame, state.current, "deception", 15) == 15
    assert skill_check(ctx, frame, state.current, "perception", 15) == 12


def test_holy_aura_imposes_disadvantage_and_blinds_fiend_on_melee_hit():
    engine, state, caster, enemy, ally = scene(protection.HOLY)
    enemy.creature_type = "fiend"
    enemy.weapons["sword"].attack_bonus = 10
    state = use(engine, state, protection.HOLY, slot=8, targets=[caster.id]).state
    state = advance(engine, state)
    outcome = attack(engine, state, caster.id)
    assert effects.has(outcome.state.current, effects.BLINDED)
    assert (
        len(
            [
                e
                for e in outcome.events
                if e["kind"] == "roll" and e.get("purpose") == "attack"
            ]
        )
        == 2
    )


def test_earthquake_drops_concentration_and_collapses_marked_structures():
    engine, state, caster, enemy, ally = scene(terrain.QUAKE)
    caster.location = point(0, 0)
    caster.saves["dex"] = 20
    enemy.concentration = "old"
    state.objects["tower"] = BattleObject(
        id="tower", name="tower", location=point(2), hp=50, structure=True, height=20
    )
    state = use(
        engine, state, terrain.QUAKE, slot=8, point=point(3), option="structures"
    ).state
    assert state.objects["tower"].condition == "destroyed"
    assert (
        state.creatures[enemy.id].concentration is None
        and state.creatures[enemy.id].prone
    )
    assert effects.has(state.creatures[enemy.id], terrain.BURIED)


def test_tsunami_finishes_channel_and_moves_away_with_declining_height():
    engine, state, caster, enemy, ally = scene(terrain.TSUNAMI)
    enemy.location = point(9)
    caster.ritual = Ritual(
        id="channel",
        started_round=1,
        maintained_round=9,
        rounds=9,
        purpose=terrain.TSUNAMI,
        slot=8,
        point=point(9),
        companion_point=point(10),
    )
    caster.concentration = "channel"
    state.round = 10
    state = use(
        engine,
        state,
        terrain.TSUNAMI,
        slot=8,
        point=point(9),
        companion_point=point(10),
    ).state
    assert state.creatures[enemy.id].hp == 76
    state = cycle(engine, state)
    zone = next(z for z in state.zones if z.effect.definition_id == terrain.WAVE)
    assert zone.center.x > 9 and zone.altitude == 250
    assert state.creatures[enemy.id].hp == 56


def test_sympathy_compels_approach_to_a_named_anchor_creature():
    engine, state, caster, enemy, ally = scene(compulsion.SPELL)
    enemy.creature_type = "fiend"
    enemy.location = point(5)
    args = {"point": None, "targets": [caster.id], "option": "sympathy:fiend"}
    caster.ritual = Ritual(
        id="channel",
        started_round=1,
        maintained_round=599,
        rounds=599,
        purpose=compulsion.SPELL,
        slot=8,
        target_ids=[caster.id],
        option=args["option"],
    )
    caster.concentration = "channel"
    state.round = 600
    state = use(engine, state, compulsion.SPELL, slot=8, **args).state
    assert effects.has(state.creatures[enemy.id], compulsion.APPROACH)
    state = advance(engine, state)
    assert state.current.location.x < 5
    with pytest.raises(ValueError):
        attack(engine, state, caster.id)


def test_weird_damage_and_repeated_save_release():
    engine, state, caster, enemy, ally = scene(nine.WEIRD)
    state = use(
        engine, state, nine.WEIRD, slot=9, point=enemy.location, targets=[enemy.id]
    ).state
    assert state.creatures[enemy.id].hp == 60
    state = advance(engine, state)
    state = advance(engine, state)
    assert state.creatures[enemy.id].hp == 40
    state = advance(engine, advance(engine, state))
    state.current.saves["wis"] = 10
    state = advance(engine, state)
    assert not effects.has(state.creatures[enemy.id], nine.TERROR)


def test_time_stop_extra_turns_and_early_exit_restore_reactions():
    engine, state, caster, enemy, ally = scene(nine.STOP)
    state = use(engine, state, nine.STOP, slot=9).state
    assert state.time_stop_turns == 5 and state.creatures[enemy.id].reactions == 0
    state = BattleState.model_validate_json(state.model_dump_json())
    state = advance(engine, state)
    assert (
        state.current.id == caster.id
        and state.round == 1
        and state.current.actions == 1
    )
    state = attack(engine, state, enemy.id).state
    assert state.time_stop_owner is None and state.creatures[enemy.id].reactions == 1
    state = advance(engine, state)
    assert state.current.id == enemy.id


def test_prismatic_wall_breaks_only_current_layer_and_applies_crossing_rays():
    engine, state, caster, enemy, ally = scene(wall.SPELL)
    enemy.location = point(3, 2)
    enemy.hp = enemy.max_hp = 500
    state = use(
        engine,
        state,
        wall.SPELL,
        slot=9,
        point=point(2, 1),
        companion_point=point(5, 1),
        targets=[ally.id],
    ).state
    zone = state.zones[0]
    ctx = engine.context(state)
    obj = next(iter(state.objects.values()))
    frame = ActionFrame(id="strike", actor_id=caster.id)
    ctx.damage_object(frame, obj, 60, "force")
    assert zone.damage_dice == 1
    ctx.damage_object(frame, obj, 25, "cold")
    assert zone.damage_dice == 2
    state = advance(engine, state)
    state = use(engine, state, "core.move", path=[point(3, 1)]).state
    assert state.current.hp < 500 and effects.has(state.current, spray.INDIGO)


def test_all_high_rank_battle_spells_are_registered():
    from app.character_loadout import spells
    from app.combat_v2.content import REGISTRY
    from app.combat_v2.scope import BATTLE_SPELLS

    for rank, total in ((7, 9), (8, 12), (9, 7)):
        keys = {
            key
            for key, row in spells().items()
            if key in BATTLE_SPELLS and row["level"] == rank
        }
        assert len(keys) == total
        assert {f"spell.{key}" for key in keys} <= REGISTRY.actions.keys()


def test_time_stop_natural_end_counts_only_rolled_extra_turns():
    _, state, caster, enemy, ally = scene(nine.STOP)
    engine = CombatEngine(lambda sides: 2 if sides == 4 else roll(sides))
    state = use(engine, state, nine.STOP, slot=9).state
    for _ in range(3):
        state = advance(engine, state)
        assert state.current.id == caster.id and state.round == 1
        assert state.creatures[enemy.id].reactions == 0
    state = advance(engine, state)
    assert state.time_stop_owner is None and state.current.id == enemy.id
    assert state.creatures[ally.id].reactions == 1


def test_dispelling_a_delayed_bead_releases_accumulated_damage():
    engine, state, caster, enemy, ally = scene(seven.DELAYED)
    ally.feature.append("spell.dispel-magic")
    ally.spell_slots["7"] = 1
    state = use(engine, state, seven.DELAYED, slot=7, point=point(4)).state
    state = advance(engine, advance(engine, state))
    bead = next(z for z in state.zones if z.effect.definition_id == seven.BEAD)
    state = use(
        engine, state, "spell.dispel-magic", slot=7, targets=[bead.effect.instance_id]
    ).state
    assert state.creatures[caster.id].concentration is None
    assert state.creatures[enemy.id].hp == 48


def test_prismatic_wall_accepts_seven_counters_in_order():
    engine, state, caster, enemy, ally = scene(wall.SPELL)
    state = use(
        engine,
        state,
        wall.SPELL,
        slot=9,
        point=point(4, 1),
        companion_point=point(7, 1),
    ).state
    zone = state.zones[0]
    frame = ActionFrame(id="break", actor_id=caster.id)
    ctx = engine.context(state)
    for index, (method, threshold) in wall.COUNTERS.items():
        assert zone.damage_dice == index
        assert wall.break_layer(ctx, frame, zone, method, threshold)
    assert zone not in state.zones and not state.objects
