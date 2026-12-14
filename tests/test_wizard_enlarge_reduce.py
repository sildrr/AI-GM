import pytest

from app import dnd2024 as dnd, inventory, item_catalog, rule_ongoing, rules
from app.rule_context import room_scope
from test_battle_improvements import command
from test_wizard_persistent_spells import setup


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def prepare(cls="wizard", level=7, subclass=None):
    room, caster, target = setup("enlarge-reduce", cls, level, subclass)
    room["custom_items"] = {
        "iron-test": dict(item_catalog.DEFINITIONS["diamond-50gp"],
                           id="iron-test", name="铁粉", tags=["material.enlarge_reduce"], quantity=1)
    }
    inventory.add(room, inventory.items(caster), "iron-test", 1)
    caster["dnd"]["spellcasting"] = "int"
    dnd.refresh(caster)
    return room, caster, target


@pytest.mark.parametrize("cls,level,subclass", [("wizard", 7, None), ("fighter", 19, "eldritch-knight")])
@pytest.mark.parametrize("effect", ["enlarge", "reduce"])
def test_shared_template_applies_strength_and_reduce_damage(cls, level, subclass, effect, monkeypatch):
    room, caster, target = prepare(cls, level, subclass)
    target = caster
    result = command(room, caster, "cast", spell="enlarge-reduce", slot_level=2,
                     targets=[target["id"]], parameters={"effect": effect})
    assert result.get("accepted", True)
    with room_scope(room):
        check = dnd.d20(target, "str", "check", dc=30)
    assert check["advantage"] is (effect == "enlarge")
    assert check["disadvantage"] is (effect == "reduce")
    if effect == "reduce":
        monkeypatch.setattr(rules.dice, "roll_dice", lambda n, s: [4] * n)
        assert rule_ongoing.damage_roll(room, target, 10)[0] == 6
    else:
        assert rule_ongoing.damage_roll(room, target, 10) == (10, [])
