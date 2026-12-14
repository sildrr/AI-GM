"""Shared fourth-level defenses: components, hit callbacks, and actual illumination."""

import copy
import json
import pytest
from app import dnd2024 as dnd, inventory, rules, rule_runtime as runtime, tactical
from app import rule_ongoing, rule_world, battlefield as grid
from app.rule_context import room_scope
from app.rule_effects import end
from app.rule_light import illumination
from app.rule_state_validation import restore
from test_wizard_persistent_spells import setup, turn, dice
from test_battle_improvements import command
from test_reaction_spells import answer
from test_wizard_blur import sense


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def prepare(spell="fire-shield", cls="wizard", level=7, subclass=None):
    room, c, enemy = setup(spell, cls, level, subclass)
    c["dnd"]["spellcasting"] = "int"
    dnd.refresh(c)
    inventory.add(room, inventory.items(c), "phb-f40c9eecac07", 1)
    if spell == "stoneskin":
        inventory.add(room, inventory.items(c), "diamond-dust-100gp", 1)
    enemy["dnd"]["enemy_range"] = [5, 5]
    enemy["dnd"]["enemy_attack_bonus"] = 100
    return room, c, enemy


def cast(room, c, spell="fire-shield", mode="warm", rank=4, target=None):
    return command(room, c, "cast", spell=spell, slot_level=rank,
                   parameters={"shield": mode} if spell == "fire-shield" else {},
                   targets=[target or c["id"]])


def attack(room, c, enemy):
    turn(room, enemy)
    return command(room, enemy, "attack", target_id=c["id"], weapon=enemy["dnd"]["weapons"][0])


def flames(c):
    return next(e for e in c["dnd"]["effects"] if e.get("spec_id") == "spell.fire_shield.flames")


def dust(c):
    return sum(i["quantity"] for i in inventory.items(c) if i["definition_id"] == "diamond-dust-100gp")


@pytest.mark.parametrize("spell", ["fire-shield", "stoneskin"])
@pytest.mark.parametrize("cls,level,subclass", [("wizard",7,None),("fighter",19,"eldritch-knight")])
def test_shared_spell_pays_action_slot_and_correct_concentration(spell, cls, level, subclass):
    room,c,enemy = prepare(spell,cls,level,subclass)
    before = c["dnd"]["slots"]["4"]["remaining"]
    result = cast(room,c,spell)
    assert result["definition_id"] == "spell." + spell.replace("-", "_")
    assert c["dnd"]["slots"]["4"]["remaining"] == before-1
    assert room["combat"]["budgets"][c["id"]]["action"] == 0
    assert bool(c["dnd"].get("concentration")) is (spell == "stoneskin")
    if spell == "stoneskin": assert dust(c) == 0


@pytest.mark.parametrize("mode,resist,retaliate", [("warm","cold","fire"),("chill","fire","cold")])
def test_each_melee_hit_retaliates_without_reaction_and_resists_only_selected_type(mode,resist,retaliate,monkeypatch):
    room,c,enemy = prepare()
    dice(monkeypatch)
    cast(room,c,mode=mode)
    with room_scope(room):
        assert dnd.resisted_damage(c,19,resist,spell=True) == 9
        assert dnd.resisted_damage(c,19,retaliate,spell=True) == 19
    reaction = room["combat"]["budgets"][c["id"]]["reaction"]
    for _ in range(2):
        hp = enemy["hp"]
        result = attack(room,c,enemy)
        assert result["hit"] and hp-enemy["hp"] == 16
        assert any(row["step"] == mode+"_damage" for row in result["attack"]["retaliations"][0]["trace"])
    assert room["combat"]["budgets"][c["id"]]["reaction"] == reaction


@pytest.mark.parametrize("kind,expected", [("immunities",0),("resistances",8),("vulnerabilities",32)])
def test_retaliation_observes_attacker_damage_traits(kind,expected,monkeypatch):
    room,c,enemy = prepare()
    dice(monkeypatch)
    cast(room,c)
    enemy["dnd"][kind] = ["fire"]
    hp = enemy["hp"]
    attack(room,c,enemy)
    assert hp-enemy["hp"] == expected


