"""Combat v2 tests for Ranger class changes and the new class spells."""

import pytest

from app.combat_v2.engine import Act, CombatEngine
from app.combat_v2.effects import has, speed
from app.combat_v2.geometry import sees_creature
from app.combat_v2.ranger import (
    DEFENSE,
    DREAD,
    FAVORED,
    FEY_FREE,
    FLURRY,
    HORDE,
    SHADOW,
    SPLASH,
    STEP_FREE,
    TIRELESS,
    TWIST,
    VEIL,
)
from app.combat_v2.spells.level_01.mark import MARK, MOVE_MARK, mark_effect
from app.combat_v2.ranger_companion import (
    COMMAND,
    DEPLOY,
    REVIVE,
    SHARE,
    TRAINING,
    companion,
)
from app.combat_v2.state import BattleState, Weapon
from app.combat_v2.spell_summons import SUMMON_FEY
from test_combat_v2_actions import advance, point, scene, use
from test_combat_v2_warlock import answer


def setup(rank, branch=None, *spells):
    state, actor, enemy, ally = scene(*spells)
    actor.classes = {"ranger": rank}
    actor.ranger_subclass = branch
    actor.ability_scores = {"dex": 16, "wis": 16}
    actor.spell_attack = 7
    actor.spell_dc = 15
    actor.resources = {
        FAVORED: 4,
        DREAD: 3,
        TIRELESS: 3,
        VEIL: 3,
        FEY_FREE: 1,
        STEP_FREE: 3,
    }
    actor.weapons = {
        "sword": Weapon(
            id="sword",
            attack_bonus=7,
            damage_sides=8,
            damage_bonus=3,
            damage_type="slashing",
        )
    }
    enemy.hp = enemy.max_hp = 100
    enemy.ac = 11
    enemy.weapons = {
        "sword": Weapon(
            id="sword",
            attack_bonus=9,
            damage_sides=8,
            damage_bonus=3,
            damage_type="slashing",
        )
    }
    return state, actor, enemy, ally


def roll(sides):
    return 12 if sides == 20 else min(4, sides)


def attack(engine, state, target):
    return use(engine, state, "core.attack", target_id=target, weapon_id="sword")


def test_favored_enemy_and_transfer_reuse_concentration_and_resource():
    state, actor, enemy, ally = setup(5, "hunter")
    enemy.hp = 10
    ally.side = "enemies"
    ally.damage_resistances = ["cold"]
    engine = CombatEngine(roll)
    state = use(engine, state, MARK, targets=[enemy.id], slot=1, payment=FAVORED).state
    state = attack(engine, state, enemy.id).state
    assert state.creatures[enemy.id].hp == 0
    assert state.current.ranger_attacks == 1
    focus = state.current.concentration
    state = advance(engine, advance(engine, state))
    result = use(engine, state, MOVE_MARK, targets=[ally.id])
    assert result.state.current.concentration == focus
    assert result.state.current.resources[FAVORED] == 3
    assert result.state.current.spell_slots["1"] == 3
    assert mark_effect(result.state.current, result.state.creatures[ally.id])
    assert any(
        event["kind"] == "hunters_lore" and event["resistances"] == ["cold"]
        for event in result.events
    )


def test_extra_attack_and_foe_slayer_use_d10():
    state, actor, enemy, _ = setup(20)
    engine = CombatEngine(roll)
    state = use(engine, state, MARK, targets=[enemy.id], slot=1, payment=FAVORED).state
    first = attack(engine, state, enemy.id)
    assert any(event.get("sides") == 10 for event in first.events)
    assert len([event for event in first.events if event.get("sides") == 20]) == 2
    second = attack(engine, first.state, enemy.id)
    assert second.state.current.ranger_attacks == 0
    assert second.state.creatures[enemy.id].hp == 78
    with pytest.raises(ValueError, match="action"):
        attack(engine, second.state, enemy.id)


def test_relentless_hunter_skips_only_damage_concentration_for_mark():
    state, actor, enemy, _ = setup(13)
    engine = CombatEngine(roll)
    state = use(engine, state, MARK, targets=[enemy.id], slot=1, payment=FAVORED).state
    state = advance(engine, state)
    result = attack(engine, state, actor.id)
    assert result.state.creatures[actor.id].concentration
    assert not any(event["kind"] == "save" for event in result.events)


