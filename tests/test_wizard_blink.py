import pytest

from app import dnd2024 as dnd, rules, rule_runtime as runtime, tactical
from app.rule_library import library
from test_battle_improvements import command
from test_wizard_persistent_spells import setup


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


@pytest.mark.parametrize("cls,level,subclass", [("wizard", 7, None), ("fighter", 19, "eldritch-knight")])
def test_blink_shared_template_teleports_on_successful_turn_end(cls, level, subclass, monkeypatch):
    room, caster, enemy = setup("blink", cls, level, subclass)
    caster["dnd"]["spellcasting"] = "int"
    dnd.refresh(caster)
    monkeypatch.setattr(rules.dice, "roll_dice", lambda count, sides: [20] * count)
    before = dict(room["combat"]["positions"][caster["id"]])
    result = command(room, caster, "cast", spell="blink", slot_level=3)
    assert result["definition_id"] == "spell.blink"
    assert library().alias("cast", "blink") == "spell.blink"
    room["combat"]["serial"] += 1
    runtime.on_turn(room, "turn_end", caster["id"])
    after = room["combat"]["positions"][caster["id"]]
    assert after != before
    assert tactical.distance(room, caster["id"], enemy["id"]) <= 10