@pytest.mark.parametrize("case", ["miss", "ranged_adjacent", "reach_ten"])
def test_nonqualifying_attack_never_rolls_retaliation(case,monkeypatch):
    room,c,enemy = prepare()
    cast(room,c)
    if case == "ranged_adjacent": enemy["dnd"]["enemy_range"] = [80,320]
    if case == "reach_ten":
        enemy["dnd"].update(npc=False, class_id="fighter", weapons=["glaive"])
        enemy["dnd"]["abilities"]["str"]=30
        dnd.refresh(enemy)
        room["combat"]["positions"][enemy["id"]] = dict(x=3,y=1)
    calls=[]
    def roll(n,s):
        calls.append((n,s))
        return [1 if s==20 and case=="miss" else min(10,s)]*n
    monkeypatch.setattr(rules.dice,"roll_dice",roll)
    hp=enemy["hp"]
    result=attack(room,c,enemy)
    if case=="reach_ten": assert result["hit"]
    assert enemy["hp"] == hp
    assert (2,8) not in calls


def test_melee_spell_attack_triggers_but_ranged_spell_at_five_feet_does_not(monkeypatch):
    room,c,enemy = prepare()
    dice(monkeypatch,20)
    cast(room,c)
    for spell in ["chill-touch", "fire-bolt"]:
        enemy["dnd"].update(prepared=[spell], spellcasting="int", rule_grants=["spell."+spell.replace("-","_")])
        turn(room,enemy)
        hp=enemy["hp"]
        command(room,enemy,"cast",spell=spell,targets=[c["id"]])
        assert hp-enemy["hp"] == (16 if spell=="chill-touch" else 0)


@pytest.mark.parametrize("choice", ["accept","decline"])
def test_shield_replay_applies_retaliation_once_only_if_final_hit(choice,monkeypatch):
    room,c,enemy = prepare()
    cast(room,c)
    c["dnd"]["prepared"].append("shield")
    enemy["dnd"]["enemy_attack_bonus"] = c["ac"]-9
    calls=[]
    def roll(n,s):
        calls.append((n,s))
        return [10 if s==20 else s]*n
    monkeypatch.setattr(rules.dice,"roll_dice",roll)
    hp=enemy["hp"]
    result=attack(room,c,enemy)
    assert result["waiting_for_rule_decision"] and enemy["hp"]==hp
    result=answer(room,choice)
    assert result["hit"] is (choice=="decline")
    assert hp-enemy["hp"] == (16 if choice=="decline" else 0)
    assert sum(s==20 for _,s in calls)==1
    assert sum((n,s)==(2,8) for n,s in calls)==(choice=="decline")


def test_mirror_image_intercepts_before_flames(monkeypatch):
    room,c,enemy=prepare()
    cast(room,c)
    turn(room,c)
    c["dnd"]["prepared"].append("mirror-image")
    command(room,c,"cast",spell="mirror-image",slot_level=2)
    dice(monkeypatch)
    hp=enemy["hp"]
    result=attack(room,c,enemy)
    assert not result["hit"] and enemy["hp"]==hp


def test_nonconcentration_preserves_existing_spell_and_critical_does_not_double_flare(monkeypatch):
    room,c,enemy=prepare("stoneskin",level=9)
    cast(room,c,"stoneskin")
    old=copy.deepcopy(c["dnd"]["concentration"])
    c["dnd"]["prepared"].append("fire-shield")
    turn(room,c)
    cast(room,c)
    assert c["dnd"]["concentration"]==old
    dice(monkeypatch,20)
    hp=enemy["hp"]
    result=attack(room,c,enemy)
    assert result["critical"] and hp-enemy["hp"]==16


