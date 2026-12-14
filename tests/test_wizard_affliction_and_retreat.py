"""2024 non-concentration afflictions and cast-owned bonus-action Dash."""

import copy
import json

import pytest

from app import dnd2024 as dnd, battle_preview, tactical, rule_runtime as runtime
from app import rule_ongoing
from app.rule_spell_bridge import specifications
from app.rule_state_validation import restore
from app.class_abilities import options
from test_wizard_persistent_spells import setup, turn, dice
from test_battle_improvements import command


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def prepare(spell, cls="wizard", level=7, subclass=None):
    room, c, enemy = setup(spell, cls, level, subclass)
    c["dnd"]["spellcasting"] = "int"
    dnd.refresh(c)
    return room, c, enemy


def afflict(room, c, targets, mode="blinded", rank=2):
    return command(room, c, "cast", spell="blindness-deafness", slot_level=rank,
                   targets=[a["id"] for a in targets], parameters=dict(condition=mode))


@pytest.mark.parametrize("cls,level,subclass", [("wizard", 7, None), ("fighter", 13, "eldritch-knight")])
@pytest.mark.parametrize("mode", ["blinded", "deafened"])
def test_affliction_cost_choice_and_shared_definition(cls, level, subclass, mode, monkeypatch):
    room, c, enemy = prepare("blindness-deafness", cls, level, subclass)
    dice(monkeypatch, 1)
    before = c["dnd"]["slots"]["2"]["remaining"]
    hp = enemy["hp"]
    result = afflict(room, c, [enemy], mode)
    assert result["definition_id"] == "spell.blindness_deafness"
    assert enemy["hp"] == hp and mode in enemy["conditions"]
    assert ("deafened" if mode == "blinded" else "blinded") not in enemy["conditions"]
    assert c["dnd"]["slots"]["2"]["remaining"] == before - 1
    assert room["combat"]["budgets"][c["id"]]["action"] == 0
    assert not c["dnd"]["concentration"]


def test_upcast_repeat_save_is_per_target_and_uses_spell_source(monkeypatch):
    room, c, enemy = prepare("blindness-deafness")
    other = room["combat"]["enemies"][1]
    room["combat"]["positions"][other["id"]] = dict(x=4, y=1)
    dice(monkeypatch, 1)
    afflict(room, c, [enemy, other], rank=3)
    assert all("blinded" in a["conditions"] for a in (enemy, other))
    observed, original = [], dnd.d20
    def save(*args, **kwargs):
        observed.append(kwargs)
        return original(*args, **kwargs)
    monkeypatch.setattr(dnd, "d20", save)
    turn(room, enemy, "turn_end")
    assert "blinded" in enemy["conditions"]
    dice(monkeypatch, 20)
    turn(room, enemy, "turn_end")
    assert "blinded" not in enemy["conditions"] and "blinded" in other["conditions"]
    assert all(k.get("spell") is True and k.get("spell_source") == c["id"] for k in observed)


@pytest.mark.parametrize("mode", ["blinded", "deafened"])
def test_success_or_immunity_does_not_install_condition(mode, monkeypatch):
    room, c, enemy = prepare("blindness-deafness")
    dice(monkeypatch, 20)
    afflict(room, c, [enemy], mode)
    assert mode not in enemy["conditions"]
    turn(room, c)
    dice(monkeypatch, 1)
    enemy["dnd"]["condition_immunities"] = [mode]
    result = afflict(room, c, [enemy], mode)
    assert mode not in enemy["conditions"]
    assert any(e.get("immune") for e in result["effects"])
    assert not any(e.get("definition_id") == "spell.blindness_deafness" for e in enemy["dnd"]["effects"])


def test_affliction_coexists_with_concentration_and_expires_outside_battle(monkeypatch):
    room, c, enemy = prepare("blindness-deafness")
    c["dnd"]["prepared"].append("blur")
    command(room, c, "cast", spell="blur", slot_level=2)
    concentration = copy.deepcopy(c["dnd"]["concentration"])
    turn(room, c)
    dice(monkeypatch, 1)
    afflict(room, c, [enemy])
    assert c["dnd"]["concentration"] == concentration
    dnd.drop_concentration(room, c)
    assert "blinded" in enemy["conditions"]
    room["combat"]["active"] = False
    room["elapsed_hours"] = room.get("elapsed_hours", 0) + 1 / 60
    runtime.expire(room)
    assert "blinded" not in enemy["conditions"]


