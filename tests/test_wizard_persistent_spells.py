"""2024 ground hazards, delayed acid, and cast-owned Witch Bolt actions."""

import copy
import json
import pytest
from app import dnd2024 as dnd, rules, tactical, rule_runtime as runtime, battle_preview
from app import rule_ongoing, rule_world
from app import battlefield as grid
from app.rule_library import library
from app.rule_state_validation import restore as validate_state
from app.class_abilities import options
from test_class_abilities import build
from test_battle_improvements import command


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def setup(spell, cls="wizard", level=7, subclass=None):
    room,c,enemy=build(cls,level,subclass)
    room["host"]="host"
    room["combat"]["map"]=grid.validate(dict(width=24,height=12,obstacles=[],
        regions=[dict(id="ground",name="平地",runs=[[y,0,24] for y in range(12)],elevation_ft=0)]))
    c["dnd"]["prepared"]=[spell]
    return room,c,enemy


def dice(monkeypatch, attack=10):
    monkeypatch.setattr(rules.dice,"roll_dice",lambda n,sides:[min(attack,sides) if sides==20 else sides]*n)


def turn(room,c,event="turn_start"):
    room["combat"]["serial"]+=1
    room["combat"]["index"]=room["combat"]["order"].index(c["id"])
    room["combat"]["budgets"][c["id"]]=dnd.budget(c)
    runtime.on_turn(room,event,c["id"])


def cast(room,c,enemy,spell,rank=1):
    return command(room,c,"cast",spell=spell,slot_level=rank,targets=[enemy["id"]])


@pytest.mark.parametrize("rank",[2,4])
def test_acid_arrow_hit_upcast_and_delayed_damage_once(rank,monkeypatch):
    room,c,enemy=setup("acid-arrow")
    dice(monkeypatch)
    enemy["ac"]=5
    hp=enemy["hp"]
    cast(room,c,enemy,"acid-arrow",rank)
    assert hp-enemy["hp"]==(rank+2)*4
    assert list(rule_ongoing.states(room))
    before=enemy["hp"]
    turn(room,enemy,"turn_end")
    assert before-enemy["hp"]==rank*4
    assert not list(rule_ongoing.states(room))
    runtime.on_turn(room,"turn_end",enemy["id"])
    assert before-enemy["hp"]==rank*4


def test_acid_arrow_critical_only_doubles_initial_damage(monkeypatch):
    room,c,enemy=setup("acid-arrow")
    dice(monkeypatch,20)
    hp=enemy["hp"]
    cast(room,c,enemy,"acid-arrow",2)
    assert hp-enemy["hp"]==32
    turn(room,enemy,"turn_end")
    assert hp-enemy["hp"]==40


def test_acid_arrow_miss_halves_initial_and_never_installs_delay(monkeypatch):
    room,c,enemy=setup("acid-arrow")
    dice(monkeypatch,1)
    hp=enemy["hp"]
    cast(room,c,enemy,"acid-arrow",2)
    assert hp-enemy["hp"]==8
    assert not list(rule_ongoing.states(room))
    turn(room,enemy,"turn_end")
    assert hp-enemy["hp"]==8


@pytest.mark.parametrize("cls,level,subclass", [("wizard",7,None),("fighter",19,"eldritch-knight")])
def test_melf_acid_arrow_alias_reuses_shared_damage_and_delayed_program(cls,level,subclass,monkeypatch):
    room,c,enemy=setup("melf-s-acid-arrow",cls,level,subclass)
    dice(monkeypatch,10)
    enemy["ac"]=5
    hp=enemy["hp"]
    result=cast(room,c,enemy,"melf-s-acid-arrow",2)
    assert result["definition_id"]=="spell.acid_arrow"
    assert library().alias("cast","melf-s-acid-arrow")==library().alias("cast","acid-arrow")
    assert hp-enemy["hp"]==16
    turn(room,enemy,"turn_end")
    assert hp-enemy["hp"]==24


def test_delayed_acid_is_not_concentration_or_limited_to_original_range(monkeypatch):
    room,c,enemy=setup("acid-arrow")
    dice(monkeypatch,20)
    cast(room,c,enemy,"acid-arrow",2)
    dnd.drop_concentration(room,c)
    room["combat"]["positions"][c["id"]]=dict(x=23,y=11)
    before=enemy["hp"]
    turn(room,enemy,"turn_end")
    assert before-enemy["hp"]==8