@pytest.mark.parametrize("operation", ["suppress","end","expire"])
def test_one_effect_lifecycle_removes_light_resistance_and_retaliation(operation,monkeypatch):
    room,c,enemy=prepare()
    cast(room,c)
    room["combat"]["map"]["illumination"]="darkness"
    state=flames(c)
    if operation=="suppress": state["suppressed"]=True
    elif operation=="end": end(room,state["id"])
    else:
        room["combat"]["active"]=False
        room["elapsed_hours"]=room.get("elapsed_hours",0)+600/3600
        runtime.expire(room)
    with room_scope(room): assert dnd.resisted_damage(c,10,"cold")==10
    assert illumination(room,room["combat"]["positions"][c["id"]])=="darkness"
    if operation!="expire":
        dice(monkeypatch)
        hp=enemy["hp"]
        attack(room,c,enemy)
        assert enemy["hp"]==hp


def test_recast_changes_mode_as_one_instance_and_json_restore_keeps_original_choices(monkeypatch):
    room,c,enemy=prepare(level=9)
    cast(room,c)
    turn(room,c)
    cast(room,c,mode="chill",rank=5)
    assert len([s for _,s in rule_ongoing.states(room)])==1
    restored=json.loads(json.dumps(room));restore(restored)
    other=dnd.actor(restored,c["id"])
    with room_scope(restored):
        assert dnd.resisted_damage(other,10,"fire")==5
        assert dnd.resisted_damage(other,10,"cold")==10
    dice(monkeypatch)
    enemy=dnd.actor(restored,enemy["id"])
    hp=enemy["hp"]
    attack(restored,other,enemy)
    assert hp-enemy["hp"]==16


@pytest.mark.parametrize("forged", ["choice","spec","digest"])
def test_restore_rejects_forged_effect(forged):
    room,c,enemy=prepare()
    cast(room,c)
    state=flames(c)
    if forged=="choice": state["choices"]["shield"]="invented"
    elif forged=="spec": state["spec_id"]="spell.mirror_image.decoys"
    else: state["library_digest"]="f"*64
    with pytest.raises(ValueError): restore(json.loads(json.dumps(room)))


def test_light_radii_follows_owner_and_changes_actual_visibility():
    room,c,enemy=prepare()
    room["combat"]["map"]["illumination"]="darkness"
    room["combat"]["positions"][enemy["id"]]=dict(x=7,y=1)
    assert not tactical.can_see(room,enemy["id"],c["id"])
    cast(room,c)
    for x,expected in [(1,"bright"),(3,"bright"),(4,"dim"),(5,"dim"),(6,"darkness")]:
        assert illumination(room,dict(x=x,y=1))==expected
    assert tactical.can_see(room,enemy["id"],c["id"])
    room["combat"]["positions"][c["id"]]=dict(x=15,y=1)
    assert illumination(room,dict(x=1,y=1))=="darkness"
    assert illumination(room,dict(x=15,y=1))=="bright"
    assert not tactical.can_see(room,c["id"],enemy["id"])
    sense(room,c,"darkvision",60)
    assert tactical.can_see(room,c["id"],enemy["id"])
    assert rule_world.sees_point(room,c,dict(x=7,y=1),0)
    c["conditions"].append("blinded")
    assert not rule_world.sees_point(room,c,dict(x=7,y=1),0)


def test_light_respects_height_and_default_ambient_bright():
    room,c,enemy=prepare()
    cast(room,c)
    p=room["combat"]["positions"][c["id"]]
    assert illumination(room,dict(x=23,y=11))=="bright"
    room["combat"]["map"]["illumination"]="darkness"
    assert illumination(room,p,10)=="bright"
    assert illumination(room,p,20)=="dim"
    assert illumination(room,p,21)=="darkness"


@pytest.mark.parametrize("kind", ["bludgeoning","piercing","slashing"])
def test_stoneskin_all_physical_including_magic_and_does_not_stack(kind):
    room,c,enemy=prepare("stoneskin")
    cast(room,c,"stoneskin")
    with room_scope(room):
        assert dnd.resisted_damage(c,19,kind)==9
        assert dnd.resisted_damage(c,19,kind,spell=True)==9
        c["dnd"]["resistances"].append(kind)
        assert dnd.resisted_damage(c,19,kind)==9
        assert dnd.resisted_damage(c,19,"force",spell=True)==19


