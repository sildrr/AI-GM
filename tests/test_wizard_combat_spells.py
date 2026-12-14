"""Shared spells execute the same templates for wizards and Eldritch Knights."""

import copy
import pytest
from app import dnd2024 as dnd, rules, tactical, rule_runtime, inventory
from app.rule_context import room_scope
from app.rule_library import library
from app.eldritch_knight import available_spells
from test_class_abilities import build
from test_battle_improvements import command


@pytest.mark.parametrize("cls,subclass,level", [("wizard", None, 7), ("fighter", "eldritch-knight", 13)])
@pytest.mark.parametrize("spell,rank", [("fireball", 3), ("lightning-bolt", 3), ("shatter", 2), ("burning-hands", 1)])
def test_shared_area_damage_spends_slot_and_action(cls, subclass, level, spell, rank, monkeypatch):
    room, c, enemy = build(cls, level, subclass)
    c["dnd"].update(prepared=[spell], spellcasting="int")
    c["dnd"]["slots"] = {str(rank): dict(max=2, remaining=2)}
    room["combat"]["positions"][c["id"]] = dict(x=1, y=1)
    point = dict(x=6 if spell == "fireball" else 4, y=1)
    room["combat"]["positions"][enemy["id"]] = point
    dnd.refresh(c)
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, sides: [1 if sides == 20 else sides] * n)
    hp = enemy["hp"]
    result = command(room, c, "cast", spell=spell, slot_level=rank, target_point=point)
    assert enemy["hp"] < hp
    assert c["dnd"]["slots"][str(rank)]["remaining"] == 1
    assert room["combat"]["budgets"][c["id"]]["action"] == 0
    assert result["definition_id"] == library().alias("cast", spell)


def test_shatter_gives_constructs_save_disadvantage(monkeypatch):
    room, caster, enemy = build("wizard", 7)
    caster["dnd"].update(prepared=["shatter"], spellcasting="int")
    enemy["dnd"]["creature_type"] = "construct"
    room["combat"]["positions"][enemy["id"]] = dict(x=4, y=1)
    monkeypatch.setattr(rules.dice, "roll_dice", lambda count, sides: [20 if sides == 20 else 1] * count)
    observed = []
    original = dnd.d20
    def record(*args, **kwargs):
        result = original(*args, **kwargs)
        if len(args) > 2 and args[2] == "save":
            observed.append(result)
        return result
    monkeypatch.setattr(dnd, "d20", record)
    command(room, caster, "cast", spell="shatter", slot_level=2, target_point=dict(x=4, y=1))
    assert observed and observed[-1]["disadvantage"]


@pytest.mark.parametrize("spell,sides", [("fire-bolt", 10), ("poison-spray", 12)])
def test_cantrip_attack_critical_doubles_scaled_dice(spell, sides, monkeypatch):
    room, c, enemy = build("fighter", 11, "eldritch-knight")
    c["dnd"].update(prepared=[spell], spellcasting="int")
    room["combat"]["positions"][enemy["id"]] = dict(x=5, y=1)
    dnd.refresh(c)
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, s: [s] * n)
    hp = enemy["hp"]
    command(room, c, "cast", spell=spell, targets=[enemy["id"]])
    assert hp - enemy["hp"] == 6 * sides


@pytest.mark.parametrize("save_roll, expected", [(20, 16), (1, 32)])
def test_mind_spike_saving_damage_and_upcast(monkeypatch, save_roll, expected):
    room, caster, enemy = build("wizard", 7)
    caster["dnd"].update(prepared=["mind-spike"], spellcasting="int")
    monkeypatch.setattr(
        rules.dice, "roll_dice",
        lambda count, sides: [save_roll if sides == 20 else 8] * count,
    )
    hp = enemy["hp"]
    result = command(room, caster, "cast", spell="mind-spike", slot_level=3,
                     targets=[enemy["id"]])
    assert hp - enemy["hp"] == expected
    assert result["definition_id"] == "spell.mind_spike"


def test_mind_spike_retains_partial_location_knowledge_status():
    assert library().bindings["spell.mind_spike"]["source_complete"] is False


def test_see_invisibility_grants_visual_access_to_invisible_targets():
    room, caster, enemy = build("wizard", 7)
    inventory.add(room, inventory.items(caster), "phb-f40c9eecac07", 1)
    caster["dnd"].update(prepared=["see-invisibility"], spellcasting="int")
    enemy["conditions"].append("invisible")
    room["combat"]["positions"][enemy["id"]] = dict(x=5, y=1)
    dnd.refresh(caster)
    assert not tactical.can_see(room, caster["id"], enemy["id"])
    command(room, caster, "cast", spell="see-invisibility", slot_level=2)
    assert tactical.can_see(room, caster["id"], enemy["id"])


@pytest.mark.parametrize("category,expected", [("fiend", True), ("undead", True), ("fey", True), ("elemental", True), ("celestial", True), ("aberration", True), ("humanoid", False), ("unknown", False)])
def test_protection_from_evil_good_disadvantages_protected_creature_attacks(monkeypatch, category, expected):
    room, caster, enemy = build("wizard", 7)
    from app import item_catalog
    room["custom_items"] = {"holy-water-test": dict(item_catalog.DEFINITIONS["diamond-50gp"],
        id="holy-water-test", name="圣水", tags=["material.protection_evil_good"],
        price_cp=2500, quantity=1)}
    inventory.add(room, inventory.items(caster), "holy-water-test", 1)
    caster["dnd"].update(prepared=["protection-from-evil-and-good"], spellcasting="int")
    enemy["dnd"]["creature_type"] = category
    command(room, caster, "cast", spell="protection-from-evil-and-good", slot_level=1,
            targets=[caster["id"]])
    monkeypatch.setattr(rules.dice, "roll_dice", lambda count, sides: [10] * count)
    with room_scope(room):
        protected = dnd.d20(enemy, "str", "attack", dc=caster["ac"], attack_target=caster)
        ordinary = dnd.d20(enemy, "str", "attack", dc=caster["ac"])
    assert protected["disadvantage"] == expected
    assert not ordinary["disadvantage"]
    dnd.drop_concentration(room, caster)
    with room_scope(room):
        assert not dnd.d20(enemy, "str", "attack", attack_target=caster)["disadvantage"]


