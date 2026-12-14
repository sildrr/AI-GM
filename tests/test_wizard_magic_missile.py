import copy

import pytest

from app import dnd2024 as dnd, rules
from test_battle_improvements import command
from test_wizard_persistent_spells import setup


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def prepare(cls="wizard", level=5, subclass=None):
    room, caster, enemy = setup("magic-missile", cls, level, subclass)
    caster["dnd"]["spellcasting"] = "int"
    caster["dnd"]["prepared"] = ["magic-missile"]
    dnd.refresh(caster)
    for target in room["combat"]["enemies"]:
        target["hp"] = target["max_hp"] = 100
        target["ac"] = 30
    return room, caster, enemy


def fixed_d4(monkeypatch, value=4):
    monkeypatch.setattr(
        rules.dice, "roll_dice", lambda count, sides: [value if sides == 4 else 10] * count
    )


def cast(room, caster, targets, rank=1, parameters=None):
    return command(
        room,
        caster,
        "cast",
        spell="magic-missile",
        slot_level=rank,
        targets=[target["id"] for target in targets],
        parameters=parameters or {},
    )


def test_single_target_has_three_independent_force_darts(monkeypatch):
    room, caster, enemy = prepare()
    fixed_d4(monkeypatch)
    before = enemy["hp"]
    result = cast(room, caster, [enemy])
    assert before - enemy["hp"] == 15
    assert len([row for row in result["trace"] if row.get("type") == "roll"]) == 3
    assert caster["dnd"]["slots"]["1"]["remaining"] == 3


def test_multiple_targets_require_and_honor_server_checked_allocation(monkeypatch):
    room, caster, first = prepare()
    second = room["combat"]["enemies"][1]
    fixed_d4(monkeypatch)
    cast(
        room,
        caster,
        [first, second],
        parameters={"missiles": [
            {"actor_id": first["id"], "amount": 2},
            {"actor_id": second["id"], "amount": 1},
        ]},
    )
    assert first["hp"] == 90 and second["hp"] == 95


def test_allocation_must_match_total_and_is_atomic(monkeypatch):
    room, caster, first = prepare()
    second = room["combat"]["enemies"][1]
    fixed_d4(monkeypatch)
    before = copy.deepcopy(room)
    with pytest.raises(ValueError, match="分配次数"):
        cast(
            room,
            caster,
            [first, second],
            parameters={"missiles": [
                {"actor_id": first["id"], "amount": 1},
                {"actor_id": second["id"], "amount": 1},
            ]},
        )
    assert room == before


@pytest.mark.parametrize("rank,count", [(2, 4), (4, 6)])
def test_upcasting_adds_one_dart_per_slot_level(monkeypatch, rank, count):
    room, caster, enemy = prepare(level=7)
    fixed_d4(monkeypatch)
    before = enemy["hp"]
    cast(room, caster, [enemy], rank)
    assert before - enemy["hp"] == count * 5


def test_shared_definition_is_available_to_eldritch_knight(monkeypatch):
    from test_eldritch_spellcasting import setup as knight_setup, choose

    room, caster, enemy = knight_setup()
    choose(room, caster, spells=["magic-missile", "shield", "mage-armor"])
    room["combat"]["active"] = True
    fixed_d4(monkeypatch)
    before = enemy["hp"]
    assert cast(room, caster, [enemy])["definition_id"] == "spell.magic_missile"
    assert before - enemy["hp"] == 15
    assert caster["dnd"]["slots"]["1"]["remaining"] == 1


@pytest.mark.parametrize("defense,expected", [("resistances", 6), ("immunities", 0), ("vulnerabilities", 30)])
def test_force_defenses_apply_to_each_dart(monkeypatch, defense, expected):
    room, caster, enemy = prepare()
    fixed_d4(monkeypatch)
    enemy["dnd"][defense] = ["force"]
    before = enemy["hp"]
    cast(room, caster, [enemy])
    assert before - enemy["hp"] == expected


def test_darts_use_independent_damage_rolls(monkeypatch):
    room, caster, enemy = prepare()
    faces = iter([1, 2, 4])
    monkeypatch.setattr(rules.dice, "roll_dice", lambda count, sides: [next(faces)] * count)
    before = enemy["hp"]
    cast(room, caster, [enemy])
    assert before - enemy["hp"] == 10


def test_silence_rejects_cast_without_spending_resources():
    room, caster, enemy = prepare()
    caster["conditions"].append("silenced")
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        cast(room, caster, [enemy])
    assert room == before