def test_delayed_acid_can_be_ended_and_outside_combat_clock_cleans_state(monkeypatch):
    from app.rule_effects import end
    room,c,enemy=setup("acid-arrow")
    dice(monkeypatch,20)
    cast(room,c,enemy,"acid-arrow",2)
    holder,state=next(rule_ongoing.states(room))
    before=enemy["hp"]
    end(room,state["id"])
    turn(room,enemy,"turn_end")
    assert enemy["hp"]==before
    turn(room,c)
    cast(room,c,enemy,"acid-arrow",2)
    before=enemy["hp"]
    room["combat"]["active"]=False
    room["elapsed_hours"]=room.get("elapsed_hours",0)+1/600
    runtime.expire(room)
    assert not list(rule_ongoing.states(room))
    assert enemy["hp"]==before-8


@pytest.mark.parametrize("attack",[1,10,20])
def test_witch_bolt_miss_still_links_and_pulse_never_attacks_or_upcasts(attack,monkeypatch):
    room,c,enemy=setup("witch-bolt")
    enemy["ac"]=5
    dice(monkeypatch,attack)
    hp=enemy["hp"]
    cast(room,c,enemy,"witch-bolt",3)
    assert hp-enemy["hp"]==(0 if attack==1 else 96 if attack==20 else 48)
    assert c["dnd"]["concentration"] and list(rule_ongoing.states(room))
    slots=copy.deepcopy(c["dnd"]["slots"])
    turn(room,c)
    before=enemy["hp"]
    # A follow-up has no attack roll, verbal components, or spell-declared event.
    c["dnd"]["effects"].append(dict(type="silence"))
    def pulse_dice(n,sides):
        assert sides==12
        return [sides]*n
    monkeypatch.setattr(rules.dice,"roll_dice",pulse_dice)
    result=command(room,c,"feature",feature="witch_bolt_pulse")
    assert enemy["hp"]==before-12 and c["dnd"]["slots"]==slots
    assert room["combat"]["budgets"][c["id"]]["bonus"]==0
    assert not result.get("interrupted")


def test_witch_bolt_cannot_pulse_during_cast_turn_or_without_link(monkeypatch):
    room,c,enemy=setup("witch-bolt")
    dice(monkeypatch)
    before=copy.deepcopy(room)
    with pytest.raises(ValueError,match="尚未获得"):
        command(room,c,"feature",feature="witch_bolt_pulse")
    assert room==before
    cast(room,c,enemy,"witch-bolt")
    before=copy.deepcopy(room)
    with pytest.raises(ValueError,match="施法后的回合"):
        command(room,c,"feature",feature="witch_bolt_pulse")
    assert room==before
    rows=options(room,c)
    pulse=next(o for o in rows if o["id"]=="witch_bolt_pulse")
    assert not pulse["available"]


@pytest.mark.parametrize("reason",["concentration","distance","cover","duration"])
def test_witch_bolt_link_ends_for_each_source_condition(reason,monkeypatch):
    room,c,enemy=setup("witch-bolt")
    dice(monkeypatch)
    cast(room,c,enemy,"witch-bolt")
    if reason=="concentration": dnd.drop_concentration(room,c)
    elif reason=="distance":
        before=room["combat"]["positions"][enemy["id"]]
        room["combat"]["positions"][enemy["id"]]=dict(x=15,y=8)
        rule_world.moved(room,enemy["id"],before,dict(x=15,y=8),teleport=True)
        assert not c["dnd"]["concentration"]
        # Returning to range does not restore a broken link.
        room["combat"]["positions"][enemy["id"]]=before
    elif reason=="cover":
        room["combat"]["positions"][enemy["id"]]=dict(x=4,y=1)
        terrain=room["combat"]["map"]
        terrain["obstacles"].append(dict(id="cover",kind="wall",**{"from":dict(x=18,y=0),"to":dict(x=18,y=15)}))
        room["combat"]["map"]=grid.validate(terrain)
    else: room["elapsed_hours"]=room.get("elapsed_hours",0)+1/60
    runtime.expire(room)
    assert not list(rule_ongoing.states(room)) and not c["dnd"]["concentration"]
    assert not any(o["id"]=="witch_bolt_pulse" for o in options(room,c))