def test_tireless_and_natures_veil_with_roving():
    state, actor, enemy, _ = setup(14)
    engine = CombatEngine(roll)
    state = use(engine, state, TIRELESS).state
    state = use(engine, state, VEIL).state
    assert state.current.temp_hp == 7 and speed(state.current) == 40
    assert not sees_creature(state, state.creatures[enemy.id], state.current)
    for _ in range(4):
        state = advance(engine, state)
    assert sees_creature(state, state.creatures[enemy.id], state.creatures[actor.id])


def test_hunter_horde_breaker_triggers_after_a_miss_without_consuming_an_attack():
    state, actor, enemy, ally = setup(5, "hunter")
    actor.ranger_prey = "horde-breaker"
    ally.side = "enemies"
    ally.location = point(0, 1)
    ally.ac = 11
    enemy.ac = 30
    engine = CombatEngine(roll)
    state = attack(engine, state, enemy.id).state
    state = answer(engine, state, rule=HORDE, choice=ally.id)
    assert state.current.ranger_attacks == 1
    assert state.creatures[ally.id].hp < ally.hp


def test_hunters_splash_and_multiattack_defense():
    state, actor, enemy, ally = setup(15, "hunter")
    engine = CombatEngine(roll)
    state = use(engine, state, MARK, targets=[enemy.id], slot=1, payment=FAVORED).state
    state = attack(engine, state, enemy.id).state
    state = answer(engine, state, rule=SPLASH, choice=ally.id)
    assert state.creatures[ally.id].hp == ally.hp - 4
    state = advance(engine, state)
    state.current.classes = {"ranger": 5}
    state = attack(engine, state, actor.id).state
    state = answer(engine, state, rule=DEFENSE, choice="slashing")
    assert state.creatures[actor.id].hp == actor.hp - 3
    result = attack(engine, state, actor.id)
    assert result.state.creatures[actor.id].hp == actor.hp - 6
    assert len([event for event in result.events if event.get("sides") == 20]) == 2


def test_gloom_stalker_wisdom_initiative_first_turn_speed_and_darkvision_detection():
    state, actor, enemy, _ = setup(7, "gloom-stalker")
    enemy.darkvision = 60
    for cell in state.cells:
        cell.brightness = "dark"
    engine = CombatEngine(roll)
    result = engine.roll_initiative(state, state.revision)
    state = result.state
    assert state.current.id == actor.id
    assert state.current.initiative == 18 and state.current.movement == 50
    assert not sees_creature(state, state.creatures[enemy.id], state.current)
    state.creatures[enemy.id].blindsight = 10
    assert sees_creature(state, state.creatures[enemy.id], state.current)


def test_gloom_stalker_uses_one_dread_charge_then_sudden_strike():
    state, actor, enemy, ally = setup(11, "gloom-stalker")
    ally.side = "enemies"
    ally.location = point(0, 1)
    ally.ac = 11
    engine = CombatEngine(roll)
    state = attack(engine, state, enemy.id).state
    state = answer(engine, state, rule=DREAD)
    state = answer(engine, state, rule=FLURRY, choice=ally.id)
    assert state.creatures[enemy.id].hp == 85
    assert state.creatures[ally.id].hp == ally.hp - 7
    assert state.current.resources[DREAD] == 2


def test_shadowy_dodge_imposes_disadvantage_and_teleports_after_a_miss():
    state, actor, enemy, _ = setup(15, "gloom-stalker")
    actor.ac = 30
    engine = CombatEngine(roll)
    state = advance(engine, state)
    state = attack(engine, state, actor.id).state
    state = answer(engine, state, rule=SHADOW)
    state = answer(
        engine,
        BattleState.model_validate_json(state.model_dump_json()),
        rule=SHADOW,
        choice="0,2",
    )
    assert state.creatures[actor.id].location == point(0, 2)
    assert state.creatures[actor.id].reactions == 0
    assert state.creatures[actor.id].hp == actor.hp


def test_fey_reinforcements_can_keep_hunter_mark_concentration():
    state, actor, enemy, _ = setup(11, "fey-wanderer", SUMMON_FEY)
    engine = CombatEngine(roll)
    state = use(engine, state, MARK, targets=[enemy.id], slot=1, payment=FAVORED).state
    focus = state.current.concentration
    state = use(
        engine,
        state,
        SUMMON_FEY,
        slot=3,
        payment=FEY_FREE,
        option="fuming",
        point=point(2, 2),
        independent_summon=True,
    ).state
    spirit = next(
        unit for unit in state.creatures.values() if unit.summoner == actor.id
    )
    assert spirit.summon_expires_round == 11 and state.current.concentration == focus
    assert (
        state.current.resources[FEY_FREE] == 0 and state.current.spell_slots["3"] == 2
    )


