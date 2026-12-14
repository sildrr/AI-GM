import pytest

from app import dnd2024 as dnd, rules
from test_battle_improvements import command
from test_wizard_persistent_spells import setup


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


@pytest.mark.parametrize("cls,level,subclass", [("wizard", 7, None), ("fighter", 19, "eldritch-knight")])
def test_remove_curse_ends_server_owned_bestow_curse_effect(cls, level, subclass, monkeypatch):
    room, caster, target = setup("remove-curse", cls, level, subclass)
    caster["dnd"]["prepared"].append("bestow-curse")
    caster["dnd"]["spellcasting"] = "int"
    dnd.refresh(caster)
    monkeypatch.setattr(rules.dice, "roll_dice", lambda count, sides: [1] * count)
    command(room, caster, "cast", spell="bestow-curse", slot_level=3,
            targets=[target["id"]], parameters={"ability": "str"})
    curse = next(effect for effect in target["dnd"]["effects"] if effect.get("definition_id") == "spell.bestow_curse")
    room["combat"]["serial"] += 1
    room["combat"]["budgets"][caster["id"]] = dnd.budget(caster)
    result = command(room, caster, "cast", spell="remove-curse", slot_level=3,
                     targets=[target["id"]], parameters={"effect": curse["id"]})
    assert result["definition_id"] == "spell.remove_curse"
    assert not any(effect.get("id") == curse["id"] for effect in target["dnd"]["effects"])
