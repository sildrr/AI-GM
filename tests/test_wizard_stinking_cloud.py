import pytest

import copy

from app import dnd2024 as dnd, inventory, item_catalog, rule_runtime
from app.rule_effects import end
from app.rule_state_validation import restore
from test_battle_improvements import command
from test_wizard_persistent_spells import setup, turn, dice


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def prepare(cls="wizard", level=7, subclass=None):
    room, caster, target = setup("stinking-cloud", cls, level, subclass)
    room["custom_items"] = {"egg-test": dict(item_catalog.DEFINITIONS["diamond-50gp"],
        id="egg-test", name="臭鸡蛋", tags=["material.stinking_cloud"], quantity=1)}
    inventory.add(room, inventory.items(caster), "egg-test", 1)
    caster["dnd"]["spellcasting"] = "int"
    dnd.refresh(caster)
    room["combat"]["positions"][caster["id"]] = dict(x=1, y=1)
    room["combat"]["positions"][target["id"]] = dict(x=4, y=1)
    return room, caster, target


def cast(room, caster):
    return command(room, caster, "cast", spell="stinking-cloud", slot_level=3,
                   target_point=dict(x=4, y=1))


@pytest.mark.parametrize("cls,level,subclass", [("wizard", 7, None), ("fighter", 19, "eldritch-knight")])
def test_stinking_cloud_failed_save_poisoned_and_loses_action_or_bonus(monkeypatch, cls, level, subclass):
    room, caster, target = prepare(cls, level, subclass)
    dice(monkeypatch, 1)
    cast(room, caster)
    turn(room, target)
    assert "poisoned" in target["conditions"]
    assert room["combat"]["budgets"][target["id"]]["action"] == 1
    with pytest.raises(ValueError, match="不能执行动作"):
        dnd.turn_budget(room, target, "action")
    with pytest.raises(ValueError, match="不能执行附赠动作"):
        dnd.turn_budget(room, target, "bonus")
    dnd.turn_budget(room, target, "reaction")
    assert room["combat"]["budgets"][target["id"]]["reaction"] == 0


def test_stinking_cloud_successful_save_has_no_condition(monkeypatch):
    room, caster, target = prepare()
    dice(monkeypatch, 20)
    cast(room, caster)
    turn(room, target)
    assert "poisoned" not in target["conditions"]


def test_stinking_cloud_poison_ends_at_target_turn_end(monkeypatch):
    room, caster, target = prepare()
    dice(monkeypatch, 1)
    cast(room, caster)
    turn(room, target)
    assert "poisoned" in target["conditions"]
    serial = room["combat"]["serial"]
    rule_runtime.on_turn(room, "turn_end", target["id"])
    assert room["combat"]["serial"] == serial
    assert "poisoned" not in target["conditions"]
    dnd.turn_budget(room, target, "action")
    dnd.turn_budget(room, target, "bonus")


def test_stinking_cloud_poison_immunity_prevents_both_action_restrictions(monkeypatch):
    room, caster, target = prepare()
    target["dnd"]["condition_immunities"] = ["poisoned"]
    dice(monkeypatch, 1)
    cast(room, caster)
    turn(room, target)
    assert "poisoned" not in target["conditions"]
    dnd.turn_budget(room, target, "action")
    dnd.turn_budget(room, target, "bonus")


@pytest.mark.parametrize("change", ["remove", "suppress"])
def test_stinking_cloud_restrictions_require_its_own_poison_grant(monkeypatch, change):
    room, caster, target = prepare()
    dice(monkeypatch, 1)
    cast(room, caster)
    turn(room, target)
    poison = next(effect for effect in target["dnd"]["effects"]
                  if effect.get("type") == "rule_condition" and effect.get("condition") == "poisoned")
    if change == "remove":
        end(room, poison["id"])
    else:
        poison["suppressed"] = True
    dnd.turn_budget(room, target, "action")
    dnd.turn_budget(room, target, "bonus")


def test_stinking_cloud_snapshot_retains_current_turn_deadline(monkeypatch):
    room, caster, target = prepare()
    dice(monkeypatch, 1)
    cast(room, caster)
    turn(room, target)
    restored = copy.deepcopy(room)
    restore(restored)
    target = dnd.actor(restored, target["id"])
    with pytest.raises(ValueError, match="不能执行动作"):
        dnd.turn_budget(restored, target, "action")
    rule_runtime.on_turn(restored, "turn_end", target["id"])
    assert "poisoned" not in target["conditions"]


def test_stinking_cloud_no_creation_or_entry_poison_and_leaving_keeps_turn_poison(monkeypatch):
    from test_cloud_of_daggers import move

    room, caster, target = prepare()
    dice(monkeypatch, 1)
    cast(room, caster)
    assert "poisoned" not in target["conditions"]
    move(room, target, dict(x=16, y=1), teleport=True)
    move(room, target, dict(x=4, y=1), teleport=True)
    assert "poisoned" not in target["conditions"]
    turn(room, target)
    move(room, target, dict(x=16, y=1), teleport=True)
    assert "poisoned" in target["conditions"]
    with pytest.raises(ValueError, match="不能执行动作"):
        dnd.turn_budget(room, target, "action")
    rule_runtime.on_turn(room, "turn_end", target["id"])
    assert "poisoned" not in target["conditions"]


def test_stinking_cloud_strong_wind_disperses_zone(monkeypatch):
    room, caster, target = prepare()
    dice(monkeypatch, 1)
    cast(room, caster)
    room["combat"]["map"]["wind"] = "strong"
    rule_runtime.on_turn(room, "turn_start", caster["id"])
    assert not room["rule_runtime"]["zones"]
