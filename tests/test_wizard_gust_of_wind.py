import pytest

from app import dnd2024 as dnd, inventory, item_catalog, rule_runtime
from test_battle_improvements import command
from test_wizard_persistent_spells import setup, turn, dice


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def prepare(cls="wizard", level=7, subclass=None):
    room, caster, target = setup("gust-of-wind", cls, level, subclass)
    room["custom_items"] = {"seed-test": dict(item_catalog.DEFINITIONS["diamond-50gp"],
        id="seed-test", name="豆类种子", tags=["material.gust_of_wind"], quantity=1)}
    inventory.add(room, inventory.items(caster), "seed-test", 1)
    caster["dnd"]["spellcasting"] = "int"
    dnd.refresh(caster)
    room["combat"]["positions"][caster["id"]] = dict(x=1, y=1)
    room["combat"]["positions"][target["id"]] = dict(x=4, y=1)
    return room, caster, target


def cast(room, caster, direction=None):
    direction = direction or dict(x=1, y=0, z=0)
    target_point = dict(x=3 if direction["x"] > 0 else 1, y=1)
    return command(room, caster, "cast", spell="gust-of-wind", slot_level=2,
                   target_point=target_point)


@pytest.mark.parametrize("cls,level,subclass", [("wizard", 7, None), ("fighter", 19, "eldritch-knight")])
def test_gust_of_wind_shared_template_creates_owner_anchored_line(cls, level, subclass, monkeypatch):
    room, caster, target = prepare(cls, level, subclass)
    dice(monkeypatch, 20)
    result = cast(room, caster)
    assert result["definition_id"] == "spell.gust_of_wind"
    zone = room["rule_runtime"]["zones"][0]
    assert zone["spec"]["geometry"]["shape"] == "line"
    assert zone["spec"]["anchor"] == "owner"


def test_gust_of_wind_failed_save_pushes_along_declared_direction(monkeypatch):
    room, caster, target = prepare()
    dice(monkeypatch, 1)
    cast(room, caster, dict(x=1, y=0, z=0))
    assert room["combat"]["positions"][target["id"]] != {"x": 4, "y": 1}


def test_gust_of_wind_successful_save_does_not_push(monkeypatch):
    room, caster, target = prepare()
    dice(monkeypatch, 20)
    cast(room, caster)
    before = room["combat"]["positions"][target["id"]].copy()
    turn(room, target)
    assert room["combat"]["positions"][target["id"]] == before


def test_gust_of_wind_ends_with_concentration(monkeypatch):
    room, caster, target = prepare()
    dice(monkeypatch, 1)
    cast(room, caster)
    dnd.drop_concentration(room, caster)
    rule_runtime.expire(room)
    assert not room["rule_runtime"]["zones"]