def test_witch_bolt_action_cannot_retarget_or_spend_unavailable_bonus(monkeypatch):
    room,c,enemy=setup("witch-bolt")
    dice(monkeypatch)
    cast(room,c,enemy,"witch-bolt")
    turn(room,c)
    before=copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(room,c,"feature",feature="witch_bolt_pulse",parameters={"recipient":[c["id"]]})
    assert room==before
    room["combat"]["budgets"][c["id"]]["bonus"]=0
    before=copy.deepcopy(room)
    with pytest.raises(ValueError,match="附赠动作"):
        command(room,c,"feature",feature="witch_bolt_pulse")
    assert room==before


@pytest.mark.parametrize("cls,level,subclass",[("wizard",7,None),("fighter",18,"eldritch-knight")])
def test_shared_witch_bolt_after_war_magic_and_ordinary_cast(cls,level,subclass,monkeypatch):
    room,c,enemy=setup("witch-bolt",cls,level,subclass)
    dice(monkeypatch)
    if cls=="fighter":
        command(room,c,"feature",feature="improved_war_magic",targets=[enemy["id"]],parameters=dict(spell="witch-bolt",slot=1))
    else: cast(room,c,enemy,"witch-bolt")
    turn(room,c)
    hp=enemy["hp"]
    command(room,c,"feature",feature="witch_bolt_pulse")
    assert enemy["hp"]==hp-12


def test_ongoing_effect_survives_json_and_rejects_tampered_recipient(monkeypatch):
    room,c,enemy=setup("witch-bolt")
    dice(monkeypatch)
    cast(room,c,enemy,"witch-bolt")
    restored=json.loads(json.dumps(room))
    validate_state(restored)
    hero=restored["characters"][0]
    state=next(rule_ongoing.states(restored))[1]
    state["target"]=hero["id"]
    with pytest.raises(ValueError,match="接收者"):
        validate_state(restored)


def test_grease_creation_entry_end_turn_and_duration(monkeypatch):
    room,c,enemy=setup("grease")
    dice(monkeypatch,1)
    point=dict(x=5,y=1)
    room["combat"]["positions"][enemy["id"]]=point
    command(room,c,"cast",spell="grease",target_point=point)
    assert "prone" in enemy["conditions"] and not c["dnd"]["concentration"]
    zone=room["rule_runtime"]["zones"][0]
    assert zone["definition_id"]=="spell.grease"
    assert rule_world.movement_cost(room,dict(x=4,y=1),point,enemy["id"])==2
    dnd.add_condition(room,enemy,"prone",True)
    turn(room,enemy,"turn_start")
    assert "prone" not in enemy["conditions"]
    runtime.on_turn(room,"turn_end",enemy["id"])
    assert "prone" in enemy["conditions"]
    dnd.add_condition(room,enemy,"prone",True)
    runtime.on_turn(room,"turn_end",enemy["id"])
    assert "prone" not in enemy["conditions"]  # Re-observing one turn does not reroll.
    outside=dict(x=8,y=1)
    room["combat"]["positions"][enemy["id"]]=outside
    rule_world.moved(room,enemy["id"],point,outside)
    assert "prone" not in enemy["conditions"]
    room["combat"]["positions"][enemy["id"]]=point
    rule_world.moved(room,enemy["id"],outside,point,forced=True)
    assert "prone" in enemy["conditions"]
    room["elapsed_hours"]=room.get("elapsed_hours",0)+1/60
    runtime.expire(room)
    assert not room["rule_runtime"]["zones"]
    # Expiring grease does not stand a fallen creature up.
    assert "prone" in enemy["conditions"]


def test_grease_success_and_airborne_targets_are_safe_and_preview_matches(monkeypatch):
    room,c,enemy=setup("grease")
    dice(monkeypatch,20)
    point=room["combat"]["positions"][enemy["id"]]
    command(room,c,"cast",spell="grease",target_point=point)
    assert "prone" not in enemy["conditions"]
    turn(room,c)
    dice(monkeypatch,1)
    enemy["dnd"]["psi_air"]={"elevation_ft":5}
    preview=battle_preview.preview(room,c["id"],tactical.turn_id(room),"cast",spell="grease",slot_level=1,to=point)
    assert enemy["id"] not in preview["targets"]
    command(room,c,"cast",spell="grease",target_point=point)
    assert "prone" not in enemy["conditions"]
    turn(room,enemy,"turn_end")
    assert "prone" not in enemy["conditions"]


def test_grease_out_of_range_rejection_does_not_spend_or_create_zone(monkeypatch):
    room,c,enemy=setup("grease")
    before=copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(room,c,"cast",spell="grease",target_point=dict(x=15,y=8))
    assert room==before