@pytest.mark.parametrize("failure", ["no_dust","too_cheap","pouch_only","too_far"])
def test_stoneskin_failed_components_and_touch_are_atomic(failure):
    room,c,enemy=prepare("stoneskin")
    if failure in {"no_dust","pouch_only"}:
        inventory.items(c)[:]=[i for i in inventory.items(c) if i["definition_id"]!="diamond-dust-100gp"]
    if failure=="too_cheap":
        from app.item_catalog import DEFINITIONS
        cheap=copy.deepcopy(DEFINITIONS["diamond-dust-100gp"])
        cheap.update(id="cheap-dust",base_price_cp=9999)
        room.setdefault("custom_items",{})["cheap-dust"]=cheap
        inventory.items(c)[:]=[i for i in inventory.items(c) if i["definition_id"]!="diamond-dust-100gp"]
        inventory.add(room,inventory.items(c),"cheap-dust",2)
    if failure=="too_far": room["combat"]["positions"][enemy["id"]]=dict(x=10,y=1)
    before=copy.deepcopy(room)
    with pytest.raises(ValueError): cast(room,c,"stoneskin",target=enemy["id"] if failure=="too_far" else None)
    assert room==before


def test_stoneskin_recast_consumes_one_dust_per_cast_not_the_entire_inventory():
    room,c,enemy=prepare("stoneskin",level=9)
    inventory.add(room,inventory.items(c),"diamond-dust-100gp",2)
    cast(room,c,"stoneskin")
    assert dust(c)==2
    turn(room,c)
    cast(room,c,"stoneskin",rank=5)
    assert dust(c)==1
    with room_scope(room): assert dnd.resisted_damage(c,19,"slashing")==9
    dnd.drop_concentration(room,c)
    assert dnd.resisted_damage(c,19,"slashing")==19


@pytest.mark.parametrize("choice", ["accept","decline"])
def test_stoneskin_willing_target_decision_precedes_consumption(choice):
    room,c,enemy=prepare("stoneskin")
    before=c["dnd"]["slots"]["4"]["remaining"]
    result=cast(room,c,"stoneskin",target=enemy["id"])
    assert result["waiting_for_rule_decision"] and dust(c)==1
    result=answer(room,choice)
    assert dust(c)==(0 if choice=="accept" else 1)
    assert c["dnd"]["slots"]["4"]["remaining"]==before-(choice=="accept")
    with room_scope(room): assert dnd.resisted_damage(enemy,10,"piercing")== (5 if choice=="accept" else 10)


def test_stoneskin_hour_expiry_and_restore():
    room,c,enemy=prepare("stoneskin")
    cast(room,c,"stoneskin")
    room=json.loads(json.dumps(room));restore(room)
    c=dnd.actor(room,c["id"])
    room["combat"]["active"]=False
    room["elapsed_hours"]=room.get("elapsed_hours",0)+3599/3600
    runtime.expire(room)
    assert dnd.resisted_damage(c,10,"slashing")==5
    room["elapsed_hours"]+=1/3600
    runtime.expire(room)
    assert dnd.resisted_damage(c,10,"slashing")==10
    assert not c["dnd"].get("concentration")


@pytest.mark.parametrize("spell", ["fire-shield","stoneskin"])
def test_improved_war_magic_excludes_fourth_level_spells_atomically(spell):
    room,c,enemy=prepare(spell,"fighter",19,"eldritch-knight")
    before=copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(room,c,"feature",feature="improved_war_magic",targets=[c["id"]],parameters=dict(spell=spell,slot=4,shield="warm"))
    assert room==before


def test_light_blocked_by_wall_and_respects_dim_ambient():
    room,c,enemy=prepare()
    cast(room,c)
    terrain=copy.deepcopy(room["combat"]["map"])
    terrain["illumination"]="darkness"
    terrain["obstacles"].append(dict(id="screen",kind="wall",**{
        "from":dict(x=12,y=0),"to":dict(x=12,y=20)}))
    room["combat"]["map"]=grid.validate(terrain)
    assert illumination(room,dict(x=3,y=1))=="darkness"
    room["combat"]["map"]["illumination"]="dim"
    assert illumination(room,dict(x=3,y=1))=="dim"
    assert illumination(room,dict(x=1,y=1))=="bright"


