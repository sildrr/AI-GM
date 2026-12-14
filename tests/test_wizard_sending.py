"""Server-recorded delivery for Sending."""

from app import dnd2024 as dnd, inventory, item_catalog
from test_battle_improvements import command
from test_wizard_persistent_spells import setup


def test_sending_consumes_slot_and_records_message():
    room, caster, target = setup("sending", "wizard", 7)
    room["custom_items"] = {"wire": dict(item_catalog.DEFINITIONS["diamond-50gp"], id="wire", name="铜丝", tags=["material.sending"], quantity=1)}
    inventory.add(room, inventory.items(caster), "wire", 1)
    caster["dnd"]["spellcasting"] = "int"
    dnd.refresh(caster)
    before = caster["dnd"]["slots"]["3"]["remaining"]

    result = command(
        room,
        caster,
        "cast",
        spell="sending",
        targets=[target["id"]],
        slot_level=3,
        parameters={"message": "队伍在北门集合。"},
    )

    message = next(effect for effect in result["effects"] if effect["type"] == "message")
    assert message["source"] == caster["id"]
    assert message["recipient"] == target["id"]
    assert message["text"] == "队伍在北门集合。"
    assert caster["dnd"]["slots"]["3"]["remaining"] == before - 1


def test_eldritch_knight_can_cast_shared_wizard_sending():
    room, caster, target = setup("sending", "fighter", 19, "eldritch-knight")
    room["custom_items"] = {"wire": dict(item_catalog.DEFINITIONS["diamond-50gp"], id="wire", name="铜丝", tags=["material.sending"], quantity=1)}
    inventory.add(room, inventory.items(caster), "wire", 1)
    caster["dnd"]["spellcasting"] = "int"
    dnd.refresh(caster)

    result = command(
        room, caster, "cast", spell="sending", targets=[target["id"]],
        slot_level=3, parameters={"message": "共享法术表已生效。"},
    )
    assert next(effect for effect in result["effects"] if effect["type"] == "message")["recipient"] == target["id"]
