"""Recipient activity, perception exceptions, and independent invisibility grants."""

import copy
import json
import pytest
from app import dnd2024 as dnd, inventory, rules, tactical, rule_runtime as runtime
from app import rule_conditions, common_actions
from app.rule_context import room_scope
from app.rule_effects import end
from app.rule_state_validation import restore
from test_wizard_persistent_spells import setup, turn, dice
from test_battle_improvements import command, fallen
from test_wizard_blur import sense, fog
from test_reaction_spells import answer


@pytest.fixture(autouse=True)
def snapshots(tmp_path,monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA",str(tmp_path))


def prepare(spell="invisibility",cls="wizard",level=7,subclass=None):
    room,c,enemy=setup(spell,cls,level,subclass)
    inventory.add(room,inventory.items(c),"phb-f40c9eecac07",1)
    c["dnd"]["spellcasting"]="int"
    dnd.refresh(c)
    return room,c,enemy


def cast(room,c,spell="invisibility",targets=None,rank=None):
    return command(room,c,"cast",spell=spell,slot_level=rank or (4 if spell=="greater-invisibility" else 2),targets=targets or [c["id"]])


def grants(c):
    return [e for e in c["dnd"]["effects"] if e.get("type")=="rule_condition" and e.get("condition")=="invisible"]


def ally(room):
    other=fallen(room,x=1,y=2)
    other["hp"]=10
    other["conditions"]=[]
    return other


def ally_caster(room):
    other=ally(room)
    other["dnd"].update(class_id="wizard",level=7,spellcasting="int",prepared=["greater-invisibility","invisibility"],slots=dnd.slots("wizard",7))
    dnd.refresh(other)
    inventory.add(room,inventory.items(other),"phb-f40c9eecac07",1)
    return other


@pytest.mark.parametrize("spell",["invisibility","greater-invisibility"])
@pytest.mark.parametrize("cls,level,subclass",[("wizard",7,None),("fighter",19,"eldritch-knight")])
def test_shared_touch_spell_with_concentration_and_paid_action_slot(spell,cls,level,subclass):
    room,c,enemy=prepare(spell,cls,level,subclass)
    rank=4 if spell=="greater-invisibility" else 2
    before=c["dnd"]["slots"][str(rank)]["remaining"]
    result=cast(room,c,spell)
    assert result["definition_id"]=="spell."+spell.replace("-","_")
    assert c["conditions"]==["invisible"] and len(grants(c))==1
    assert c["dnd"]["concentration"]["cast_id"]==grants(c)[0]["cast_id"]
    assert c["dnd"]["slots"][str(rank)]["remaining"]==before-1
    assert room["combat"]["budgets"][c["id"]]["action"]==0
    assert not tactical.can_see(room,enemy["id"],c["id"])


@pytest.mark.parametrize("rank",[2,3,4])
def test_invisibility_upcast_and_each_recipient_ends_independently(rank,monkeypatch):
    room,c,enemy=prepare()
    other=ally(room)
    selected=[c["id"],other["id"],enemy["id"]][:rank-1]
    cast(room,c,targets=selected,rank=rank)
    dice(monkeypatch,1)
    turn(room,c)
    command(room,c,"attack",target_id=enemy["id"],weapon=c["dnd"]["weapons"][0])
    assert not grants(c) and "invisible" not in c["conditions"]
    for key in selected[1:]: assert "invisible" in dnd.actor(room,key)["conditions"]
    assert bool(c["dnd"]["concentration"]) is (rank>2)


@pytest.mark.parametrize("natural",[1,10,20])
def test_first_attack_keeps_advantage_then_ends_even_on_miss(natural,monkeypatch):
    room,c,enemy=prepare()
    cast(room,c)
    dice(monkeypatch,natural)
    turn(room,c)
    result=command(room,c,"attack",target_id=enemy["id"],weapon=c["dnd"]["weapons"][0])
    assert result["attack"]["advantage"]
    assert "invisible" not in c["conditions"] and not grants(c)
    turn(room,c)
    result=command(room,c,"attack",target_id=enemy["id"],weapon=c["dnd"]["weapons"][0])
    assert not result["attack"]["advantage"]


@pytest.mark.parametrize("spell",["invisibility","greater-invisibility"])
def test_spell_attack_first_roll_advantage_and_normal_invisibility_ends(spell,monkeypatch):
    room,c,enemy=prepare(spell)
    cast(room,c,spell)
    c["dnd"]["prepared"].append("fire-bolt")
    room["combat"]["positions"][enemy["id"]]=dict(x=5,y=1)
    dice(monkeypatch,10)
    turn(room,c)
    result=command(room,c,"cast",spell="fire-bolt",targets=[enemy["id"]])
    rolled=next(row["result"] for row in result["trace"] if row["type"]=="test")
    assert rolled["advantage"]
    assert ("invisible" in c["conditions"]) is (spell=="greater-invisibility")


def test_nondamaging_spell_ends_invisibility_but_not_newly_cast_invisibility():
    room,c,enemy=prepare()
    cast(room,c)
    c["dnd"]["prepared"].append("false-life")
    turn(room,c)
    command(room,c,"cast",spell="false-life",slot_level=1)
    assert not grants(c) and "invisible" not in c["conditions"]


@pytest.mark.parametrize("spell,seconds",[("invisibility",3600),("greater-invisibility",60)])
def test_duration_json_restore_and_concentration_loss(spell,seconds):
    room,c,enemy=prepare(spell)
    cast(room,c,spell)
    restored=json.loads(json.dumps(room));restore(restored)
    assert grants(dnd.actor(restored,c["id"]))
    room["combat"]["active"]=False
    room["elapsed_hours"]=room.get("elapsed_hours",0)+(seconds+1)/3600
    runtime.expire(room)
    assert "invisible" not in c["conditions"] and not grants(c)
    rc=dnd.actor(restored,c["id"])
    dnd.drop_concentration(restored,rc)
    assert not grants(rc) and "invisible" not in rc["conditions"]


@pytest.mark.parametrize("failure",["materials","range","targets","silence","no_slot","no_action"])
def test_illegal_invisibility_cast_is_atomic(failure):
    room,c,enemy=prepare()
    targets=[c["id"]]
    if failure=="materials": c["dnd"]["inventory"]=[i for i in inventory.items(c) if i["definition_id"]!="phb-f40c9eecac07"]
    if failure=="range":
        room["combat"]["positions"][enemy["id"]]=dict(x=10,y=1);targets=[enemy["id"]]
    if failure=="targets": targets=[c["id"],enemy["id"]]
    if failure=="silence": c["dnd"]["effects"].append(dict(type="silence"))
    if failure=="no_slot": c["dnd"]["slots"]["2"]["remaining"]=0
    if failure=="no_action": room["combat"]["budgets"][c["id"]]["action"]=0
    before=copy.deepcopy(room)
    with pytest.raises(ValueError): cast(room,c,targets=targets)
    assert room==before


@pytest.mark.parametrize("kind,bypasses",[("blindsight",True),("truesight",True),("darkvision",False),("tremorsense",False)])
def test_invisibility_attack_modifiers_respect_perceiving_defender(kind,bypasses,monkeypatch):
    room,c,enemy=prepare("greater-invisibility")
    cast(room,c,"greater-invisibility")
    sense(room,enemy,kind,10)
    dice(monkeypatch,10)
    turn(room,c)
    result=command(room,c,"attack",target_id=enemy["id"],weapon=c["dnd"]["weapons"][0])
    assert result["attack"]["advantage"] is not bypasses


def test_invisible_target_seen_by_truesight_has_no_defensive_disadvantage(monkeypatch):
    room,c,enemy=prepare("greater-invisibility")
    cast(room,c,"greater-invisibility")
    sense(room,enemy,"truesight",10)
    enemy["dnd"]["enemy_range"]=[5,5]
    dice(monkeypatch,10)
    turn(room,enemy)
    result=command(room,enemy,"attack",target_id=c["id"],weapon=enemy["dnd"]["weapons"][0])
    assert not result["attack"]["disadvantage"]


def test_nonattack_damage_from_delayed_spell_ends_invisibility(monkeypatch):
    room,c,enemy=prepare("acid-arrow")
    c["dnd"]["prepared"].append("invisibility")
    dice(monkeypatch,20)
    command(room,c,"cast",spell="acid-arrow",slot_level=2,targets=[enemy["id"]])
    turn(room,c);cast(room,c)
    turn(room,enemy,"turn_end")
    assert not grants(c) and "invisible" not in c["conditions"]


def test_damage_requires_real_positive_damage_and_correct_source(monkeypatch):
    room,c,enemy=prepare()
    cast(room,c)
    dnd.damage(room,enemy,0,"fire",damage_source=c)
    assert grants(c)
    dnd.damage(room,enemy,1,"fire",damage_source=enemy)
    assert grants(c)
    enemy["dnd"]["temp_hp"]=10
    dnd.damage(room,enemy,1,"fire",damage_source=c)
    assert not grants(c) and "invisible" not in c["conditions"]


@pytest.mark.parametrize("order",["hide_first","spell_first"])
def test_hiding_and_magic_have_separate_invisibility_sources(order):
    room,c,enemy=prepare("greater-invisibility")
    if order=="hide_first":
        common_actions.effect(c,"hiding",dc=20,preserve_invisible=False)
        dnd.add_condition(room,c,"invisible")
    cast(room,c,"greater-invisibility")
    if order=="spell_first":
        # The actual Hide command supplies this native-only preservation flag.
        common_actions.effect(c,"hiding",dc=20,preserve_invisible=False)
    common_actions.break_hide(room,c,"测试")
    assert grants(c) and "invisible" in c["conditions"]
    dnd.drop_concentration(room,c)
    assert "invisible" not in c["conditions"]


def test_magic_ends_while_hidden_then_revealing_does_not_leave_ghost_invisibility():
    room,c,enemy=prepare("greater-invisibility")
    common_actions.effect(c,"hiding",dc=20,preserve_invisible=False)
    dnd.add_condition(room,c,"invisible")
    other=ally_caster(room)
    turn(room,other);cast(room,other,"greater-invisibility",targets=[c["id"]])
    dnd.drop_concentration(room,other)
    assert "invisible" in c["conditions"]
    common_actions.break_hide(room,c,"测试")
    assert "invisible" not in c["conditions"]


def test_native_invisibility_preserved_after_spell_ends():
    room,c,enemy=prepare("greater-invisibility")
    c["conditions"].append("invisible")
    cast(room,c,"greater-invisibility")
    dnd.drop_concentration(room,c)
    assert "invisible" in c["conditions"]


def test_greater_invisibility_and_ordinary_from_different_casters_remain_independent(monkeypatch):
    room,c,enemy=prepare()
    other=ally(room)
    other["dnd"].update(class_id="wizard",level=7,spellcasting="int",prepared=["greater-invisibility"],slots=dnd.slots("wizard",7))
    dnd.refresh(other)
    cast(room,c)
    turn(room,other);cast(room,other,"greater-invisibility",targets=[c["id"]])
    assert len(grants(c))==2
    dice(monkeypatch,10);turn(room,c)
    command(room,c,"attack",target_id=enemy["id"],weapon=c["dnd"]["weapons"][0])
    assert len(grants(c))==1 and "invisible" in c["conditions"]
    dnd.drop_concentration(room,other)
    assert "invisible" not in c["conditions"]


@pytest.mark.parametrize("bad",[[],["damage_dealt"],["spell_cast","attack_roll","damage_dealt"],"attack_roll"])
def test_restore_rejects_forged_recipient_ending_rules(bad):
    room,c,enemy=prepare();cast(room,c)
    grants(c)[0]["ends_on"]=bad
    with pytest.raises(ValueError): restore(json.loads(json.dumps(room)))


def test_restore_rejects_deleted_ending_rules():
    room,c,enemy=prepare();cast(room,c)
    grants(c)[0].pop("ends_on")
    with pytest.raises(ValueError): restore(json.loads(json.dumps(room)))


def test_suppression_resumes_and_activity_ends_suppressed_invisibility(monkeypatch):
    room,c,enemy=prepare();cast(room,c)
    state=grants(c)[0];state["suppressed"]=True
    rule_conditions.sync(room,c)
    assert "invisible" not in c["conditions"]
    state.pop("suppressed");rule_conditions.sync(room,c)
    assert "invisible" in c["conditions"]
    state["suppressed"]=True;rule_conditions.sync(room,c)
    dice(monkeypatch,1);turn(room,c)
    command(room,c,"attack",target_id=enemy["id"],weapon=c["dnd"]["weapons"][0])
    assert not grants(c)


def test_initiative_advantage_while_invisible(monkeypatch):
    room,c,enemy=prepare();cast(room,c)
    dice(monkeypatch,10)
    with room_scope(room):
        result=dnd.d20(c,"dex","check",initiative=True)
    assert result["advantage"] and grants(c)


def test_mapless_spell_attack_and_visible_sense_exception(monkeypatch):
    room,c,enemy=prepare("greater-invisibility")
    cast(room,c,"greater-invisibility")
    room["combat"].pop("map");room["combat"].pop("positions")
    c["dnd"]["prepared"].append("fire-bolt")
    dice(monkeypatch,10)
    turn(room,c)
    result=command(room,c,"cast",spell="fire-bolt",targets=[enemy["id"]])
    assert next(r["result"] for r in result["trace"] if r["type"]=="test")["advantage"]
    enemy["dnd"]["senses"]={"truesight":10}
    turn(room,c)
    result=command(room,c,"cast",spell="fire-bolt",targets=[enemy["id"]])
    assert not next(r["result"] for r in result["trace"] if r["type"]=="test")["advantage"]


def test_opportunity_attack_visibility_exception_for_invisibility():
    room,c,enemy=prepare("greater-invisibility");cast(room,c,"greater-invisibility")
    enemy["dnd"]["enemy_range"]=[5,5]
    source=room["combat"]["positions"][c["id"]]
    assert enemy["id"] not in tactical.reaction_candidates(room,c,source,dict(x=0,y=3),())
    enemy["dnd"]["senses"]={"blindsight":10}
    assert enemy["id"] in tactical.reaction_candidates(room,c,source,dict(x=0,y=3),())


@pytest.mark.parametrize("spell",["invisibility","greater-invisibility"])
def test_improved_war_magic_spell_rank_and_shared_invisibility(spell):
    room,c,enemy=prepare(spell,"fighter",19,"eldritch-knight")
    args=dict(spell=spell,slot=2 if spell=="invisibility" else 4)
    before=copy.deepcopy(room)
    if spell=="greater-invisibility":
        with pytest.raises(ValueError): command(room,c,"feature",feature="improved_war_magic",targets=[c["id"]],parameters=args)
        assert room==before
    else:
        command(room,c,"feature",feature="improved_war_magic",targets=[c["id"]],parameters=args)
        assert grants(c) and room["combat"]["budgets"][c["id"]]["attacks"]==1


def test_hiding_after_magic_uses_actual_hide_action_without_preserving_expired_magic(monkeypatch):
    room,c,enemy=prepare("greater-invisibility")
    cast(room,c,"greater-invisibility")
    dice(monkeypatch,20);turn(room,c)
    # The fog supplies Hide's environmental requirement; invisibility alone does not.
    fog(room,room["combat"]["positions"][c["id"]])
    command(room,c,"action",action="hide")
    hiding=next(e for e in c["dnd"]["effects"] if e.get("type")=="hiding")
    assert not hiding["preserve_invisible"]
    dnd.drop_concentration(room,c)
    assert "invisible" in c["conditions"]
    common_actions.break_hide(room,c,"测试")
    assert "invisible" not in c["conditions"]


@pytest.mark.parametrize("choice",["accept","decline"])
def test_attack_reaction_resume_preserves_first_invisible_roll_and_ends_once(choice,monkeypatch):
    room,c,enemy=prepare();cast(room,c)
    enemy["dnd"].update(prepared=["shield"],spellcasting="int",rule_grants=["spell.shield"],slots=dnd.slots("wizard",3))
    enemy["ac"]=12
    calls=[]
    def roll(n,s):
        calls.append((n,s));return [min(10,s)]*n
    monkeypatch.setattr(rules.dice,"roll_dice",roll)
    turn(room,c)
    result=command(room,c,"attack",target_id=enemy["id"],weapon=c["dnd"]["weapons"][0])
    assert result["waiting_for_rule_decision"] and grants(c)
    count=len([x for x in calls if x[1]==20])
    result=answer(room,choice)
    assert result["attack"]["advantage"] and not grants(c)
    assert len([x for x in calls if x[1]==20])==count


@pytest.mark.parametrize("sees",[False,True])
def test_counterspell_requires_seeing_invisible_caster_and_interruption_ends_invisibility(sees,monkeypatch):
    room,c,enemy=prepare();cast(room,c)
    c["dnd"]["prepared"].append("fire-bolt")
    enemy["dnd"].update(prepared=["counterspell"],spellcasting="int",rule_grants=["spell.counterspell"],slots=dnd.slots("wizard",5))
    room["combat"]["positions"][enemy["id"]]=dict(x=5,y=1)
    if sees: enemy["dnd"]["senses"]={"truesight":60}
    dice(monkeypatch,1);turn(room,c)
    result=command(room,c,"cast",spell="fire-bolt",targets=[enemy["id"]])
    assert bool(result.get("waiting_for_rule_decision")) is sees
    if sees:
        assert grants(c)
        result=answer(room,"accept")
        assert result["interrupted"]
    assert not grants(c) and "invisible" not in c["conditions"]


def test_snapshot_ending_rules_pinned_across_library_changes(monkeypatch):
    from app.rule_library import library,Library
    room,c,enemy=prepare();cast(room,c)
    changed=copy.deepcopy(library().snapshot())
    definition=next(d for d in changed["pack"]["definitions"] if d["id"]=="spell.invisibility")
    definition["programs"][0]["steps"][1]["steps"][0]["ends_on"]=["damage_dealt"]
    replacement=Library.from_snapshot(changed)
    monkeypatch.setattr(runtime,"library",lambda:replacement)
    dice(monkeypatch,1);turn(room,c)
    command(room,c,"attack",target_id=enemy["id"],weapon=c["dnd"]["weapons"][0])
    assert not grants(c)


def test_component_pouch_not_consumed_and_cannot_replace_consumed_material():
    from app.rule_mechanics import Materials
    from app.rule_actions import components
    from app.rule_runtime import Execution
    from app.rule_library import library
    room,c,enemy=prepare()
    count=sum(i["quantity"] for i in inventory.items(c) if i["definition_id"]=="phb-f40c9eecac07")
    cast(room,c)
    assert sum(i["quantity"] for i in inventory.items(c) if i["definition_id"]=="phb-f40c9eecac07")==count
    definition=library().require("spell.invisibility")
    spec=library().mechanics[definition.mechanic_ids[0]].model_dump(mode="json")
    spec["requirements"][0].update(consumed=True,allow_focus=False)
    ex=Execution(room,c,definition,{},library())
    with pytest.raises(ValueError): components(ex,Materials.model_validate(spec))


def test_greater_invisibility_rejects_occupied_somatic_hands_atomically():
    room,c,enemy=prepare("greater-invisibility")
    first=inventory.add(room,inventory.items(c),"longsword",1)[0]
    second=inventory.add(room,inventory.items(c),"dagger",1)[0]
    c["dnd"].setdefault("equipment_slots",{}).update(main_hand=first,off_hand=second)
    before=copy.deepcopy(room)
    with pytest.raises(ValueError): cast(room,c,"greater-invisibility")
    assert room==before


def test_invisibility_pouch_still_requires_a_hand_to_handle_materials():
    room,c,enemy=prepare()
    first=inventory.add(room,inventory.items(c),"longsword",1)[0]
    second=inventory.add(room,inventory.items(c),"dagger",1)[0]
    c["dnd"].setdefault("equipment_slots",{}).update(main_hand=first,off_hand=second)
    before=copy.deepcopy(room)
    with pytest.raises(ValueError): cast(room,c)
    assert room==before


def test_outside_combat_invisibility_with_materials():
    room,c,enemy=prepare()
    room["combat"].pop("map");room["combat"].pop("positions")
    room["combat"]["active"]=False
    cast(room,c)
    assert "invisible" in c["conditions"] and grants(c)


def test_readied_release_is_not_a_new_cast_for_recipient_activity(monkeypatch):
    from app import rule_decisions
    room,c,enemy=prepare()
    other=ally_caster(room)
    other["owner"]="host"
    other["dnd"]["armor"]="none"
    dnd.refresh(other)
    c["dnd"]["prepared"].append("mage-armor")
    command(room,c,"action",action="ready",target_id=other["id"],
            parameters=dict(trigger="attack",response="spell",spell="mage-armor",slot=1))
    turn(room,other);cast(room,other,targets=[c["id"]])
    assert grants(c) and c["dnd"].get("readied_action")
    room["combat"]["positions"][enemy["id"]]=dict(x=2,y=2)
    dice(monkeypatch,1);turn(room,other)
    result=command(room,other,"attack",target_id=enemy["id"],weapon=other["dnd"]["weapons"][0])
    assert result["waiting_for_rule_decision"]
    while rule_decisions.pending(room):
        answer(room,"accept")
    assert not c["dnd"].get("readied_action")
    assert room["combat"]["budgets"][c["id"]]["reaction"]==0
    assert grants(c) and "invisible" in c["conditions"]