def test_misty_wanderer_teleports_an_adjacent_ally():
    state, actor, _, ally = setup(15, "fey-wanderer", "spell.misty-step")
    ally.location = point(0, 1)
    engine = CombatEngine(roll)
    state = use(
        engine,
        state,
        "spell.misty-step",
        slot=2,
        payment=STEP_FREE,
        point=point(3, 0),
        secondary_target_id=ally.id,
        companion_point=point(3, 1),
    ).state
    assert state.current.location == point(3)
    assert state.creatures[ally.id].location == point(3, 1)
    assert state.current.resources[STEP_FREE] == 2


def test_beast_master_commands_beast_in_own_turn_and_shares_mark_once():
    state, actor, enemy, _ = setup(11, "beast-master")
    engine = CombatEngine(roll)
    state = use(engine, state, DEPLOY, point=point(0, 1)).state
    state = use(engine, state, MARK, targets=[enemy.id], slot=1, payment=FAVORED).state
    state = use(
        engine,
        state,
        COMMAND,
        targets=[enemy.id, enemy.id],
        option="force",
        payment="attack",
    ).state
    assert state.creatures[enemy.id].hp == 78
    assert state.current.ranger_attacks == 1
    assert state.current.actions == 0
    assert advance(engine, state).current.id == enemy.id


def test_beast_master_can_move_beast_and_command_bonus_disengage():
    state, actor, enemy, _ = setup(7, "beast-master")
    engine = CombatEngine(roll)
    state = use(engine, state, DEPLOY, point=point(0, 1)).state
    state = use(engine, state, COMMAND, option="dodge").state
    state = use(engine, state, TRAINING, option="disengage").state
    pet = companion(state, state.current)
    state = engine.act(
        state,
        actor.controller,
        Act(
            action_id="core.move",
            actor_id=pet.id,
            revision=state.revision,
            path=[point(0, 2)],
        ),
    ).state
    assert state.decision is None
    assert companion(state, state.current).location == point(0, 2)


def test_share_spells_applies_same_concentration_effect_beyond_normal_range():
    state, actor, _, _ = setup(15, "beast-master", "spell.greater-invisibility")
    actor.spell_slots["4"] = 1
    engine = CombatEngine(roll)
    state = use(engine, state, DEPLOY, point=point(0, 1)).state
    companion(state, state.current).location = point(4, 0)
    state = use(
        engine, state, "spell.greater-invisibility", slot=4, targets=[actor.id]
    ).state
    state = answer(engine, state, rule=SHARE)
    assert len(companion(state, state.current).buff) == 1
    assert (
        companion(state, state.current).buff[0].concentration_id
        == state.current.concentration
    )


def test_beguiling_twist_redirects_after_another_creature_saves():
    from app.combat_v2.spells.level_03.effects import FEAR_SPELL

    state, actor, enemy, ally = setup(7, "fey-wanderer")
    enemy.feature = [FEAR_SPELL]
    enemy.spell_slots = {"3": 1}
    enemy.spell_dc = 14
    ally.saves = {"wis": -10}
    actor.saves = {"wis": 6}
    engine = CombatEngine(roll)
    state = advance(engine, state)
    state = use(engine, state, FEAR_SPELL, slot=3, point=actor.location).state
    state = answer(engine, state, rule=TWIST, choice=ally.id)
    state = answer(engine, state, rule=TWIST, choice="charmed")
    from app.combat_v2.bard_colleges import CHARMED

    assert has(state.creatures[ally.id], CHARMED)
    assert state.creatures[actor.id].reactions == 0


def test_fear_spends_action_to_move_away_and_applies_concentration():
    from app.combat_v2.spells.level_03.effects import FEAR_PANIC, FEAR_SPELL

    state, actor, enemy, _ = setup(9, "gloom-stalker", FEAR_SPELL)
    enemy.saves = {"wis": -10}
    engine = CombatEngine(roll)
    state = use(engine, state, FEAR_SPELL, slot=3, point=point(4)).state
    assert any(effect.option == FEAR_PANIC for effect in state.creatures[enemy.id].buff)
    assert state.current.concentration
    state = advance(engine, state)
    if state.decision:
        state = answer(engine, state, rule="core.opportunity_attack", accept=False)
    assert state.current.id == enemy.id and state.current.location.x > 1
    assert state.current.actions == 0