@pytest.mark.parametrize("accept", [True, False])
def test_evil_good_touch_protects_recipient_and_consumes_real_holy_water(accept):
    from test_reaction_spells import answer
    from app.rule_constraints import incoming_attack_disadvantage

    room, caster, enemy = build("fighter", 19, "eldritch-knight")
    room["host"] = "host"
    caster["dnd"].update(prepared=["protection-from-evil-and-good"], spellcasting="int")
    inventory.add(room, inventory.items(caster), "phb-0655fb7b4b26", 1)
    enemy["dnd"]["creature_type"] = "fiend"
    result = command(room, caster, "cast", spell="protection-from-evil-and-good", slot_level=1,
                     targets=[enemy["id"]])
    assert result["waiting_for_rule_decision"]
    answer(room, "accept" if accept else "decline")
    with room_scope(room):
        assert incoming_attack_disadvantage(enemy, enemy) == accept
        assert not incoming_attack_disadvantage(caster, enemy)
    assert any(item["definition_id"] == "phb-0655fb7b4b26" for item in inventory.items(caster)) != accept


def test_evil_good_restored_constraint_suppression_and_timeout():
    import json
    from app.rule_state_validation import restore
    from app.rule_constraints import incoming_attack_disadvantage, active

    room, caster, enemy = build("wizard", 7)
    caster["dnd"].update(prepared=["protection-from-evil-and-good"], spellcasting="int")
    inventory.add(room, inventory.items(caster), "phb-0655fb7b4b26", 1)
    enemy["dnd"]["creature_type"] = "undead"
    command(room, caster, "cast", spell="protection-from-evil-and-good", slot_level=1,
            targets=[caster["id"]])
    restored = json.loads(json.dumps(room))
    restore(restored)
    recipient = dnd.actor(restored, caster["id"])
    attacker = dnd.actor(restored, enemy["id"])
    state = active(recipient, "incoming_attack_disadvantage")[0]
    with room_scope(restored):
        assert incoming_attack_disadvantage(recipient, attacker)
        state["suppressed"] = True
        assert not incoming_attack_disadvantage(recipient, attacker)
        state.pop("suppressed")
        assert incoming_attack_disadvantage(recipient, attacker)
        restored["elapsed_hours"] = restored.get("elapsed_hours", 0) + 10 / 60
        assert not incoming_attack_disadvantage(recipient, attacker)
    state["constraint"]["creature_types"] = ["beast"]
    with pytest.raises(ValueError):
        restore(restored)


def test_evil_good_missing_holy_water_is_atomic():
    room, caster, enemy = build("wizard", 7)
    caster["dnd"].update(prepared=["protection-from-evil-and-good"], spellcasting="int")
    inventory.add(room, inventory.items(caster), "phb-f40c9eecac07", 1)
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(room, caster, "cast", spell="protection-from-evil-and-good", slot_level=1,
                targets=[caster["id"]])
    assert room == before


def test_evil_good_provides_attacker_filtered_charm_and_fear_immunity():
    from app.rule_constraints import condition_immune_by_attacker

    room, caster, enemy = build("wizard", 7)
    caster["dnd"].update(prepared=["protection-from-evil-and-good"], spellcasting="int")
    inventory.add(room, inventory.items(caster), "phb-0655fb7b4b26", 1)
    enemy["dnd"]["creature_type"] = "fiend"
    command(room, caster, "cast", spell="protection-from-evil-and-good", slot_level=1,
            targets=[caster["id"]])
    with room_scope(room):
        assert condition_immune_by_attacker(caster, enemy, "charmed")
        assert condition_immune_by_attacker(caster, enemy, "frightened")
        enemy["dnd"]["creature_type"] = "humanoid"
        assert not condition_immune_by_attacker(caster, enemy, "charmed")


@pytest.mark.parametrize("blocker", ["darkness", "blinded", "fog", "suppression", "expiry"])
def test_see_invisibility_respects_visual_blockers_and_lifetime(blocker):
    from test_wizard_blur import fog
    from app import battlefield as grid

    room, caster, enemy = build("wizard", 7)
    inventory.add(room, inventory.items(caster), "phb-f40c9eecac07", 1)
    caster["dnd"].update(prepared=["see-invisibility"], spellcasting="int")
    caster["dnd"]["senses"] = {}
    enemy["conditions"].append("invisible")
    command(room, caster, "cast", spell="see-invisibility", slot_level=2)
    if blocker == "darkness":
        terrain = copy.deepcopy(room["combat"]["map"])
        terrain["illumination"] = "darkness"
        room["combat"]["map"] = grid.validate(terrain)
    elif blocker == "blinded":
        caster["conditions"].append("blinded")
    elif blocker == "fog":
        fog(room, room["combat"]["positions"][enemy["id"]])
    elif blocker == "suppression":
        room["rule_runtime"]["perceptions"][0]["suppressed"] = True
    else:
        room["elapsed_hours"] = room.get("elapsed_hours", 0) + 1
        rule_runtime.expire(room)
    assert not tactical.can_see(room, caster["id"], enemy["id"])
    if blocker == "darkness":
        caster["dnd"]["senses"] = {"darkvision": 60}
        assert tactical.can_see(room, caster["id"], enemy["id"])
    assert library().bindings["spell.see_invisibility"]["source_complete"] is False