def test_affliction_preserves_preexisting_condition_on_end(monkeypatch):
    room, c, enemy = prepare("blindness-deafness")
    enemy["conditions"].append("blinded")
    dice(monkeypatch, 1)
    afflict(room, c, [enemy])
    dice(monkeypatch, 20)
    turn(room, enemy, "turn_end")
    assert "blinded" in enemy["conditions"]
    assert not any(e.get("definition_id") == "spell.blindness_deafness" for e in enemy["dnd"]["effects"])


@pytest.mark.parametrize("fault", ["choice", "too_many", "range", "sight"])
def test_affliction_invalid_requests_are_atomic_and_preview_filters(fault):
    room, c, enemy = prepare("blindness-deafness")
    targets, mode = [enemy], "blinded"
    if fault == "choice":
        mode = "paralyzed"
    elif fault == "too_many":
        other = room["combat"]["enemies"][1]
        room["combat"]["positions"][other["id"]] = dict(x=4, y=1)
        targets.append(other)
    elif fault == "range":
        room["combat"]["positions"][c["id"]] = dict(x=0, y=0)
        room["combat"]["positions"][enemy["id"]] = dict(x=23, y=11)
    else:
        c["conditions"].append("blinded")
    before = copy.deepcopy(room)
    if fault in {"range", "sight"}:
        preview = battle_preview.preview(room, c["id"], tactical.turn_id(room), "cast",
            spell="blindness-deafness", slot_level=2, parameters=dict(condition=mode))
        assert enemy["id"] not in preview["targets"] and room == before
    with pytest.raises(ValueError):
        afflict(room, c, targets, mode)
    assert room == before


def test_affliction_json_restore_keeps_lifetime_and_repeat_save(monkeypatch):
    room, c, enemy = prepare("blindness-deafness")
    dice(monkeypatch, 1)
    afflict(room, c, [enemy], "deafened")
    restored = json.loads(json.dumps(room))
    restore(restored)
    target = dnd.actor(restored, enemy["id"])
    assert "deafened" in target["conditions"]
    dice(monkeypatch, 20)
    turn(restored, target, "turn_end")
    assert "deafened" not in target["conditions"]


def test_recast_different_condition_uses_newest_and_restores_older_duration(monkeypatch):
    from app.rule_effects import end

    room, c, enemy = prepare("blindness-deafness")
    dice(monkeypatch, 1)
    afflict(room, c, [enemy])
    turn(room, c)
    afflict(room, c, [enemy], "deafened")
    assert "deafened" in enemy["conditions"] and "blinded" not in enemy["conditions"]
    states = [e for e in enemy["dnd"]["effects"] if e.get("definition_id") == "spell.blindness_deafness"]
    assert len(states) == 2
    old = next(e for e in states if e["condition"] == "blinded")
    newest = next(e for e in states if e["condition"] == "deafened")
    assert old["stack_suppressed"]
    restored = json.loads(json.dumps(room))
    restore(restored)
    restored_enemy = dnd.actor(restored, enemy["id"])
    assert "deafened" in restored_enemy["conditions"] and "blinded" not in restored_enemy["conditions"]
    end(restored, newest["id"])
    assert "deafened" not in restored_enemy["conditions"] and "blinded" in restored_enemy["conditions"]
    end(restored, old["id"])
    assert "blinded" not in restored_enemy["conditions"]


def test_overlap_does_not_suppress_a_native_condition(monkeypatch):
    from app.rule_effects import end

    room, c, enemy = prepare("blindness-deafness")
    enemy["conditions"].append("blinded")
    dice(monkeypatch, 1)
    afflict(room, c, [enemy])
    turn(room, c)
    afflict(room, c, [enemy], "deafened")
    assert {"blinded", "deafened"} <= set(enemy["conditions"])
    for state in list(enemy["dnd"]["effects"]):
        if state.get("definition_id") == "spell.blindness_deafness":
            end(room, state["id"])
    assert "blinded" in enemy["conditions"] and "deafened" not in enemy["conditions"]


