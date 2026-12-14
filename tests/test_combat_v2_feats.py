"""Verify feat grants and their command and reaction paths."""

from app import dnd2024, party_resources
from app.combat_v2.actions import ATTACK, MOVE
from app.combat_v2.effects import has, speed
from app.combat_v2.geometry import invisible
from app.combat_v2.engine import CombatEngine
from app.combat_v2.feats import GRAPPLER, GUARDED_MIND, LUCKY, PARRY, PROWESS, SAVAGE
from app.combat_v2.feats import CRUSHER_CRITICAL, CRUSHER_MOVE, SLASHER_CRITICAL, SLASHER_SLOW
from app.combat_v2.feats import TAVERN_PUSH
from app.combat_v2.feats import FORTITUDE, OFFENSE, PIERCER, RECOVERY, RECOVERY_DICE, SHIELD_BASH
from app.combat_v2.feats import CHARGER, HEW, SENTINEL
from app.combat_v2.monk import GRAPPLE
from app.combat_v2.party import creature_from_sheet
from app.combat_v2.state import BattleItem, Effect, Hidden, Weapon
from test_combat_v2 import FixedDice
from test_combat_v2_actions import advance, point, use
from test_combat_v2_level_one import setup
from test_combat_v2_warlock import answer


def test_sharpshooter_ignores_close_enemy_and_long_range():
    state, unit, enemy, ally = setup("feat:sharpshooter", large=True)
    close = ally.model_copy(update={"id": "second-enemy", "side": enemy.side})
    state.creatures[close.id] = close
    state.order.append(close.id)
    enemy.location = point(20)
    unit.weapons["longbow"] = Weapon(
        id="longbow", mode="ranged", reach=600, normal_reach=80,
        attack_bonus=5, damage_type="piercing",
    )
    result = use(
        CombatEngine(FixedDice((20, 12), (8, 6))),
        state, ATTACK, target_id=enemy.id, weapon_id="longbow",
    ).state
    assert result.creatures[enemy.id].hp == 94


def test_spell_sniper_extends_spell_attack_range():
    state, unit, enemy, _ = setup("feat:spell-sniper", "spell.fire-bolt", large=True)
    enemy.location = point(28)
    state = use(
        CombatEngine(FixedDice((20, 15), (10, 6))),
        state, "spell.fire-bolt", targets=[enemy.id],
    ).state
    assert state.creatures[enemy.id].hp == 94


def test_piercer_replaces_selected_die_and_adds_critical_die():
    state, unit, enemy, _ = setup("feat:piercer")
    unit.weapons["sword"].damage_type = "piercing"
    engine = CombatEngine(FixedDice((20, 20), (8, 1), (8, 3), (8, 5), (8, 4)))
    state = use(engine, state, ATTACK, target_id=enemy.id, weapon_id="sword").state
    state = answer(engine, state, choice="0", rule=PIERCER)
    assert state.creatures[enemy.id].hp == 85


def test_irresistible_offense_bypasses_resistance_but_not_immunity():
    state, unit, enemy, _ = setup("feat:boon-of-irresistible-offense")
    unit.offense_ability = "str"
    unit.ability_scores["str"] = 20
    enemy.damage_resistances = ["slashing"]
    engine = CombatEngine(FixedDice((20, 20), (8, 3), (8, 4)))
    state = use(engine, state, ATTACK, target_id=enemy.id, weapon_id="sword").state
    state = answer(engine, state, rule=OFFENSE)
    assert state.creatures[enemy.id].hp == 70


def test_recovery_keeps_defender_at_one_then_heals_and_spends_dice():
    state, attacker, defender, _ = setup()
    defender.hp = 3
    defender.feature = ["feat:boon-of-recovery"]
    defender.resources = {RECOVERY: 1, RECOVERY_DICE: 10}
    engine = CombatEngine(FixedDice((20, 15), (8, 5), (10, 6), (10, 3)))
    state = use(engine, state, ATTACK, target_id=defender.id, weapon_id="sword").state
    state = answer(engine, state, rule=RECOVERY)
    assert state.creatures[defender.id].hp == 51
    state = use(engine, advance(engine, state), RECOVERY_DICE, dice_count=2).state
    assert state.current.hp == 60
    assert state.current.resources == {RECOVERY: 0, RECOVERY_DICE: 8}


