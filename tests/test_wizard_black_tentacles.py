import copy

import pytest

from app import dnd2024 as dnd, inventory, item_catalog, rule_runtime
from test_battle_improvements import command
from test_wizard_persistent_spells import setup, turn, dice
from test_cloud_of_daggers import move


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def prepare(cls="wizard", level=7, subclass=None):
    room, caster, target = setup("black-tentacles", cls, level, subclass)
    room["custom_items"] = {"tentacle-test": dict(item_catalog.DEFINITIONS["diamond-50gp"],
        id="tentacle-test", name="触手", tags=["material.black_tentacles"], quantity=1)}
    inventory.add(room, inventory.items(caster), "tentacle-test", 1)
    caster["dnd"]["spellcasting"] = "int"
    dnd.refresh(caster)
    room["combat"]["positions"][target["id"]] = dict(x=4, y=1)
    dice_result = 1
    return room, caster, target, dice_result


def cast(room, caster, rank=4):
    return command(room, caster, "cast", spell="black-tentacles", slot_level=rank,
                   target_point=dict(x=4, y=1))


def grants(target):
    return [e for e in target["dnd"]["effects"] if e.get("bound_zone_id")]


def test_black_tentacles_reuses_shared_template_for_wizard_and_eldritch_knight(monkeypatch):
    for cls, level, subclass in [("wizard", 7, None), ("fighter", 19, "eldritch-knight")]:
        room, caster, target, _ = prepare(cls, level, subclass)
        dice(monkeypatch, 1)
        result = cast(room, caster)
        assert result["definition_id"] == "spell.black_tentacles"
        assert room["combat"]["budgets"][caster["id"]]["action"] == 0


def test_black_tentacles_saves_damage_and_restrained_escape(monkeypatch):
    room, caster, target, _ = prepare()
    dice(monkeypatch, 1)
    hp = target["hp"]
    cast(room, caster)
    turn(room, target)
    assert hp - target["hp"] == 18
    assert "restrained" in target["conditions"]
    assert grants(target)
    before_slots = copy.deepcopy(target["dnd"]["slots"])
    dice(monkeypatch, 20)
    command(room, target, "feature", feature="black_tentacles_escape")
    assert "restrained" not in target["conditions"]
    assert target["dnd"]["slots"] == before_slots


def test_black_tentacles_successful_save_does_not_damage_or_grant(monkeypatch):
    room, caster, target, _ = prepare()
    dice(monkeypatch, 20)
    hp = target["hp"]
    cast(room, caster)
    turn(room, target)
    assert target["hp"] == hp
    assert "restrained" not in target["conditions"]
    assert not grants(target)


def test_black_tentacles_ends_bound_condition_with_concentration(monkeypatch):
    room, caster, target, _ = prepare()
    dice(monkeypatch, 1)
    cast(room, caster)
    turn(room, target)
    assert grants(target)
    dnd.drop_concentration(room, caster)
    rule_runtime.expire(room)
    assert not grants(target)
    assert "restrained" not in target["conditions"]


def test_black_tentacles_leaving_does_not_release_bound_restraint(monkeypatch):
    room, caster, target, _ = prepare()
    dice(monkeypatch, 1)
    cast(room, caster)
    turn(room, target)
    move(room, target, dict(x=16, y=1), forced=True)
    assert "restrained" in target["conditions"]


def test_black_tentacles_can_escape_after_leaving_area(monkeypatch):
    room, caster, target, _ = prepare()
    dice(monkeypatch, 1)
    cast(room, caster)
    turn(room, target)
    move(room, target, dict(x=16, y=1), forced=True)
    dice(monkeypatch, 20)
    command(room, target, "feature", feature="black_tentacles_escape")
    assert "restrained" not in target["conditions"]
