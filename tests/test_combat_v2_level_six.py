"""End-to-end checks for the remaining sixth-level combat spells."""

import pytest

from app.combat_v2.effects import BLINDED, disabled, drop_concentration, has, speed
from app.combat_v2.engine import CombatEngine
from app.combat_v2.geometry import brightness, visible
from app.combat_v2.paladin import frightened, restrained
from app.combat_v2.spells.level_06 import control, freezing, globe, rays, summons, walls
from app.combat_v2.state import ActionFrame, BattleObject, BattleState
from test_combat_v2_actions import advance, point, use
from test_combat_v2_level_one import attack, roll, setup
from test_combat_v2_warlock import answer


def scene(*features):
    state, caster, enemy, ally = setup(*features, large=True)
    caster.spell_slots["6"] = 2
    return CombatEngine(roll), state, caster, enemy, ally


def test_chain_lightning_branches_to_creatures_and_objects_with_shared_damage():
    engine, state, _, enemy, ally = scene(rays.CHAIN)
    ally.saves["dex"] = 10
    state.objects["urn"] = BattleObject(id="urn", name="瓮", location=point(2), hp=35)
    with pytest.raises(ValueError):
        use(engine, state, rays.CHAIN, slot=6, targets=[enemy.id, enemy.id])
    state = use(
        engine, state, rays.CHAIN, slot=6, targets=[enemy.id, ally.id, "urn"]
    ).state
    assert state.creatures[enemy.id].hp == 60
    assert state.creatures[ally.id].hp == 80
    assert state.objects["urn"].condition == "destroyed"


def test_disintegrate_marks_death_and_removes_a_force_object():
    engine, state, caster, enemy, _ = scene(rays.DISINTEGRATE)
    enemy.hp = 65
    outcome = use(engine, state, rays.DISINTEGRATE, slot=6, targets=[enemy.id])
    assert (
        outcome.state.creatures[enemy.id].disintegrated
        and outcome.state.creatures[enemy.id].dead
    )
    state.objects["force"] = BattleObject(
        id="force",
        name="力场墙",
        location=point(4),
        hp=100,
        magical=True,
        magical_force=True,
        blocks_sight=True,
    )
    state = use(engine, state, rays.DISINTEGRATE, slot=6, targets=["force"]).state
    assert state.objects["force"].condition == "destroyed"
    assert state.creatures[caster.id].spell_slots["6"] == 1


@pytest.mark.parametrize(("rank", "hp"), [(5, 100), (6, 56)])
def test_globe_excludes_lower_rank_area_from_outside(rank, hp):
    engine, state, caster, enemy, ally = scene(globe.SPELL)
    enemy.location = point(7)
    enemy.feature.append("spell.fireball")
    enemy.spell_slots[str(rank)] = 1
    state = use(engine, state, globe.SPELL, slot=6).state
    state = advance(engine, state)
    state = use(engine, state, "spell.fireball", slot=rank, point=point(1)).state
    assert state.creatures[caster.id].hp == hp
    assert state.creatures[ally.id].hp == hp


def test_globe_allows_spells_from_inside():
    engine, state, caster, enemy, _ = scene(globe.SPELL)
    enemy.feature.append("spell.magic-missile")
    state = use(engine, state, globe.SPELL, slot=6).state
    state = advance(engine, state)
    state = use(
        engine, state, "spell.magic-missile", slot=1, targets=[caster.id] * 3
    ).state
    assert state.creatures[caster.id].hp == 85