def test_legacy_condition_records_migrate_before_new_cast(monkeypatch):
    room, c, enemy = prepare("blindness-deafness")
    dice(monkeypatch, 1)
    afflict(room, c, [enemy])
    old = next(e for e in enemy["dnd"]["effects"] if e.get("definition_id") == "spell.blindness_deafness")
    for key in ("stacking_policy", "stacking_group", "created_index", "program_id", "stack_suppressed"):
        old.pop(key, None)
    restored = json.loads(json.dumps(room))
    restore(restored)
    caster, target = dnd.actor(restored, c["id"]), dnd.actor(restored, enemy["id"])
    turn(restored, caster)
    afflict(restored, caster, [target], "deafened")
    assert "deafened" in target["conditions"] and "blinded" not in target["conditions"]


def test_suppressed_older_affliction_keeps_its_original_expiration(monkeypatch):
    from app.rule_effects import end

    room, c, enemy = prepare("blindness-deafness")
    dice(monkeypatch, 1)
    afflict(room, c, [enemy])
    room["elapsed_hours"] = room.get("elapsed_hours", 0) + 30 / 3600
    turn(room, c)
    afflict(room, c, [enemy], "deafened")
    room["elapsed_hours"] += 31 / 3600
    runtime.expire(room)
    states = [e for e in enemy["dnd"]["effects"] if e.get("definition_id") == "spell.blindness_deafness"]
    assert len(states) == 1 and states[0]["condition"] == "deafened"
    end(room, states[0]["id"])
    assert "blinded" not in enemy["conditions"] and "deafened" not in enemy["conditions"]


@pytest.mark.parametrize("field,value", [("stacking_group", "forged"), ("created_index", -1), ("program_id", "forged")])
def test_restore_rejects_forged_condition_stacking(field, value, monkeypatch):
    room, c, enemy = prepare("blindness-deafness")
    dice(monkeypatch, 1)
    afflict(room, c, [enemy])
    effect = next(e for e in enemy["dnd"]["effects"] if e.get("definition_id") == "spell.blindness_deafness")
    effect[field] = value
    with pytest.raises(ValueError):
        restore(room)


def test_improved_war_magic_uses_affliction_choice_and_attack_substitution(monkeypatch):
    room, c, enemy = prepare("blindness-deafness", "fighter", 18, "eldritch-knight")
    dice(monkeypatch, 1)
    result = command(room, c, "feature", feature="improved_war_magic", targets=[enemy["id"]],
        parameters=dict(spell="blindness-deafness", slot=2, spell_parameters=json.dumps(dict(condition="deafened"))))
    assert not result.get("waiting_for_rule_decision") and "deafened" in enemy["conditions"]
    assert room["combat"]["budgets"][c["id"]]["attacks"] == 1


def retreat(room, c, rank=1):
    return command(room, c, "cast", spell="expeditious-retreat", slot_level=rank)


def dash(room, c, **params):
    return command(room, c, "feature", feature="expeditious_retreat_dash", **params)


@pytest.mark.parametrize("cls,level,subclass", [("wizard", 7, None), ("fighter", 7, "eldritch-knight")])
def test_retreat_initial_bonus_dash_and_subsequent_dash_pay_no_new_slot(cls, level, subclass):
    room, c, enemy = prepare("expeditious-retreat", cls, level, subclass)
    budget = room["combat"]["budgets"][c["id"]]
    movement, action = budget["movement"], budget["action"]
    slots = c["dnd"]["slots"]["1"]["remaining"]
    result = retreat(room, c)
    assert result["definition_id"] == "spell.expeditious_retreat"
    assert budget["movement"] == movement + c["dnd"]["effective_speed"]
    assert budget["bonus"] == 0 and budget["action"] == action
    assert c["dnd"]["slots"]["1"]["remaining"] == slots - 1
    assert c["dnd"]["concentration"]["spell"] == "expeditious-retreat"
    turn(room, c)
    command(room, c, "action", action="dash")
    budget = room["combat"]["budgets"][c["id"]]
    prior = budget["movement"]
    c["dnd"]["effects"].append(dict(type="silence"))
    dash(room, c)
    assert budget["movement"] == prior + c["dnd"]["effective_speed"]
    assert budget["action"] == 0 and budget["bonus"] == 0
    assert c["dnd"]["slots"]["1"]["remaining"] == slots - 1


