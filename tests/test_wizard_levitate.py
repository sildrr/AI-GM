import pytest

from app import dnd2024 as dnd, inventory, item_catalog
from test_battle_improvements import command
from test_wizard_persistent_spells import setup


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def test_levitate_shared_template_sets_speed_zero(monkeypatch):
    room, caster, target = setup("levitate", "wizard", 7, None)
    room["custom_items"] = {"loop": dict(item_catalog.DEFINITIONS["diamond-50gp"], id="loop",
        name="皮环", tags=["material.levitate"], quantity=1)}
    inventory.add(room, inventory.items(caster), "loop", 1)
    caster["dnd"]["spellcasting"] = "int"
    dnd.refresh(caster)
    command(room, caster, "cast", spell="levitate", slot_level=2, targets=[caster["id"]])
    assert caster["dnd"]["effective_speed"] == 0