def test_sunbeam_repeat_and_mobile_light_use_existing_concentration():
    engine, state, caster, enemy, _ = scene(rays.SUNBEAM)
    for cell in state.cells:
        cell.brightness = "dark"
    state = use(engine, state, rays.SUNBEAM, slot=6, point=point(6)).state
    assert (
        has(state.creatures[enemy.id], BLINDED) and state.creatures[enemy.id].hp == 76
    )
    assert brightness(state, point(5)) == "bright"
    assert brightness(state, point(8)) == "dim"
    for _ in state.order:
        state = advance(engine, state)
    assert not has(state.creatures[enemy.id], BLINDED)
    state = use(engine, state, rays.BEAM, point=point(6)).state
    assert state.creatures[enemy.id].hp == 52 and state.current.spell_slots["6"] == 1
    drop_concentration(
        engine.context(state), ActionFrame(id="end", actor_id=caster.id), state.current
    )
    assert brightness(state, point(5)) == "dark"


def test_eyebite_can_use_subsequent_magic_action_and_sleep_ends_on_damage():
    engine, state, caster, enemy, ally = scene(control.EYE)
    state = use(
        engine, state, control.EYE, slot=6, option="asleep", targets=[enemy.id]
    ).state
    assert disabled(state.creatures[enemy.id]) and has(
        state.creatures[enemy.id], control.ASLEEP
    )
    state = advance(engine, advance(engine, state))
    state = attack(engine, state, enemy.id).state
    assert not has(state.creatures[enemy.id], control.ASLEEP)
    state = advance(engine, state)
    state = use(engine, state, control.LOOK, option="sickened", targets=[ally.id]).state
    assert has(state.creatures[ally.id], "condition.poisoned")
    assert state.creatures[caster.id].spell_slots["6"] == 1


def test_petrification_counts_saves_and_persists_after_full_duration():
    engine, state, caster, enemy, _ = scene(control.STONE)
    state = use(engine, state, control.STONE, slot=6, targets=[enemy.id]).state
    assert restrained(state.creatures[enemy.id])
    for _ in range(6):
        state = advance(engine, state)
    assert has(state.creatures[enemy.id], control.PETRIFIED)
    assert disabled(state.creatures[enemy.id])
    for _ in range(24):
        state = advance(engine, state)
    assert state.round == 11 and state.current.concentration is None
    assert has(state.creatures[enemy.id], control.PETRIFIED)


def test_stone_success_and_construct_zero_speed_end_on_next_caster_turn():
    engine, state, _, enemy, _ = scene(control.STONE)
    enemy.creature_type = "construct"
    state = use(engine, state, control.STONE, slot=6, targets=[enemy.id]).state
    assert speed(state.creatures[enemy.id]) == 0
    for _ in state.order:
        state = advance(engine, state)
    assert speed(state.creatures[enemy.id]) == 30


def test_blade_wall_grants_cover_and_has_appearance_and_end_damage():
    engine, state, _, enemy, _ = scene(walls.BLADE)
    enemy.location = point(2)
    state = use(
        engine, state, walls.BLADE, slot=6, point=point(2), companion_point=point(5)
    ).state
    assert state.creatures[enemy.id].hp == 76
    assert (
        engine.context(state).armor_class(state.creatures[enemy.id], state.current)
        == enemy.ac + 5
    )
    state = advance(engine, advance(engine, state))
    assert state.creatures[enemy.id].hp == 52


def test_thorns_block_sight_and_charge_twenty_feet_per_ground_step():
    from app.combat_v2.actions import step_cost

    engine, state, caster, enemy, _ = scene(walls.THORNS)
    enemy.location = point(3, 2)
    state = use(
        engine,
        state,
        walls.THORNS,
        slot=6,
        point=point(1, 1),
        companion_point=point(5, 1),
    ).state
    assert not visible(state, state.creatures[enemy.id], point(3, 0))
    assert (
        step_cost(state, state.creatures[enemy.id], point(3, 2), point(3, 1), 0) == 20
    )
    state = advance(engine, state)
    state = use(engine, state, "core.move", path=[point(3, 1)]).state
    assert state.current.hp == 72 and state.current.movement == 10
    state = advance(engine, state)
    assert state.creatures[enemy.id].hp == 72