@pytest.mark.parametrize("fault", ["no_spell", "no_bonus", "concentration", "expiry", "suppression"])
def test_unavailable_retreat_dash_rejects_atomically(fault):
    room, c, enemy = prepare("expeditious-retreat")
    if fault != "no_spell":
        retreat(room, c)
        if fault != "no_bonus":
            turn(room, c)
    if fault == "concentration":
        dnd.drop_concentration(room, c)
    elif fault == "expiry":
        room["elapsed_hours"] = room.get("elapsed_hours", 0) + 1 / 6
        runtime.expire(room)
    elif fault == "suppression":
        next(rule_ongoing.states(room))[1]["suppressed_by"] = ["test"]
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        dash(room, c)
    assert room == before


def test_retreat_followup_uses_current_speed_and_never_refills_spent_movement():
    room, c, enemy = prepare("expeditious-retreat")
    retreat(room, c)
    turn(room, c)
    c["dnd"]["effects"].append(dict(type="ray-of-frost", expires=99))
    dnd.refresh(c)
    speed = c["dnd"]["effective_speed"]
    budget = room["combat"]["budgets"][c["id"]]
    budget["movement"] = 5
    dash(room, c)
    assert budget["movement"] == 5 + speed
    dnd.refresh(c)
    assert budget["movement"] == 5 + speed


@pytest.mark.parametrize("keep_battle", [True, False])
def test_precombat_retreat_installs_duration_without_banking_movement(keep_battle):
    room, c, enemy = prepare("expeditious-retreat")
    saved_battle = room["combat"]
    saved_battle["active"] = False
    terrain = saved_battle.pop("map")
    positions = saved_battle.pop("positions")
    budgets = copy.deepcopy(saved_battle["budgets"])
    if not keep_battle:
        room.pop("combat")
    dnd.execute(room, dict(op="cast", actor_id=c["id"], spell="expeditious-retreat", slot_level=1))
    assert list(rule_ongoing.states(room)) and c["dnd"]["concentration"]
    assert saved_battle["budgets"] == budgets
    room["combat"] = saved_battle
    saved_battle["map"] = terrain
    saved_battle["positions"] = positions
    saved_battle["active"] = True
    turn(room, c)
    budget = saved_battle["budgets"][c["id"]]
    assert budget["movement"] == c["dnd"]["effective_speed"]
    dash(room, c)
    assert budget["movement"] == 2 * c["dnd"]["effective_speed"]


def test_retreat_restore_and_option_exposure_are_source_owned():
    room, c, enemy = prepare("expeditious-retreat")
    assert not any(o["id"] == "expeditious_retreat_dash" for o in options(room, c))
    retreat(room, c)
    restored = json.loads(json.dumps(room))
    restore(restored)
    caster = dnd.actor(restored, c["id"])
    turn(restored, caster)
    assert any(o["id"] == "expeditious_retreat_dash" and o["available"] for o in options(restored, caster))
    slots = copy.deepcopy(caster["dnd"]["slots"])
    dash(restored, caster)
    assert caster["dnd"]["slots"] == slots
    assert not any(o["id"] == "expeditious_retreat_dash" for o in options(restored, dnd.actor(restored, enemy["id"])))


def test_bonus_action_retreat_is_not_offered_for_improved_war_magic():
    from app.eldritch_knight import available_spells

    room, c, enemy = prepare("expeditious-retreat", "fighter", 18, "eldritch-knight")
    assert "expeditious-retreat" not in available_spells(room, c)
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(room, c, "feature", feature="improved_war_magic", parameters=dict(spell="expeditious-retreat", slot=1))
    assert room == before


def test_spell_specs_expose_affliction_options_and_correct_range():
    room, c, enemy = prepare("blindness-deafness")
    spec = specifications(room, c)["blindness-deafness"]
    assert spec["multiple_targets"]
    assert next(p for p in spec["parameters"] if p["id"] == "condition")["options"] == ["blinded", "deafened"]
    before = copy.deepcopy(room)
    preview = battle_preview.preview(room, c["id"], tactical.turn_id(room), "cast",
        spell="blindness-deafness", slot_level=4, parameters=dict(condition="deafened"))
    assert preview["maximum_targets"] == 3 and preview["max_range_ft"] == 120
    assert enemy["id"] in preview["targets"] and room == before