def test_fortitude_max_hp_is_idempotent_and_augments_healing_once():
    char = dict(id="ward", name="Ward", mode="human", conditions=[], hp=10, max_hp=10)
    char["dnd"] = dnd2024.make_sheet(char, class_id="fighter", background="guard")
    char["dnd"]["rule_selections"] = {"epic": {"entry_id": "feat:boon-of-fortitude"}}
    for _ in range(2):
        dnd2024.refresh(char)
        assert char["max_hp"] == 50
    state, unit, _, _ = setup("feat:boon-of-fortitude", "feat:durable")
    unit.ability_scores["con"] = 16
    unit.hp, unit.hit_dice = 50, 1
    engine = CombatEngine(FixedDice((8, 5)))
    state = use(engine, state, "feat.durable.heal").state
    state = answer(engine, state, rule=FORTITUDE)
    assert state.current.hp == 58


def test_shield_master_can_knock_target_prone_after_melee_hit():
    state, unit, enemy, _ = setup("feat:shield-master")
    unit.shield_worn = True
    engine = CombatEngine(FixedDice((20, 15), (8, 4), (20, 5)))
    state = use(engine, state, ATTACK, target_id=enemy.id, weapon_id="sword").state
    state = answer(engine, state, choice="prone", rule=SHIELD_BASH)
    assert state.creatures[enemy.id].prone


def test_shield_master_interposes_after_successful_dexterity_save():
    state, unit, enemy, _ = setup(large=True)
    unit.shield_worn = True
    unit.feature = ["feat:shield-master"]
    unit.saves["dex"] = 20
    enemy.feature.append("spell.fireball")
    enemy.spell_slots["3"] = 1
    enemy.location = point(7)
    engine = CombatEngine(lambda sides: min(10, sides))
    state = advance(engine, state)
    state = use(engine, state, "spell.fireball", slot=3, point=point(1)).state
    state = answer(engine, state, rule="feat.shield-master.interpose")
    assert state.creatures[unit.id].hp == 100
    assert state.creatures[unit.id].reactions == 0


def test_charger_dash_and_damage_require_straight_run():
    state, unit, enemy, _ = setup("feat:charger", large=True)
    enemy.location = point(3)
    engine = CombatEngine(FixedDice((20, 15), (8, 4), (8, 5)))
    state = use(engine, state, "core.dash", path=[]).state
    assert state.current.movement == 70
    for _ in state.order:
        state = advance(engine, state)
    state = use(engine, state, MOVE, path=[point(1), point(2)]).state
    state = use(engine, state, ATTACK, target_id=enemy.id, weapon_id="sword").state
    state = answer(engine, state, choice="damage", rule=CHARGER)
    assert state.creatures[enemy.id].hp == 88


def test_great_weapon_master_adds_proficiency_and_hews_after_a_critical():
    state, unit, enemy, _ = setup("feat:great-weapon-master")
    unit.weapons["greatsword"] = Weapon(
        id="greatsword", hands=2, attack_bonus=5, damage_type="slashing",
    )
    engine = CombatEngine(FixedDice((20, 20), (8, 2), (8, 3), (20, 15), (8, 4)))
    state = use(engine, state, ATTACK, target_id=enemy.id, weapon_id="greatsword").state
    state = answer(engine, state, choice=enemy.id, rule=HEW)
    assert state.creatures[enemy.id].hp == 89
    assert state.current.bonus_actions == 0


def test_night_spirit_invisibility_survives_movement_and_ends_with_an_action():
    state, unit, enemy, ally = setup("feat:boon-of-the-night-spirit")
    for cell in state.cells:
        cell.brightness = "dim"
    ally.location = point(2, 1)
    engine = CombatEngine(FixedDice())
    state = use(engine, state, "feat.boon-of-the-night-spirit").state
    assert invisible(state.current)
    state = use(engine, state, MOVE, path=[point(0, 1)]).state
    assert invisible(state.current)
    state = use(engine, state, "core.dodge").state
    assert not invisible(state.current)


def test_sentinel_attacks_disengaging_enemy_and_stops_movement_until_turn_end():
    state, unit, enemy, _ = setup()
    enemy.feature = ["feat:sentinel"]
    engine = CombatEngine(FixedDice((20, 15), (8, 4)))
    state = use(engine, state, "core.disengage").state
    state = answer(engine, state, choice="sword", rule=SENTINEL)
    assert speed(state.current) == 0
    assert state.current.hp == 93
    assert state.creatures[enemy.id].reactions == 0
    state = advance(engine, state)
    assert speed(state.creatures[unit.id]) == 30


