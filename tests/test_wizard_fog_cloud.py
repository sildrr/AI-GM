"""Fog scaling, perception, wind dispersal, and pinned map geometry."""
import copy
import json
import pytest
from app import dnd2024 as dnd, tactical, battlefield as grid, rule_runtime as runtime, rule_world, battle_preview, inventory
from app.rule_effects import end
from app.rule_state_validation import restore as restore_actors
from test_wizard_persistent_spells import setup, turn, dice
from test_battle_improvements import command
from test_wizard_blur import sense


@pytest.fixture(autouse=True)
def snapshots(tmp_path,monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA",str(tmp_path))


def prepare(cls="wizard",level=7,subclass=None):
    room,c,enemy=setup("fog-cloud",cls,level,subclass)
    c["dnd"]["spellcasting"]="int"
    dnd.refresh(c)
    return room,c,enemy


def cast(room,c,rank=1,point=None):
    return command(room,c,"cast",spell="fog-cloud",slot_level=rank,target_point=point or dict(x=4,y=1))


def zone(room):
    return next(z for z in room["rule_runtime"]["zones"] if z["definition_id"]=="spell.fog_cloud")


def restore(room):
    rule_world.restore_state(room,copy.deepcopy(room))
    restore_actors(room)


@pytest.mark.parametrize("cls,level,subclass",[("wizard",7,None),("druid",7,None),("sorcerer",7,None),("ranger",7,None),("fighter",19,"eldritch-knight")])
def test_shared_fog_pays_one_action_and_slot_and_concentrates(cls,level,subclass):
    room,c,enemy=prepare(cls,level,subclass)
    before=c["dnd"]["slots"]["1"]["remaining"]
    result=cast(room,c)
    state=zone(room)
    assert result["definition_id"]=="spell.fog_cloud"
    assert state["geometry"]["radius_ft"]==20
    assert c["dnd"]["concentration"]["cast_id"]==state["cast_id"]
    assert c["dnd"]["slots"]["1"]["remaining"]==before-1
    assert room["combat"]["budgets"][c["id"]]["action"]==0
    assert not tactical.can_see(room,c["id"],enemy["id"])
    assert not tactical.can_see(room,enemy["id"],c["id"])


@pytest.mark.parametrize("rank",[1,2,3,4,9])
def test_upcast_preview_and_committed_geometry_agree(rank):
    room,c,enemy=prepare(level=17)
    point=dict(x=12,y=1)
    before=copy.deepcopy(room)
    preview=battle_preview.preview(room,c["id"],tactical.turn_id(room),"cast",spell="fog-cloud",slot_level=rank,to=point)
    assert room==before
    assert preview["radius_ft"]==20*rank
    cast(room,c,rank,point)
    state=zone(room)
    assert state["geometry"]["radius_ft"]==20*rank
    cells=[dict(x=x,y=y) for y in range(12) for x in range(24)
           if rule_world.contains(state,rule_world.xyz(room,dict(x=x,y=y)))
           and rule_world.line_of_effect(room,point,dict(x=x,y=y))]
    assert preview["area_cells"]==cells
    assert state["spec"]["geometry"]["radius_ft"]==20


def test_boundary_height_and_movement_cost_remain_physical():
    room,c,enemy=prepare()
    cast(room,c,point=dict(x=4,y=1))
    state=zone(room)
    center=state["origin"]
    assert rule_world.contains(state,[center[0],center[1],center[2]+20])
    assert not rule_world.contains(state,[center[0],center[1],center[2]+20.01])
    assert rule_world.movement_cost(room,dict(x=1,y=1),dict(x=2,y=1),c["id"])==1
    assert c["conditions"]==[] and enemy["conditions"]==[]


@pytest.mark.parametrize("kind,visible",[("darkvision",False),("truesight",False),("blindsight",True)])
def test_heavy_fog_obscures_visual_senses_but_not_actual_blindsight(kind,visible):
    room,c,enemy=prepare()
    cast(room,c)
    sense(room,c,kind,60)
    assert tactical.can_see(room,c["id"],enemy["id"]) is visible
    assert not rule_world.sees_point(room,c,dict(x=4,y=1),0)


def test_looking_through_fog_blocks_vision_even_with_both_endpoints_outside():
    room,c,enemy=prepare()
    room["combat"]["positions"][enemy["id"]]=dict(x=15,y=1)
    assert tactical.can_see(room,c["id"],enemy["id"])
    cast(room,c,point=dict(x=8,y=1))
    assert not rule_world.contains(zone(room),rule_world.xyz(room,dict(x=1,y=1)))
    assert not rule_world.contains(zone(room),rule_world.xyz(room,dict(x=15,y=1)))
    assert not tactical.can_see(room,c["id"],enemy["id"])


@pytest.mark.parametrize("failure",["range","wall","slot","somatic","silence"])
def test_invalid_cast_is_atomic_and_fog_has_no_material_requirement(failure):
    room,c,enemy=prepare()
    point=dict(x=4,y=1)
    if failure=="range":
        c["dnd"]["psi_air"]=dict(elevation_ft=121)
    if failure=="wall":
        terrain=copy.deepcopy(room["combat"]["map"])
        terrain["obstacles"].append(dict(id="wall",kind="wall",**{"from":dict(x=12,y=0),"to":dict(x=12,y=20)}))
        room["combat"]["map"]=grid.validate(terrain)
    if failure=="slot": c["dnd"]["slots"]["1"]["remaining"]=0
    if failure=="silence": c["dnd"]["effects"].append(dict(type="silence"))
    if failure=="somatic":
        a=inventory.add(room,inventory.items(c),"dagger",1)[0]
        b=inventory.add(room,inventory.items(c),"longsword",1)[0]
        c["dnd"].setdefault("equipment_slots",{}).update(main_hand=a,off_hand=b)
    before=copy.deepcopy(room)
    with pytest.raises(ValueError): cast(room,c,point=point)
    assert room==before


@pytest.mark.parametrize("when",["before","after","suppressed"])
def test_strong_wind_disperses_whole_fog_and_ends_its_concentration(when):
    room,c,enemy=prepare()
    if when=="before": command(room,c,"set_wind",wind="strong")
    cast(room,c)
    if when=="suppressed": zone(room)["suppressed"]=True
    if when!="before":
        result=command(room,c,"set_wind",wind="strong")
        assert result["dispersed"]
    assert not room["rule_runtime"]["zones"]
    assert not c["dnd"].get("concentration")
    assert tactical.can_see(room,c["id"],enemy["id"])
    command(room,c,"set_wind",wind="calm")
    assert not room["rule_runtime"]["zones"]


def test_wind_disperses_fog_but_preserves_other_zones_and_new_concentration():
    room,c,enemy=prepare()
    cast(room,c)
    other=copy.deepcopy(zone(room))
    # Use a real independent non-fog hazard owned by another caster.
    enemy["dnd"].update(prepared=["grease"],rule_grants=["spell.grease"],spellcasting="int",slots=dnd.slots("wizard",3))
    turn(room,enemy)
    dicecast=command(room,enemy,"cast",spell="grease",slot_level=1,target_point=dict(x=7,y=1))
    existing=[z["id"] for z in room["rule_runtime"]["zones"] if z["definition_id"]!="spell.fog_cloud"]
    assert existing
    command(room,c,"set_wind",wind="strong")
    assert [z["id"] for z in room["rule_runtime"]["zones"]]==existing


def test_end_suppression_expiry_and_concentration_are_independent():
    room,c,enemy=prepare()
    cast(room,c)
    state=zone(room)
    state["suppressed"]=True
    assert tactical.can_see(room,c["id"],enemy["id"])
    state.pop("suppressed")
    assert not tactical.can_see(room,c["id"],enemy["id"])
    room["combat"]["active"]=False
    room["elapsed_hours"]=room.get("elapsed_hours",0)+1
    runtime.expire(room)
    assert not room["rule_runtime"]["zones"]
    assert not c["dnd"].get("concentration")


def test_concentration_loss_clears_fog():
    room,c,enemy=prepare()
    cast(room,c)
    dnd.drop_concentration(room,c)
    assert not room["rule_runtime"]["zones"]
    assert tactical.can_see(room,c["id"],enemy["id"])


@pytest.mark.parametrize("forged",["geometry","slot","missing_geometry","spec","radius_expression"])
def test_json_restore_preserves_scaled_geometry_and_rejects_forgery(forged):
    room,c,enemy=prepare()
    cast(room,c,rank=3)
    restored=json.loads(json.dumps(room));restore(restored)
    state=zone(restored)
    assert state["geometry"]["radius_ft"]==60
    if forged=="geometry": state["geometry"]["radius_ft"]=1000
    elif forged=="slot": state["choices"]["slot"]=99
    elif forged=="missing_geometry": state.pop("geometry")
    elif forged=="spec": state["spec"]["geometry"]["radius_ft"]=1000
    else: state["geometry"]["radius_multiplier"]={"type":"constant","value":10}
    with pytest.raises(ValueError): restore(restored)


def test_fixed_version_keeps_original_upcast_radius_after_template_changes(monkeypatch):
    from app.rule_library import library,Library
    room,c,enemy=prepare()
    cast(room,c,rank=3)
    changed=copy.deepcopy(library().snapshot())
    spec=next(s for s in changed["pack"]["mechanics"] if s["id"]=="spell.fog_cloud.fog")
    spec["geometry"]["radius_ft"]=5
    replacement=Library.from_snapshot(changed)
    monkeypatch.setattr(runtime,"library",lambda:replacement)
    restored=json.loads(json.dumps(room));restore(restored)
    assert zone(restored)["geometry"]["radius_ft"]==60


def test_improved_war_magic_reuses_shared_fog_and_rank():
    room,c,enemy=prepare("fighter",19,"eldritch-knight")
    command(room,c,"feature",feature="improved_war_magic",parameters=dict(spell="fog-cloud",slot=2,x=4,y=1))
    assert zone(room)["geometry"]["radius_ft"]==40
    assert room["combat"]["budgets"][c["id"]]["attacks"]==1


@pytest.mark.parametrize("invalid",[None,[],{},"hurricane",1])
def test_wind_invalid_input_is_atomic(invalid):
    room,c,enemy=prepare()
    before=copy.deepcopy(room)
    with pytest.raises(ValueError): command(room,c,"set_wind",wind=invalid)
    assert room==before
    terrain=copy.deepcopy(room["combat"]["map"])
    terrain["wind"]=invalid
    with pytest.raises(ValueError):grid.validate(terrain)


def test_environment_command_is_host_only_and_http_retry_is_idempotent(tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import create_app
    app=create_app(tmp_path / "api",battle_lab=False)
    monkeypatch.setattr(app.state.engine.battles,"kick",lambda rid:None)
    with TestClient(app) as host,TestClient(app) as guest:
        host.post("/api/auth/register",json=dict(username="host",password="test-password"))
        guest.post("/api/auth/register",json=dict(username="guest",password="test-password"))
        created=host.post("/api/rooms",json=dict(name="风力权限")).json()
        rid=created["id"]
        invited=created["characters"][1]["id"]
        code=host.post(f"/api/rooms/{rid}/invites/{invited}").json()["code"]
        assert guest.post("/api/join",json=dict(code=code)).status_code==200
        sample,c,enemy=prepare()
        cast(sample,c)
        with app.state.store.edit(rid) as live:
            live.update(characters=sample["characters"],combat=sample["combat"],rule_runtime=sample["rule_runtime"],
                        character_creation_ids=[],party_setup=False,party_confirmed=True,busy=False)
            live["characters"][0]["owner"]=live["host"]
        body=dict(request_id="wind-test-request",command=dict(op="set_wind",wind="strong"))
        assert guest.post(f"/api/rooms/{rid}/dnd/command",json=body).status_code==403
        first=host.post(f"/api/rooms/{rid}/dnd/command",json=body)
        assert first.status_code==200,first.text
        assert first.json()["dispersed"]
        again=host.post(f"/api/rooms/{rid}/dnd/command",json=body)
        assert again.status_code==200 and again.json()==first.json()
        saved=app.state.store.get("rooms",rid)
        assert saved["combat"]["map"]["wind"]=="strong"
        assert not saved["rule_runtime"]["zones"]


def test_missing_map_rejects_wind_without_creating_environment():
    room,c,enemy=prepare()
    room["combat"].pop("map")
    before=copy.deepcopy(room)
    with pytest.raises(ValueError): command(room,c,"set_wind",wind="strong")
    assert room==before


def test_wind_does_not_drop_a_different_active_concentration():
    room,c,enemy=prepare()
    cast(room,c)
    # End concentration explicitly, then start a different real spell.
    dnd.drop_concentration(room,c)
    c["dnd"]["prepared"].append("blur")
    turn(room,c)
    command(room,c,"cast",spell="blur",slot_level=2)
    original=copy.deepcopy(c["dnd"]["concentration"])
    command(room,c,"set_wind",wind="strong")
    assert c["dnd"]["concentration"]==original


def test_map_created_with_strong_wind_never_retains_fog_after_tick():
    room,c,enemy=prepare()
    cast(room,c)
    room["combat"]["map"]["wind"]="strong"
    runtime.expire(room)
    assert not room["rule_runtime"]["zones"] and not c["dnd"].get("concentration")


def test_dynamic_radius_rejects_non_numeric_and_invalid_runtime_multiplier():
    from app.rule_library import library,Library
    from app.rule_targeting import resolved_geometry
    from app.rule_contract import Area
    from app.rule_runtime import Execution
    room,c,enemy=prepare()
    definition=library().require("spell.fog_cloud")
    for factor in [0,-1,float("inf")]:
        with pytest.raises(ValueError):
            area=Area(shape="sphere",origin="point",point_parameter="point",radius_ft=20,
                      radius_multiplier=dict(type="constant",value=factor))
            resolved_geometry(Execution(room,c,definition,{},library()),area)
    changed=copy.deepcopy(library().snapshot())
    spec=next(s for s in changed["pack"]["mechanics"] if s["id"]=="spell.fog_cloud.fog")
    spec["geometry"]["radius_multiplier"]={"type":"constant","value":True}
    with pytest.raises(ValueError): Library.from_snapshot(changed)


def test_snapshot_restore_preserves_map_wind_and_source_version():
    room,c,enemy=prepare()
    cast(room,c,rank=2)
    restored=json.loads(json.dumps(room));restore(restored)
    assert zone(restored)["geometry"]["radius_ft"]==40
    command(restored,dnd.actor(restored,c["id"]),"set_wind",wind="strong")
    again=json.loads(json.dumps(restored));restore(again)
    assert again["combat"]["map"]["wind"]=="strong" and not again["rule_runtime"]["zones"]


def test_solid_wall_keeps_fog_from_obscuring_a_separate_chamber():
    room,c,enemy=prepare()
    terrain=copy.deepcopy(room["combat"]["map"])
    terrain["obstacles"].append(dict(id="partition",kind="wall",height_ft=100,**{
        "from":dict(x=17,y=0),"to":dict(x=17,y=50)}))
    room["combat"]["map"]=grid.validate(terrain)
    cast(room,c,point=dict(x=2,y=1))
    room["combat"]["positions"][c["id"]]=dict(x=4,y=1)
    room["combat"]["positions"][enemy["id"]]=dict(x=5,y=1)
    assert tactical.can_see(room,c["id"],enemy["id"])
    assert rule_world.sees_point(room,c,dict(x=5,y=1),0)


def test_opening_and_closing_partition_door_updates_fog_visibility():
    room,c,enemy=prepare()
    terrain=copy.deepcopy(room["combat"]["map"])
    terrain["obstacles"].append(dict(id="door",kind="door",height_ft=100,is_open=False,**{
        "from":dict(x=17,y=0),"to":dict(x=17,y=50)}))
    room["combat"]["map"]=grid.validate(terrain)
    cast(room,c,point=dict(x=2,y=1))
    room["combat"]["positions"][c["id"]]=dict(x=4,y=1)
    room["combat"]["positions"][enemy["id"]]=dict(x=5,y=1)
    assert tactical.can_see(room,c["id"],enemy["id"])
    room["combat"]["map"]["obstacles"][0]["is_open"]=True
    assert not tactical.can_see(room,c["id"],enemy["id"])
    room["combat"]["map"]["obstacles"][0]["is_open"]=False
    assert tactical.can_see(room,c["id"],enemy["id"])


def test_fog_point_does_not_require_sight_when_line_of_effect_is_clear():
    room,c,enemy=prepare()
    room["combat"]["map"]["illumination"]="darkness"
    assert not rule_world.sees_point(room,c,dict(x=4,y=1),0)
    cast(room,c)
    assert zone(room)


def test_second_caster_fog_survives_first_concentration_loss():
    room,c,enemy=prepare()
    cast(room,c)
    enemy["dnd"].update(prepared=["fog-cloud"],rule_grants=["spell.fog_cloud"],spellcasting="int",slots=dnd.slots("wizard",3))
    turn(room,enemy)
    cast(room,enemy,rank=2)
    assert len(room["rule_runtime"]["zones"])==2
    dnd.drop_concentration(room,c)
    assert len(room["rule_runtime"]["zones"])==1
    assert room["rule_runtime"]["zones"][0]["source"]==enemy["id"]
    assert not tactical.can_see(room,c["id"],enemy["id"])
    command(room,c,"set_wind",wind="strong")
    assert not room["rule_runtime"]["zones"] and not enemy["dnd"].get("concentration")


def test_suppressed_fog_still_expires_on_original_hour():
    room,c,enemy=prepare()
    cast(room,c)
    zone(room)["suppressed"]=True
    room["combat"]["active"]=False
    room["elapsed_hours"]=room.get("elapsed_hours",0)+1
    runtime.expire(room)
    assert not room["rule_runtime"]["zones"] and not c["dnd"].get("concentration")
