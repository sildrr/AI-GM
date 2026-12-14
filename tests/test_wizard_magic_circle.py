import pytest

from app import dnd2024 as dnd, inventory, item_catalog, rule_world
from app import battlefield as grid
from test_battle_improvements import command
from test_wizard_persistent_spells import setup


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


@pytest.mark.parametrize("cls,level,subclass", [("wizard", 7, None), ("fighter", 19, "eldritch-knight")])
def test_magic_circle_blocks_selected_creature_type_in_server_zone(cls, level, subclass):
    room, caster, enemy = setup("magic-circle", cls, level, subclass)
    room["combat"]["map"] = grid.validate(dict(width=20, height=8, obstacles=[], regions=[dict(id="ground", name="平地", runs=[[y, 0, 20] for y in range(8)], elevation_ft=0)]))
    room["combat"]["positions"][caster["id"]] = {"x": 2, "y": 2}
    room["combat"]["positions"][enemy["id"]] = {"x": 5, "y": 2}
    enemy["dnd"]["creature_type"] = "fiend"
    room["custom_items"] = {"circle-material": dict(item_catalog.DEFINITIONS["diamond-50gp"], id="circle-material", name="圣水与粉末", tags=["material.magic_circle"], quantity=1)}
    inventory.add(room, inventory.items(caster), "circle-material", 1)
    caster["dnd"]["spellcasting"] = "int"
    dnd.refresh(caster)
    result = command(room, caster, "cast", spell="magic-circle", slot_level=3, target_point={"x": 4, "y": 2}, parameters={"creature_type": "fiend"})
    assert result["definition_id"] == "spell.magic_circle"
    zone = next(row for row in room["rule_runtime"]["zones"] if row["spec_id"] == "spell.magic_circle.zone")
    assert rule_world.affect(room, zone, enemy["id"])
    assert rule_world.movement_cost(room, {"x": 4, "y": 2}, {"x": 6, "y": 2}, enemy["id"]) == float("inf")
