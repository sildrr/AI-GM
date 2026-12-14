import pytest

from app import dnd2024 as dnd, inventory, item_catalog
from test_battle_improvements import command
from test_wizard_persistent_spells import setup


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


@pytest.mark.parametrize("cls,level,subclass", [("wizard", 7, None), ("fighter", 19, "eldritch-knight")])
def test_arcane_lock_consumes_material_and_locks_server_object(cls, level, subclass):
    room, caster, _ = setup("arcane-lock", cls, level, subclass)
    room["custom_items"] = {"gold-dust": dict(item_catalog.DEFINITIONS["diamond-50gp"], id="gold-dust", name="金粉", tags=["material.arcane_lock"], quantity=1)}
    inventory.add(room, inventory.items(caster), "gold-dust", 1)
    caster["dnd"]["spellcasting"] = "int"
    dnd.refresh(caster)
    lock_id = "object:arcane-lock"
    room.setdefault("rule_runtime", {}).setdefault("objects", []).append({"id": lock_id, "target": caster["id"], "locked": False, "item_ids": []})
    result = command(room, caster, "cast", spell="arcane-lock", slot_level=2, parameters={"object": lock_id})
    assert result["definition_id"] == "spell.arcane_lock"
    assert room["rule_runtime"]["objects"][0]["locked"] is True
    assert not any(item.get("tags") == ["material.arcane_lock"] for item in inventory.items(caster))