def test_dual_wielder_uses_different_weapon_and_spends_bonus_action():
    state, unit, enemy, _ = setup("feat:dual-wielder")
    unit.light_starters["dagger"] = True
    unit.weapons["sword"].attack_ability = "str"
    unit.ability_scores["str"] = 16
    engine = CombatEngine(FixedDice((20, 15), (8, 4)))
    state = use(engine, state, "feat.dual-wielder.attack", target_id=enemy.id, weapon_id="sword").state
    assert state.current.bonus_actions == 0 and state.current.actions == 1
    assert state.creatures[enemy.id].hp == 96


def test_polearm_master_butt_end_uses_a_d4():
    state, unit, enemy, _ = setup("feat:polearm-master")
    unit.weapons["quarterstaff"] = Weapon(id="quarterstaff", attack_bonus=5, damage_sides=6)
    engine = CombatEngine(FixedDice((20, 15), (6, 3), (20, 15), (4, 2)))
    state = use(engine, state, ATTACK, target_id=enemy.id, weapon_id="quarterstaff").state
    state = use(engine, state, "feat.polearm-master.attack", target_id=enemy.id, weapon_id="quarterstaff").state
    assert state.creatures[enemy.id].hp == 95


def test_magic_initiate_free_cast_uses_feat_ability_and_spends_its_resource():
    state, unit, _, _ = setup("spell.cure-wounds")
    payment = "feat.magic-initiate:cure-wounds"
    unit.feat_spell_abilities["spell.cure-wounds"] = "cha"
    unit.feat_spell_payments["spell.cure-wounds"] = [payment]
    unit.resources[payment] = 1
    unit.ability_scores["cha"] = 18
    unit.hp = 50
    engine = CombatEngine(FixedDice((8, 3), (8, 4)))
    state = use(engine, state, "spell.cure-wounds", targets=[unit.id], slot=1, payment=payment).state
    assert state.current.resources[payment] == 0 and state.current.spell_slots["1"] == 3
    assert state.current.hp == 61 and state.current.spell_modifier == 3


def test_battle_medic_spends_a_kit_use_and_rerolls_one():
    state, unit, _, _ = setup("feat:healer")
    unit.items["kit"] = BattleItem(name="医疗包", quantity=10, effect="healers-kit")
    unit.hp, unit.hit_dice = 60, 2
    engine = CombatEngine(FixedDice((8, 1), (8, 5)))
    state = use(engine, state, "feat.healer.battle-medic", item_id="kit", targets=[unit.id]).state
    state = answer(engine, state, rule="feat.healer.reroll")
    assert state.current.hp == 67 and state.current.hit_dice == 1
    assert state.current.items["kit"].quantity == 9


def test_dimensional_travel_follows_attack_action():
    state, unit, enemy, _ = setup("feat:boon-of-dimensional-travel")
    engine = CombatEngine(FixedDice((20, 15), (8, 3)))
    state = use(engine, state, ATTACK, target_id=enemy.id, weapon_id="sword").state
    state = answer(engine, state, choice="0,1", rule="feat.boon-of-dimensional-travel.step")
    assert state.current.location == point(0, 1)


def test_elemental_adept_increases_damage_floor_and_bypasses_resistance():
    state, unit, enemy, _ = setup("spell.fire-bolt")
    unit.elemental_adept = ["fire"]
    enemy.damage_resistances = ["fire"]
    enemy.location = point(2)
    engine = CombatEngine(FixedDice((20, 15), (10, 1)))
    state = use(engine, state, "spell.fire-bolt", targets=[enemy.id]).state
    assert state.creatures[enemy.id].hp == 98


def test_war_caster_replaces_opportunity_attack_with_single_target_spell():
    state, unit, enemy, ally = setup(large=True)
    enemy.feature = ["feat:war-caster", "spell.fire-bolt"]
    enemy.spell_attack = 6
    ally.location = point(2, 1)
    engine = CombatEngine(FixedDice((20, 16), (20, 12), (10, 4)))
    state = use(engine, state, MOVE, path=[point(0, 1), point(0, 2)]).state
    state = answer(engine, state, rule="core.opportunity_attack")
    state = answer(engine, state, choice="spell.fire-bolt/0", rule="feat.war-caster.cast")
    assert state.current.location == point(0, 2) and state.current.hp == 96
    assert state.creatures[enemy.id].reactions == 0


