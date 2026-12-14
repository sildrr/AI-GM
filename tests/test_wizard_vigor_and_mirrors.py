"""2024 hit-die healing and post-hit decoys share native and spell attacks."""

import copy
import json
import pytest
from app import dnd2024 as dnd, rules, rule_runtime as runtime, rule_ongoing
from app.rule_state_validation import restore
from test_wizard_persistent_spells import setup, turn, dice
from test_wizard_blur import sense, fog
from test_battle_improvements import command
from test_reaction_spells import answer


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def vigor(room, c, count=1, rank=2):
    return command(room, c, "cast", spell="arcane-vigor", slot_level=rank, parameters={"dice": count})


def mirrors(room, c):
    return command(room, c, "cast", spell="mirror-image", slot_level=2)


def image(c):
    return next(e for e in c["dnd"]["effects"] if "decoys_remaining" in e)


def attack(room, c, enemy):
    turn(room, enemy)
    return command(room, enemy, "attack", target_id=c["id"], weapon=enemy["dnd"]["weapons"][0])


@pytest.mark.parametrize("cls,subclass,level,sides", [("wizard", None, 7, 6), ("fighter", "eldritch-knight", 19, 10)])
@pytest.mark.parametrize("rank,count", [(2,1),(2,2),(4,4)])
def test_vigor_consumes_chosen_hit_dice_and_adds_spell_modifier_once(cls,subclass,level,sides,rank,count,monkeypatch):
    room,c,enemy=setup("arcane-vigor",cls,level,subclass)
    c["dnd"].update(hit_dice=level,spellcasting="int")
    dnd.refresh(c)
    c["hp"]=1
    dice(monkeypatch)
    slots=c["dnd"]["slots"][str(rank)]["remaining"]
    result=vigor(room,c,count,rank)
    modifier=runtime.actor_view(c)["spellcasting"]["modifier"]
    assert result["definition_id"]=="spell.arcane_vigor"
    assert c["hp"]==1+count*sides+modifier
    assert c["dnd"]["hit_dice"]==level-count
    assert c["dnd"]["slots"][str(rank)]["remaining"]==slots-1
    assert room["combat"]["budgets"][c["id"]]["bonus"]==0
    assert room["combat"]["budgets"][c["id"]]["action"]==1
    assert not c["dnd"].get("concentration")


@pytest.mark.parametrize("failure",["zero","too_many","no_dice","no_bonus","no_slot","silence","incapacitated","dead"])
def test_vigor_illegal_cast_is_atomic(failure):
    room,c,enemy=setup("arcane-vigor")
    c["dnd"]["hit_dice"]=7
    count=0 if failure=="zero" else 3 if failure=="too_many" else 1
    if failure=="no_dice": c["dnd"]["hit_dice"]=0
    if failure=="no_bonus": room["combat"]["budgets"][c["id"]]["bonus"]=0
    if failure=="no_slot": c["dnd"]["slots"]["2"]["remaining"]=0
    if failure=="silence": c["dnd"]["effects"].append(dict(type="silence"))
    if failure=="incapacitated": c["conditions"].append("incapacitated")
    if failure=="dead": c["dnd"]["death"]["dead"]=True
    before=copy.deepcopy(room)
    with pytest.raises(ValueError): vigor(room,c,count)
    assert room==before


def test_vigor_caps_hp_and_never_refills_dice_on_refresh(monkeypatch):
    room,c,enemy=setup("arcane-vigor")
    dice(monkeypatch)
    c["dnd"]["hit_dice"]=7
    c["hp"]=c["max_hp"]-1
    vigor(room,c,2)
    assert c["hp"]==c["max_hp"] and c["dnd"]["hit_dice"]==5
    dnd.refresh(c)
    assert c["dnd"]["hit_dice"]==5
    room["combat"].pop("map")
    room["combat"]["active"]=False
    dnd.rest(room,c,"long")
    assert c["dnd"]["hit_dice"]==7


def test_vigor_outside_combat_preserves_concentration_and_clamps_negative_healing(monkeypatch):
    room,c,enemy=setup("blur")
    command(room,c,"cast",spell="blur",slot_level=2)
    concentration=copy.deepcopy(c["dnd"]["concentration"])
    c["dnd"]["prepared"].append("arcane-vigor")
    c["dnd"]["abilities"]["int"]=1
    dnd.refresh(c)
    c["hp"]=10
    room["combat"].pop("map")
    room["combat"].pop("positions")
    room["combat"]["active"]=False
    monkeypatch.setattr(rules.dice,"roll_dice",lambda n,s:[1]*n)
    vigor(room,c)
    assert c["hp"]==10 and c["dnd"]["hit_dice"]==0
    assert c["dnd"]["concentration"]==concentration


