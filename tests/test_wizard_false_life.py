"""2024 False Life grants an instantaneous buffer, not healing or a timed buff."""

import copy
import pytest
from app import dnd2024 as dnd, rule_runtime as runtime
from test_wizard_persistent_spells import setup, turn, dice
from test_battle_improvements import command


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


@pytest.mark.parametrize("cls,subclass,level", [("wizard", None, 7), ("fighter", "eldritch-knight", 19)])
@pytest.mark.parametrize("rank", [1, 4])
def test_false_life_upcast_spends_slot_without_healing_or_concentration(cls, subclass, level, rank, monkeypatch):
    room, c, enemy = setup("false-life", cls, level, subclass)
    dice(monkeypatch)
    c["hp"] = 10
    before = c["dnd"]["slots"][str(rank)]["remaining"]
    command(room, c, "cast", spell="false-life", slot_level=rank)
    assert c["dnd"]["temp_hp"] == 12 + 5 * (rank - 1)
    assert c["hp"] == 10 and not c["dnd"].get("concentration")
    assert c["dnd"]["slots"][str(rank)]["remaining"] == before - 1
    assert room["combat"]["budgets"][c["id"]]["action"] == 0


def test_false_life_preserves_concentration_and_higher_existing_temp_hp(monkeypatch):
    room, c, enemy = setup("blur")
    dice(monkeypatch)
    c["dnd"]["prepared"].append("false-life")
    command(room, c, "cast", spell="blur", slot_level=2)
    concentration = copy.deepcopy(c["dnd"]["concentration"])
    c["dnd"]["temp_hp"] = 30
    turn(room, c)
    command(room, c, "cast", spell="false-life", slot_level=1)
    assert c["dnd"]["temp_hp"] == 30
    assert c["dnd"]["concentration"] == concentration


def test_false_life_damage_buffer_does_not_replenish_on_tick_or_refresh(monkeypatch):
    room, c, enemy = setup("false-life")
    dice(monkeypatch)
    command(room, c, "cast", spell="false-life", slot_level=1)
    dnd.damage(room, c, 5, "force")
    assert c["hp"] == c["max_hp"] and c["dnd"]["temp_hp"] == 7
    dnd.refresh(c)
    runtime.on_turn(room, "turn_end", c["id"])
    assert c["dnd"]["temp_hp"] == 7
    turn(room, c)
    command(room, c, "cast", spell="false-life", slot_level=1)
    assert c["dnd"]["temp_hp"] == 12  # New buffer replaces, never adds.
    dnd.damage(room, c, 15, "force")
    assert c["dnd"]["temp_hp"] == 0 and c["hp"] == c["max_hp"] - 3


def test_false_life_survives_clock_and_short_rest_until_long_rest(monkeypatch):
    room, c, enemy = setup("false-life")
    dice(monkeypatch)
    command(room, c, "cast", spell="false-life", slot_level=1)
    room["combat"]["active"] = False
    room["elapsed_hours"] = room.get("elapsed_hours", 0) + 2
    runtime.expire(room)
    assert c["dnd"]["temp_hp"] == 12
    dnd.rest(room, c, "short")
    assert c["dnd"]["temp_hp"] == 12
    dnd.rest(room, c, "long")
    assert c["dnd"]["temp_hp"] == 0
