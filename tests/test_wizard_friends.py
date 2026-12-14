import pytest

from app import dnd2024 as dnd
from app.rule_context import room_scope
from test_battle_improvements import command
from test_wizard_persistent_spells import setup


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def test_friends_grants_charisma_check_advantage_and_expires():
    room, caster, target = setup("friends", "wizard", 3, None)
    caster["dnd"]["spellcasting"] = "int"
    caster["dnd"]["prepared"] = ["friends"]
    dnd.refresh(caster)
    room["combat"]["positions"][caster["id"]] = {"x": 2, "y": 1}
    room["combat"]["positions"][target["id"]] = {"x": 3, "y": 1}
    command(room, caster, "cast", spell="friends", targets=[target["id"]])
    with room_scope(room):
        result = dnd.d20(target, "cha", "check")
    assert result["advantage"]
    room["elapsed_hours"] = room.get("elapsed_hours", 0) + 1 / 60
    from app import rule_runtime
    rule_runtime.expire(room)
    with room_scope(room):
        result = dnd.d20(target, "cha", "check")
    assert not result["advantage"]
