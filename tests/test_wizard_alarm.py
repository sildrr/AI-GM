"""Alarm's persistent zone is server-owned and source-bound."""

from app import dnd2024 as dnd, inventory, item_catalog
from test_battle_improvements import command
from test_wizard_persistent_spells import setup


def test_alarm_creates_eight_hour_zone():
    room, caster, _ = setup("alarm", "wizard", 3)
    room["combat"]["positions"][caster["id"]] = {"x": 1, "y": 1}
    room["custom_items"] = {"alarm-material": dict(item_catalog.DEFINITIONS["diamond-50gp"], id="alarm-material", name="铃与银线", tags=["material.alarm"], quantity=1)}
    inventory.add(room, inventory.items(caster), "alarm-material", 1)
    caster["dnd"]["spellcasting"] = "int"
    dnd.refresh(caster)

    result = command(room, caster, "cast", spell="alarm", slot_level=1, target_point={"x": 2, "y": 1})
    assert result["definition_id"] == "spell.alarm"
    zone = next(row for row in room["rule_runtime"]["zones"] if row["spec_id"] == "spell.alarm.zone")
    assert zone["id"]
    assert zone["expires_hours"] - room.get("elapsed_hours", 0) == 8