def test_witch_bolt_can_skip_a_turn_and_survive_another_slotted_spell(monkeypatch):
    room,c,enemy=setup("witch-bolt")
    dice(monkeypatch)
    cast(room,c,enemy,"witch-bolt")
    turn(room,c)
    turn(room,enemy)
    turn(room,c)
    c["dnd"]["prepared"].append("magic-missile")
    cast(room,c,enemy,"magic-missile")
    before=enemy["hp"]
    command(room,c,"feature",feature="witch_bolt_pulse")
    assert enemy["hp"]==before-12


def test_delayed_acid_resistance_and_immunity_apply_to_each_damage_event(monkeypatch):
    room,c,enemy=setup("acid-arrow")
    dice(monkeypatch)
    enemy["ac"]=5
    enemy["dnd"]["resistances"]=["acid"]
    before=enemy["hp"]
    cast(room,c,enemy,"acid-arrow",2)
    assert enemy["hp"]==before-8
    enemy["dnd"]["immunities"]=["acid"]
    turn(room,enemy,"turn_end")
    assert enemy["hp"]==before-8


def test_new_effect_contract_rejects_undeclared_source_and_free_form_continuation():
    from app.rule_contract_v2 import RulePack
    raw=library().pack.model_dump(mode="json")
    acid=next(m for m in raw["mechanics"] if m["id"]=="spell.acid_arrow.delayed")
    acid["source_definition_id"]="spell.nonexistent"
    with pytest.raises(ValueError,match="declared source"): RulePack.model_validate(raw)
    raw=library().pack.model_dump(mode="json")
    witch=next(m for m in raw["mechanics"] if m["id"]=="spell.witch_bolt.link")
    witch["continuation_program"]="unknown"
    with pytest.raises(ValueError,match="registered action"): RulePack.model_validate(raw)


def test_ongoing_callbacks_use_original_pinned_damage_after_template_refresh(monkeypatch):
    from app.rule_library import Library
    from app.rule_protocol import RuleIntent
    room,c,enemy=setup("witch-bolt")
    dice(monkeypatch)
    cast(room,c,enemy,"witch-bolt")
    turn(room,c)
    snapshot=copy.deepcopy(library().snapshot())
    d=next(d for d in snapshot["pack"]["definitions"] if d["id"]=="spell.witch_bolt")
    next(p for p in d["programs"] if p["id"]=="pulse")["steps"][0]["count"]={"type":"constant","value":9}
    newer=Library.from_snapshot(snapshot)
    token=runtime.active_library.set(newer)
    try:
        hp=enemy["hp"]
        payload=runtime.legacy_intent(room,c,"action.witch_bolt_pulse",{},newer)
        runtime.execute(room,payload,lib=newer)
        assert enemy["hp"]==hp-12
    finally: runtime.active_library.reset(token)


@pytest.mark.parametrize("spell,rank",[("acid-arrow",2),("witch-bolt",1)])
def test_lethal_initial_damage_does_not_leave_callback_on_a_corpse(spell,rank,monkeypatch):
    room,c,enemy=setup(spell)
    dice(monkeypatch,20)
    enemy["hp"]=1
    cast(room,c,enemy,spell,rank)
    assert enemy["dnd"]["death"]["dead"]
    assert not list(rule_ongoing.states(room)) and not c["dnd"]["concentration"]


def test_grease_skips_corpses_without_invalidating_area_cast(monkeypatch):
    room,c,enemy=setup("grease")
    dice(monkeypatch,1)
    enemy["hp"]=0
    enemy["dnd"]["death"]["dead"]=True
    command(room,c,"cast",spell="grease",target_point=room["combat"]["positions"][enemy["id"]])
    assert room["rule_runtime"]["zones"] and "prone" not in enemy["conditions"]


def test_initial_self_damage_cannot_recreate_broken_concentration(monkeypatch):
    room,c,enemy=setup("witch-bolt")
    for index,e in enumerate(room["combat"]["enemies"]):
        room["combat"]["positions"][e["id"]]=dict(x=10+index,y=8)
    calls=0
    def rolled(n,sides):
        nonlocal calls
        if sides==20:
            calls+=1
            return [20 if calls==1 else 1]*n
        return [sides]*n
    monkeypatch.setattr(rules.dice,"roll_dice",rolled)
    cast(room,c,c,"witch-bolt")
    assert c["hp"]<100 and not c["dnd"]["concentration"]
    assert not list(rule_ongoing.states(room))
