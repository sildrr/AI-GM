"""Face-origin 2024 cubes push creatures and measured unsecured objects."""

import copy
import json
import math
import pytest
from app import dnd2024 as dnd, rules, tactical, battlefield as grid, battle_preview, psionic_powers
from app.rule_library import library, Library
from app.rule_protocol import RuleIntent
from app import rule_runtime as runtime
from test_wizard_persistent_spells import setup
from test_battle_improvements import command, fallen


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def prepare(cls="wizard", level=7, subclass=None):
    room, c, enemy = setup("thunderwave", cls, level, subclass)
    room["combat"]["positions"][c["id"]] = dict(x=4, y=4)
    room["combat"]["positions"][enemy["id"]] = dict(x=6, y=4)
    for other in room["combat"]["enemies"][1:]:
        room["combat"]["positions"][other["id"]] = dict(x=23, y=10)
    c["dnd"]["spellcasting"] = "int"
    dnd.refresh(c)
    return room, c, enemy


def dice(monkeypatch, face=1):
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, s: [face if s == 20 else s] * n)


def cast(room, c, rank=1, **params):
    return command(room, c, "cast", spell="thunderwave", slot_level=rank,
                   target_point=dict(x=8, y=4), parameters=params)


def register(room, *, x=5, y=5, dims=None, fixed=False, **extra):
    data = dict(name="木箱", size=2, fixed=fixed, x=x, y=y, **extra)
    if dims is not None:
        data["dimensions_ft"] = dict(zip(("x_ft", "y_ft", "z_ft"), dims))
    key = psionic_powers.register_object(room, data)["object_id"]
    return next(o for o in psionic_powers.objects(room) if o["id"] == key)


@pytest.mark.parametrize("cls,level,subclass", [("wizard", 7, None), ("fighter", 19, "eldritch-knight")])
@pytest.mark.parametrize("rank", [1, 4])
def test_failed_save_damage_scaling_and_ten_foot_push(cls, level, subclass, rank, monkeypatch):
    room, c, enemy = prepare(cls, level, subclass)
    dice(monkeypatch)
    budget = copy.deepcopy(room["combat"]["budgets"][enemy["id"]])
    result = cast(room, c, rank)
    assert enemy["hp"] == 1000 - (rank + 1) * 8
    assert room["combat"]["positions"][enemy["id"]] == dict(x=8, y=4)
    assert room["combat"]["budgets"][enemy["id"]] == budget
    assert c["hp"] == 100
    assert result["definition_id"] == "spell.thunderwave"
    assert next(e for e in result["effects"] if e.get("type") == "sound")["radius_ft"] == 300


def test_successful_save_halves_damage_without_push(monkeypatch):
    room, c, enemy = prepare()
    dice(monkeypatch, 20)
    cast(room, c, 2)
    assert enemy["hp"] == 988 and room["combat"]["positions"][enemy["id"]] == dict(x=6, y=4)


def test_cube_extends_forward_not_around_caster(monkeypatch):
    room, c, enemy = prepare()
    ally = fallen(room, x=3, y=4)
    ally.update(hp=100, conditions=[])
    dice(monkeypatch)
    cast(room, c)
    assert ally["hp"] == 100 and enemy["hp"] == 984


def test_face_offset_changes_preview_and_execution_together(monkeypatch):
    room, c, enemy = prepare()
    room["combat"]["positions"][enemy["id"]] = dict(x=6, y=6)
    before = copy.deepcopy(room)
    default = battle_preview.preview(room, c["id"], tactical.turn_id(room), "cast", spell="thunderwave", slot_level=1, to=dict(x=8, y=4))
    shifted = battle_preview.preview(room, c["id"], tactical.turn_id(room), "cast", spell="thunderwave", slot_level=1,
                                    to=dict(x=8, y=4), parameters=dict(face_horizontal=0.25))
    assert enemy["id"] not in default["targets"] and enemy["id"] in shifted["targets"]
    assert room == before
    dice(monkeypatch)
    cast(room, c, face_horizontal=0.25)
    assert enemy["hp"] == 984


def test_rotation_and_vertical_offset_are_real_geometry():
    from app.rule_targeting import area_geometry
    from app.rule_world import contains
    room, c, enemy = prepare()
    lib = library(); definition = lib.definitions["spell.thunderwave"]
    shape, _ = area_geometry(runtime.Execution(room, c, definition, dict(direction=dict(x=1,y=0,z=0), slot=1), lib), definition.programs[0].target)
    origin = shape["origin"]
    assert contains(shape, [origin[0]+10, origin[1]+7, origin[2]+14])
    rotated, _ = area_geometry(runtime.Execution(room, c, definition,
        dict(direction=dict(x=1,y=0,z=0), slot=1, face_rotation=45.0), lib), definition.programs[0].target)
    assert not contains(rotated, [origin[0]+10, origin[1]+7, origin[2]+14])


