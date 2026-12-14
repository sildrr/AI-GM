"""Chosen resistance remains source-owned and uses the shared damage pipeline."""

import copy
import json
import pytest
from app import dnd2024 as dnd, rule_runtime as runtime
from app.rule_constraints import active, resistant
from app.rule_state_validation import restore
from app.rule_spell_bridge import specifications
from test_wizard_persistent_spells import setup, turn, dice
from test_battle_improvements import command
from test_reaction_spells import answer


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def cast(room, c, kind="fire", target=None, rank=3):
    return command(room, c, "cast", spell="protection-from-energy", slot_level=rank,
                   targets=[(target or c)["id"]], parameters={"energy": kind})


@pytest.mark.parametrize("kind", ["acid", "cold", "fire", "lightning", "thunder"])
def test_energy_choice_only_resists_one_type_and_never_stacks(kind):
    room, c, enemy = setup("protection-from-energy")
    cast(room, c, kind)
    assert resistant(c, kind)
    assert dnd.resisted_damage(c, 15, kind) == 7
    assert dnd.resisted_damage(c, 15, "force") == 15
    c["dnd"]["resistances"].append(kind)
    assert dnd.resisted_damage(c, 15, kind) == 7
    c["dnd"]["vulnerabilities"].append(kind)
    assert dnd.resisted_damage(c, 15, kind) == 14
    c["dnd"]["immunities"].append(kind)
    assert dnd.resisted_damage(c, 15, kind) == 0


@pytest.mark.parametrize("kind", ["poison", "radiant", "force", "bludgeoning", "all", None])
def test_invalid_energy_is_rejected_without_costs(kind):
    room, c, enemy = setup("protection-from-energy")
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        cast(room, c, kind)
    assert room == before


@pytest.mark.parametrize("accept", [True, False])
def test_other_creature_must_consent_and_concentration_is_owned_by_caster(accept):
    room, c, enemy = setup("protection-from-energy")
    before = c["dnd"]["slots"]["3"]["remaining"]
    result = cast(room, c, "cold", enemy)
    assert result["waiting_for_rule_decision"]
    assert not resistant(enemy, "cold") and c["dnd"]["slots"]["3"]["remaining"] == before
    answer(room, "accept" if accept else "decline")
    assert resistant(enemy, "cold") == accept
    assert c["dnd"]["slots"]["3"]["remaining"] == before - int(accept)
    if accept:
        assert not resistant(c, "cold")
        dnd.drop_concentration(room, enemy)
        assert resistant(enemy, "cold")
        dnd.drop_concentration(room, c)
        assert not resistant(enemy, "cold")


def test_out_of_touch_range_rolls_back():
    room, c, enemy = setup("protection-from-energy")
    room["combat"]["positions"][enemy["id"]] = dict(x=5, y=1)
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        cast(room, c, target=enemy)
    assert room == before


def test_suppression_expiry_and_concentration_do_not_remove_native_resistance():
    room, c, enemy = setup("protection-from-energy")
    c["dnd"]["resistances"] = ["cold"]
    cast(room, c)
    state = active(c, "damage_resistance")[0]
    state["suppressed_by"] = ["test"]
    assert dnd.resisted_damage(c, 10, "fire") == 10
    state.pop("suppressed_by")
    assert dnd.resisted_damage(c, 10, "fire") == 5
    room["combat"]["active"] = False
    room["elapsed_hours"] = room.get("elapsed_hours", 0) + 1 + 1 / 3600
    runtime.expire(room)
    assert not resistant(c, "fire") and dnd.resisted_damage(c, 10, "cold") == 5


def test_recast_switches_energy_and_import_rejects_forged_type():
    room, c, enemy = setup("protection-from-energy")
    cast(room, c)
    turn(room, c)
    cast(room, c, "lightning", rank=4)
    assert not resistant(c, "fire") and resistant(c, "lightning")
    restored = json.loads(json.dumps(room))
    restore(restored)
    assert resistant(restored["characters"][0], "lightning")
    active(restored["characters"][0], "damage_resistance")[0]["constraint"]["damage_types"] = ["force"]
    with pytest.raises(ValueError):
        restore(restored)


def test_resistance_applies_before_concentration_dc_and_ek_reuses_spell(monkeypatch):
    room, c, enemy = setup("protection-from-energy", "fighter", 19, "eldritch-knight")
    cast(room, c)
    dcs = []
    original = dnd.d20

    def save(*args, **kwargs):
        if len(args) > 2 and args[2] == "save":
            dcs.append(kwargs["dc"])
        return original(*args, **kwargs)

    monkeypatch.setattr(dnd, "d20", save)
    dice(monkeypatch, 20)
    dnd.damage(room, c, 60, "fire")
    assert c["hp"] == c["max_hp"] - 30 and dcs == [15]
    assert resistant(c, "fire")
    spec = specifications(room, c)["protection-from-energy"]
    assert next(p for p in spec["parameters"] if p["id"] == "energy")["options"] == ["acid", "cold", "fire", "lightning", "thunder"]
