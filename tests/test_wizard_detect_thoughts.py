from app import dnd2024 as dnd, inventory, item_catalog
from test_battle_improvements import command
from test_wizard_persistent_spells import setup


def test_detect_thoughts_installs_telepathic_perception():
    room, caster, target = setup("detect-thoughts", "wizard", 5)
    room["custom_items"] = {"copper": dict(item_catalog.DEFINITIONS["diamond-50gp"], id="copper", name="铜币", tags=["material.detect_thoughts"], quantity=1)}
    inventory.add(room, inventory.items(caster), "copper", 1)
    caster["dnd"]["spellcasting"] = "int"
    dnd.refresh(caster)
    result = command(room, caster, "cast", spell="detect-thoughts", slot_level=2, targets=[target["id"]])
    assert result["definition_id"] == "spell.detect_thoughts"
    assert any(row["spec_id"] == "spell.detect_thoughts.sense" for row in room["rule_runtime"]["perceptions"])