def test_unsecured_fully_contained_object_moves_without_a_save(monkeypatch):
    room, c, enemy = prepare()
    obj = register(room, dims=(2, 2, 2))
    original = copy.deepcopy(obj["position"])
    dice(monkeypatch, 20)
    result = cast(room, c)
    moved = next(e for e in result["effects"] if e.get("type") == "push_area_objects")["objects"]
    assert moved[0]["object_id"] == obj["id"] and moved[0]["distance_ft"] == 10
    assert obj["position"] != original


@pytest.mark.parametrize("reason", ["fixed", "partial", "tall", "outside"])
def test_ineligible_objects_are_not_pushed(reason, monkeypatch):
    room, c, enemy = prepare()
    obj = register(room, x=8 if reason == "outside" else 5, dims=(20 if reason == "partial" else 2, 2, 20 if reason == "tall" else 2), fixed=reason=="fixed")
    before = copy.deepcopy(obj)
    dice(monkeypatch)
    cast(room, c)
    assert obj == before


def test_missing_dimensions_reject_before_any_cost_or_damage():
    room, c, enemy = prepare()
    register(room)
    before = copy.deepcopy(room)
    with pytest.raises(ValueError, match="实际长、宽、高"):
        cast(room, c)
    assert room == before


def test_carried_object_is_not_torn_from_its_holder(monkeypatch):
    room, c, enemy = prepare()
    obj = register(room, dims=(2,2,2))
    obj["carried_by"] = enemy["id"]
    before = copy.deepcopy(obj)
    dice(monkeypatch, 20)
    cast(room, c)
    assert obj == before


def test_push_hits_wall_and_never_pathfinds_around_it(monkeypatch):
    room, c, enemy = prepare()
    point = grid.center(dict(x=7,y=4))
    terrain = copy.deepcopy(room["combat"]["map"])
    terrain["obstacles"] = [dict(id="wall", kind="wall", **{"from":dict(x=point["x"]+2.5,y=0),"to":dict(x=point["x"]+2.5,y=40)})]
    room["combat"]["map"] = grid.validate(terrain)
    dice(monkeypatch)
    result = cast(room,c)
    assert room["combat"]["positions"][enemy["id"]] == dict(x=7,y=4)
    assert next(e for e in result["effects"] if e.get("type")=="push_away")["distance_ft"] == 5
    assert enemy["hp"] == 984


def test_push_can_move_restrained_target_and_cross_damage_zone(monkeypatch):
    from app.rule_world import moved
    room,c,enemy=prepare()
    enemy["conditions"].append("restrained")
    dice(monkeypatch)
    cast(room,c)
    assert room["combat"]["positions"][enemy["id"]] == dict(x=8,y=4)
    assert "restrained" in enemy["conditions"]


@pytest.mark.parametrize("value", [-0.1, 15.1, float("inf"), True, "7.5"])
def test_invalid_face_number_is_atomic(value):
    room,c,enemy=prepare()
    before=copy.deepcopy(room)
    with pytest.raises(ValueError):
        cast(room,c,face_horizontal=value)
    assert room==before


def test_scene_dimensions_roundtrip_and_tampering():
    room,c,enemy=prepare()
    register(room,dims=(2.5,3.5,4.5))
    restored=json.loads(json.dumps(room))
    psionic_powers.restore_objects(restored,copy.deepcopy(restored))
    assert restored["rule_runtime"]["psi_objects"][0]["dimensions_ft"]==dict(x_ft=2.5,y_ft=3.5,z_ft=4.5)
    restored["rule_runtime"]["psi_objects"][0]["dimensions_ft"]["x_ft"]=-1
    with pytest.raises(ValueError):
        psionic_powers.restore_objects(copy.deepcopy(restored),restored)


def test_improved_war_magic_uses_same_cube_and_number_choices(monkeypatch):
    room,c,enemy=prepare("fighter",18,"eldritch-knight")
    dice(monkeypatch)
    result=command(room,c,"feature",feature="improved_war_magic",
        parameters=dict(spell="thunderwave",slot=1,x=8,y=4,spell_parameters=json.dumps(dict(face_horizontal=7.5,face_vertical=0.0,face_rotation=0.0))))
    assert not result.get("waiting_for_rule_decision")
    assert enemy["hp"]==984 and room["combat"]["budgets"][c["id"]]["attacks"]==1


def test_compile_rejects_face_choice_with_wrong_type():
    snapshot=copy.deepcopy(library().snapshot())
    definition=next(d for d in snapshot["pack"]["definitions"] if d["id"]=="spell.thunderwave")
    parameter=next(p for p in definition["parameters"] if p["id"]=="face_horizontal")
    parameter.update(kind="integer",default=None)
    with pytest.raises(ValueError,match="Cube face choices"):
        Library.from_snapshot(snapshot)