def test_area_success_halves_and_higher_slot_scales_without_client_results(monkeypatch):
    room, c, enemy = build("wizard", 9)
    c["dnd"].update(prepared=["fireball"], spellcasting="int")
    dnd.refresh(c)
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, s: [s] * n)
    hp = enemy["hp"]
    command(room, c, "cast", spell="fireball", slot_level=4, target_point=dict(x=2, y=1))
    assert hp - enemy["hp"] == 27  # 9d6 / 2, natural 20 save.


def test_unprepared_or_out_of_range_does_not_spend(monkeypatch):
    room, c, enemy = build("wizard", 7)
    c["dnd"].update(prepared=[], spellcasting="int")
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(room, c, "cast", spell="poison-spray", targets=[enemy["id"]])
    assert room == before
    c["dnd"]["prepared"] = ["poison-spray"]
    room["combat"]["positions"][enemy["id"]] = dict(x=10, y=1)
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(room, c, "cast", spell="poison-spray", targets=[enemy["id"]])
    assert room == before


def test_war_magic_lists_shared_cantrips_and_spells():
    room, c, enemy = build("fighter", 18, "eldritch-knight")
    c["dnd"].update(prepared=["poison-spray", "fire-bolt", "shatter", "fireball"], spellcasting="int")
    assert set(available_spells(room, c, 0)) == {"poison-spray", "fire-bolt"}
    assert set(available_spells(room, c, 2)) == {"poison-spray", "fire-bolt", "shatter"}


def test_ice_storm_combines_damage_and_leaves_terrain_until_next_turn_end(monkeypatch):
    from app.rule_world import movement_cost

    room, c, enemy = build("wizard", 9)
    c["dnd"].update(prepared=["ice-storm"], spellcasting="int")
    dnd.refresh(c)
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, sides: [1 if sides == 20 else sides] * n)
    hp = enemy["hp"]
    result = command(room, c, "cast", spell="ice-storm", slot_level=4, target_point=dict(x=2, y=1))
    assert hp - enemy["hp"] == 20 + 24
    packets = [effect for effect in result["effects"] if effect.get("type") == "apply_damage" and effect["applied"] == 44]
    assert packets
    assert movement_cost(room, dict(x=2, y=1), dict(x=3, y=1), enemy["id"]) == 2
    # The end of the casting turn must not remove next-turn terrain.
    rule_runtime.on_turn(room, "turn_end", c["id"])
    assert room["rule_runtime"]["zones"]
    room["combat"]["serial"] += 2
    rule_runtime.on_turn(room, "turn_end", c["id"])
    assert not room["rule_runtime"]["zones"]


def test_ray_of_frost_speed_reduction_expires_on_next_caster_turn(monkeypatch):
    room, c, enemy = build("wizard", 5)
    c["dnd"]["prepared"] = ["ray-of-frost"]
    room["combat"]["positions"][enemy["id"]] = dict(x=4, y=1)
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, sides: [sides] * n)
    speed = enemy["dnd"]["effective_speed"]
    command(room, c, "cast", spell="ray-of-frost", targets=[enemy["id"]])
    assert enemy["dnd"]["effective_speed"] == speed - 10
    room["combat"]["serial"] += 1
    rule_runtime.on_turn(room, "turn_start", c["id"])
    assert enemy["dnd"]["effective_speed"] == speed


def test_improved_war_magic_reuses_shared_area_template(monkeypatch):
    room, c, enemy = build("fighter", 18, "eldritch-knight")
    c["dnd"].update(prepared=["shatter"], spellcasting="int", slots={"2": dict(max=2, remaining=2)})
    room["combat"]["positions"][enemy["id"]] = dict(x=5, y=1)
    dnd.refresh(c)
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, sides: [1 if sides == 20 else sides] * n)
    hp = enemy["hp"]
    result = command(room, c, "feature", feature="improved_war_magic", parameters=dict(spell="shatter", slot=2, x=5, y=1))
    assert not result.get("waiting_for_rule_decision")
    assert hp - enemy["hp"] == 24
    assert room["combat"]["budgets"][c["id"]]["attacks"] == 1
    assert c["dnd"]["slots"]["2"]["remaining"] == 1


def test_template_area_preserves_sculpt_spells_without_rolling_protected_save(monkeypatch):
    from test_battle_improvements import fallen

    room, c, enemy = build("wizard", 10, "evoker")
    ally = fallen(room, x=6, y=1)
    ally.update(hp=100, max_hp=100, conditions=[])
    c["dnd"]["prepared"] = ["fireball"]
    room["combat"]["positions"][enemy["id"]] = dict(x=7, y=1)
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, sides: [3] * n)
    result = command(room, c, "cast", spell="fireball", slot_level=3,
                     target_point=dict(x=6, y=1), sculpt_targets=[ally["id"]])
    assert ally["hp"] == 100
    assert enemy["hp"] == 1000 - 24 - dnd.modifier(c["dnd"]["abilities"]["int"])
    assert any(row["type"] == "test" and row["result"].get("automatic") for row in result["trace"])
    assert len([roll for roll in result["rolls"] if roll["notation"].startswith("d20")]) == 1


def test_template_sculpt_choice_is_rejected_without_feature_and_atomic():
    room, c, enemy = build("wizard", 5)
    c["dnd"]["prepared"] = ["fireball"]
    before = copy.deepcopy(room)
    with pytest.raises(ValueError, match="保护目标"):
        command(room, c, "cast", spell="fireball", slot_level=3,
                target_point=dict(x=2, y=1), sculpt_targets=[enemy["id"]])
    assert room == before