def test_ice_wall_push_sections_immunity_vulnerability_and_frigid_air():
    engine, state, caster, enemy, _ = scene(walls.ICE)
    enemy.location = point(2)
    state = use(
        engine,
        state,
        walls.ICE,
        slot=6,
        point=point(1),
        companion_point=point(5),
        option="line:left",
    ).state
    assert state.creatures[enemy.id].location != point(2)
    assert state.creatures[enemy.id].hp == 60
    section = next(obj for obj in state.objects.values() if point(2) in obj.footprint)
    ctx = engine.context(state)
    frame = ActionFrame(id="breach", actor_id=caster.id)
    assert ctx.damage_object(frame, section, 40, "cold") == 0
    assert ctx.damage_object(frame, section, 15, "fire") == 30
    assert section.condition == "destroyed"
    assert any(z.effect.definition_id == walls.FRIGID for z in state.zones)
    state = advance(engine, state)
    state = use(engine, state, "core.move", path=[point(2)]).state
    assert state.current.hp == 40
    drop_concentration(engine.context(state), frame, state.creatures[caster.id])
    assert not any(z.effect.definition_id.startswith(walls.ICE) for z in state.zones)


def test_freezing_sphere_freezes_water_and_can_break_out():
    engine, state, _, enemy, _ = scene(freezing.SPELL)
    for cell in state.cells:
        if cell.location == enemy.location:
            cell.surface = "water"
    enemy.skills["athletics"] = 10
    state = use(engine, state, freezing.SPELL, slot=6, point=enemy.location).state
    assert state.creatures[enemy.id].hp == 60 and restrained(state.creatures[enemy.id])
    assert freezing.frozen(state, enemy.location)
    state = advance(engine, state)
    state = use(engine, state, freezing.ESCAPE).state
    assert not restrained(state.current)


def test_delayed_sphere_survives_round_trip_and_explodes_where_dropped():
    engine, state, _, enemy, _ = scene(freezing.SPELL)
    state = use(engine, state, freezing.SPELL, slot=6, option="hold").state
    key = next(iter(state.objects))
    state = BattleState.model_validate_json(state.model_dump_json())
    assert state.creatures[enemy.id].hp == 100
    state = use(engine, state, freezing.DROP, targets=[key]).state
    for _ in range(30):
        state = advance(engine, state)
    assert state.round == 11 and key not in state.objects
    assert state.creatures[enemy.id].hp == 60


def test_conjure_fey_strikes_and_repositions_as_bonus_action():
    engine, state, _, enemy, _ = scene(summons.FEY)
    state = use(
        engine, state, summons.FEY, slot=6, point=point(2), targets=[enemy.id]
    ).state
    assert state.creatures[enemy.id].hp == 85
    assert frightened(state, state.creatures[enemy.id])
    assert len(state.order) == 3
    for _ in state.order:
        state = advance(engine, state)
    assert not frightened(state, state.creatures[enemy.id])
    state = use(
        engine, state, summons.FEY_STEP, point=point(0, 1), targets=[enemy.id]
    ).state
    assert state.creatures[enemy.id].hp == 70 and state.current.bonus_actions == 0


@pytest.mark.parametrize(
    ("form", "hp"), [("demon", 50), ("devil", 40), ("yugoloth", 60)]
)
def test_fiend_forms_and_signature_abilities(form, hp):
    engine, state, caster, enemy, _ = scene(summons.FIEND)
    state = use(
        engine, state, summons.FIEND, slot=6, option=form, point=point(0, 1)
    ).state
    state = advance(engine, state)
    assert (
        state.current.hp == hp
        and state.current.ac == 18
        and state.current.summon_rank == 6
    )
    assert state.current.magic_resistance
    if form == "demon":
        drop_concentration(
            engine.context(state),
            ActionFrame(id="drop", actor_id=caster.id),
            state.creatures[caster.id],
        )
        assert state.creatures[enemy.id].hp == 86
    elif form == "devil":
        assert (
            state.current.natural_flight == 60
            and state.current.weapons["fiery-strike-ranged"].reach == 150
        )
    else:
        state = use(
            engine, state, "core.attack", target_id=enemy.id, weapon_id="claws"
        ).state
        state = answer(engine, state, rule=summons.CLAWS, choice="2,1")
        assert state.current.summon_attacks == 2
        assert (
            state.current.location == point(2, 1) and state.creatures[enemy.id].hp == 87
        )