@pytest.mark.parametrize("kind", ["darkvision","truesight","blindsight"])
def test_dark_visual_stimulus_requires_in_range_functioning_visual_sense(kind):
    room,c,enemy=prepare()
    room["combat"]["map"]["illumination"]="darkness"
    p=dict(x=5,y=1)
    effect=sense(room,c,kind,10)
    assert not rule_world.sees_point(room,c,p,0)
    effect["spec"]["senses"][0]["range_ft"]["value"]=60
    assert rule_world.sees_point(room,c,p,0) is (kind!="blindsight")
    effect["suppressed"]=True
    assert not rule_world.sees_point(room,c,p,0)
    effect.pop("suppressed")
    from test_wizard_blur import fog
    fog(room,p)
    assert not rule_world.sees_point(room,c,p,0)


@pytest.mark.parametrize("invalid", [[],{},None,"magical_darkness",1])
def test_map_rejects_invalid_ambient_illumination(invalid):
    room,c,enemy=prepare()
    terrain=copy.deepcopy(room["combat"]["map"])
    terrain["illumination"]=invalid
    with pytest.raises(ValueError): grid.validate(terrain)


def test_stoneskin_halves_before_concentration_dc(monkeypatch):
    room,c,enemy=prepare("stoneskin")
    cast(room,c,"stoneskin")
    dice(monkeypatch)
    result=dnd.damage(room,c,50,"slashing",spell=True)
    assert result["applied"]==25
    assert result["concentration"]["dc"]==12


def test_fire_resistance_does_not_survive_clock_expiry_even_before_cleanup():
    room,c,enemy=prepare()
    cast(room,c)
    room["elapsed_hours"]=room.get("elapsed_hours",0)+600/3600
    result=dnd.damage(room,c,10,"cold")
    assert result["applied"]==10


def test_caster_death_from_retaliation_does_not_cancel_landed_attack(monkeypatch):
    room,c,enemy=prepare()
    cast(room,c)
    dice(monkeypatch)
    enemy["hp"]=1
    hp=c["hp"]
    result=attack(room,c,enemy)
    assert enemy["hp"]==0 and result["hit"] and c["hp"]<hp


def test_no_material_fire_shield_rejection_is_atomic():
    room,c,enemy=prepare()
    inventory.items(c)[:]=[i for i in inventory.items(c) if i["definition_id"]!="phb-f40c9eecac07"]
    before=copy.deepcopy(room)
    with pytest.raises(ValueError): cast(room,c)
    assert room==before


def test_stoneskin_counterspell_consumes_attempt_material_but_refunds_slot(monkeypatch):
    room,c,enemy=prepare("stoneskin")
    enemy["dnd"].update(prepared=["counterspell"],spellcasting="int",spell_dc=15,rule_grants=["spell.counterspell"],slots=dnd.slots("wizard",5))
    dice(monkeypatch,1)
    before=c["dnd"]["slots"]["4"]["remaining"]
    result=cast(room,c,"stoneskin")
    assert result["waiting_for_rule_decision"] and dust(c)==1
    result=answer(room)
    assert result["interrupted"] and dust(c)==0
    assert c["dnd"]["slots"]["4"]["remaining"]==before
    assert not c["dnd"].get("concentration")
    assert dnd.resisted_damage(c,10,"slashing")==10


def test_missing_material_rejects_before_counterspell_window():
    room,c,enemy=prepare("stoneskin")
    enemy["dnd"].update(prepared=["counterspell"],spellcasting="int",rule_grants=["spell.counterspell"],slots=dnd.slots("wizard",5))
    inventory.items(c)[:]=[i for i in inventory.items(c) if i["definition_id"]!="diamond-dust-100gp"]
    before=copy.deepcopy(room)
    with pytest.raises(ValueError,match="材料"):
        cast(room,c,"stoneskin")
    assert room==before