def test_weapon_master_choice_is_projected_and_retrained_once():
    from app.feat_choices import reselect

    character = dict(id="hero", name="Hero", mode="human", conditions=[], hp=10, max_hp=10)
    sheet = character["dnd"] = dnd2024.make_sheet(character, "wizard")
    record = {"entry_id": "feat:weapon-master", "feat_choices": ["dagger"]}
    sheet["rule_selections"] = {"feat-level-4": record}
    sheet["feat_retraining"] = ["feat:weapon-master"]
    dnd2024.refresh(character)
    assert "dagger" in creature_from_sheet(character, point(0)).mastered_weapons
    reselect({}, character, dict(choice_id="feat-level-4", feat_choices=["club"]))
    assert "club" in creature_from_sheet(character, point(0)).mastered_weapons
    assert "feat:weapon-master" not in sheet["feat_retraining"]


def test_background_and_advancement_grants_project_into_battle():
    char = dict(id="guard", name="Guard", mode="human", conditions=[], hp=10, max_hp=10)
    sheet = dnd2024.make_sheet(char, class_id="fighter", background="guard")
    char["dnd"] = sheet
    sheet["armor"] = "chain-shirt"
    sheet["abilities"]["dex"] = 18
    sheet["rule_selections"] = {
        key: dict(entry_id=f"feat:{key}")
        for key in ("alert", "medium-armor-master", "boon-of-truesight", "mage-slayer")
    }
    dnd2024.refresh(char)
    unit = creature_from_sheet(char, point(0))
    assert unit.feature.count("feat:alert") == 1
    assert unit.ac == 16
    assert unit.true_sight == 60
    party_resources.set_count(char, GUARDED_MIND, 0)
    party_resources.recover(dict(), char, "short")
    assert party_resources.left(char, GUARDED_MIND) == 1


def test_alert_swaps_only_with_other_controllers_consent():
    state, guard, enemy, ally = setup("feat:alert")
    engine = CombatEngine(FixedDice((20, 8), (20, 12), (20, 15)))
    state = engine.roll_initiative(state, 0).state
    state = answer(engine, state, choice=ally.id, rule="feat.alert.swap")
    assert state.decision.owner_id == ally.id
    state = answer(engine, state, rule="feat.alert.consent")
    assert state.initiative_rolled
    assert state.order == [guard.id, enemy.id, ally.id]
    assert state.creatures[ally.id].initiative == 10


def test_durable_spends_a_die_and_bonus_action_without_constitution_bonus():
    state, unit, _, _ = setup("feat:durable")
    unit.hit_dice, unit.hp = 2, 80
    unit.ability_scores["con"] = 18
    after = use(CombatEngine(FixedDice((8, 5))), state, "feat.durable.heal").state.current
    assert (after.hp, after.hit_dice, after.bonus_actions, after.actions) == (85, 1, 0, 1)


def test_speedy_dash_ignores_difficult_ground():
    state, unit, _, _ = setup("feat:speedy")
    next_cell = point(0, 1)
    state.creatures["ally"].location = point(1, 1)
    next(cell for cell in state.cells if cell.location == next_cell).surface = "difficult"
    engine = CombatEngine(FixedDice())
    state = use(engine, state, "core.dash").state
    assert state.current.movement == 80
    state = use(engine, state, MOVE, path=[next_cell]).state
    assert state.current.movement == 75


def test_athlete_stands_then_jumps_with_five_feet_of_run_up():
    state, unit, enemy, ally = setup("feat:athlete", large=True)
    unit.ability_scores["str"] = 14
    unit.prone = True
    enemy.reactions = 0
    ally.location = point(1, 1)
    engine = CombatEngine(FixedDice())
    state = use(engine, state, "core.stand").state
    assert state.current.movement == 25
    state = use(engine, state, MOVE, path=[point(0, 1)]).state
    state = use(engine, state, "feat.athlete.jump", point=point(0, 3)).state
    assert state.current.location == point(0, 3)
    assert state.current.walked_this_turn == 5