@pytest.mark.parametrize("ability", ["str", "dex", "int", "wis", "cha"])
def test_enhance_ability_grants_selected_check_advantage_until_concentration(ability, monkeypatch):
    room, caster, enemy = build("wizard", 5)
    inventory.add(room, inventory.items(caster), "phb-f40c9eecac07", 1)
    caster["dnd"].update(prepared=["enhance-ability"], spellcasting="int")
    before = caster["dnd"]["slots"]["2"]["remaining"]
    result = command(room, caster, "cast", spell="enhance-ability", slot_level=2,
                     targets=[caster["id"]], parameters={"ability": ability})
    assert result["definition_id"] == "spell.enhance_ability"
    assert caster["dnd"]["slots"]["2"]["remaining"] == before - 1
    with room_scope(room):
        assert dnd.d20(caster, ability, "check", dc=30)["advantage"]
        assert not dnd.d20(caster, ability, "save", dc=30)["advantage"]
        assert not dnd.d20(caster, ability, "attack", dc=30)["advantage"]
        other = "dex" if ability != "dex" else "str"
        assert not dnd.d20(caster, other, "check", dc=30)["advantage"]
    dnd.drop_concentration(room, caster)
    with room_scope(room):
        assert not dnd.d20(caster, ability, "check", dc=30)["advantage"]


def test_enhance_ability_upcast_targets_and_eldritch_knight_reuses_shared_definition(monkeypatch):
    room, caster, enemy = build("fighter", 13, "eldritch-knight")
    inventory.add(room, inventory.items(caster), "phb-f40c9eecac07", 1)
    caster["dnd"].update(prepared=["enhance-ability"], spellcasting="int")
    other = room["combat"]["enemies"][1]
    room["combat"]["positions"][other["id"]] = dict(x=2, y=1)
    result = command(room, caster, "cast", spell="enhance-ability", slot_level=3,
                     targets=[caster["id"], other["id"]], parameters={"ability": "str"})
    assert result["definition_id"] == library().alias("cast", "enhance-ability")
    with room_scope(room):
        assert dnd.d20(caster, "str", "check", dc=30)["advantage"]
        assert dnd.d20(other, "str", "check", dc=30)["advantage"]


def test_enhance_ability_upcast_allows_different_attribute_per_target():
    room, caster, enemy = build("wizard", 5)
    inventory.add(room, inventory.items(caster), "phb-f40c9eecac07", 1)
    caster["dnd"].update(prepared=["enhance-ability"], spellcasting="int")
    other = room["combat"]["enemies"][1]
    room["combat"]["positions"][other["id"]] = dict(x=2, y=1)
    result = command(room, caster, "cast", spell="enhance-ability", slot_level=3,
                     targets=[caster["id"], other["id"]], parameters={"abilities": {
                         caster["id"]: "str", other["id"]: "dex"}})
    assert result["definition_id"] == "spell.enhance_ability"
    with room_scope(room):
        assert dnd.d20(caster, "str", "check", dc=30)["advantage"]
        assert not dnd.d20(caster, "dex", "check", dc=30)["advantage"]
        assert dnd.d20(other, "dex", "check", dc=30)["advantage"]
        assert not dnd.d20(other, "str", "check", dc=30)["advantage"]


@pytest.mark.parametrize("failure", ["missing", "extra", "invalid", "empty", "no_choices"])
def test_enhance_per_target_options_are_validated_before_cost(failure):
    room, caster, enemy = build("wizard", 5)
    inventory.add(room, inventory.items(caster), "phb-f40c9eecac07", 1)
    caster["dnd"]["prepared"] = ["enhance-ability"]
    choices = {caster["id"]: "str"}
    if failure == "missing":
        choices = {enemy["id"]: "str"}
    elif failure == "extra":
        choices[enemy["id"]] = "dex"
    elif failure == "invalid":
        choices[caster["id"]] = "con"
    elif failure == "empty":
        choices = {}
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(room, caster, "cast", spell="enhance-ability", slot_level=2,
                targets=[caster["id"]], parameters={} if failure == "no_choices" else {"abilities": choices})
    assert room == before


def test_enhance_per_target_options_survive_restore(tmp_path, monkeypatch):
    import json
    from app.rule_state_validation import restore

    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))
    room, caster, enemy = build("fighter", 13, "eldritch-knight")
    inventory.add(room, inventory.items(caster), "phb-f40c9eecac07", 1)
    caster["dnd"]["prepared"] = ["enhance-ability"]
    command(room, caster, "cast", spell="enhance-ability", slot_level=3,
            targets=[caster["id"], enemy["id"]], parameters={"abilities": {
                caster["id"]: "wis", enemy["id"]: "cha"}})
    restored = json.loads(json.dumps(room))
    restore(restored)
    with room_scope(restored):
        assert dnd.d20(dnd.actor(restored, caster["id"]), "wis", "check")["advantage"]
        assert dnd.d20(dnd.actor(restored, enemy["id"]), "cha", "check")["advantage"]


def test_enhance_protocol_rejects_duplicate_recipient_options():
    from app.rule_protocol import Selection
    from app.rule_contract_v2 import validate_selections

    definition = library().definitions["spell.enhance_ability"]
    selections = [
        Selection.model_validate(dict(id="recipient", value=dict(kind="actor", actor_ids=["target"]))),
        Selection.model_validate(dict(id="slot", value=dict(kind="integer", value=2))),
        Selection.model_validate(dict(id="abilities", value=dict(kind="actor_options", entries=[
            dict(actor_id="target", option="str"), dict(actor_id="target", option="dex")]))),
    ]
    with pytest.raises(ValueError):
        validate_selections(definition, "use", selections)


