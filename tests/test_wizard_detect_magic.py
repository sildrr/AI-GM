import pytest

from app import dnd2024 as dnd, rule_world
from test_battle_improvements import command
from test_wizard_persistent_spells import setup


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def test_detect_magic_reports_active_magic_effects_in_range():
    room, caster, _ = setup("detect-magic", "wizard", 5, None)
    caster["dnd"]["spellcasting"] = "int"
    caster["dnd"]["prepared"] = ["light", "detect-magic"]
    dnd.refresh(caster)
    room["combat"]["positions"][caster["id"]] = {"x": 2, "y": 1}
    command(room, caster, "cast", spell="light", targets=[caster["id"]])
    room["combat"]["budgets"][caster["id"]]["action"] = 1
    command(room, caster, "cast", spell="detect-magic", slot_level=1)
    found = rule_world.detect_magic(room, caster)
    assert any(row["definition_id"] == "spell.light" for row in found)


def test_detect_magic_ends_with_concentration():
    room, caster, _ = setup("detect-magic", "wizard", 5, None)
    caster["dnd"]["spellcasting"] = "int"
    caster["dnd"]["prepared"] = ["detect-magic"]
    dnd.refresh(caster)
    command(room, caster, "cast", spell="detect-magic", slot_level=1)
    dnd.drop_concentration(room, caster)
    assert rule_world.detect_magic(room, caster) == []
