import copy

import pytest

from app import dnd2024 as dnd, inventory, rule_runtime
from app.rule_state_validation import restore
from app.rule_context import room_scope
from test_battle_improvements import command
from test_wizard_persistent_spells import setup, dice, turn
from test_reaction_spells import answer


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def prepare(cls="wizard", level=7, subclass=None):
    room, caster, enemy = setup("haste", cls, level, subclass)
    inventory.add(room, inventory.items(caster), "phb-f40c9eecac07", 1)
    caster["dnd"]["spellcasting"] = "int"
    dnd.refresh(caster)
    room["combat"]["positions"][caster["id"]] = dict(x=1, y=1)
    room["combat"]["positions"][enemy["id"]] = dict(x=5, y=1)
    return room, caster, enemy


@pytest.mark.parametrize("cls,level,subclass", [("wizard", 7, None), ("fighter", 19, "eldritch-knight")])
def test_haste_shared_cast_applies_ac_speed_and_dex_save_advantage(cls, level, subclass, monkeypatch):
    room, caster, enemy = prepare(cls, level, subclass)
    before_ac = enemy["ac"]
    before_speed = enemy["dnd"]["effective_speed"]
    dice(monkeypatch, 1)
    result = command(room, caster, "cast", spell="haste", slot_level=3, targets=[enemy["id"]])
    assert result["waiting_for_rule_decision"]
    result = answer(room, "accept")
    assert result["definition_id"] == "spell.haste"
    assert enemy["ac"] == before_ac + 2
    assert enemy["dnd"]["effective_speed"] == before_speed * 2
    assert enemy["dnd"]["concentration"] is None
    observed = []
    original = dnd.d20

    def record(*args, **kwargs):
        value = original(*args, **kwargs)
        if len(args) > 2 and args[2] == "save":
            observed.append(value)
        return value

    monkeypatch.setattr(dnd, "d20", record)
    with room_scope(room):
        dnd.d20(enemy, "dex", "save", dc=10)
    assert observed[-1]["advantage"]


def test_haste_material_is_nonconsumed_and_concentration_ends_bonuses():
    room, caster, enemy = prepare()
    items = copy.deepcopy(inventory.items(caster))
    before_ac = enemy["ac"]
    command(room, caster, "cast", spell="haste", slot_level=3, targets=[enemy["id"]])
    answer(room, "accept")
    assert inventory.items(caster) == items
    dnd.drop_concentration(room, caster)
    rule_runtime.expire(room)
    assert enemy["ac"] == before_ac
    assert "incapacitated" in enemy["conditions"]
    assert enemy["dnd"]["effective_speed"] == 0
    turn(room, enemy, "turn_end")
    assert "incapacitated" not in enemy["conditions"]
    assert enemy["dnd"]["effective_speed"] == enemy["dnd"]["speed"]


@pytest.mark.parametrize("reason", ["material", "range"])
def test_haste_missing_material_and_out_of_range_are_atomic(reason):
    room, caster, enemy = prepare()
    if reason == "material":
        inventory.items(caster)[:] = []
    else:
        room["combat"]["positions"][enemy["id"]] = dict(x=23, y=1)
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(room, caster, "cast", spell="haste", slot_level=3, targets=[enemy["id"]])
    assert room == before


def test_haste_snapshot_restore_preserves_derived_effects():
    room, caster, enemy = prepare()
    result = command(room, caster, "cast", spell="haste", slot_level=3, targets=[enemy["id"]])
    assert result["waiting_for_rule_decision"]
    answer(room, "accept")
    restored = copy.deepcopy(room)
    restore(restored)
    target = dnd.actor(restored, enemy["id"])
    assert target["ac"] == 14 and target["dnd"]["effective_speed"] == 60


def test_haste_decline_preserves_slot_materials_and_target():
    room, caster, enemy = prepare()
    before_slots = copy.deepcopy(caster["dnd"]["slots"])
    before_items = copy.deepcopy(inventory.items(caster))
    before_target = copy.deepcopy(enemy)
    command(room, caster, "cast", spell="haste", slot_level=3, targets=[enemy["id"]])
    assert answer(room, "decline")["cancelled"]
    assert caster["dnd"]["slots"] == before_slots
    assert inventory.items(caster) == before_items
    assert enemy == before_target


def test_haste_self_expiry_removes_statistics_and_save_advantage():
    room, caster, enemy = prepare()
    before_ac = caster["ac"]
    command(room, caster, "cast", spell="haste", slot_level=3, targets=[caster["id"]])
    assert caster["ac"] == before_ac + 2
    room["elapsed_hours"] = room.get("elapsed_hours", 0) + 1 / 60
    rule_runtime.expire(room)
    assert caster["ac"] == before_ac
    assert "incapacitated" in caster["conditions"]
    assert caster["dnd"]["effective_speed"] == 0
    turn(room, caster, "turn_end")
    assert "incapacitated" not in caster["conditions"]
    assert caster["dnd"]["effective_speed"] == caster["dnd"]["speed"]
    with room_scope(room):
        assert not dnd.d20(caster, "dex", "save")["advantage"]


def test_haste_suppression_restores_statistics_without_accumulation():
    room, caster, enemy = prepare()
    before_ac = caster["ac"]
    command(room, caster, "cast", spell="haste", slot_level=3, targets=[caster["id"]])
    state = caster["dnd"]["rule_derived"][0]
    state["suppressed"] = True
    dnd.refresh(caster)
    assert caster["ac"] == before_ac
    assert caster["dnd"]["effective_speed"] == caster["dnd"]["speed"]
    state.pop("suppressed")
    for iteration in range(3):
        dnd.refresh(caster)
        assert caster["ac"] == before_ac + 2
        assert caster["dnd"]["effective_speed"] == caster["dnd"]["speed"] * 2