@pytest.mark.parametrize("cls,subclass,level", [("wizard",None,7),("fighter","eldritch-knight",13)])
def test_mirrors_spends_action_slot_no_concentration_and_no_reaction_per_hit(cls,subclass,level,monkeypatch):
    room,c,enemy=setup("mirror-image",cls,level,subclass)
    dice(monkeypatch,20)
    result=mirrors(room,c)
    assert result["definition_id"]=="spell.mirror_image"
    assert image(c)["decoys_remaining"]==3 and not c["dnd"].get("concentration")
    assert room["combat"]["budgets"][c["id"]]["action"]==0
    before=copy.deepcopy(c["dnd"]["slots"])
    hp=c["hp"]
    result=attack(room,c,enemy)
    assert not result["hit"] and not result["critical"] and c["hp"]==hp
    assert image(c)["decoys_remaining"]==2
    assert c["dnd"]["slots"]==before
    assert room["combat"]["budgets"][c["id"]]["reaction"]==1


def test_each_hit_rolls_once_per_remaining_image_and_destroys_only_one(monkeypatch):
    room,c,enemy=setup("mirror-image")
    mirrors(room,c)
    rolled=[]
    def roll(n,s):
        if s==6: rolled.append(n)
        return [s]*n
    monkeypatch.setattr(rules.dice,"roll_dice",roll)
    hp=c["hp"]
    for remaining in [2,1,0]:
        result=attack(room,c,enemy)
        assert not result["hit"] and c["hp"]==hp
        if remaining: assert image(c)["decoys_remaining"]==remaining
    assert rolled==[3,2,1]
    assert not list(rule_ongoing.states(room))
    assert attack(room,c,enemy)["hit"] and c["hp"]<hp


@pytest.mark.parametrize("face",[1,2,3])
def test_decoy_threshold_and_native_damage(face,monkeypatch):
    room,c,enemy=setup("mirror-image")
    mirrors(room,c)
    monkeypatch.setattr(rules.dice,"roll_dice",lambda n,s:[20 if s==20 else face]*n)
    hp=c["hp"]
    result=attack(room,c,enemy)
    assert result["hit"] is (face<3)
    assert (c["hp"]<hp) is (face<3)
    assert image(c)["decoys_remaining"]==(3 if face<3 else 2)


def test_miss_does_not_roll_decoys(monkeypatch):
    room,c,enemy=setup("mirror-image")
    mirrors(room,c)
    def roll(n,s):
        assert s==20
        return [1]*n
    monkeypatch.setattr(rules.dice,"roll_dice",roll)
    assert not attack(room,c,enemy)["hit"] and image(c)["decoys_remaining"]==3


def test_compiled_spell_attack_intercepted_but_save_damage_ignores_images(monkeypatch):
    room,c,enemy=setup("mirror-image")
    mirrors(room,c)
    dice(monkeypatch,20)
    enemy["dnd"].update(prepared=["fire-bolt","burning-hands"],spellcasting="int",rule_grants=["spell.fire_bolt","spell.burning_hands"])
    room["combat"]["positions"][enemy["id"]]=dict(x=5,y=1)
    turn(room,enemy)
    hp=c["hp"]
    result=command(room,enemy,"cast",spell="fire-bolt",targets=[c["id"]])
    assert c["hp"]==hp and image(c)["decoys_remaining"]==2
    tested=next(row["result"] for row in result["trace"] if row["type"]=="test")
    assert not tested["success"] and tested["decoy_defense"]["intercepted"]
    dnd.damage(room,c,3,"fire")
    assert c["hp"]==hp-3 and image(c)["decoys_remaining"]==2


@pytest.mark.parametrize("kind,bypasses",[("blindsight",True),("truesight",True),("darkvision",False),("tremorsense",False)])
def test_actual_special_sense_bypasses_images(kind,bypasses,monkeypatch):
    room,c,enemy=setup("mirror-image")
    mirrors(room,c)
    sense(room,enemy,kind,10)
    dice(monkeypatch,20)
    result=attack(room,c,enemy)
    assert result["hit"] is bypasses
    assert image(c)["decoys_remaining"]==(3 if bypasses else 2)


@pytest.mark.parametrize("mode",["blinded","fog","invisible"])
def test_unseen_images_do_not_protect(mode,monkeypatch):
    room,c,enemy=setup("mirror-image")
    mirrors(room,c)
    if mode=="blinded": enemy["conditions"].append("blinded")
    turn(room,enemy)
    if mode=="fog": fog(room,room["combat"]["positions"][c["id"]])
    if mode=="invisible": c["conditions"].append("invisible")
    dice(monkeypatch,20)
    result=command(room,enemy,"attack",target_id=c["id"],weapon=enemy["dnd"]["weapons"][0])
    assert result["hit"] and image(c)["decoys_remaining"]==3


def test_suppressed_sense_and_out_of_range_sense_do_not_bypass(monkeypatch):
    room,c,enemy=setup("mirror-image")
    mirrors(room,c)
    sense(room,enemy,"truesight",60)["suppressed"]=True
    sense(room,enemy,"blindsight",1)
    dice(monkeypatch,20)
    assert not attack(room,c,enemy)["hit"] and image(c)["decoys_remaining"]==2


