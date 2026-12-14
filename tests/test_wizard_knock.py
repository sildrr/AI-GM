import pytest

from app import dnd2024 as dnd
from app.rule_library import library
from test_battle_improvements import command
from test_wizard_persistent_spells import setup


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


@pytest.mark.parametrize("cls,level,subclass", [("wizard", 7, None), ("fighter", 19, "eldritch-knight")])
def test_knock_unlocks_server_registered_lock_for_wizard_and_eldritch_knight(cls, level, subclass):
    room, caster, _ = setup("knock", cls, level, subclass)
    caster["dnd"]["spellcasting"] = "int"
    dnd.refresh(caster)
    lock_id = "object:locked-chest"
    room.setdefault("rule_runtime", {}).setdefault("objects", []).append({
        "id": lock_id,
        "target": caster["id"],
        "locked": True,
        "item_ids": [],
    })
    result = command(room, caster, "cast", spell="knock", slot_level=2,
                     parameters={"object": lock_id})
    assert result["definition_id"] == "spell.knock"
    assert library().alias("cast", "knock") == "spell.knock"
    assert room["rule_runtime"]["objects"][0]["locked"] is False
