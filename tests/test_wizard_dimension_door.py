import copy

import pytest

from app import dnd2024 as dnd, inventory
from test_battle_improvements import command
from test_wizard_persistent_spells import setup


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def prepare():
    room, caster, enemy = setup("dimension-door", "wizard", 7, None)
    caster["dnd"]["spellcasting"] = "int"
    dnd.refresh(caster)
    room["combat"]["positions"][caster["id"]] = dict(x=1, y=1)
    room["combat"]["positions"][enemy["id"]] = dict(x=20, y=1)
    return room, caster, enemy


def test_dimension_door_relocates_self_and_spends_action_and_slot():
    room, caster, _ = prepare()
    before = copy.deepcopy(room["combat"]["positions"][caster["id"]])
    result = command(
        room,
        caster,
        "cast",
        spell="dimension-door",
        slot_level=4,
        target_point=dict(x=8, y=1),
    )
    assert result["definition_id"] == "spell.dimension_door"
    assert room["combat"]["positions"][caster["id"]] == dict(x=8, y=1)
    assert room["combat"]["positions"][caster["id"]] != before
    assert caster["dnd"]["slots"]["4"]["remaining"] == 0
    assert room["combat"]["budgets"][caster["id"]]["action"] == 0


def test_dimension_door_rejects_occupied_destination_atomically():
    room, caster, enemy = prepare()
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(
            room,
            caster,
            "cast",
            spell="dimension-door",
            slot_level=4,
            target_point=room["combat"]["positions"][enemy["id"]],
        )
    assert room == before