def test_mirrors_json_suppression_recast_and_expiry(monkeypatch):
    room,c,enemy=setup("mirror-image")
    mirrors(room,c)
    dice(monkeypatch,20)
    attack(room,c,enemy)
    restored=json.loads(json.dumps(room))
    restore(restored)
    assert image(dnd.actor(restored,c["id"]))["decoys_remaining"]==2
    image(c)["suppressed"]=True
    assert attack(room,c,enemy)["hit"] and image(c)["decoys_remaining"]==2
    image(c).pop("suppressed")
    assert not attack(room,c,enemy)["hit"] and image(c)["decoys_remaining"]==1
    turn(room,c)
    mirrors(room,c)
    assert len(list(rule_ongoing.states(room)))==1 and image(c)["decoys_remaining"]==3
    room["combat"]["active"]=False
    room["elapsed_hours"]=room.get("elapsed_hours",0)+61/3600
    runtime.expire(room)
    assert not list(rule_ongoing.states(room))


@pytest.mark.parametrize("count",[0,4,-1,True,1.5,None])
def test_forged_decoy_counts_rejected(count):
    room,c,enemy=setup("mirror-image")
    mirrors(room,c)
    image(c)["decoys_remaining"]=count
    with pytest.raises(ValueError): restore(json.loads(json.dumps(room)))


@pytest.mark.parametrize("choice",["accept","decline"])
def test_shield_precedes_images_and_resume_does_not_reroll_attack(choice,monkeypatch):
    room,c,enemy=setup("mirror-image")
    mirrors(room,c)
    c["dnd"]["prepared"].append("shield")
    enemy["dnd"]["enemy_attack_bonus"]=c["ac"]-9
    calls=[]
    def roll(n,s):
        calls.append((n,s))
        return [10 if s==20 else 6]*n
    monkeypatch.setattr(rules.dice,"roll_dice",roll)
    turn(room,enemy)
    result=command(room,enemy,"attack",target_id=c["id"],weapon=enemy["dnd"]["weapons"][0])
    assert result["waiting_for_rule_decision"] and image(c)["decoys_remaining"]==3
    attack_calls=list(calls)
    result=answer(room,choice)
    assert not result["hit"]
    assert [(n,s) for n,s in calls if s==20]==attack_calls
    assert sum(s==6 for n,s in calls)==(choice=="decline")
    assert image(c)["decoys_remaining"]==(3 if choice=="accept" else 2)


def test_decoy_snapshot_keeps_old_threshold_after_live_changes(monkeypatch):
    from app.rule_library import library, Library

    room,c,enemy=setup("mirror-image")
    mirrors(room,c)
    changed=copy.deepcopy(library().snapshot())
    spec=next(m for m in changed["pack"]["mechanics"] if m["id"]=="spell.mirror_image.decoys")
    spec["decoys"]["intercept_at_least"]=6
    replacement=Library.from_snapshot(changed)
    monkeypatch.setattr(runtime,"library",lambda:replacement)
    monkeypatch.setattr(rules.dice,"roll_dice",lambda n,s:[20 if s==20 else 3]*n)
    assert not attack(room,c,enemy)["hit"] and image(c)["decoys_remaining"]==2


def test_improved_war_magic_reuses_mirrors_but_excludes_bonus_action_vigor():
    room,c,enemy=setup("mirror-image","fighter",19,"eldritch-knight")
    c["dnd"]["prepared"].append("arcane-vigor")
    before=copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(room,c,"feature",feature="improved_war_magic",parameters=dict(spell="arcane-vigor",slot=2))
    assert room==before
    command(room,c,"feature",feature="improved_war_magic",parameters=dict(spell="mirror-image",slot=2))
    assert image(c)["decoys_remaining"]==3
    assert room["combat"]["budgets"][c["id"]]["attacks"]==1


def test_save_spell_damage_does_not_consume_mirrors(monkeypatch):
    room,c,enemy=setup("mirror-image")
    mirrors(room,c)
    enemy["dnd"].update(prepared=["thunderclap"],spellcasting="int",rule_grants=["spell.thunderclap"])
    dice(monkeypatch,1)
    turn(room,enemy)
    before=c["hp"]
    command(room,enemy,"cast",spell="thunderclap")
    assert c["hp"]<before and image(c)["decoys_remaining"]==3


def test_blocked_healing_still_consumes_vigor_dice(monkeypatch):
    from app.rule_constraints import blocked
    room,c,enemy=setup("chill-touch")
    c["dnd"]["prepared"].append("arcane-vigor")
    enemy["dnd"].update(prepared=["chill-touch"],spellcasting="int",rule_grants=["spell.chill_touch"])
    dice(monkeypatch,20)
    turn(room,enemy)
    command(room,enemy,"cast",spell="chill-touch",targets=[c["id"]])
    assert blocked(c,"healing")
    turn(room,c)
    hp=c["hp"]
    vigor(room,c)
    assert c["hp"]==hp and c["dnd"]["hit_dice"]==0