def test_all_sixth_level_battle_spells_resolve_to_implementations():
    from app.character_loadout import spells
    from app.combat_v2.content import REGISTRY
    from app.combat_v2.scope import BATTLE_SPELL_ALIASES, BATTLE_SPELLS

    ids = {
        BATTLE_SPELL_ALIASES.get(key, key)
        for key, spell in spells().items()
        if spell["level"] == 6 and key in BATTLE_SPELLS
    }
    assert len(ids) == 16
    assert {"spell." + key for key in ids} <= REGISTRY.actions.keys()


def test_outside_spell_cannot_damage_object_within_globe():
    from app.combat_v2.state import CastFrame

    engine, state, caster, enemy, _ = scene(globe.SPELL)
    enemy.location = point(7)
    state.objects["urn"] = BattleObject(id="urn", name="瓮", location=point(2), hp=35)
    state = use(engine, state, globe.SPELL, slot=6).state
    ctx = engine.context(state)
    obj = state.objects["urn"]
    cast = CastFrame(id="strike-urn", actor_id=enemy.id, spell_id="spell.fire-bolt")
    assert ctx.damage_object(cast, obj, 10, "fire") == 0 and obj.hp == 35
    cast.actor_id = caster.id
    assert ctx.damage_object(cast, obj, 10, "fire") == 10 and obj.hp == 25


def test_ice_section_can_be_breached_by_ordinary_weapon_action():
    engine, state, caster, enemy, _ = scene(walls.ICE)
    enemy.location = point(2, 1)
    enemy.weapons["sword"].damage_bonus = 30
    state = use(
        engine, state, walls.ICE, slot=6, point=point(2), companion_point=point(5)
    ).state
    section = next(
        obj.id for obj in state.objects.values() if point(2) in obj.footprint
    )
    state = advance(engine, state)
    state = use(
        engine, state, walls.ATTACK_ICE, option="sword", targets=[section]
    ).state
    assert state.objects[section].hp == 0
    assert state.current.actions == 0
    assert any(z.effect.definition_id == walls.FRIGID for z in state.zones)


def test_orb_can_be_passed_and_thrown_without_using_recipients_spell_slot():
    engine, state, caster, enemy, ally = scene(freezing.SPELL)
    ally.location = point(0, 1)
    state = use(engine, state, freezing.SPELL, slot=6, option="hold").state
    orb = next(iter(state.objects))
    state = use(
        engine, state, freezing.PASS, targets=[orb], secondary_target_id=ally.id
    ).state
    assert state.objects[orb].carried_by == ally.id
    state = advance(engine, advance(engine, state))
    state = use(engine, state, freezing.THROW, targets=[orb], point=point(4, 1)).state
    assert orb not in state.objects and state.current.actions == 0
    assert (
        state.creatures[enemy.id].hp == 60
        and state.creatures[caster.id].spell_slots["6"] == 1
    )


def test_eyebite_panicked_target_dashes_away_automatically():
    engine, state, caster, enemy, ally = scene(control.EYE)
    state = use(
        engine, state, control.EYE, slot=6, option="panicked", targets=[enemy.id]
    ).state
    state = advance(engine, state)
    assert state.current.id == enemy.id
    assert state.current.actions == 0 and state.current.dashes == 1
    state = answer(engine, state, accept=False, rule="core.opportunity_attack")
    assert state.current.location.x > 1