def test_lucky_defense_spends_a_point_without_a_reaction():
    state, unit, enemy, _ = setup()
    enemy.feature.append("feat:lucky")
    enemy.resources[LUCKY] = 2
    engine = CombatEngine(FixedDice((20, 19), (20, 2)))
    state = use(engine, state, ATTACK, target_id=enemy.id, weapon_id="sword").state
    state = answer(engine, state, rule=LUCKY)
    defender = state.creatures[enemy.id]
    assert (defender.hp, defender.reactions, defender.resources[LUCKY]) == (100, 1, 1)


def test_duelist_rejudges_melee_hit_and_keeps_parry_until_turn_start():
    state, unit, enemy, _ = setup()
    enemy.feature.append("feat:defensive-duelist")
    enemy.weapons["sword"].finesse = True
    engine = CombatEngine(FixedDice((20, 9)))
    state = use(engine, state, ATTACK, target_id=enemy.id, weapon_id="sword").state
    state = answer(engine, state, rule=PARRY)
    defender = state.creatures[enemy.id]
    assert defender.hp == 100 and defender.reactions == 0 and has(defender, PARRY)
    state = advance(engine, state)
    assert not has(state.current, PARRY)


def test_savage_selects_weapon_dice_set_before_heavy_armor_reduction():
    state, unit, enemy, _ = setup("feat:savage-attacker")
    enemy.heavy_armor = True
    enemy.feature.append("feat:heavy-armor-master")
    engine = CombatEngine(FixedDice((20, 15), (8, 2), (8, 7)))
    state = use(engine, state, ATTACK, target_id=enemy.id, weapon_id="sword").state
    state = answer(engine, state, rule=SAVAGE)
    state = answer(engine, state, choice="second", rule=SAVAGE + ".choose")
    assert state.creatures[enemy.id].hp == 92


def test_combat_prowess_turns_natural_one_into_normal_hit():
    state, unit, enemy, _ = setup("feat:boon-of-combat-prowess")
    engine = CombatEngine(FixedDice((20, 1), (8, 4)))
    state = use(engine, state, ATTACK, target_id=enemy.id, weapon_id="sword").state
    state = answer(engine, state, rule=PROWESS)
    assert state.creatures[enemy.id].hp == 93
    assert state.current.combat_prowess_used


def test_spell_recall_preserves_slot_on_matching_roll():
    state, unit, enemy, _ = setup("feat:boon-of-spell-recall", "spell.magic-missile")
    engine = CombatEngine(FixedDice((4, 1), (4, 2), (4, 2), (4, 2)))
    state = use(engine, state, "spell.magic-missile", slot=1, targets=[enemy.id] * 3).state
    assert state.current.spell_slots["1"] == 3
    assert state.current.actions == 0
    assert state.creatures[enemy.id].hp == 91


def test_observant_search_spends_bonus_and_reveals_target():
    state, unit, enemy, _ = setup("feat:observant")
    enemy.hidden = Hidden(dc=10, from_ids=[unit.id])
    engine = CombatEngine(FixedDice((20, 15)))
    state = use(engine, state, "feat.observant.search", target_id=enemy.id).state
    assert state.current.actions == 1 and state.current.bonus_actions == 0
    assert state.creatures[enemy.id].hidden is None


def test_grappler_unarmed_hit_can_damage_and_grapple():
    state, unit, enemy, _ = setup("feat:grappler")
    engine = CombatEngine(FixedDice((20, 19), (20, 4)))
    state = use(engine, state, ATTACK, target_id=enemy.id, weapon_id="unarmed").state
    state = answer(engine, state, rule=GRAPPLER)
    assert state.creatures[enemy.id].hp == 99
    assert has(state.creatures[enemy.id], GRAPPLE)
    assert state.current.actions == 0


def test_boon_of_speed_ends_grapple_and_does_not_spend_action():
    state, unit, enemy, _ = setup("feat:boon-of-speed")
    unit.buff.append(Effect(instance_id="hold", definition_id=GRAPPLE, source_id=enemy.id))
    unit.movement = 0
    state = use(CombatEngine(FixedDice()), state, "feat.boon-of-speed.disengage").state
    assert not has(state.current, GRAPPLE)
    assert state.current.movement == 60
    assert (state.current.actions, state.current.bonus_actions) == (1, 0)
    assert f"disengage:{unit.id}" in state.used_this_turn


