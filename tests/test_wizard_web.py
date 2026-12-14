"""Ground Web restraints belong to their original zone, not a permanent condition."""

import copy
import json
import pytest
from app import dnd2024 as dnd, rule_runtime as runtime, rule_world
from app.class_abilities import options
from app.rule_state_validation import restore
from test_wizard_persistent_spells import setup, turn, dice
from test_cloud_of_daggers import move
from test_battle_improvements import command


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def prepare(monkeypatch, cls="wizard", level=7, subclass=None):
    room, caster, target = setup("web", cls, level, subclass)
    room["combat"]["positions"][target["id"]] = dict(x=4, y=1)
    dice(monkeypatch, 1)
    command(room, caster, "cast", spell="web", slot_level=2, target_point=dict(x=4, y=1))
    return room, caster, target


def grants(target):
    return [e for e in target["dnd"]["effects"] if e.get("bound_zone_id")]


def escape(room, target):
    return command(room, target, "feature", feature="web_escape")


@pytest.mark.parametrize("cls,level,subclass", [("wizard", 7, None), ("fighter", 19, "eldritch-knight")])
def test_no_creation_save_but_start_restrains_and_successful_save_does_not_release(monkeypatch, cls, level, subclass):
    room, caster, target = prepare(monkeypatch, cls, level, subclass)
    assert "restrained" not in target["conditions"]
    turn(room, target)
    assert "restrained" in target["conditions"] and len(grants(target)) == 1
    dice(monkeypatch, 20)
    turn(room, target)
    assert "restrained" in target["conditions"]
    assert not any(o["id"] == "web_escape" for o in options(room, caster))
    assert any(o["id"] == "web_escape" for o in options(room, target))


@pytest.mark.parametrize("mode", ["forced", "teleport"])
def test_leaving_releases_only_web_and_reentry_once_per_turn(monkeypatch, mode):
    room, caster, target = prepare(monkeypatch)
    move(room, target, dict(x=15, y=1), **{mode: True})
    move(room, target, dict(x=4, y=1), **{mode: True})
    assert "restrained" in target["conditions"]
    move(room, target, dict(x=15, y=1), **{mode: True})
    assert "restrained" not in target["conditions"] and not grants(target)
    move(room, target, dict(x=4, y=1), **{mode: True})
    assert "restrained" not in target["conditions"]
    turn(room, target)  # Start is a distinct trigger even after entering this turn.
    assert "restrained" in target["conditions"]


@pytest.mark.parametrize("roll,success", [(1, False), (20, True)])
def test_escape_costs_action_uses_original_dc_and_never_spends_slots(monkeypatch, roll, success):
    room, caster, target = prepare(monkeypatch)
    turn(room, target)
    target["dnd"]["spell_dc"] = 99
    slots = copy.deepcopy(target["dnd"].get("slots"))
    dice(monkeypatch, roll)
    escape(room, target)
    assert ("restrained" not in target["conditions"]) == success
    assert room["combat"]["budgets"][target["id"]]["action"] == 0
    assert target["dnd"].get("slots") == slots


@pytest.mark.parametrize("reason", ["concentration", "expiry", "dispel"])
def test_zone_end_releases_restraint(monkeypatch, reason):
    from app.rule_effects import end
    room, caster, target = prepare(monkeypatch)
    turn(room, target)
    if reason == "concentration":
        dnd.drop_concentration(room, caster)
    elif reason == "expiry":
        room["elapsed_hours"] = room.get("elapsed_hours", 0) + 3601 / 3600
    else:
        end(room, room["rule_runtime"]["zones"][0]["id"])
    runtime.expire(room)
    assert not grants(target) and "restrained" not in target["conditions"]


def test_native_restraint_survives_leaving(monkeypatch):
    room, caster, target = prepare(monkeypatch)
    target["conditions"].append("restrained")
    turn(room, target)
    move(room, target, dict(x=15, y=1), forced=True)
    assert "restrained" in target["conditions"] and not grants(target)


def test_suppression_preserves_and_restores_grant(monkeypatch):
    from app.rule_conditions import tick_bound
    room, caster, target = prepare(monkeypatch)
    turn(room, target)
    zone = room["rule_runtime"]["zones"][0]
    zone["suppressed_by"] = ["test"]
    tick_bound(room)
    assert "restrained" not in target["conditions"] and grants(target)
    assert not any(o["id"] == "web_escape" for o in options(room, target))
    zone.pop("suppressed_by")
    tick_bound(room)
    assert "restrained" in target["conditions"]


@pytest.mark.parametrize("tamper", ["replace", "remove"])
def test_json_roundtrip_and_tampered_zone_link(monkeypatch, tamper):
    room, caster, target = prepare(monkeypatch)
    turn(room, target)
    room = json.loads(json.dumps(room))
    rule_world.restore_state(room, copy.deepcopy(room))
    restore(room)
    target = dnd.actor(room, target["id"])
    assert "restrained" in target["conditions"]
    if tamper == "replace":
        grants(target)[0]["bound_zone_id"] = "invented"
    else:
        grants(target)[0].pop("bound_zone_id")
    with pytest.raises(ValueError, match="区域绑定"):
        restore(room)


def test_airborne_target_avoids_floor_web_then_descent_entangles(monkeypatch):
    room, caster, target = prepare(monkeypatch)
    target["dnd"]["psi_air"] = dict(elevation_ft=10)
    turn(room, target)
    assert "restrained" not in target["conditions"]
    target["dnd"]["psi_air"]["elevation_ft"] = 0
    point = room["combat"]["positions"][target["id"]]
    rule_world.moved(room, target["id"], point, point, forced=True,
                     from_elevation_ft=10, to_elevation_ft=0)
    assert "restrained" in target["conditions"]


def test_improved_war_magic_reuses_web_and_two_attack_cost(monkeypatch):
    room, caster, target = setup("web", "fighter", 18, "eldritch-knight")
    room["combat"]["positions"][target["id"]] = dict(x=4, y=1)
    dice(monkeypatch, 1)
    command(room, caster, "feature", feature="improved_war_magic",
            parameters=dict(spell="web", slot=2, x=4, y=1))
    assert room["rule_runtime"]["zones"][0]["definition_id"] == "spell.web"
    assert room["combat"]["budgets"][caster["id"]]["attacks"] == 1
    assert "restrained" not in target["conditions"]
    turn(room, target)
    assert "restrained" in target["conditions"]


def test_escape_athletics_uses_caster_dc_and_is_not_a_spell_save(monkeypatch):
    room, caster, target = prepare(monkeypatch)
    turn(room, target)
    original = dnd.d20
    seen = []
    def observed(actor, ability, kind="check", **kwargs):
        seen.append((actor["id"], ability, kind, kwargs))
        return original(actor, ability, kind, **kwargs)
    monkeypatch.setattr(dnd, "d20", observed)
    escape(room, target)
    calls = [call for call in seen if call[2] == "check"]
    assert len(calls) == 1
    assert calls[0][0:3] == (target["id"], "str", "check")
    assert calls[0][3]["skill"] == "athletics"
    assert calls[0][3]["dc"] == caster["dnd"]["spell_dc"]
    assert not calls[0][3].get("spell")


def test_illegal_escape_rolls_back_budget_and_room(monkeypatch):
    room, caster, target = prepare(monkeypatch)
    turn(room, target)
    move(room, target, dict(x=15, y=1), teleport=True)
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        escape(room, target)
    assert room == before