def test_coordinated_barrage_selects_targets_and_upcasts():
    from app.combat_v2.area_spells import BARRAGE

    state, actor, enemy, ally = setup(13, None, BARRAGE)
    actor.spell_slots["4"] = 1
    ally.location = point(3)
    enemy.saves = {"dex": -10}
    engine = CombatEngine(roll)
    state = use(
        engine, state, BARRAGE, slot=4, point=point(6), targets=[enemy.id]
    ).state
    assert state.creatures[enemy.id].hp == 76
    assert state.creatures[ally.id].hp == ally.hp


def test_conjure_volley_uses_twenty_foot_cylinder_with_upper_boundary():
    from app.combat_v2.area_spells import VOLLEY

    state, actor, enemy, ally = setup(17, None, VOLLEY)
    actor.spell_slots["5"] = 1
    enemy.altitude = 20
    ally.altitude = 25
    engine = CombatEngine(roll)
    with pytest.raises(ValueError, match="区域"):
        use(engine, state, VOLLEY, slot=5, point=point(2), targets=[ally.id])
    state = use(engine, state, VOLLEY, slot=5, point=point(2), targets=[enemy.id]).state
    assert state.creatures[enemy.id].hp < enemy.hp


def test_ensnaring_strike_ticks_and_adjacent_creature_can_free_target():
    from app.combat_v2.spells.level_01.weapon import BREAK_VINES, ENSNARING

    state, actor, enemy, ally = setup(5, None, ENSNARING)
    enemy.saves = {"str": -10}
    ally.skills = {"athletics": 8}
    engine = CombatEngine(roll)
    state = attack(engine, state, enemy.id).state
    state = answer(engine, state, rule=ENSNARING, choice="2")
    assert has(state.creatures[enemy.id], "condition.restrained")
    state = advance(engine, state)
    assert state.current.hp == 85
    state = advance(engine, state)
    state = use(engine, state, BREAK_VINES, targets=[enemy.id]).state
    assert not has(state.creatures[enemy.id], "condition.restrained")
    assert state.creatures[actor.id].concentration is None


def give_bow(actor):
    actor.weapons["longbow"] = Weapon(
        id="longbow",
        mode="ranged",
        reach=150,
        attack_bonus=7,
        damage_bonus=3,
        damage_sides=8,
        damage_type="piercing",
    )


def test_hail_of_thorns_damages_weapon_target_and_nearby_creature():
    from app.combat_v2.spells.level_01.weapon import HAIL

    state, actor, enemy, ally = setup(5, None, HAIL)
    give_bow(actor)
    engine = CombatEngine(roll)
    state = use(
        engine, state, "core.attack", target_id=enemy.id, weapon_id="longbow"
    ).state
    state = answer(engine, state, rule=HAIL, choice="2")
    assert state.creatures[enemy.id].hp == 85
    assert state.creatures[ally.id].hp == ally.hp - 8


def test_lightning_arrow_on_miss_replaces_damage_and_splashes():
    from app.combat_v2.spells.level_03.effects import LIGHTNING_ARROW

    state, actor, enemy, ally = setup(9, None, LIGHTNING_ARROW)
    give_bow(actor)
    enemy.ac = 30
    engine = CombatEngine(roll)
    state = use(
        engine, state, "core.attack", target_id=enemy.id, weapon_id="longbow"
    ).state
    state = answer(engine, state, rule=LIGHTNING_ARROW, choice="3")
    assert state.creatures[enemy.id].hp == 92
    assert state.creatures[ally.id].hp == ally.hp - 8


def test_swift_quiver_attacks_when_cast_and_again_with_bonus_action():
    from app.combat_v2.spells.level_05.quiver import QUIVER, RELOAD, SWIFT

    state, actor, enemy, _ = setup(17, None, SWIFT)
    give_bow(actor)
    actor.spell_slots["5"] = 1
    engine = CombatEngine(roll)
    state = use(
        engine, state, SWIFT, slot=5, option="longbow", targets=[enemy.id, enemy.id]
    ).state
    assert state.creatures[enemy.id].hp == 86 and has(state.current, QUIVER)
    assert state.current.actions == 1 and state.current.bonus_actions == 0
    state = advance(engine, advance(engine, advance(engine, state)))
    state = use(
        engine, state, RELOAD, option="longbow", targets=[enemy.id, enemy.id]
    ).state
    assert state.creatures[enemy.id].hp == 72


