import pytest

from app import dnd2024 as dnd, inventory, item_catalog, rule_runtime
from test_battle_improvements import command
from test_wizard_persistent_spells import setup, turn, dice


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def prepare(cls="wizard", level=7, subclass=None):
    room, caster, target = setup("sleet-storm", cls, level, subclass)
    room["custom_items"] = {"umbrella-test": dict(item_catalog.DEFINITIONS["diamond-50gp"],
        id="umbrella-test", name="迷你雨伞", tags=["material.sleet_storm"], quantity=1)}
    inventory.add(room, inventory.items(caster), "umbrella-test", 1)
    caster["dnd"]["spellcasting"] = "int"
    dnd.refresh(caster)
    room["combat"]["positions"][target["id"]] = dict(x=4, y=1)
    return room, caster, target


def cast(room, caster):
    return command(room, caster, "cast", spell="sleet-storm", slot_level=3,
                   target_point=dict(x=4, y=1))


@pytest.mark.parametrize("cls,level,subclass", [("wizard", 7, None), ("fighter", 19, "eldritch-knight")])
def test_sleet_storm_shared_template_creates_difficult_obscured_cylinder(cls, level, subclass, monkeypatch):
    room, caster, target = prepare(cls, level, subclass)
    dice(monkeypatch, 20)
    result = cast(room, caster)
    assert result["definition_id"] == "spell.sleet_storm"
    zone = room["rule_runtime"]["zones"][0]
    assert zone["spec"]["geometry"]["shape"] == "cylinder"
    assert zone["spec"]["movement"] == "difficult"
    assert zone["spec"]["sight"] == "heavily_obscured"


def test_sleet_storm_failed_save_knocks_target_prone(monkeypatch):
    room, caster, target = prepare()
    dice(monkeypatch, 1)
    cast(room, caster)
    turn(room, target)
    assert "prone" in target["conditions"]


def test_sleet_storm_successful_save_does_not_knock_target_prone(monkeypatch):
    room, caster, target = prepare()
    dice(monkeypatch, 20)
    cast(room, caster)
    turn(room, target)
    assert "prone" not in target["conditions"]


def test_sleet_storm_ends_with_concentration(monkeypatch):
    room, caster, target = prepare()
    dice(monkeypatch, 1)
    cast(room, caster)
    turn(room, target)
    dnd.drop_concentration(room, caster)
    rule_runtime.expire(room)
    assert not room["rule_runtime"]["zones"]
