"""Touch attacks, damage-derived healing, and retargetable cast-owned actions."""

import copy
import json
import pytest
from app import dnd2024 as dnd, rule_runtime as runtime, rule_ongoing, rules, battlefield as grid
from app.rule_effects import end
from app.rule_state_validation import restore
from app.rule_library import library
from test_wizard_persistent_spells import setup, turn, dice
from test_battle_improvements import command
from test_reaction_spells import answer


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def prepare(cls="wizard", level=7, subclass=None):
    room,c,enemy=setup("vampiric-touch",cls,level,subclass)
    c["dnd"]["spellcasting"]="int"
    dnd.refresh(c)
    c["hp"]=20
    return room,c,enemy


def cast(room,c,enemy,rank=3):
    return command(room,c,"cast",spell="vampiric-touch",slot_level=rank,targets=[enemy["id"]])


def repeat(room,c,enemy):
    return command(room,c,"feature",feature="vampiric_touch_attack",targets=[enemy["id"]])


def hand(c):
    return next(e for e in c["dnd"]["effects"] if e.get("spec_id")=="spell.vampiric_touch.hand")


@pytest.mark.parametrize("cls,level,subclass",[("wizard",7,None),("sorcerer",7,None),("warlock",5,None),("fighter",13,"eldritch-knight")])
def test_shared_initial_touch_spends_action_and_slot_and_heals(cls,level,subclass,monkeypatch):
    room,c,enemy=prepare(cls,level,subclass)
    dice(monkeypatch)
    before=c["dnd"]["slots"]["3"]["remaining"]
    result=cast(room,c,enemy)
    assert result["definition_id"]=="spell.vampiric_touch"
    assert enemy["hp"]==982 and c["hp"]==29
    assert hand(c)["target"]==c["id"]
    assert c["dnd"]["concentration"]["cast_id"]==hand(c)["cast_id"]
    assert c["dnd"]["slots"]["3"]["remaining"]==before-1
    assert room["combat"]["budgets"][c["id"]]["action"]==0


@pytest.mark.parametrize("rank,attack,expected",[(3,1,0),(3,10,18),(3,20,36),(4,10,24),(4,20,48),(9,10,54)])
def test_upcast_critical_and_miss_keep_hand(rank,attack,expected,monkeypatch):
    room,c,enemy=prepare(level=17)
    dice(monkeypatch,attack)
    cast(room,c,enemy,rank)
    assert 1000-enemy["hp"]==expected
    assert c["hp"]==20+expected//2
    assert hand(c)


@pytest.mark.parametrize("kind,expected",[("resistances",9),("immunities",0),("vulnerabilities",36)])
def test_recovery_uses_final_necrotic_damage_and_rounds_down(kind,expected,monkeypatch):
    room,c,enemy=prepare()
    dice(monkeypatch)
    enemy["dnd"][kind]=["necrotic"]
    cast(room,c,enemy)
    assert 1000-enemy["hp"]==expected and c["hp"]==20+expected//2


@pytest.mark.parametrize("temp,hp",[(30,1000),(5,1000),(0,1)])
def test_damage_includes_temporary_hp_and_is_not_capped_to_remaining_hp(temp,hp,monkeypatch):
    room,c,enemy=prepare()
    dice(monkeypatch)
    enemy["dnd"]["temp_hp"]=temp
    enemy["hp"]=hp
    cast(room,c,enemy)
    assert c["hp"]==29
    assert enemy["dnd"]["temp_hp"]==max(0,temp-18)
    assert enemy["hp"]==max(0,hp-max(0,18-temp))


@pytest.mark.parametrize("blocked",[False,True])
def test_recovery_caps_hp_and_respects_healing_block(blocked,monkeypatch):
    room,c,enemy=prepare()
    c["hp"]=99
    dice(monkeypatch)
    if blocked:
        enemy["dnd"].update(prepared=["chill-touch"],spellcasting="int",rule_grants=["spell.chill_touch"])
        turn(room,enemy)
        dice(monkeypatch,20)
        command(room,enemy,"cast",spell="chill-touch",targets=[c["id"]])
        turn(room,c)
        dice(monkeypatch)
        from app.rule_constraints import blocked as healing_blocked
        assert healing_blocked(c,"healing")
    c["hp"]=99
    cast(room,c,enemy)
    assert c["hp"]==(99 if blocked else 100)


def test_next_turn_retargets_and_reuses_original_upcast_without_slot_or_recast(monkeypatch):
    room,c,enemy=prepare()
    dice(monkeypatch)
    cast(room,c,enemy,4)
    slots=copy.deepcopy(c["dnd"]["slots"])
    second=room["combat"]["enemies"][1]
    room["combat"]["positions"][second["id"]]=dict(x=1,y=2)
    enemy["dnd"]["death"]["dead"]=True
    enemy["hp"]=0
    room["combat"]["positions"][enemy["id"]]=dict(x=20,y=10)
    turn(room,c)
    state=copy.deepcopy(hand(c))
    before=second["hp"]
    result=repeat(room,c,second)
    assert result["definition_id"]=="action.vampiric_touch_attack"
    assert before-second["hp"]==24 and c["hp"]==44
    assert c["dnd"]["slots"]==slots and hand(c)==state
    assert room["combat"]["budgets"][c["id"]]["action"]==0