@pytest.mark.parametrize("failure", ["missing_material", "silenced", "range"])
def test_enhance_material_components_and_touch_range_are_atomic(failure):
    room, caster, enemy = build("wizard", 5)
    caster["dnd"]["prepared"] = ["enhance-ability"]
    if failure != "missing_material":
        inventory.add(room, inventory.items(caster), "phb-f40c9eecac07", 1)
    else:
        inventory.items(caster)[:] = []
    if failure == "silenced":
        caster["conditions"].append("silenced")
    if failure == "range":
        room["combat"]["positions"][enemy["id"]] = dict(x=4, y=1)
    target = enemy if failure == "range" else caster
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(room, caster, "cast", spell="enhance-ability", slot_level=2,
                targets=[target["id"]], parameters={"abilities": {target["id"]: "int"}})
    assert room == before


def test_magic_weapon_adds_scaled_attack_and_damage_bonus_and_expires(monkeypatch):
    room, caster, enemy = build("wizard", 7)
    caster["dnd"].update(prepared=["magic-weapon"], spellcasting="int")
    weapon = caster["dnd"]["weapons"][0]
    command(room, caster, "cast", spell="magic-weapon", slot_level=4,
            parameters={"weapon": weapon})
    room["combat"]["positions"][enemy["id"]] = dict(x=2, y=1)
    monkeypatch.setattr(rules.dice, "roll_dice", lambda count, sides: [min(10, sides)] * count)
    result = command(room, caster, "attack", target_id=enemy["id"], weapon=weapon)
    assert result["attack"]["bonus"] >= caster["dnd"]["proficiency"] + 2
    assert result["damage"]["incoming"] == 8
    dnd.drop_concentration(room, caster)
    assert any(effect.get("definition_id") == "spell.magic_weapon" for effect in caster["dnd"]["effects"])
    room["elapsed_hours"] = room.get("elapsed_hours", 0) + 1
    rule_runtime.expire(room)
    assert not any(effect.get("type") == "rule_constraint" and
                   effect["constraint"].get("restriction") == "weapon_magic_bonus"
                   for effect in caster["dnd"]["effects"])


@pytest.mark.parametrize("rank,expected", [(2, 1), (3, 2), (4, 2), (5, 2), (6, 3), (9, 3)])
def test_magic_weapon_scaling_applies_only_to_selected_weapon(rank, expected):
    from app.rule_constraints import weapon_bonus

    room, caster, enemy = build("wizard", 17)
    caster["dnd"]["prepared"] = ["magic-weapon"]
    first, second = caster["dnd"]["weapons"][:2]
    before = caster["dnd"]["slots"][str(rank)]["remaining"]
    command(room, caster, "cast", spell="magic-weapon", slot_level=rank, parameters={"weapon": first})
    with room_scope(room):
        assert weapon_bonus(caster, first) == expected
        assert weapon_bonus(caster, second) == 0
        assert weapon_bonus(caster, "unarmed") == 0
    assert caster["dnd"]["slots"][str(rank)]["remaining"] == before - 1
    assert room["combat"]["budgets"][caster["id"]]["bonus"] == 0
    assert room["combat"]["budgets"][caster["id"]]["action"] == 1
    assert not caster["dnd"]["concentration"]


def test_magic_weapon_rejects_magical_or_unowned_weapon_atomically(monkeypatch):
    room, caster, enemy = build("wizard", 7)
    caster["dnd"].update(prepared=["magic-weapon"], spellcasting="int")
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(room, caster, "cast", spell="magic-weapon", slot_level=2,
                parameters={"weapon": "not-owned"})
    assert room == before


def test_magic_weapon_supports_detailed_inventory_item_instance(monkeypatch):
    from app import inventory

    room, caster, enemy = build("wizard", 7)
    caster["dnd"].update(prepared=["magic-weapon"], spellcasting="int")
    inventory.ensure_character(room, caster)
    item = next(i for i in inventory.items(caster) if i["definition_id"] == "quarterstaff")
    inventory.equip(room, caster, item["id"], "main_hand")
    command(room, caster, "cast", spell="magic-weapon", slot_level=2,
            parameters={"weapon": item["id"]})
    with room_scope(room):
        from app.rule_constraints import weapon_bonus
        assert weapon_bonus(caster, "quarterstaff") == 1
    room["combat"]["positions"][enemy["id"]] = dict(x=2, y=1)
    monkeypatch.setattr(rules.dice, "roll_dice", lambda count, sides: [min(10, sides)] * count)
    result = command(room, caster, "attack", target_id=enemy["id"], weapon="quarterstaff")
    assert result["attack"]["bonus"] >= caster["dnd"]["proficiency"] + 1
    from app import dnd_catalog as cat
    magical = "magic-test-weapon"
    monkeypatch.setitem(cat.WEAPONS, magical, dict(cat.WEAPONS[caster["dnd"]["weapons"][0]], id=magical, magic_bonus=1))
    caster["dnd"]["weapons"].append(magical)
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(room, caster, "cast", spell="magic-weapon", slot_level=2,
                parameters={"weapon": magical})
    assert room == before


def test_magic_weapon_detailed_binding_stops_after_unequipping_and_survives_restore():
    import json
    from app import inventory
    from app.rule_constraints import weapon_bonus
    from app.rule_state_validation import restore

    room, caster, enemy = build("wizard", 7)
    caster["dnd"].update(prepared=["magic-weapon"], spellcasting="int")
    inventory.ensure_character(room, caster)
    item = next(i for i in inventory.items(caster) if i["definition_id"] == "quarterstaff")
    inventory.equip(room, caster, item["id"], "main_hand")
    command(room, caster, "cast", spell="magic-weapon", slot_level=2,
            parameters={"weapon": item["id"]})
    restored = json.loads(json.dumps(room))
    restore(restored)
    restored_caster = next(c for c in restored["characters"] if c["id"] == caster["id"])
    with room_scope(restored):
        assert weapon_bonus(restored_caster, "quarterstaff") == 1
        restored_caster["dnd"]["equipment_slots"].pop("main_hand")
        assert weapon_bonus(restored_caster, "quarterstaff") == 0


