import pytest

from app import dnd2024 as dnd, rule_light
from test_battle_improvements import command
from test_wizard_persistent_spells import setup
from test_wizard_persistent_spells import turn


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def test_dancing_lights_adds_dim_light_and_ends_with_concentration():
    room, caster, _ = setup("dancing-lights", "wizard", 3, None)
    caster["dnd"]["spellcasting"] = "int"
    caster["dnd"]["prepared"] = ["dancing-lights"]
    dnd.refresh(caster)
    room["combat"]["map"]["illumination"] = "darkness"
    room["combat"]["positions"][caster["id"]] = {"x": 2, "y": 1}
    command(room, caster, "cast", spell="dancing-lights", target_point={"x": 5, "y": 1})
    turn(room, caster)
    assert rule_light.illumination(room, {"x": 5, "y": 1}) == "dim"
    dnd.drop_concentration(room, caster)
    assert rule_light.illumination(room, {"x": 5, "y": 1}) == "darkness"


def test_dancing_lights_move_uses_bonus_action_and_repositions_light():
    room, caster, _ = setup("dancing-lights", "wizard", 3, None)
    caster["dnd"]["spellcasting"] = "int"
    caster["dnd"]["prepared"] = ["dancing-lights"]
    dnd.refresh(caster)
    room["combat"]["map"]["illumination"] = "darkness"
    room["combat"]["positions"][caster["id"]] = {"x": 2, "y": 1}
    command(room, caster, "cast", spell="dancing-lights", target_point={"x": 5, "y": 1})
    turn(room, caster)
    room["combat"]["budgets"][caster["id"]]["bonus"] = 1
    command(room, caster, "feature", feature="dancing_lights_move", target_point={"x": 8, "y": 1})
    assert rule_light.illumination(room, {"x": 8, "y": 1}) == "dim"
    assert rule_light.illumination(room, {"x": 5, "y": 1}) == "darkness"