@pytest.mark.parametrize("failure",["missing_hand","same_turn","ended","concentration","suppressed","expired","far","wall","dead","action"])
def test_illegal_continuation_is_atomic(failure):
    room,c,enemy=prepare()
    if failure!="missing_hand": cast(room,c,enemy)
    if failure!="same_turn": turn(room,c)
    if failure=="ended": end(room,hand(c)["id"])
    if failure=="concentration": dnd.drop_concentration(room,c)
    if failure=="suppressed": hand(c)["suppressed"]=True
    if failure=="expired": room["elapsed_hours"]=room.get("elapsed_hours",0)+1/60
    if failure=="far": room["combat"]["positions"][enemy["id"]]=dict(x=5,y=1)
    if failure=="wall":
        terrain=copy.deepcopy(room["combat"]["map"])
        a=grid.center(room["combat"]["positions"][c["id"]])
        b=grid.center(room["combat"]["positions"][enemy["id"]])
        x=(a["x"]+b["x"])/2
        terrain["obstacles"]=[dict(id="wall",kind="wall",**{"from":dict(x=x,y=0),"to":dict(x=x,y=20)})]
        room["combat"]["map"]=grid.validate(terrain)
    if failure=="dead": enemy["hp"]=0;enemy["dnd"]["death"]["dead"]=True
    if failure=="action": room["combat"]["budgets"][c["id"]]["action"]=0
    before=copy.deepcopy(room)
    with pytest.raises(ValueError): repeat(room,c,enemy)
    assert room==before


@pytest.mark.parametrize("failure",["far","slot","silence","hands"])
def test_illegal_initial_cast_does_not_pay_or_start_concentration(failure):
    room,c,enemy=prepare()
    if failure=="far": room["combat"]["positions"][enemy["id"]]=dict(x=5,y=1)
    if failure=="slot": c["dnd"]["slots"]["3"]["remaining"]=0
    if failure=="silence": c["dnd"]["effects"].append(dict(type="silence"))
    if failure=="hands":
        from app import inventory
        from test_wizard_fire_shield_and_stoneskin import hand_items
        first=inventory.add(room,inventory.items(c),"dagger",1)[0]
        hand_items(room,c,first)
    before=copy.deepcopy(room)
    with pytest.raises(ValueError): cast(room,c,enemy)
    assert room==before


def test_json_restore_preserves_self_anchored_hand_and_rejects_forged_recipient(monkeypatch):
    room,c,enemy=prepare()
    dice(monkeypatch)
    cast(room,c,enemy,4)
    room=json.loads(json.dumps(room));restore(room)
    c=dnd.actor(room,c["id"]);enemy=dnd.actor(room,enemy["id"])
    turn(room,c)
    repeat(room,c,enemy)
    assert enemy["hp"]==952 and c["hp"]==44
    hand(c)["target"]=enemy["id"]
    with pytest.raises(ValueError,match="自身持续法术"): restore(room)


def test_continuation_is_not_a_spell_and_cannot_be_counterspelled(monkeypatch):
    room,c,enemy=prepare()
    dice(monkeypatch)
    cast(room,c,enemy)
    turn(room,c)
    enemy["dnd"].update(prepared=["counterspell"],spellcasting="int",rule_grants=["spell.counterspell"],
                           slots={"3":dict(max=1,remaining=1)})
    dnd.refresh(enemy)
    c["dnd"]["effects"].append(dict(type="silence"))
    c["dnd"]["prepared"]=[]
    result=repeat(room,c,enemy)
    assert not result.get("waiting_for_rule_decision") and enemy["dnd"]["slots"]["3"]["remaining"]==1
    assert enemy["hp"]==964 and c["hp"]==38


def test_repeated_touch_checks_new_ac_and_rolls_new_attack_each_time(monkeypatch):
    room,c,enemy=prepare()
    dice(monkeypatch,1)
    cast(room,c,enemy)
    assert enemy["hp"]==1000 and c["hp"]==20
    turn(room,c);dice(monkeypatch,20)
    repeat(room,c,enemy)
    assert enemy["hp"]==964 and c["hp"]==38


def test_hand_expires_and_removes_followup(monkeypatch):
    room,c,enemy=prepare()
    dice(monkeypatch)
    cast(room,c,enemy)
    room["combat"]["active"]=False
    room["elapsed_hours"]=room.get("elapsed_hours",0)+1/60
    runtime.expire(room)
    assert not list(rule_ongoing.states(room)) and not c["dnd"].get("concentration")


def test_arcane_ward_absorption_does_not_supply_healing(monkeypatch):
    from test_class_abilities import build
    room,c,enemy=prepare()
    dice(monkeypatch)
    _,warded,_=build("wizard",7,"abjurer")
    room["characters"].append(warded)
    room["combat"]["positions"][warded["id"]]=dict(x=1,y=2)
    room["combat"]["order"].append(warded["id"])
    room["combat"]["budgets"][warded["id"]]=dnd.budget(warded)
    warded["dnd"]["arcane_ward"]=dict(hp=10,max_hp=14)
    cast(room,c,warded)
    assert warded["hp"]==92 and c["hp"]==24
    assert warded["dnd"]["arcane_ward"]["hp"]==0