def test_magic_weapon_detailed_duplicate_instances_reject_atomically():
    from app import inventory

    room, caster, enemy = build("fighter", 7, "eldritch-knight")
    caster["dnd"].update(prepared=["magic-weapon"], spellcasting="int")
    caster["dnd"]["rule_selections"] = {"test": dict(entry_id="feat:war-caster", choices={})}
    inventory.ensure_character(room, caster)
    inventory.add(room, inventory.items(caster), "dagger", 2)
    daggers = [i for i in inventory.items(caster) if i["definition_id"] == "dagger"]
    inventory.equip(room, caster, daggers[-1]["id"], "main_hand")
    first = caster["dnd"]["equipment_slots"]["main_hand"]
    remaining = next(i for i in inventory.items(caster) if i["definition_id"] == "dagger" and i["id"] != first)
    inventory.equip(room, caster, remaining["id"], "off_hand")
    before = copy.deepcopy(room)
    with pytest.raises(ValueError, match="同类武器实例不唯一"):
        command(room, caster, "cast", spell="magic-weapon", slot_level=2,
                parameters={"weapon": first})
    assert room == before


def test_magic_weapon_recasting_replaces_same_source_and_persists_through_restore(tmp_path, monkeypatch):
    import json
    from app.rule_state_validation import restore

    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))
    room, caster, enemy = build("fighter", 13, "eldritch-knight")
    caster["dnd"].update(prepared=["magic-weapon"], spellcasting="int")
    first, second = caster["dnd"]["weapons"][:2]
    command(room, caster, "cast", spell="magic-weapon", slot_level=2, parameters={"weapon": first})
    room["combat"]["serial"] += 1
    room["combat"]["budgets"][caster["id"]] = dnd.budget(caster)
    command(room, caster, "cast", spell="magic-weapon", slot_level=3, parameters={"weapon": second})
    states = [effect for effect in caster["dnd"]["effects"] if effect.get("type") == "rule_constraint" and
              effect["constraint"].get("restriction") == "weapon_magic_bonus"]
    assert len(states) == 1 and states[0]["choices"]["weapon"] == second
    restore(json.loads(json.dumps(room)))


def test_enhance_same_spell_different_attribute_uses_latest_then_restores_old():
    from test_wizard_persistent_spells import turn

    room, caster, enemy = build("wizard", 5)
    other = room["combat"]["enemies"][1]
    other["dnd"].update(prepared=["enhance-ability"], spellcasting="int",
                        rule_grants=["spell.enhance_ability"], slots={"2": dict(max=2, remaining=2)})
    caster["dnd"]["prepared"] = ["enhance-ability"]
    for source in (caster, other):
        inventory.add(room, inventory.items(source), "phb-f40c9eecac07", 1)
    room["combat"]["positions"][other["id"]] = dict(x=1, y=1)
    command(room, caster, "cast", spell="enhance-ability", slot_level=2,
            targets=[caster["id"]], parameters={"ability": "str"})
    turn(room, other)
    command(room, other, "cast", spell="enhance-ability", slot_level=2,
            targets=[caster["id"]], parameters={"ability": "dex"})
    with room_scope(room):
        assert not dnd.d20(caster, "str", "check")["advantage"]
        assert dnd.d20(caster, "dex", "check")["advantage"]
    dnd.drop_concentration(room, other)
    with room_scope(room):
        assert dnd.d20(caster, "str", "check")["advantage"]
        assert not dnd.d20(caster, "dex", "check")["advantage"]


def test_enhance_ability_rejects_unknown_attribute_and_excess_targets_atomically():
    room, caster, enemy = build("wizard", 5)
    inventory.add(room, inventory.items(caster), "phb-f40c9eecac07", 1)
    caster["dnd"].update(prepared=["enhance-ability"], spellcasting="int")
    other = room["combat"]["enemies"][1]
    room["combat"]["positions"][other["id"]] = dict(x=2, y=1)
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(room, caster, "cast", spell="enhance-ability", slot_level=2,
                targets=[caster["id"]], parameters={"ability": "con"})
    assert room == before
    with pytest.raises(ValueError):
        command(room, caster, "cast", spell="enhance-ability", slot_level=2,
                targets=[caster["id"], other["id"]], parameters={"ability": "str"})
    assert room == before


@pytest.mark.parametrize("operation", ["expire", "suppressed", "restore"])
def test_enhance_ability_lifetime_and_restore(operation, tmp_path, monkeypatch):
    import json
    from app.rule_state_validation import restore

    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))
    room, caster, enemy = build("wizard", 5)
    inventory.add(room, inventory.items(caster), "phb-f40c9eecac07", 1)
    caster["dnd"]["prepared"] = ["enhance-ability"]
    command(room, caster, "cast", spell="enhance-ability", slot_level=2,
            targets=[caster["id"]], parameters={"ability": "dex"})
    if operation == "expire":
        room["elapsed_hours"] = room.get("elapsed_hours", 0) + 1
        rule_runtime.expire(room)
    elif operation == "suppressed":
        effect = next(effect for effect in caster["dnd"]["effects"]
                      if effect.get("definition_id") == "spell.enhance_ability")
        effect["suppressed"] = True
    else:
        room = json.loads(json.dumps(room))
        restore(room)
        caster = dnd.actor(room, caster["id"])
    with room_scope(room):
        assert dnd.d20(caster, "dex", "check")["advantage"] is (operation == "restore")


