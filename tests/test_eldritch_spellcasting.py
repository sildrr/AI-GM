"""Real EK growth, source-owned choices, rest and shared combat execution."""

import copy
import json
import pytest
from fastapi.testclient import TestClient
from app import dnd2024 as dnd, dnd_catalog as cat, character_rules, progression, rules
from app import eldritch_spellcasting as casting
from app.rule_passives import sync
from app.main import create_app
from test_class_abilities import build
from test_battle_improvements import command
from test_main_battle_flow import ready

CANTRIPS = ["ray-of-frost", "shocking-grasp"]
SPELLS = ["burning-hands", "shield", "mage-armor"]


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def setup(level=3):
    room, c, enemy = build("fighter", level)
    room["combat"]["active"] = False
    c["dnd"].update(detailed_rules=True, subclass="eldritch-knight", xp=cat.XP[level - 1])
    sync(room, c)
    return room, c, enemy


def choose(room, c, cantrips=None, spells=None):
    state = casting.selection_state(c)
    if cantrips is None:
        cantrips = list(state["cantrips"] or CANTRIPS)
        cantrips += [e["id"] for e in state["options"] if e["level"] == 0 and e["id"] not in cantrips][:state["cantrip_limit"]-len(cantrips)]
    if spells is None:
        spells = list(state["prepared"] or SPELLS)
        spells += [e["id"] for e in state["options"] if e["level"] > 0 and e["id"] not in spells][:state["prepared_limit"]-len(spells)]
    return casting.select_training(room, c, dict(cantrips=cantrips, spells=spells))


@pytest.mark.parametrize("level,cantrips,prepared,pools", [
    (3,2,3,[2]),(4,2,4,[3]),(7,2,5,[4,2]),(10,3,7,[4,3]),
    (13,3,9,[4,3,2]),(19,3,12,[4,3,3,1]),(20,3,13,[4,3,3,1]),
])
def test_official_progression_and_initial_choices(level,cantrips,prepared,pools):
    room,c,_=setup(level)
    s=c["dnd"]
    assert s["spellcasting"] == "int"
    assert s["spell_dc"] == 8+s["proficiency"]+dnd.modifier(s["abilities"]["int"])
    assert [v["max"] for v in s["slots"].values()] == pools
    state=choose(room,c)
    assert state["completed"] and len(state["cantrips"])==cantrips and len(state["prepared"])==prepared
    assert not casting.requirements(c)
    dnd.validate_sheet(c)


def test_selecting_subclass_grants_casting_and_creates_choice_gate():
    room,c,_=build("fighter",3)
    room["combat"]["active"]=False
    c["dnd"]["detailed_rules"]=True
    character_rules.select(room,c,dict(choice_id="subclass",entry_id="subclass:eldritch-knight"))
    assert c["dnd"]["spellcasting"]=="int" and c["dnd"]["slots"]["1"]["max"]==2
    assert any(r["kind"]=="eldritch_spellcasting" for r in character_rules.requirements(c))
    with pytest.raises(ValueError,match="先完成"):
        progression.confirm(room,c,"unknown")


def test_growth_preserves_spent_slots_and_allows_only_one_of_each_replacement():
    room,c,_=setup()
    choose(room,c)
    c["dnd"]["slots"]["1"]["remaining"]=0
    progression.apply_xp(room,c,cat.XP[3]-c["dnd"]["xp"])
    assert c["dnd"]["slots"]["1"]==dict(max=3,remaining=1)
    choose(room,c,cantrips=["fire-bolt","shocking-grasp"],spells=["shield","mage-armor","magic-missile","burning-hands"])
    assert c["dnd"]["slots"]["1"]["remaining"]==1
    before=copy.deepcopy(room)
    with pytest.raises(ValueError,match="已完成"):
        choose(room,c)
    assert room==before
    progression.apply_xp(room,c,cat.XP[4]-c["dnd"]["xp"])
    before=copy.deepcopy(room)
    with pytest.raises(ValueError,match="最多替换"):
        choose(room,c,cantrips=["poison-spray","chill-touch"])
    assert room==before
    choose(room,c,cantrips=["fire-bolt","chill-touch"],spells=["shield","mage-armor","magic-missile","color-spray"])
    assert "shocking-grasp" not in c["dnd"]["prepared"]
    assert "burning-hands" not in c["dnd"]["prepared"]