def test_continuation_uses_pinned_original_program_after_template_refresh(monkeypatch):
    from app.rule_library import Library
    room,c,enemy=prepare()
    dice(monkeypatch)
    cast(room,c,enemy)
    turn(room,c)
    snapshot=copy.deepcopy(library().snapshot())
    definition=next(d for d in snapshot["pack"]["definitions"] if d["id"]=="spell.vampiric_touch")
    program=next(p for p in definition["programs"] if p["id"]=="touch")
    program["steps"][1]["then"][0]["count"]={"type":"constant","value":9}
    newer=Library.from_snapshot(snapshot)
    token=runtime.active_library.set(newer)
    try:
        payload=runtime.legacy_intent(room,c,"action.vampiric_touch_attack",dict(targets=[enemy["id"]]),newer)
        runtime.execute(room,payload,lib=newer)
        assert enemy["hp"]==964 and c["hp"]==38
    finally: runtime.active_library.reset(token)


@pytest.mark.parametrize("fatal",[False,True])
def test_landed_touch_survives_retaliation_but_does_not_resurrect_dead_caster(fatal,monkeypatch):
    from app import inventory
    room,c,enemy=prepare()
    dice(monkeypatch)
    enemy["dnd"].update(prepared=["fire-shield"],spellcasting="int",rule_grants=["spell.fire_shield"],
                           slots={"4":dict(max=1,remaining=1)})
    inventory.add(room,inventory.items(enemy),"phb-f40c9eecac07",1)
    turn(room,enemy)
    command(room,enemy,"cast",spell="fire-shield",slot_level=4,parameters=dict(shield="warm"))
    turn(room,c)
    c["hp"]=1
    if fatal: c["max_hp"]=10
    cast(room,c,enemy)
    assert enemy["hp"]==982
    assert c["hp"]==(0 if fatal else 9)
    assert c["dnd"]["death"]["dead"] is fatal
    assert not c["dnd"].get("concentration")


def test_shield_cancels_damage_and_recovery_but_keeps_hand(monkeypatch):
    room,c,enemy=prepare()
    dice(monkeypatch)
    enemy["dnd"].update(prepared=["shield"],spellcasting="int",rule_grants=["spell.shield"],
                           slots={"1":dict(max=1,remaining=1)})
    result=cast(room,c,enemy)
    assert result["waiting_for_rule_decision"] and enemy["hp"]==1000 and c["hp"]==20
    answer(room)
    assert enemy["hp"]==1000 and c["hp"]==20 and hand(c)


def test_counterspell_interrupts_initial_cast_and_refunds_slot_without_hand(monkeypatch):
    room,c,enemy=prepare()
    dice(monkeypatch,1)
    enemy["dnd"].update(prepared=["counterspell"],spellcasting="int",rule_grants=["spell.counterspell"],
                           slots={"3":dict(max=1,remaining=1)})
    dnd.refresh(enemy)
    slots=c["dnd"]["slots"]["3"]["remaining"]
    result=cast(room,c,enemy)
    assert result["waiting_for_rule_decision"]
    answer(room)
    assert c["dnd"]["slots"]["3"]["remaining"]==slots
    assert enemy["hp"]==1000 and c["hp"]==20
    assert not list(rule_ongoing.states(room)) and not c["dnd"].get("concentration")


@pytest.mark.parametrize("mutation",["actor_limit","kind","result_type","forward_result"])
def test_contract_rejects_incompatible_retarget_and_damage_results(mutation):
    from app.rule_contract_v2 import RulePack
    pack=library().pack.model_dump(mode="json")
    source=next(x for x in pack["definitions"] if x["id"]=="spell.vampiric_touch")
    action=next(x for x in pack["definitions"] if x["id"]=="action.vampiric_touch_attack")
    if mutation=="actor_limit": action["parameters"][0]["maximum"]=2
    if mutation=="kind": action["parameters"][0]["kind"]="point"
    steps=source["programs"][0]["steps"][3]["then"]
    if mutation=="result_type": steps[2]["then"][0]["amount"]={"type":"reference","path":"roll.drain.dead"}
    if mutation=="forward_result": steps[:]=[steps[0],steps[2],steps[1]]
    with pytest.raises(ValueError): RulePack.model_validate(pack)


def test_improved_war_magic_does_not_offer_third_level_touch():
    from app.class_abilities import options
    room,c,enemy=prepare("fighter",19,"eldritch-knight")
    ability=next(x for x in options(room,c) if x["id"]=="improved_war_magic")
    assert all(x["id"]!="vampiric-touch" for x in ability.get("spells",[]))
    before=copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(room,c,"feature",feature="improved_war_magic",targets=[enemy["id"]],parameters=dict(spell="vampiric-touch",slot=3))
    assert room==before