def orb_caster(cls="wizard", level=7, subclass=None):
    room, caster, enemy = build(cls, level, subclass)
    inventory.add(room, inventory.items(caster), "diamond-50gp", 1)
    return room, caster, enemy


@pytest.mark.parametrize("damage_type", ["acid", "cold", "fire", "lightning", "poison", "thunder"])
def test_chromatic_orb_supports_each_damage_type_and_slot_scaling(damage_type, monkeypatch):
    room, c, enemy = orb_caster()
    c["dnd"].update(prepared=["chromatic-orb"], spellcasting="int")
    room["combat"]["positions"][enemy["id"]] = dict(x=6, y=1)
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, sides: [sides] * n)
    hp = enemy["hp"]
    result = command(room, c, "cast", spell="chromatic-orb", slot_level=3,
                     targets=[enemy["id"]], parameters={"damage_type": damage_type})
    assert hp - enemy["hp"] == 80
    assert any(row["step"] == "orb_damage_" + damage_type for row in result["trace"])
    assert c["dnd"]["slots"]["3"]["remaining"] == 2


def test_chromatic_orb_critical_doubles_damage_and_resistance_applies(monkeypatch):
    room, c, enemy = orb_caster(level=3)
    c["dnd"].update(prepared=["chromatic-orb"], spellcasting="int")
    enemy["dnd"]["resistances"] = ["fire"]
    room["combat"]["positions"][enemy["id"]] = dict(x=6, y=1)
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, sides: [sides] * n)
    hp = enemy["hp"]
    result = command(room, c, "cast", spell="chromatic-orb", slot_level=1,
                     targets=[enemy["id"]], parameters={"damage_type": "fire"})
    assert result["effects"][-1]["critical"] is True
    assert hp - enemy["hp"] == 24


def test_chromatic_orb_reuses_shared_definition_for_eldritch_knight(monkeypatch):
    room, c, enemy = orb_caster("fighter", 13, "eldritch-knight")
    c["dnd"].update(prepared=["chromatic-orb"], spellcasting="int")
    room["combat"]["positions"][enemy["id"]] = dict(x=6, y=1)
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, sides: [sides] * n)
    result = command(room, c, "cast", spell="chromatic-orb", slot_level=1,
                     targets=[enemy["id"]], parameters={"damage_type": "acid"})
    assert result["definition_id"] == library().alias("cast", "chromatic-orb")


@pytest.mark.parametrize("parameters", [{"damage_type": "psychic"}, {}, {"damage_type": "fire", "extra": 1}])
def test_chromatic_orb_rejects_invalid_parameters_atomically(parameters):
    room, c, enemy = orb_caster(level=3)
    c["dnd"].update(prepared=["chromatic-orb"], spellcasting="int")
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(room, c, "cast", spell="chromatic-orb", slot_level=1,
                targets=[enemy["id"]], parameters=parameters)
    assert room == before


@pytest.mark.parametrize("rank", [1, 2, 3])
@pytest.mark.parametrize("attack", [1, 15, 20])
def test_chromatic_orb_hit_miss_and_critical_scale(rank, attack, monkeypatch):
    room, c, enemy = orb_caster()
    c["dnd"].update(prepared=["chromatic-orb"], spellcasting="int")
    room["combat"]["positions"][enemy["id"]] = dict(x=6, y=1)
    monkeypatch.setattr(rules.dice, "roll_dice", lambda count, sides: [attack if sides == 20 else 4] * count)
    hp = enemy["hp"]
    slots = c["dnd"]["slots"][str(rank)]["remaining"]
    command(room, c, "cast", spell="chromatic-orb", slot_level=rank,
            targets=[enemy["id"]], parameters={"damage_type": "cold"})
    assert hp - enemy["hp"] == (0 if attack == 1 else (rank + 2) * 4 * (2 if attack == 20 else 1))
    assert c["dnd"]["slots"][str(rank)]["remaining"] == slots - 1
    assert room["combat"]["budgets"][c["id"]]["action"] == 0


@pytest.mark.parametrize("damage_type", ["acid", "cold", "fire", "lightning", "poison", "thunder"])
def test_chromatic_orb_selected_damage_immunity(damage_type, monkeypatch):
    room, c, enemy = orb_caster()
    c["dnd"].update(prepared=["chromatic-orb"], spellcasting="int")
    enemy["dnd"]["immunities"] = [damage_type]
    room["combat"]["positions"][enemy["id"]] = dict(x=6, y=1)
    monkeypatch.setattr(rules.dice, "roll_dice", lambda count, sides: [sides] * count)
    hp = enemy["hp"]
    command(room, c, "cast", spell="chromatic-orb", slot_level=1,
            targets=[enemy["id"]], parameters={"damage_type": damage_type})
    assert enemy["hp"] == hp


@pytest.mark.parametrize("invalid", ["missing", "multiple"])
def test_chromatic_orb_invalid_targets_roll_back(invalid):
    room, c, enemy = orb_caster()
    c["dnd"].update(prepared=["chromatic-orb"], spellcasting="int")
    targets = [enemy["id"]]
    if invalid == "missing":
        targets = ["unknown-target"]
    else:
        targets.append(room["combat"]["enemies"][1]["id"])
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(room, c, "cast", spell="chromatic-orb", slot_level=1,
                targets=targets, parameters={"damage_type": "fire"})
    assert room == before