def test_skipped_levels_are_resolved_separately_and_cannot_learn_future_rank():
    room,c,_=setup()
    choose(room,c)
    progression.apply_xp(room,c,cat.XP[6]-c["dnd"]["xp"])
    assert casting.selection_state(c)["level"]==4
    before=copy.deepcopy(room)
    with pytest.raises(ValueError,match="当前等级"):
        choose(room,c,spells=SPELLS+["shatter"])
    assert room==before
    for level in (4,5,6):
        assert casting.selection_state(c)["level"]==level
        choose(room,c)
    assert casting.selection_state(c)["level"]==7
    choose(room,c,spells=c["dnd"]["eldritch_spellcasting"]["prepared"]+["shatter"])
    assert casting.selection_state(c)["completed"]


def test_long_rest_restores_slots_not_retraining_short_rest_preserves_slots():
    room,c,_=setup(7)
    choose(room,c)
    old=copy.deepcopy(c["dnd"]["eldritch_spellcasting"])
    c["dnd"]["slots"]["1"]["remaining"]=0
    c["dnd"]["slots"]["2"]["remaining"]=0
    dnd.rest(room,c,"short")
    assert c["dnd"]["slots"]["1"]["remaining"]==0
    dnd.rest(room,c,"long")
    assert c["dnd"]["slots"]==casting.pools(7)
    assert c["dnd"]["eldritch_spellcasting"]==old
    assert casting.selection_state(c)["completed"]
    before=copy.deepcopy(room)
    casting.selection_state(c); character_rules.state(c); dnd.refresh(c); sync(room,c)
    assert room==before


@pytest.mark.parametrize("cantrips,spells", [
    (["ray-of-frost"]*2,SPELLS), (CANTRIPS,SPELLS[:2]),
    (["eldritch-blast","shocking-grasp"],SPELLS), (CANTRIPS,["fireball","shield","mage-armor"]),
    (CANTRIPS,["healing-word","shield","mage-armor"]),
])
def test_illegal_choices_do_not_mutate_character(cantrips,spells):
    room,c,_=setup()
    before=copy.deepcopy(room)
    with pytest.raises(ValueError): choose(room,c,cantrips,spells)
    assert room==before


def test_choice_state_json_restore_validation_and_foreign_spell_preservation():
    room,c,_=setup()
    c["dnd"]["prepared"].append("guidance")
    choose(room,c)
    assert "guidance" in c["dnd"]["prepared"]
    restored=json.loads(json.dumps(c))
    dnd.validate_sheet(restored)
    restored["dnd"]["prepared"].remove("shield")
    with pytest.raises(ValueError,match="不一致"): dnd.validate_sheet(restored)


def test_shared_spell_from_another_source_survives_ek_replacement():
    room,c,_=setup()
    c["dnd"]["prepared"].append("ray-of-frost")
    choose(room,c)
    progression.apply_xp(room,c,cat.XP[3]-c["dnd"]["xp"])
    choose(room,c,cantrips=["fire-bolt","shocking-grasp"])
    assert "ray-of-frost" in c["dnd"]["prepared"]
    assert "ray-of-frost" not in c["dnd"]["eldritch_spellcasting"]["cantrips"]
    dnd.validate_sheet(c)


def test_tenth_level_adds_cantrip_and_preserves_spent_pools():
    room,c,_=setup(9)
    choose(room,c)
    c["dnd"]["slots"]["2"]["remaining"]=0
    progression.apply_xp(room,c,cat.XP[9]-c["dnd"]["xp"])
    choose(room,c)
    assert len(c["dnd"]["eldritch_spellcasting"]["cantrips"])==3
    assert c["dnd"]["slots"]["2"]==dict(max=3,remaining=1)


