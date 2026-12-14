"""2024 weakness: Strength tests, all damage rolls, and success-only next attack."""

import copy
import json
import pytest
from app import dnd2024 as dnd, rules, rule_runtime as runtime, rule_ongoing, tactical
from app.rule_context import room_scope
from app.rule_effects import end
from app.rule_state_validation import restore
from app.rule_library import library
from test_wizard_persistent_spells import setup, turn
from test_battle_improvements import command


@pytest.fixture(autouse=True)
def snapshots(tmp_path,monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA",str(tmp_path))


def dice(monkeypatch,natural=10,penalty=8,damage=None):
    monkeypatch.setattr(rules.dice,"roll_dice",lambda n,s:[natural if s==20 else penalty if s==8 else s if damage is None else min(damage,s)]*n)


def prepare(cls="wizard",level=7,subclass=None):
    room,c,enemy=setup("ray-of-enfeeblement",cls,level,subclass)
    c["dnd"]["spellcasting"]="int"
    dnd.refresh(c)
    return room,c,enemy


def cast(room,c,enemy,rank=2):
    return command(room,c,"cast",spell="ray-of-enfeeblement",slot_level=rank,targets=[enemy["id"]])


def effect(enemy):
    return next(e for e in enemy["dnd"]["effects"] if e.get("definition_id")=="spell.ray_of_enfeeblement")


def weaken(room,c,enemy,monkeypatch,success=False):
    dice(monkeypatch,20 if success else 1)
    return cast(room,c,enemy)


@pytest.mark.parametrize("cls,level,subclass",[("wizard",7,None),("warlock",3,None),("fighter",7,"eldritch-knight")])
@pytest.mark.parametrize("success",[False,True])
def test_shared_spell_uses_con_save_not_attack_and_pays_costs(cls,level,subclass,success,monkeypatch):
    room,c,enemy=prepare(cls,level,subclass)
    before=c["dnd"]["slots"]["2"]["remaining"]
    result=weaken(room,c,enemy,monkeypatch,success)
    assert result["definition_id"]=="spell.ray_of_enfeeblement"
    assert enemy["hp"]==1000 and c["hp"]==100
    assert c["dnd"]["slots"]["2"]["remaining"]==before-1
    assert room["combat"]["budgets"][c["id"]]["action"]==0
    assert effect(enemy)["spec_id"].endswith("glancing" if success else "weakness")
    assert c["dnd"]["concentration"]["cast_id"]==effect(enemy)["cast_id"]
    assert not any(x.get("type")=="test" and x.get("result",{}).get("critical") for x in result["trace"])


@pytest.mark.parametrize("kind,ability,expected",[(k,a,a=="str") for k in ["check","save","attack"] for a in ["str","dex","con","int","wis","cha"]])
def test_failure_affects_all_strength_tests_only(kind,ability,expected,monkeypatch):
    room,c,enemy=prepare()
    weaken(room,c,enemy,monkeypatch)
    dice(monkeypatch,10)
    with room_scope(room): result=dnd.d20(enemy,ability,kind,dc=30)
    assert result["disadvantage"] is expected


def test_success_next_attack_any_ability_once_and_no_damage_penalty(monkeypatch):
    room,c,enemy=prepare()
    weaken(room,c,enemy,monkeypatch,True)
    dice(monkeypatch)
    with room_scope(room):
        assert not dnd.d20(enemy,"str","check")["disadvantage"]
        assert not dnd.d20(enemy,"str","save")["disadvantage"]
        assert dnd.d20(enemy,"dex","attack")["disadvantage"]
        assert not dnd.d20(enemy,"str","attack")["disadvantage"]
    assert rule_ongoing.damage_roll(room,enemy,19)==(19,[])
    assert effect(enemy)["test_uses_remaining"]=={"0":0}


@pytest.mark.parametrize("success",[False,True])
def test_disadvantage_combines_with_advantage_without_extra_rolls(success,monkeypatch):
    room,c,enemy=prepare()
    weaken(room,c,enemy,monkeypatch,success)
    dice(monkeypatch)
    with room_scope(room): result=dnd.d20(enemy,"str","attack",advantage=True)
    assert not result["advantage"] and not result["disadvantage"]
    assert len(result["rolls"])==1


def test_success_expires_at_caster_start_not_target_end(monkeypatch):
    room,c,enemy=prepare()
    weaken(room,c,enemy,monkeypatch,True)
    turn(room,enemy,"turn_end")
    assert effect(enemy)
    turn(room,c)
    assert not list(rule_ongoing.states(room)) and not c["dnd"].get("concentration")


def test_failure_repeats_con_save_once_at_target_end_and_clears_all_effects(monkeypatch):
    room,c,enemy=prepare()
    weaken(room,c,enemy,monkeypatch)
    dice(monkeypatch,1)
    turn(room,enemy,"turn_end")
    assert effect(enemy)
    dice(monkeypatch,20)
    turn(room,enemy,"turn_end")
    assert not list(rule_ongoing.states(room)) and not c["dnd"].get("concentration")
    with room_scope(room): assert not dnd.d20(enemy,"str","check")["disadvantage"]
    assert rule_ongoing.damage_roll(room,enemy,19)==(19,[])


@pytest.mark.parametrize("reason",["drop","end","suppressed","expired"])
def test_lifetime_and_suppression_disable_both_roll_effects(reason,monkeypatch):
    room,c,enemy=prepare()
    weaken(room,c,enemy,monkeypatch)
    if reason=="drop": dnd.drop_concentration(room,c)
    if reason=="end": end(room,effect(enemy)["id"])
    if reason=="suppressed": effect(enemy)["suppressed"]=True
    if reason=="expired": room["elapsed_hours"]=room.get("elapsed_hours",0)+1/60
    dice(monkeypatch)
    with room_scope(room): assert not dnd.d20(enemy,"str","check")["disadvantage"]
    assert rule_ongoing.damage_roll(room,enemy,19)==(19,[])
    if reason=="suppressed":
        effect(enemy).pop("suppressed")
        with room_scope(room): assert dnd.d20(enemy,"str","check")["disadvantage"]


@pytest.mark.parametrize("attack",[1,10,20])
def test_native_weapon_hit_damage_roll_subtracts_d8_once_even_critical(attack,monkeypatch):
    room,c,enemy=prepare()
    weaken(room,c,enemy,monkeypatch)
    enemy["dnd"]["enemy_range"]=[5,5]
    enemy["dnd"]["enemy_attack_bonus"]=100
    turn(room,enemy)
    dice(monkeypatch,attack)
    result=command(room,enemy,"attack",target_id=c["id"],weapon=enemy["dnd"]["weapons"][0])
    rolls=result["rolls"]
    penalties=[r for r in rolls if r["notation"]=="1d8"]
    assert len(penalties)==(0 if attack==1 else 1)
    assert result["attack"]["disadvantage"]
    if attack!=1:
        damage_rolls=[r for r in rolls if "d20" not in r["notation"] and r["notation"]!="1d8"]
        assert result["damage"]["original_incoming"]==max(0,sum(r["total"] for r in damage_rolls)-8)


def spell_enemy(enemy,key):
    enemy["dnd"].update(prepared=[key],spellcasting="int",rule_grants=["spell."+key.replace("-","_")],
                        slots={"1":dict(max=2,remaining=2),"2":dict(max=2,remaining=2),"3":dict(max=2,remaining=2),"4":dict(max=2,remaining=2)})
    dnd.refresh(enemy)


@pytest.mark.parametrize("spell,rank,expected",[("fire-bolt",0,2),("scorching-ray",2,12),("vampiric-touch",3,10)])
def test_template_spells_each_damage_roll_penalized_independent_of_ability(spell,rank,expected,monkeypatch):
    room,c,enemy=prepare()
    weaken(room,c,enemy,monkeypatch)
    spell_enemy(enemy,spell)
    turn(room,enemy)
    dice(monkeypatch,10,8)
    c["dnd"]["npc_ac"]=5
    dnd.refresh(c)
    before=c["hp"]
    result=command(room,enemy,"cast",spell=spell,slot_level=rank,targets=[c["id"]])
    traces=[x for x in result["trace"] if x.get("damage_roll_penalties")]
    assert len(traces)==(3 if spell=="scorching-ray" else 1)
    assert all(len(x["damage_roll_penalties"])==1 for x in traces)
    assert before-c["hp"]==expected


def test_shared_area_damage_roll_penalty_rolls_once_for_all_targets(monkeypatch):
    room,c,enemy=prepare()
    weaken(room,c,enemy,monkeypatch)
    spell_enemy(enemy,"fireball")
    turn(room,enemy);dice(monkeypatch,1)
    point=room["combat"]["positions"][c["id"]]
    result=command(room,enemy,"cast",spell="fireball",slot_level=3,target_point=point)
    traces=[x for x in result["trace"] if x.get("damage_roll_penalties")]
    assert len(traces)==1 and traces[0]["before_penalties"]==48 and traces[0]["total"]==40
    assert c["hp"]==60


def test_zero_damage_is_clamped_without_turning_penalty_into_healing(monkeypatch):
    room,c,enemy=prepare()
    weaken(room,c,enemy,monkeypatch)
    spell_enemy(enemy,"fire-bolt")
    turn(room,enemy);dice(monkeypatch,10,8,1)
    c["dnd"]["npc_ac"]=5
    result=command(room,enemy,"cast",spell="fire-bolt",targets=[c["id"]])
    assert c["hp"]==100
    assert next(x for x in result["trace"] if x.get("damage_roll_penalties"))["total"]==-7


@pytest.mark.parametrize("success",[False,True])
def test_json_restore_rejects_forged_remaining_uses(success,monkeypatch):
    room,c,enemy=prepare()
    weaken(room,c,enemy,monkeypatch,success)
    room=json.loads(json.dumps(room));restore(room)
    enemy=dnd.actor(room,enemy["id"])
    if success:
        with room_scope(room): dnd.d20(enemy,"dex","attack")
        restore(room)
    effect(enemy)["test_uses_remaining"]={"0":99}
    with pytest.raises(ValueError,match="检定修改次数"): restore(room)


@pytest.mark.parametrize("failure",["range","slot","silence","target_count"])
def test_invalid_cast_is_atomic(failure):
    room,c,enemy=prepare()
    if failure=="range": room["combat"]["positions"][enemy["id"]]=dict(x=20,y=10)
    if failure=="slot": c["dnd"]["slots"]["2"]["remaining"]=0
    if failure=="silence": c["dnd"]["effects"].append(dict(type="silence"))
    before=copy.deepcopy(room)
    with pytest.raises(ValueError):
        if failure=="target_count": command(room,c,"cast",spell="ray-of-enfeeblement",slot_level=2,targets=[a["id"] for a in room["combat"]["enemies"]])
        else: cast(room,c,enemy)
    assert room==before


def test_improved_war_magic_uses_shared_definition_and_strength_rules(monkeypatch):
    room,c,enemy=prepare("fighter",19,"eldritch-knight")
    dice(monkeypatch,1)
    result=command(room,c,"feature",feature="improved_war_magic",targets=[enemy["id"]],parameters=dict(spell="ray-of-enfeeblement",slot=2))
    assert effect(enemy) and room["combat"]["budgets"][c["id"]]["attacks"]==1
    assert result["definition_id"]=="feature.improved_war_magic"


def add_caster(room):
    _,other,_=prepare()
    room["characters"].append(other)
    room["combat"]["positions"][other["id"]]=dict(x=1,y=2)
    room["combat"]["order"].append(other["id"])
    room["combat"]["budgets"][other["id"]]=dnd.budget(other)
    return other


def test_two_failed_casts_never_double_damage_penalty_and_old_survives_new_end(monkeypatch):
    room,c,enemy=prepare()
    weaken(room,c,enemy,monkeypatch)
    old=effect(enemy)["id"]
    other=add_caster(room);turn(room,other)
    weaken(room,other,enemy,monkeypatch)
    newest=next(e for e in enemy["dnd"]["effects"] if e.get("source")==other["id"])
    dice(monkeypatch)
    value,penalties=rule_ongoing.damage_roll(room,enemy,19)
    assert value==11 and len(penalties)==1 and penalties[0]["effect_id"]==newest["id"]
    end(room,newest["id"])
    assert not other["dnd"].get("concentration") and c["dnd"].get("concentration")
    assert rule_ongoing.damage_roll(room,enemy,19)[1][0]["effect_id"]==old


def test_two_successes_use_up_same_next_attack_even_when_latest_expires(monkeypatch):
    room,c,enemy=prepare()
    weaken(room,c,enemy,monkeypatch,True)
    other=add_caster(room);turn(room,other)
    weaken(room,other,enemy,monkeypatch,True)
    dice(monkeypatch)
    with room_scope(room): assert dnd.d20(enemy,"dex","attack")["disadvantage"]
    assert all(e["test_uses_remaining"]=={"0":0} for e in enemy["dnd"]["effects"] if e.get("definition_id")=="spell.ray_of_enfeeblement")
    turn(room,other)
    with room_scope(room): assert not dnd.d20(enemy,"dex","attack")["disadvantage"]


def test_success_does_not_override_failed_casts_damage_or_strength_effect(monkeypatch):
    room,c,enemy=prepare()
    weaken(room,c,enemy,monkeypatch)
    other=add_caster(room);turn(room,other)
    weaken(room,other,enemy,monkeypatch,True)
    dice(monkeypatch)
    assert rule_ongoing.damage_roll(room,enemy,19)[0]==11
    with room_scope(room):
        assert dnd.d20(enemy,"dex","attack")["disadvantage"]
        assert dnd.d20(enemy,"str","attack")["disadvantage"]
        assert not dnd.d20(enemy,"dex","attack")["disadvantage"]


def test_repeated_turn_end_does_not_offer_another_save(monkeypatch):
    room,c,enemy=prepare()
    weaken(room,c,enemy,monkeypatch)
    dice(monkeypatch,1)
    turn(room,enemy,"turn_end")
    dice(monkeypatch,20)
    runtime.on_turn(room,"turn_end",enemy["id"])
    assert effect(enemy)
    turn(room,enemy,"turn_end")
    assert not list(rule_ongoing.states(room))


def test_success_next_spell_attack_is_consumed_even_if_it_misses(monkeypatch):
    room,c,enemy=prepare()
    turn(room,enemy)
    dice(monkeypatch,20)
    spell_enemy(enemy,"ray-of-enfeeblement")
    command(room,enemy,"cast",spell="ray-of-enfeeblement",slot_level=2,targets=[c["id"]])
    spell_enemy(c,"scorching-ray");turn(room,c)
    for index,foe in enumerate(room["combat"]["enemies"]):
        room["combat"]["positions"][foe["id"]]=dict(x=5+index,y=1)
    dice(monkeypatch,1)
    result=command(room,c,"cast",spell="scorching-ray",slot_level=2,targets=[enemy["id"]])
    attacks=[x["result"] for x in result["trace"] if x.get("type")=="test"]
    assert len(attacks)==3 and [r["disadvantage"] for r in attacks]==[True,False,False]
    assert enemy["hp"]==1000


def test_fixed_damage_and_healing_are_not_damage_rolls(monkeypatch):
    room,c,enemy=prepare()
    weaken(room,c,enemy,monkeypatch)
    dice(monkeypatch)
    with rules.capture_rolls() as recorded:
        dnd.damage(room,c,12,"fire",damage_source=enemy)
        dnd.heal(room,c,5)
    assert c["hp"]==93


def test_penalty_precedes_damage_resistance(monkeypatch):
    room,c,enemy=prepare()
    weaken(room,c,enemy,monkeypatch)
    spell_enemy(enemy,"fire-bolt");turn(room,enemy)
    dice(monkeypatch,10,5)
    c["dnd"].update(npc_ac=5,resistances=["fire"])
    command(room,enemy,"cast",spell="fire-bolt",targets=[c["id"]])
    assert c["hp"]==98


@pytest.mark.parametrize("rank",[2,4,9])
def test_upcast_keeps_one_target_one_d8_and_same_duration(rank,monkeypatch):
    room,c,enemy=prepare(level=17)
    dice(monkeypatch,1)
    cast(room,c,enemy,rank)
    dice(monkeypatch)
    assert rule_ongoing.damage_roll(room,enemy,20)[0]==12
    assert effect(enemy)["expires_hours"]==1/60


@pytest.mark.parametrize("success",[False,True])
def test_mapless_expiry_ends_concentration_and_roll_grants(success,monkeypatch):
    room,c,enemy=prepare()
    weaken(room,c,enemy,monkeypatch,success)
    room["combat"]["active"]=False
    room["combat"].pop("map")
    room["elapsed_hours"]=room.get("elapsed_hours",0)+(1/600 if success else 1/60)
    runtime.expire(room)
    assert not list(rule_ongoing.states(room)) and not c["dnd"].get("concentration")


def test_json_and_pinned_damage_die_survive_template_change(monkeypatch):
    from app.rule_library import Library
    room,c,enemy=prepare()
    weaken(room,c,enemy,monkeypatch)
    room=json.loads(json.dumps(room));restore(room)
    enemy=dnd.actor(room,enemy["id"])
    snapshot=copy.deepcopy(library().snapshot())
    spec=next(m for m in snapshot["pack"]["mechanics"] if m["id"]=="spell.ray_of_enfeeblement.weakness")
    spec["damage_roll_penalty"]["sides"]=12
    newer=Library.from_snapshot(snapshot)
    token=runtime.active_library.set(newer)
    try:
        dice(monkeypatch)
        value,penalties=rule_ongoing.damage_roll(room,enemy,19)
        assert value==11 and penalties[0]["notation"]=="1d8"
    finally: runtime.active_library.reset(token)


@pytest.mark.parametrize("case",["duplicate_kind","duplicate_ability","invalid_uses","invalid_die","zero_dice"])
def test_invalid_roll_modifier_contract_is_rejected(case):
    from app.rule_mechanics import OngoingEffect
    spec=library().mechanics["spell.ray_of_enfeeblement.weakness"].model_dump(mode="json")
    if case=="duplicate_kind": spec["test_modifiers"][0]["kinds"]=["attack","attack"]
    if case=="duplicate_ability": spec["test_modifiers"][0]["abilities"]=["str","str"]
    if case=="invalid_uses": spec["test_modifiers"][0]["uses"]=0
    if case=="invalid_die": spec["damage_roll_penalty"]["sides"]=20
    if case=="zero_dice": spec["damage_roll_penalty"]["count"]=0
    with pytest.raises(ValueError): OngoingEffect.model_validate(spec)