def test_skulker_keeps_hidden_position_on_miss():
    state, unit, enemy, _ = setup("feat:skulker")
    for cell in state.cells:
        cell.brightness = "dark"
    unit.darkvision = 60
    unit.hidden = Hidden(dc=10, from_ids=[enemy.id])
    engine = CombatEngine(FixedDice((20, 1), (20, 2)))
    state = use(engine, state, ATTACK, target_id=enemy.id, weapon_id="sword").state
    assert state.current.hidden and enemy.id in state.current.hidden.from_ids


def test_telekinetic_shove_uses_selected_ability_and_moves_target():
    state, unit, enemy, _ = setup("feat:telekinetic")
    unit.telekinetic_ability = "wis"
    unit.ability_scores.update(int=10, wis=18)
    enemy.saves["str"] = 0
    engine = CombatEngine(FixedDice((20, 13)))
    after = use(engine, state, "feat.telekinetic.shove", option="push", targets=[enemy.id])
    assert after.state.creatures[enemy.id].location == point(2)
    assert any(event["kind"] == "save" and event["dc"] == 14 for event in after.events)
    assert after.state.current.bonus_actions == 0


def test_crossbow_expert_bypasses_loading_and_can_fire_holding_a_shield():
    state, unit, enemy, _ = setup("feat:crossbow-expert")
    unit.classes = {"fighter": 5}
    unit.shield_worn = True
    unit.hand_weapons = {"main_hand": "hand-crossbow"}
    unit.weapons = {"hand-crossbow": Weapon(
        id="hand-crossbow", instance_id="hand-crossbow", mode="ranged",
        reach=120, normal_reach=30, attack_bonus=5, damage_sides=6,
    )}
    unit.items["bolts"] = BattleItem(
        name="弩矢", definition_id="bolt", effect="ammunition", quantity=2,
    )
    engine = CombatEngine(FixedDice((20, 15), (6, 4), (20, 15), (6, 4)))
    for _ in range(2):
        state = use(engine, state, ATTACK, target_id=enemy.id, weapon_id="hand-crossbow").state
    assert state.creatures[enemy.id].hp == 92
    assert state.current.items["bolts"].quantity == 0


def test_slasher_critical_penalties_expire_at_attackers_next_turn():
    state, unit, enemy, _ = setup("feat:slasher")
    engine = CombatEngine(FixedDice((20, 20), (8, 4), (8, 5)))
    state = use(engine, state, ATTACK, target_id=enemy.id, weapon_id="sword").state
    state = answer(engine, state, rule=SLASHER_SLOW)
    assert speed(state.creatures[enemy.id]) == 20
    assert has(state.creatures[enemy.id], SLASHER_CRITICAL)
    for _ in state.order:
        state = advance(engine, state)
    assert speed(state.creatures[enemy.id]) == 30
    assert not has(state.creatures[enemy.id], SLASHER_CRITICAL)


def test_crusher_can_choose_unoccupied_adjacent_destination():
    state, unit, enemy, _ = setup("feat:crusher")
    unit.weapons["sword"].damage_type = "bludgeoning"
    engine = CombatEngine(FixedDice((20, 20), (8, 4), (8, 5)))
    state = use(engine, state, ATTACK, target_id=enemy.id, weapon_id="sword").state
    assert "2,0" in state.decision.target_ids
    assert "0,0" not in state.decision.target_ids
    state = answer(engine, state, rule=CRUSHER_MOVE, choice="2,0")
    assert state.creatures[enemy.id].location == point(2)
    assert has(state.creatures[enemy.id], CRUSHER_CRITICAL)


def test_tavern_brawler_can_reroll_d4_and_push_on_unarmed_hit():
    state, unit, enemy, _ = setup("feat:tavern-brawler")
    engine = CombatEngine(FixedDice((20, 19), (4, 1), (4, 3)))
    state = use(engine, state, ATTACK, target_id=enemy.id, weapon_id="unarmed").state
    state = answer(engine, state, rule="feat.tavern-brawler.reroll")
    state = answer(engine, state, rule=TAVERN_PUSH)
    assert state.creatures[enemy.id].hp == 97
    assert state.creatures[enemy.id].location == point(2)