def test_combat_and_generic_preparation_cannot_bypass_growth():
    room,c,_=setup()
    before=copy.deepcopy(room)
    with pytest.raises(ValueError,match="成长面板"):
        command(room,c,"prepare",spells=CANTRIPS+SPELLS)
    assert room==before
    room["combat"]["active"]=True
    before=copy.deepcopy(room)
    with pytest.raises(ValueError,match="战斗外"):
        choose(room,c)
    assert room==before
    room["combat"]["active"]=False
    c["dnd"]["subclass"]="champion"
    before=copy.deepcopy(room)
    with pytest.raises(ValueError,match="奥法骑士"):
        choose(room,c,CANTRIPS,SPELLS)
    assert room==before


def test_improved_war_magic_uses_learned_second_rank_and_real_slots(monkeypatch):
    room,c,enemy=setup(18)
    state=casting.selection_state(c)
    spells=["shatter"]+[e["id"] for e in state["options"] if e["level"]>0 and e["id"]!="shatter"][:state["prepared_limit"]-1]
    choose(room,c,spells=spells)
    room["combat"]["active"]=True
    room["combat"]["positions"][enemy["id"]]=dict(x=5,y=1)
    monkeypatch.setattr(rules.dice,"roll_dice",lambda n,sides:[1 if sides==20 else sides]*n)
    before=c["dnd"]["slots"]["2"]["remaining"]
    hp=enemy["hp"]
    result=command(room,c,"feature",feature="improved_war_magic",parameters=dict(spell="shatter",slot=2,x=5,y=1))
    assert not result.get("waiting_for_rule_decision")
    assert enemy["hp"]==hp-24 and c["dnd"]["slots"]["2"]["remaining"]==before-1
    assert room["combat"]["budgets"][c["id"]]["attacks"]==1


@pytest.mark.parametrize("op,spell", [("cast","ray-of-frost"),("feature","ray-of-frost")])
def test_combat_uses_real_learned_spells_without_patching_casting_or_slots(op,spell,monkeypatch):
    room,c,enemy=setup(7)
    choose(room,c)
    room["combat"]["active"]=True
    monkeypatch.setattr(rules.dice,"roll_dice",lambda n,sides:[sides]*n)
    hp=enemy["hp"]
    if op=="cast": result=command(room,c,op,spell=spell,targets=[enemy["id"]])
    else: result=command(room,c,op,feature="war_magic",targets=[enemy["id"]],parameters=dict(spell=spell,slot=0))
    assert not result.get("waiting_for_rule_decision") and enemy["hp"]<hp
    assert c["dnd"]["spellcasting"]=="int"
    if op=="feature": assert room["combat"]["budgets"][c["id"]]["attacks"]==1


def test_api_allows_owned_growth_choice_while_pending_and_rejects_other_player(tmp_path):
    app=create_app(tmp_path,battle_lab=False)
    with TestClient(app) as host, TestClient(app) as outsider:
        rid=ready(app,host)
        with app.state.store.edit(rid) as room:
            c=room["characters"][0]
            c["dnd"]=dnd.make_sheet(c,class_id="fighter")
            c["dnd"].update(level=3,subclass="eldritch-knight",detailed_rules=True,rule_review="ek-review")
            cid=c["id"]
            c["owner"]=room["host"]
            sync(room,c)
        request=dict(request_id="ek-training-request",command=dict(op="select_eldritch_knight_training",actor_id=cid,cantrips=CANTRIPS,spells=SPELLS))
        outsider.post("/api/auth/register",json=dict(username="outsider",password="test-password"))
        result=outsider.post(f"/api/rooms/{rid}/dnd/command",json=request)
        assert result.status_code in (403,404)
        result=host.post(f"/api/rooms/{rid}/dnd/command",json=request)
        assert result.status_code==200,result.text
        stored=copy.deepcopy(app.state.store.get("rooms",rid))
        assert host.post(f"/api/rooms/{rid}/dnd/command",json=request).status_code==200
        replay=copy.deepcopy(app.state.store.get("rooms",rid))
        replay.pop("revision"); stored.pop("revision")
        assert replay==stored
        with app.state.store.edit(rid) as live:
            live["characters"][0]["dnd"].pop("rule_review",None)
        blocked=host.post(f"/api/rooms/{rid}/dnd/command",json=dict(request_id="ek-approve-bypass",command=dict(op="approve_spell",actor_id=cid,spell_id="magic-missile",reason="尝试绕过本级法术学习额度")))
        assert blocked.status_code==400 and "成长面板" in blocked.text
