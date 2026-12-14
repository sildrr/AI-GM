import pytest

from app import dnd2024 as dnd, rule_light
from test_battle_improvements import command
from test_wizard_persistent_spells import setup


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def test_light_creates_source_owned_emission_on_touch_target():
    room, caster, _ = setup("light", "wizard", 3, None)
    caster["dnd"]["spellcasting"] = "int"
    dnd.refresh(caster)
    room["combat"]["map"]["illumination"] = "darkness"
    room["combat"]["positions"][caster["id"]] = {"x": 3, "y": 1}
    command(room, caster, "cast", spell="light", targets=[caster["id"]])
    assert any(e.get("spec_id") == "spell.light.glow" for e in caster["dnd"]["effects"])
    assert rule_light.illumination(room, {"x": 3, "y": 1}) == "bright"
