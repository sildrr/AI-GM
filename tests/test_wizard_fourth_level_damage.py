"""2024 creature exceptions and area-delayed damage, including EK reuse."""

import copy
import json
import pytest
from app import dnd2024 as dnd, rule_runtime as runtime, rule_ongoing
from app.rule_state_validation import restore
from test_wizard_persistent_spells import setup, turn, dice
from test_battle_improvements import command


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def sphere_setup(cls="wizard", level=9, subclass=None):
    room, c, enemy = setup("vitriolic-sphere", cls, level, subclass)
    for actor in room["combat"]["enemies"]:
        room["combat"]["positions"][actor["id"]] = dict(x=20, y=10)
    room["combat"]["positions"][enemy["id"]] = dict(x=7, y=1)
    return room, c, enemy


def sphere(room, c, rank=4, **kwargs):
    return command(room, c, "cast", spell="vitriolic-sphere", slot_level=rank,
                   target_point=dict(x=7, y=1), **kwargs)


@pytest.mark.parametrize("cls,level,subclass", [("wizard", 9, None), ("fighter", 19, "eldritch-knight")])
@pytest.mark.parametrize("success", [False, True])
def test_sphere_save_controls_delayed_damage_and_shared_ek_cast(cls, level, subclass, success, monkeypatch):
    room, c, enemy = sphere_setup(cls, level, subclass)
    dice(monkeypatch, 20 if success else 1)
    before = enemy["hp"]
    result = sphere(room, c)
    assert result["definition_id"] == "spell.vitriolic_sphere"
    assert before - enemy["hp"] == (20 if success else 40)
    assert bool(list(rule_ongoing.states(room))) is not success
    before = enemy["hp"]
    turn(room, enemy, "turn_end")
    assert before - enemy["hp"] == (0 if success else 20)
    assert not list(rule_ongoing.states(room))
    runtime.on_turn(room, "turn_end", enemy["id"])
    assert before - enemy["hp"] == (0 if success else 20)


def test_sphere_upcast_increases_initial_damage_only(monkeypatch):
    room, c, enemy = sphere_setup()
    dice(monkeypatch, 1)
    before = enemy["hp"]
    sphere(room, c, 5)
    assert before - enemy["hp"] == 48
    turn(room, enemy, "turn_end")
    assert before - enemy["hp"] == 68


def test_sphere_multiple_recipients_restore_and_keep_original_delayed_targets(monkeypatch):
    room, c, enemy = sphere_setup()
    second = room["combat"]["enemies"][1]
    room["combat"]["positions"][second["id"]] = dict(x=8, y=1)
    dice(monkeypatch, 1)
    sphere(room, c)
    assert {state["target"] for _, state in rule_ongoing.states(room)} == {enemy["id"], second["id"]}
    room = json.loads(json.dumps(room))
    restore(room)
    c, enemy, second = [dnd.actor(room, actor["id"]) for actor in [c, enemy, second]]
    room["combat"]["positions"][enemy["id"]] = dict(x=23, y=11)
    room["combat"]["positions"][second["id"]] = dict(x=0, y=11)
    before = enemy["hp"], second["hp"]
    turn(room, enemy, "turn_end")
    assert enemy["hp"] == before[0] - 20 and second["hp"] == before[1]
    turn(room, second, "turn_end")
    assert second["hp"] == before[1] - 20 and not list(rule_ongoing.states(room))


def test_sphere_delayed_resistance_is_rechecked_without_concentration(monkeypatch):
    room, c, enemy = sphere_setup()
    dice(monkeypatch, 1)
    sphere(room, c)
    assert not c["dnd"].get("concentration")
    before = enemy["hp"]
    enemy["dnd"]["resistances"] = ["acid"]
    turn(room, enemy, "turn_end")
    assert before - enemy["hp"] == 10


def test_sphere_sculpted_creature_has_no_delayed_effect(monkeypatch):
    room, c, enemy = sphere_setup("wizard", 9, "evoker")
    dice(monkeypatch, 1)
    before = enemy["hp"]
    sphere(room, c, sculpt_targets=[enemy["id"]])
    assert enemy["hp"] == before and not list(rule_ongoing.states(room))


def test_sphere_outside_combat_clock_resolves_once_after_caster_leaves(monkeypatch):
    room, c, enemy = sphere_setup()
    dice(monkeypatch, 1)
    sphere(room, c)
    before = enemy["hp"]
    room["combat"]["active"] = False
    room["elapsed_hours"] = room.get("elapsed_hours", 0) + 7 / 3600
    runtime.expire(room)
    assert enemy["hp"] == before - 20 and not list(rule_ongoing.states(room))
    runtime.expire(room)
    assert enemy["hp"] == before - 20


def test_sphere_rejects_forged_delayed_recipient_after_json_restore(monkeypatch):
    room, c, enemy = sphere_setup()
    dice(monkeypatch, 1)
    sphere(room, c)
    _, state = next(rule_ongoing.states(room))
    assert state["choices"]["recipient"] == [enemy["id"]]
    state["choices"]["recipient"] = [c["id"]]
    with pytest.raises(ValueError):
        restore(room)


@pytest.mark.parametrize("kind,success", [("plant", False), ("undead", True), ("construct", True), ("humanoid", True)])
def test_blight_2024_plant_automatically_fails_other_types_save_normally(kind, success, monkeypatch):
    room, c, enemy = setup("blight")
    enemy["dnd"]["creature_type"] = kind
    dice(monkeypatch, 20)
    before = enemy["hp"]
    result = command(room, c, "cast", spell="blight", slot_level=4, targets=[enemy["id"]])
    assert before - enemy["hp"] == (32 if success else 64)
    saves = [row for row in result["trace"] if row["type"] == "test"]
    assert bool(saves) == success


def test_blight_plant_damage_is_not_maximized_and_upcast_scales(monkeypatch):
    room, c, enemy = setup("blight", level=9)
    enemy["dnd"]["creature_type"] = "plant"
    from app import rules
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, sides: [1] * n)
    before = enemy["hp"]
    command(room, c, "cast", spell="blight", slot_level=5, targets=[enemy["id"]])
    assert before - enemy["hp"] == 9


def test_blight_cannot_select_invisible_creature_or_out_of_range(monkeypatch):
    room, c, enemy = setup("blight")
    for change in ["invisible", "range"]:
        if change == "invisible":
            enemy["conditions"] = ["invisible"]
        else:
            enemy["conditions"] = []
            room["combat"]["positions"][enemy["id"]] = dict(x=15, y=1)
        before = copy.deepcopy(room)
        with pytest.raises(ValueError):
            command(room, c, "cast", spell="blight", slot_level=4, targets=[enemy["id"]])
        assert room == before
