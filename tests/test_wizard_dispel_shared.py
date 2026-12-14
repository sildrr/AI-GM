import pytest

from app import dnd2024 as dnd, rules
from test_battle_improvements import command
from test_wizard_persistent_spells import setup, turn


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def cast_target(room, caster, rank):
    command(room, caster, "cast", spell="mirror-image", slot_level=rank)
    return next(e["id"] for e in caster["dnd"]["effects"] if e.get("type") == "rule_ongoing")


def test_dispel_magic_ends_lower_effect_without_check():
    room, caster, target = setup("mirror-image")
    caster["dnd"]["spellcasting"] = "int"
    dnd.refresh(caster)
    effect_id = cast_target(room, caster, 2)
    caster["dnd"]["prepared"] = ["dispel-magic"]
    turn(room, caster)
    result = command(room, caster, "cast", spell="dispel-magic", slot_level=3,
                     targets=[caster["id"]], parameters={"effect": effect_id})
    assert result["rolls"] == []
    assert not any(e.get("id") == effect_id for e in caster["dnd"]["effects"])
