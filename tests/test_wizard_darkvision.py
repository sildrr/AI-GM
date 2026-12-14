"""2024 Darkvision grants an independent, recipient-owned 150-foot sense."""

import copy
import json
import pytest
from app import dnd2024 as dnd, inventory, tactical, battlefield as grid, rule_runtime as runtime, rule_world
from app.rule_effects import end
from app.rule_state_validation import restore as restore_actors
from test_wizard_persistent_spells import setup, turn
from test_battle_improvements import command
from test_reaction_spells import answer
from test_wizard_blur import fog


@pytest.fixture(autouse=True)
def snapshots(tmp_path,monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA",str(tmp_path))


def prepare(cls="wizard",level=7,subclass=None):
    room,c,enemy=setup("darkvision",cls,level,subclass)
    room["combat"]["map"]=grid.validate(dict(width=32,height=12,obstacles=[],illumination="darkness",
        regions=[dict(id="ground",name="平地",runs=[[y,0,32] for y in range(12)],elevation_ft=0)]))
    inventory.add(room,inventory.items(c),"phb-f40c9eecac07",1)
    c["dnd"]["spellcasting"]="int"
    dnd.refresh(c)
    return room,c,enemy


def cast(room,c,target=None,rank=2):
    return command(room,c,"cast",spell="darkvision",slot_level=rank,targets=[target or c["id"]])


def sight(room,c):
    return [s for s in room.get("rule_runtime",{}).get("perceptions",[])
            if s.get("definition_id")=="spell.darkvision" and s["target"]==c["id"]]


def restore(room):
    rule_world.restore_state(room,copy.deepcopy(room))
    restore_actors(room)


@pytest.mark.parametrize("cls,level,subclass",[("wizard",7,None),("druid",7,None),("ranger",7,None),("sorcerer",7,None),("fighter",19,"eldritch-knight")])
def test_shared_darkvision_casts_with_action_slot_material_and_no_concentration(cls,level,subclass):
    room,c,enemy=prepare(cls,level,subclass)
    assert not tactical.can_see(room,c["id"],enemy["id"])
    before=c["dnd"]["slots"]["2"]["remaining"]
    result=cast(room,c)
    assert result["definition_id"]=="spell.darkvision" and tactical.can_see(room,c["id"],enemy["id"])
    assert not c["dnd"].get("concentration")
    assert c["dnd"]["slots"]["2"]["remaining"]==before-1
    assert room["combat"]["budgets"][c["id"]]["action"]==0
    assert inventory.items(c)[-1]["definition_id"]=="phb-f40c9eecac07"
    assert len(sight(room,c))==1 and not sight(room,enemy)


@pytest.mark.parametrize("rank",[2,3,4])
def test_actual_150_foot_boundary_and_no_upcast_range_increase(rank):
    room,c,enemy=prepare()
    cast(room,c,rank=rank)
    room["combat"]["positions"][enemy["id"]]=dict(x=31,y=1)
    assert tactical.distance(room,c["id"],enemy["id"])==150
    assert tactical.can_see(room,c["id"],enemy["id"])
    room["combat"]["positions"][c["id"]]=dict(x=0,y=1)
    assert tactical.distance(room,c["id"],enemy["id"])==155
    assert not tactical.can_see(room,c["id"],enemy["id"])


@pytest.mark.parametrize("choice",["accept","decline"])
def test_willing_touch_recipient_gets_sense_without_granting_it_to_caster(choice):
    room,c,enemy=prepare()
    result=cast(room,c,enemy["id"])
    assert result["waiting_for_rule_decision"] and not sight(room,enemy)
    answer(room,choice)
    assert bool(sight(room,enemy)) is (choice=="accept")
    assert tactical.can_see(room,enemy["id"],c["id"]) is (choice=="accept")
    assert not tactical.can_see(room,c["id"],enemy["id"])


@pytest.mark.parametrize("case",["range","material","somatic"])
def test_illegal_touch_or_components_reject_atomically(case):
    room,c,enemy=prepare()
    if case=="range": room["combat"]["positions"][enemy["id"]]=dict(x=4,y=1)
    if case=="material": inventory.items(c)[:]=[i for i in inventory.items(c) if i["definition_id"]!="phb-f40c9eecac07"]
    if case=="somatic":
        first=inventory.add(room,inventory.items(c),"dagger",1)[0]
        second=inventory.add(room,inventory.items(c),"longsword",1)[0]
        c["dnd"].setdefault("equipment_slots",{}).update(main_hand=first,off_hand=second)
    before=copy.deepcopy(room)
    with pytest.raises(ValueError): cast(room,c,enemy["id"] if case=="range" else None)
    assert room==before


def test_preserves_existing_concentration_and_longer_native_sense():
    room,c,enemy=prepare()
    c["dnd"]["prepared"].append("blur")
    command(room,c,"cast",spell="blur",slot_level=2)
    original=copy.deepcopy(c["dnd"]["concentration"])
    turn(room,c)
    cast(room,c)
    assert c["dnd"]["concentration"]==original
    dnd.drop_concentration(room,c)
    assert sight(room,c)
    c["dnd"]["senses"]={"darkvision":200}
    room["combat"]["positions"][c["id"]]=dict(x=0,y=1)
    room["combat"]["positions"][enemy["id"]]=dict(x=31,y=1)
    assert tactical.can_see(room,c["id"],enemy["id"])
    end(room,sight(room,c)[0]["id"])
    assert tactical.can_see(room,c["id"],enemy["id"]) and c["dnd"]["senses"]["darkvision"]==200


@pytest.mark.parametrize("blocker",["blinded","fog","invisibility","wall"])
def test_darkvision_does_not_bypass_other_visual_limits(blocker):
    room,c,enemy=prepare()
    cast(room,c)
    if blocker=="blinded": c["conditions"].append("blinded")
    elif blocker=="invisibility": enemy["conditions"].append("invisible")
    elif blocker=="fog": fog(room,room["combat"]["positions"][enemy["id"]])
    else:
        terrain=copy.deepcopy(room["combat"]["map"])
        terrain["obstacles"].append(dict(id="wall",kind="wall",**{"from":dict(x=12,y=0),"to":dict(x=12,y=20)}))
        room["combat"]["map"]=grid.validate(terrain)
    assert not tactical.can_see(room,c["id"],enemy["id"])


def test_suppression_end_and_eight_hour_expiry_preserve_native_senses():
    room,c,enemy=prepare()
    cast(room,c)
    effect=sight(room,c)[0]
    effect["suppressed"]=True
    assert not tactical.can_see(room,c["id"],enemy["id"])
    effect.pop("suppressed")
    assert tactical.can_see(room,c["id"],enemy["id"])
    room["combat"]["active"]=False
    room["elapsed_hours"]=room.get("elapsed_hours",0)+8-1/3600
    runtime.expire(room)
    assert sight(room,c)
    room["elapsed_hours"]+=1/3600
    runtime.expire(room)
    assert not sight(room,c) and not tactical.can_see(room,c["id"],enemy["id"])


def test_json_restore_keeps_pinned_perception_and_rejects_forged_range():
    room,c,enemy=prepare()
    cast(room,c)
    restored=json.loads(json.dumps(room));restore(restored)
    assert tactical.can_see(restored,c["id"],enemy["id"])
    state=sight(restored,dnd.actor(restored,c["id"]))[0]
    state["spec"]["senses"][0]["range_ft"]["value"]=999
    with pytest.raises(ValueError): restore(restored)


def test_visual_stimulus_uses_granted_darkvision_and_mapless_expiry():
    room,c,enemy=prepare()
    assert not rule_world.sees_point(room,c,dict(x=5,y=1),0)
    cast(room,c)
    assert rule_world.sees_point(room,c,dict(x=5,y=1),0)
    room["combat"].pop("map")
    room["combat"]["active"]=False
    room["elapsed_hours"]=room.get("elapsed_hours",0)+8
    runtime.expire(room)
    assert not sight(room,c)


def test_improved_war_magic_reuses_second_level_definition():
    room,c,enemy=prepare("fighter",19,"eldritch-knight")
    command(room,c,"feature",feature="improved_war_magic",targets=[c["id"]],parameters=dict(spell="darkvision",slot=2))
    assert sight(room,c) and tactical.can_see(room,c["id"],enemy["id"])
    assert room["combat"]["budgets"][c["id"]]["attacks"]==1


@pytest.mark.parametrize("choice",["accept","decline"])
def test_willing_recipient_gets_sense_without_granting_it_to_caster(choice):
    room,c,enemy=prepare()
    before=c["dnd"]["slots"]["2"]["remaining"]
    result=cast(room,c,enemy["id"])
    assert result["waiting_for_rule_decision"] and not sight(room,enemy)
    answer(room,choice)
    assert bool(sight(room,enemy)) is (choice=="accept")
    assert c["dnd"]["slots"]["2"]["remaining"]==before-(choice=="accept")
    assert not sight(room,c)
    assert tactical.can_see(room,enemy["id"],c["id"]) is (choice=="accept")
    assert not tactical.can_see(room,c["id"],enemy["id"])


def test_material_pouch_is_not_consumed_and_upcasting_does_not_extend_range_or_time():
    room,c,enemy=prepare()
    count=sum(i["quantity"] for i in inventory.items(c) if i["definition_id"]=="phb-f40c9eecac07")
    cast(room,c,rank=4)
    state=sight(room,c)[0]
    assert state["spec"]["senses"][0]["range_ft"]["value"]==150
    assert state["expires_hours"]-room.get("elapsed_hours",0)==8
    assert sum(i["quantity"] for i in inventory.items(c) if i["definition_id"]=="phb-f40c9eecac07")==count


def test_mapless_outside_combat_can_install_recipient_sense():
    room,c,enemy=prepare()
    room["combat"].pop("map")
    room["combat"]["active"]=False
    cast(room,c)
    assert sight(room,c)
    room["elapsed_hours"]=room.get("elapsed_hours",0)+8
    runtime.expire(room)
    assert not sight(room,c)


def test_granted_range_is_pinned_when_live_template_changes(monkeypatch):
    from app.rule_library import library,Library
    room,c,enemy=prepare()
    cast(room,c)
    changed=copy.deepcopy(library().snapshot())
    spec=next(s for s in changed["pack"]["mechanics"] if s["id"]=="spell.darkvision.sight")
    spec["senses"][0]["range_ft"]["value"]=30
    replacement=Library.from_snapshot(changed)
    monkeypatch.setattr(runtime,"library",lambda:replacement)
    room["combat"]["positions"][enemy["id"]]=dict(x=31,y=1)
    assert tactical.can_see(room,c["id"],enemy["id"])
    restored=json.loads(json.dumps(room));restore(restored)
    assert tactical.can_see(restored,c["id"],enemy["id"])


def test_exact_150_foot_boundary_and_actual_elevation():
    room,c,enemy=prepare()
    cast(room,c)
    room["combat"]["positions"][enemy["id"]]=dict(x=31,y=1)
    assert tactical.distance(room,c["id"],enemy["id"])==150
    assert tactical.can_see(room,c["id"],enemy["id"])
    enemy["dnd"]["psi_air"]=dict(elevation_ft=5)
    assert not tactical.can_see(room,c["id"],enemy["id"])
    enemy["dnd"].pop("psi_air")
    room["combat"]["positions"][c["id"]]=dict(x=0,y=1)
    assert tactical.distance(room,c["id"],enemy["id"])==155
    assert not tactical.can_see(room,c["id"],enemy["id"])