def test_haste_extra_action_belongs_to_recipient_and_is_limited():
    room, caster, enemy = prepare()
    command(room, caster, "cast", spell="haste", slot_level=3, targets=[enemy["id"]])
    answer(room, "accept")
    turn(room, enemy)
    budget = room["combat"]["budgets"][enemy["id"]]
    assert budget["restricted_actions"][0]["remaining"] == 1
    assert not room["combat"]["budgets"][caster["id"]].get("restricted_actions")
    dnd.turn_budget(room, enemy)
    with pytest.raises(ValueError):
        dnd.turn_budget(room, enemy, action_tag="dodge")
    with pytest.raises(ValueError):
        dnd.turn_budget(room, enemy, magic=True)
    dnd.turn_budget(room, enemy, action_tag="dash")
    with pytest.raises(ValueError):
        dnd.turn_budget(room, enemy, action_tag="dash")
    rule_runtime.on_turn(room, "turn_start", enemy["id"])
    assert len(budget["restricted_actions"]) == 1


def test_haste_extra_attack_does_not_grant_extra_attack_sequence():
    room, caster, enemy = prepare("fighter", 19, "eldritch-knight")
    command(room, caster, "cast", spell="haste", slot_level=3, targets=[caster["id"]])
    turn(room, caster)
    budget = room["combat"]["budgets"][caster["id"]]
    budget["action"] = 0
    dnd.turn_budget(room, caster, attack=True)
    assert budget["attacks"] == 0
    with pytest.raises(ValueError):
        dnd.turn_budget(room, caster, attack=True)


@pytest.mark.parametrize("end", ["concentration", "suppression"])
def test_haste_unused_action_is_disabled_with_its_effect(end):
    room, caster, enemy = prepare()
    command(room, caster, "cast", spell="haste", slot_level=3, targets=[enemy["id"]])
    answer(room, "accept")
    turn(room, enemy)
    if end == "concentration":
        dnd.drop_concentration(room, caster)
    else:
        next(effect for effect in enemy["dnd"]["effects"] if effect.get("type") == "rule_ongoing")["suppressed"] = True
    room["combat"]["budgets"][enemy["id"]]["action"] = 0
    with pytest.raises(ValueError):
        dnd.turn_budget(room, enemy, action_tag="dash")


def test_haste_recipient_turn_snapshot_preserves_single_extra_action():
    room, caster, enemy = prepare()
    command(room, caster, "cast", spell="haste", slot_level=3, targets=[enemy["id"]])
    answer(room, "accept")
    turn(room, enemy)
    restored = copy.deepcopy(room)
    restore(restored)
    target = dnd.actor(restored, enemy["id"])
    budget = restored["combat"]["budgets"][target["id"]]
    budget["action"] = 0
    dnd.turn_budget(restored, target, action_tag="disengage")
    rule_runtime.on_turn(restored, "turn_start", target["id"])
    with pytest.raises(ValueError):
        dnd.turn_budget(restored, target, action_tag="disengage")


@pytest.mark.parametrize("cls,level,subclass", [("wizard", 7, None), ("fighter", 19, "eldritch-knight")])
def test_haste_self_cast_grants_immediate_single_attack(cls, level, subclass):
    room, caster, enemy = prepare(cls, level, subclass)
    command(room, caster, "cast", spell="haste", slot_level=3, targets=[caster["id"]])
    assert room["combat"]["budgets"][caster["id"]]["action"] == 0
    dnd.turn_budget(room, caster, attack=True)
    assert room["combat"]["budgets"][caster["id"]]["attacks"] == 0
    with pytest.raises(ValueError):
        dnd.turn_budget(room, caster, attack=True)


def test_haste_lethargy_does_not_end_on_the_current_turn_end():
    room, caster, enemy = prepare()
    command(room, caster, "cast", spell="haste", slot_level=3, targets=[caster["id"]])
    dnd.drop_concentration(room, caster)
    rule_runtime.on_turn(room, "turn_end", caster["id"])
    assert "incapacitated" in caster["conditions"]
    assert caster["dnd"]["effective_speed"] == 0
    turn(room, caster)
    assert "incapacitated" in caster["conditions"]
    turn(room, caster, "turn_end")
    assert "incapacitated" not in caster["conditions"]
    assert caster["dnd"]["effective_speed"] == caster["dnd"]["speed"]


@pytest.mark.parametrize("ending", ["concentration", "dispel", "expiry"])
def test_haste_lethargy_persists_through_restore_until_recipient_next_turn_end(ending):
    from app.rule_effects import end

    room, caster, enemy = prepare()
    command(room, caster, "cast", spell="haste", slot_level=3, targets=[enemy["id"]])
    answer(room, "accept")
    room["combat"]["positions"][enemy["id"]] = dict(x=23, y=1)
    if ending == "concentration":
        dnd.drop_concentration(room, caster)
    elif ending == "dispel":
        state = next(effect for effect in enemy["dnd"]["effects"] if effect.get("type") == "rule_ongoing")
        end(room, state["id"])
    else:
        room["elapsed_hours"] = room.get("elapsed_hours", 0) + 1 / 60
    rule_runtime.expire(room)
    restored = copy.deepcopy(room)
    restore(restored)
    target = dnd.actor(restored, enemy["id"])
    turn(restored, target)
    assert target["dnd"]["effective_speed"] == 0
    with pytest.raises(ValueError, match="失能"):
        dnd.turn_budget(restored, target)
    turn(restored, caster, "turn_end")
    assert "incapacitated" in target["conditions"]
    turn(restored, target, "turn_end")
    assert "incapacitated" not in target["conditions"]
    assert target["dnd"]["effective_speed"] == target["dnd"]["speed"]