def test_pinned_fire_shield_keeps_original_retaliation_after_template_changes(monkeypatch):
    from app.rule_library import library,Library
    room,c,enemy=prepare()
    cast(room,c)
    changed=copy.deepcopy(library().snapshot())
    spec=next(m for m in changed["pack"]["mechanics"] if m["id"]=="spell.fire_shield.flames")
    spec["melee_hit_range_ft"]=1
    spec["resistances"]=[]
    replacement=Library.from_snapshot(changed)
    monkeypatch.setattr(runtime,"library",lambda:replacement)
    with room_scope(room): assert dnd.resisted_damage(c,10,"cold")==5
    dice(monkeypatch)
    hp=enemy["hp"]
    attack(room,c,enemy)
    assert hp-enemy["hp"]==16


@pytest.mark.parametrize("spell", ["fire-shield","stoneskin"])
def test_mapless_defenses_cast_and_expire_outside_combat(spell):
    room,c,enemy=prepare(spell)
    room["combat"].pop("map")
    room["combat"]["active"]=False
    cast(room,c,spell)
    kind="cold" if spell=="fire-shield" else "slashing"
    assert dnd.resisted_damage(c,10,kind)==5
    room["elapsed_hours"]=room.get("elapsed_hours",0)+(600 if spell=="fire-shield" else 3600)/3600
    runtime.expire(room)
    assert dnd.resisted_damage(c,10,kind)==10


def test_ongoing_light_and_hit_callback_require_valid_contract():
    from app.rule_mechanics import LightEmission,OngoingEffect
    from app.rule_library import library
    for values in [dict(bright_ft=0,dim_ft=0),dict(bright_ft=-1,dim_ft=10),dict(bright_ft=float("inf"),dim_ft=0)]:
        with pytest.raises(ValueError): LightEmission.model_validate(values)
    spec=library().mechanics["spell.fire_shield.flames"].model_dump(mode="json")
    spec["melee_hit_range_ft"]=None
    with pytest.raises(ValueError): OngoingEffect.model_validate(spec)
    spec["melee_hit_range_ft"]=5
    spec["callbacks"]=[]
    with pytest.raises(ValueError): OngoingEffect.model_validate(spec)


def hand_items(room,c,first,second="dagger"):
    other=inventory.add(room,inventory.items(c),second,1)[0]
    c["dnd"].setdefault("equipment_slots",{}).update(main_hand=first,off_hand=other)


def focus(room,c):
    room.setdefault("custom_items",{})["test-focus"]=dict(inventory.definition(room,"dagger"),id="test-focus",tags=["focus"])
    return inventory.add(room,inventory.items(c),"test-focus",1)[0]


def test_full_hands_with_focus_cannot_supply_consumed_priced_dust_from_backpack():
    room,c,enemy=prepare("stoneskin")
    hand_items(room,c,focus(room,c))
    before=copy.deepcopy(room)
    with pytest.raises(ValueError,match="材料"):
        cast(room,c,"stoneskin")
    assert room==before and dust(c)==1


def test_holding_real_dust_supplies_material_and_somatic_hand_and_clears_consumed_slot():
    room,c,enemy=prepare("stoneskin")
    material=next(i["id"] for i in inventory.items(c) if i["definition_id"]=="diamond-dust-100gp")
    c["dnd"].setdefault("equipment_slots",{})
    inventory.equip(room,c,material,"main_hand")
    other=inventory.add(room,inventory.items(c),"dagger",1)[0]
    inventory.equip(room,c,other,"off_hand")
    cast(room,c,"stoneskin")
    assert dust(c)==0
    assert "main_hand" not in c["dnd"]["equipment_slots"]
    assert c["dnd"]["equipment_slots"]["off_hand"]==other


def test_fire_shield_allows_focus_with_occupied_hands_for_free_material():
    room,c,enemy=prepare()
    hand_items(room,c,focus(room,c))
    cast(room,c)
    assert flames(c)


def test_holding_actual_free_material_supplies_somatic_hand_without_focus():
    room,c,enemy=prepare()
    room.setdefault("custom_items",{})["firefly"]=dict(inventory.definition(room,"diamond-dust-100gp"),id="firefly",base_price_cp=0,tags=["material.fire_shield"])
    material=inventory.add(room,inventory.items(c),"firefly",1)[0]
    hand_items(room,c,material)
    cast(room,c)
    assert flames(c) and inventory.find(c,material)["quantity"]==1