def test_restore_dead_companion_consumes_slot_and_revives_after_ten_rounds():
    state, actor, enemy, _ = setup(7, "beast-master")
    engine = CombatEngine(roll)
    state = use(engine, state, DEPLOY, point=point(0, 1)).state
    pet = companion(state, state.current)
    pet.hp = 0
    pet.dead = True
    pet.died_round = 1
    state = use(engine, state, REVIVE, slot=1).state
    assert state.current.spell_slots["1"] == 2
    assert not companion(state, state.current).hp
    for _ in range(30):
        state = advance(engine, state)
    pet = companion(state, state.current)
    assert state.round == 11 and pet.hp == pet.max_hp and not pet.dead


def test_ranger_late_short_rest_and_sheet_projection():
    from app import dnd2024 as dnd
    from app.character_loadout import learn
    from app.combat_v2.party import creature_from_sheet

    pc = dict(
        id="scout", name="游侠", hp=20, max_hp=30, ac=14, conditions=[], mode="ai"
    )
    sheet = pc["dnd"] = dnd.make_sheet(pc, "ranger")
    sheet.update(
        level=18, subclass="fey-wanderer", exhaustion=2, slots=dnd.slots("ranger", 18)
    )
    learn(pc, ["conjure-barrage", "swift-quiver"])
    sheet["prepared"] = ["conjure-barrage", "swift-quiver"]
    unit = creature_from_sheet(pc, point(0))
    assert {
        "spell.misty-step",
        "spell.summon-fey",
        MARK,
        "spell.conjure-barrage",
        "spell.swift-quiver",
    } <= set(unit.feature)
    assert unit.blindsight == 30 and unit.resources[FAVORED] == 6
    dnd.rest({"characters": [pc]}, pc, "short")
    assert sheet["exhaustion"] == 1


def test_companion_uses_saved_form_and_shares_ranger_turn():
    state, actor, enemy, _ = setup(7, "beast-master")
    actor.ranger_companion_form = "sky"
    actor.ranger_companion_hp = 14
    engine = CombatEngine(roll)
    state = engine.roll_initiative(state, state.revision).state
    pet = companion(state, state.current)
    assert pet and pet.hp == 14 and pet.natural_flight == 60 and pet.flyby
    assert pet.weapons["beast-strike"].damage_type == "slashing"
    state = BattleState.model_validate_json(state.model_dump_json())
    assert advance(engine, state).current.id != pet.id


def test_land_companion_straight_charge_rolls_damage_and_knocks_target_prone():
    state, actor, enemy, _ = setup(7, "beast-master")
    actor.location = point(0, 1)
    enemy.location = point(5)
    actor.ranger_companion_damage = "slashing"
    engine = CombatEngine(roll)
    state = use(engine, state, DEPLOY, point=point(0)).state
    pet = companion(state, state.current)
    state = engine.act(
        state,
        actor.controller,
        Act(
            action_id="core.move",
            actor_id=pet.id,
            revision=state.revision,
            path=[point(x) for x in range(1, 5)],
        ),
    ).state
    state = use(engine, state, COMMAND, targets=[enemy.id], option="strike").state
    assert state.creatures[enemy.id].prone
    assert state.creatures[enemy.id].hp == 87


def test_sea_companion_grapples_with_spell_save_dc():
    state, actor, enemy, _ = setup(7, "beast-master")
    actor.ranger_companion_form = "sea"
    engine = CombatEngine(roll)
    state = use(engine, state, DEPLOY, point=point(0, 1)).state
    state = use(engine, state, COMMAND, targets=[enemy.id], option="strike").state
    effects = state.creatures[enemy.id].buff
    assert effects[0].definition_id == "monk.unarmed.grapple"
    assert effects[0].dc == actor.spell_dc


def test_roving_crosses_steep_terrain_and_water_at_normal_cost():
    state, actor, _, _ = setup(6)
    engine = CombatEngine(roll)
    state.cells[0].height = 10
    next(tile for tile in state.cells if tile.location == point(0, 1)).surface = "water"
    state = use(engine, state, "core.move", path=[point(0, 1)]).state
    assert state.current.location == point(0, 1) and state.current.movement_spent == 10


def test_mark_grants_advantage_only_when_searching_for_its_hidden_target():
    from app.combat_v2.state import Hidden

    state, actor, enemy, _ = setup(5)
    engine = CombatEngine(roll)
    state = use(engine, state, MARK, targets=[enemy.id], slot=1, payment=FAVORED).state
    state.creatures[enemy.id].hidden = Hidden(dc=14, from_ids=[actor.id])
    result = use(engine, state, "core.search_hidden", target_id=enemy.id)
    assert len([event for event in result.events if event.get("sides") == 20]) == 2