@pytest.mark.parametrize("failure", ["missing", "cheap", "wrong_material", "silenced"])
def test_chromatic_orb_material_and_verbal_requirements_are_atomic(failure):
    room, caster, enemy = orb_caster()
    caster["dnd"].update(prepared=["chromatic-orb"], spellcasting="int")
    if failure == "silenced":
        caster["conditions"].append("silenced")
    else:
        inventory.items(caster)[:] = [item for item in inventory.items(caster)
                                    if item["definition_id"] != "diamond-50gp"]
        if failure != "missing":
            definition = dict(inventory.definition(room, "diamond-50gp"))
            definition.update(id="invalid-orb-material")
            if failure == "cheap":
                definition["base_price_cp"] = 4999
            else:
                definition["tags"] = ["material.diamond_dust"]
            room.setdefault("custom_items", {})[definition["id"]] = definition
            inventory.add(room, inventory.items(caster), definition["id"], 1)
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(room, caster, "cast", spell="chromatic-orb", slot_level=1,
                targets=[enemy["id"]], parameters={"damage_type": "fire"})
    assert room == before


def test_chromatic_orb_reuses_diamond_without_consumption(monkeypatch):
    room, caster, enemy = orb_caster()
    caster["dnd"].update(prepared=["chromatic-orb"], spellcasting="int")
    room["combat"]["positions"][enemy["id"]] = dict(x=6, y=1)
    monkeypatch.setattr(rules.dice, "roll_dice", lambda count, sides: [1] * count)
    before = copy.deepcopy(inventory.items(caster))
    for _ in range(2):
        room["combat"]["serial"] += 1
        room["combat"]["budgets"][caster["id"]] = dnd.budget(caster)
        command(room, caster, "cast", spell="chromatic-orb", slot_level=1,
                targets=[enemy["id"]], parameters={"damage_type": "acid"})
        assert inventory.items(caster) == before


@pytest.mark.parametrize("rank,rays", [(2, 3), (4, 5)])
def test_scorching_ray_independent_critical_attacks_spend_one_slot(rank, rays, monkeypatch):
    room, c, enemy = build("wizard", 9)
    c["dnd"]["prepared"] = ["scorching-ray"]
    room["combat"]["positions"][enemy["id"]] = dict(x=6, y=1)
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, sides: [sides] * n)
    hp, slots = enemy["hp"], c["dnd"]["slots"][str(rank)]["remaining"]
    result = command(room, c, "cast", spell="scorching-ray", slot_level=rank, targets=[enemy["id"]])
    attacks = [e for e in result["effects"] if "attack" in e]
    assert len(attacks) == rays
    assert len({e["attack_id"] for e in attacks}) == rays
    assert all(e["hit"] and e["critical"] and e["damage"]["applied"] == 24 for e in attacks)
    assert hp - enemy["hp"] == rays * 24
    assert c["dnd"]["slots"][str(rank)]["remaining"] == slots - 1
    assert room["combat"]["budgets"][c["id"]]["action"] == 0


def test_scorching_ray_split_targets_and_missed_rays(monkeypatch):
    room, c, enemy = build("wizard", 5)
    other = room["combat"]["enemies"][1]
    c["dnd"]["prepared"] = ["scorching-ray"]
    for i, target in enumerate([enemy, other]):
        room["combat"]["positions"][target["id"]] = dict(x=6, y=1+i)
    values = iter([20, 1, 20])
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, sides: [next(values) if sides == 20 else sides] * n)
    hp = [enemy["hp"], other["hp"]]
    result = command(room, c, "cast", spell="scorching-ray", slot_level=2,
                     targets=[enemy["id"], other["id"]], parameters={"rays": [
                         dict(actor_id=enemy["id"], amount=2), dict(actor_id=other["id"], amount=1)]})
    assert [hp[0] - enemy["hp"], hp[1] - other["hp"]] == [24, 24]
    assert len([e for e in result["effects"] if e.get("hit") is True]) == 2
    assert len([e for e in result["effects"] if e.get("hit") is False]) == 1


@pytest.mark.parametrize("amounts", [None, [1, 1], [2, 2], [0, 3]])
def test_scorching_ray_invalid_allocation_rolls_back(amounts):
    room, c, enemy = build("wizard", 5)
    other = room["combat"]["enemies"][1]
    c["dnd"]["prepared"] = ["scorching-ray"]
    parameters = {} if amounts is None else {"rays": [
        dict(actor_id=target["id"], amount=amount) for target, amount in zip([enemy, other], amounts)]}
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(room, c, "cast", spell="scorching-ray", slot_level=2,
                targets=[enemy["id"], other["id"]], parameters=parameters)
    assert room == before


def test_improved_war_magic_casts_all_rays_for_two_attacks(monkeypatch):
    room, c, enemy = build("fighter", 18, "eldritch-knight")
    c["dnd"].update(prepared=["scorching-ray"], spellcasting="int", slots={"2": dict(max=2, remaining=2)})
    room["combat"]["positions"][enemy["id"]] = dict(x=6, y=1)
    dnd.refresh(c)
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, sides: [sides] * n)
    hp = enemy["hp"]
    command(room, c, "feature", feature="improved_war_magic", targets=[enemy["id"]],
            parameters=dict(spell="scorching-ray", slot=2))
    assert hp - enemy["hp"] == 72
    assert room["combat"]["budgets"][c["id"]]["attacks"] == 1
    assert c["dnd"]["slots"]["2"]["remaining"] == 1


def test_scorching_ray_preview_and_war_magic_expose_trusted_allocation_counts():
    room, c, enemy = build("fighter", 18, "eldritch-knight")
    c["dnd"]["prepared"] = ["scorching-ray"]
    from app.battle_preview import preview as target_preview
    preview = target_preview(room, c["id"], tactical.turn_id(room), "cast", spell="scorching-ray", slot_level=2)
    assert preview["allocation_counts"] == {"rays": 3}
    assert available_spells(room, c, 2)["scorching-ray"]["allocation_by_slot"] == {"2": {"rays": 3}}
