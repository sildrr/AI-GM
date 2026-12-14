import copy

import pytest

from app import dnd2024 as dnd, inventory, rule_runtime
from app.psionic_powers import flight_speed, elevation
from app.rule_context import room_scope
from app.rule_effects import end
from app.rule_state_validation import restore
from test_battle_improvements import command
from test_reaction_spells import answer
from test_wizard_persistent_spells import setup, dice, turn


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def prepare(cls="wizard", level=7, subclass=None):
    room, caster, enemy = setup("fly", cls, level, subclass)
    inventory.add(room, inventory.items(caster), "phb-f40c9eecac07", 1)
    caster["dnd"]["spellcasting"] = "int"
    dnd.refresh(caster)
    room["combat"]["positions"][caster["id"]] = dict(x=1, y=1)
    room["combat"]["positions"][enemy["id"]] = dict(x=20, y=1)
    return room, caster, enemy


def cast(room, caster, targets=None, rank=3):
    return command(room, caster, "cast", spell="fly", slot_level=rank,
                   targets=targets or [caster["id"]])


def state(actor):
    return next(effect for effect in actor["dnd"]["effects"]
                if effect.get("spec_id") == "spell.fly.effect")


@pytest.mark.parametrize("cls,level,subclass", [("wizard", 7, None), ("fighter", 19, "eldritch-knight")])
def test_shared_fly_spends_slot_and_action_keeps_material_and_grants_60_feet(cls, level, subclass):
    room, caster, enemy = prepare(cls, level, subclass)
    before_items = copy.deepcopy(inventory.items(caster))
    before_slots = caster["dnd"]["slots"]["3"]["remaining"]
    result = cast(room, caster)
    assert result["definition_id"] == "spell.fly"
    assert caster["dnd"]["slots"]["3"]["remaining"] == before_slots - 1
    assert inventory.items(caster) == before_items
    assert room["combat"]["budgets"][caster["id"]]["action"] == 0
    assert room["combat"]["budgets"][caster["id"]]["movement"] == 60
    assert flight_speed(room, caster) == 60
    assert caster["dnd"]["concentration"]["cast_id"] == state(caster)["cast_id"]
    assert caster["dnd"]["effective_speed"] == 30


def test_fly_movement_budget_preserves_distance_spent_and_dash_uses_flight_speed():
    room, caster, enemy = prepare()
    command(room, caster, "move", to=dict(x=3, y=1))
    cast(room, caster)
    assert room["combat"]["budgets"][caster["id"]]["movement"] == 50
    command(room, caster, "move", to=dict(x=3, y=1), elevation_ft=20)
    assert elevation(room, caster) == 20
    assert room["combat"]["budgets"][caster["id"]]["movement"] == 30
    with room_scope(room):
        turn(room, caster)
    assert room["combat"]["budgets"][caster["id"]]["movement"] == 60
    command(room, caster, "action", action="dash")
    assert room["combat"]["budgets"][caster["id"]]["movement"] == 120


@pytest.mark.parametrize("ending", ["concentration", "expiry", "dispel"])
def test_fly_end_falls_with_damage_and_restores_from_snapshot(ending, monkeypatch):
    room, caster, enemy = prepare()
    dice(monkeypatch)
    cast(room, caster)
    command(room, caster, "move", to=dict(x=1, y=1), elevation_ft=20)
    restored = copy.deepcopy(room)
    restore(restored)
    target = dnd.actor(restored, caster["id"])
    assert flight_speed(restored, target) == 60
    assert elevation(restored, target) == 20
    before = target["hp"]
    if ending == "concentration":
        dnd.drop_concentration(restored, target)
    elif ending == "expiry":
        restored["elapsed_hours"] = restored.get("elapsed_hours", 0) + 1 / 6
    else:
        end(restored, state(target)["id"])
    rule_runtime.expire(restored)
    assert elevation(restored, target) == 0
    assert target["hp"] == before - 12
    assert "prone" in target["conditions"]
    assert flight_speed(restored, target) == 0


def test_fly_hover_prevents_prone_and_incapacity_fall_on_recipient():
    room, caster, enemy = prepare()
    room["combat"]["positions"][enemy["id"]] = dict(x=2, y=1)
    cast(room, caster, [enemy["id"]])
    answer(room, "accept")
    room["combat"]["positions"][caster["id"]] = dict(x=15, y=1)
    with room_scope(room):
        turn(room, enemy)
    command(room, enemy, "move", to=dict(x=2, y=1), elevation_ft=20)
    dnd.add_condition(room, enemy, "incapacitated")
    rule_runtime.expire(room)
    assert elevation(room, enemy) == 20
    assert state(enemy)


@pytest.mark.parametrize("failure", ["range", "material", "height", "no_flight"])
def test_fly_invalid_requests_are_atomic(failure):
    room, caster, enemy = prepare()
    if failure == "material":
        inventory.items(caster)[:] = []
    if failure in {"height", "no_flight"}:
        if failure == "height":
            cast(room, caster)
        before = copy.deepcopy(room)
        with pytest.raises(ValueError):
            command(room, caster, "move", to=dict(x=1, y=1),
                    elevation_ft="20" if failure == "height" else 20)
    else:
        before = copy.deepcopy(room)
        with pytest.raises(ValueError):
            cast(room, caster, [enemy["id"]] if failure == "range" else None)
    assert room == before


def test_fly_upcast_two_willing_targets_and_decline_rolls_back():
    room, caster, enemy = prepare()
    room["combat"]["positions"][enemy["id"]] = dict(x=2, y=1)
    before = copy.deepcopy(caster["dnd"]["slots"])
    cast(room, caster, [caster["id"], enemy["id"]], rank=4)
    assert answer(room, "decline")["cancelled"]
    assert caster["dnd"]["slots"] == before
    assert flight_speed(room, caster) == 0
    cast(room, caster, [caster["id"], enemy["id"]], rank=4)
    answer(room, "accept")
    assert flight_speed(room, caster) == flight_speed(room, enemy) == 60
    assert state(caster)["cast_id"] == state(enemy)["cast_id"]


@pytest.mark.parametrize("suppression", ["suppressed", "suppressed_by"])
def test_fly_suppression_falls_once_and_resumes_without_automatic_ascent(suppression, monkeypatch):
    room, caster, enemy = prepare()
    dice(monkeypatch)
    cast(room, caster)
    command(room, caster, "move", to=dict(x=1, y=1), elevation_ft=20)
    effect = state(caster)
    effect[suppression] = True if suppression == "suppressed" else ["test"]
    before = caster["hp"]
    rule_runtime.expire(room)
    assert elevation(room, caster) == 0
    assert caster["hp"] == before - 12
    rule_runtime.expire(room)
    assert caster["hp"] == before - 12
    effect.pop(suppression)
    rule_runtime.expire(room)
    assert flight_speed(room, caster) == 60
    assert elevation(room, caster) == 0


def test_fly_speed_zero_keeps_magical_suspension():
    room, caster, enemy = prepare()
    cast(room, caster)
    command(room, caster, "move", to=dict(x=1, y=1), elevation_ft=20)
    dnd.add_condition(room, caster, "restrained")
    rule_runtime.expire(room)
    assert flight_speed(room, caster) == 0
    assert elevation(room, caster) == 20
    with pytest.raises(ValueError):
        command(room, caster, "move", to=dict(x=2, y=1), elevation_ft=20)
