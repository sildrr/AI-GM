import copy

import pytest

from app import dnd2024 as dnd, inventory, rule_world, tactical, rule_light, rule_runtime
from app.rule_state_validation import restore
from test_battle_improvements import command
from test_wizard_persistent_spells import setup, turn, dice


@pytest.fixture(autouse=True)
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path))


def prepare(cls="wizard", level=7, subclass=None):
    room, caster, enemy = setup("darkness", cls, level, subclass)
    inventory.add(room, inventory.items(caster), "phb-f40c9eecac07", 1)
    caster["dnd"]["spellcasting"] = "int"
    dnd.refresh(caster)
    room["combat"]["positions"][caster["id"]] = dict(x=1, y=1)
    room["combat"]["positions"][enemy["id"]] = dict(x=5, y=1)
    return room, caster, enemy


@pytest.mark.parametrize("cls,level,subclass", [("wizard", 7, None), ("fighter", 19, "eldritch-knight")])
def test_darkness_shared_cast_creates_magical_darkness(cls, level, subclass):
    room, caster, enemy = prepare(cls, level, subclass)
    result = command(room, caster, "cast", spell="darkness", slot_level=2,
                     target_point=dict(x=5, y=1))
    assert result["definition_id"] == "spell.darkness"
    zone = next(z for z in room["rule_runtime"]["zones"] if z["definition_id"] == "spell.darkness")
    assert zone["spec"]["sight"] == "magical_darkness"
    assert zone["spec"]["geometry"]["radius_ft"] == 15
    assert not tactical.can_see(room, caster["id"], enemy["id"])
    assert not tactical.can_see(room, enemy["id"], caster["id"])


@pytest.mark.parametrize("sense", ["darkvision", "truesight", "see_invisible"])
def test_darkness_blocks_visual_senses_inside_and_from_outside(sense):
    room, caster, enemy = prepare()
    command(room, caster, "cast", spell="darkness", slot_level=2, target_point=dict(x=5, y=1))
    if sense == "see_invisible":
        effect = dict(id="test.sense", source=enemy["id"], target=enemy["id"], spec=dict(
            id="test.sense", kind="perception_knowledge", applies_to=["spell.darkness"],
            senses=[dict(kind="see_invisible", range_ft=dict(type="constant", value=60), blocked_by=[])],
            tracks=["visible"], audience="observer_controller"))
        room["rule_runtime"]["perceptions"] = [effect]
    else:
        enemy["dnd"].setdefault("senses", {})[sense] = 60
    assert tactical.can_see(room, enemy["id"], caster["id"]) is (sense == "truesight")
    room["combat"]["positions"][enemy["id"]] = dict(x=10, y=1)
    assert tactical.can_see(room, enemy["id"], caster["id"]) is (sense == "truesight")


def test_darkness_material_is_nonconsumed_and_missing_components_roll_back():
    room, caster, enemy = prepare()
    before_items = copy.deepcopy(inventory.items(caster))
    command(room, caster, "cast", spell="darkness", slot_level=2, target_point=dict(x=5, y=1))
    assert inventory.items(caster) == before_items
    room, caster, enemy = prepare()
    inventory.items(caster)[:] = []
    before = copy.deepcopy(room)
    with pytest.raises(ValueError, match="材料"):
        command(room, caster, "cast", spell="darkness", slot_level=2, target_point=dict(x=5, y=1))
    assert room == before


def test_darkness_snapshot_restores_sight_and_concentration():
    room, caster, enemy = prepare()
    command(room, caster, "cast", spell="darkness", slot_level=2, target_point=dict(x=5, y=1))
    restored = copy.deepcopy(room)
    restore(restored)
    assert not tactical.can_see(restored, caster["id"], enemy["id"])
    assert dnd.actor(restored, caster["id"])["dnd"]["concentration"]


@pytest.mark.parametrize("sense,expected", [("darkvision", False), ("truesight", True), ("blindsight", False)])
def test_visual_stimulus_visibility_obeys_magical_darkness(sense, expected):
    room, caster, enemy = prepare()
    command(room, caster, "cast", spell="darkness", slot_level=2, target_point=dict(x=5, y=1))
    caster["dnd"]["senses"] = {sense: 60}
    assert rule_world.sees_point(room, caster, dict(x=5, y=1), 0) is expected


def test_darkness_light_is_local_and_expiry_restores_sight():
    room, caster, enemy = prepare()
    command(room, caster, "cast", spell="darkness", slot_level=2, target_point=dict(x=5, y=1))
    assert rule_light.illumination(room, dict(x=5, y=1)) == "darkness"
    assert rule_light.illumination(room, dict(x=15, y=1)) == "bright"
    zone = room["rule_runtime"]["zones"][0]
    zone["suppressed"] = True
    assert tactical.can_see(room, caster["id"], enemy["id"])
    zone.pop("suppressed")
    assert not tactical.can_see(room, caster["id"], enemy["id"])
    room["elapsed_hours"] = room.get("elapsed_hours", 0) + 1 / 6
    rule_runtime.expire(room)
    assert tactical.can_see(room, caster["id"], enemy["id"])


def test_darkness_out_of_range_rolls_back():
    room, caster, enemy = prepare()
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(room, caster, "cast", spell="darkness", slot_level=2, target_point=dict(x=23, y=1))
    assert room == before


@pytest.mark.parametrize("caster_sense,expected", [(None, (False, False)), ("truesight", (True, False))])
def test_darkness_attack_command_uses_asymmetric_visibility(caster_sense, expected, monkeypatch):
    room, caster, enemy = prepare()
    room["combat"]["positions"][enemy["id"]] = dict(x=2, y=1)
    caster["dnd"]["senses"] = {caster_sense: 60} if caster_sense else {}
    command(room, caster, "cast", spell="darkness", slot_level=2, target_point=dict(x=2, y=1))
    dice(monkeypatch, 10)
    records = []
    original = dnd.d20

    def record(*args, **kwargs):
        result = original(*args, **kwargs)
        if len(args) > 2 and args[2] == "attack":
            records.append(result)
        return result

    monkeypatch.setattr(dnd, "d20", record)
    turn(room, caster)
    command(room, caster, "unarmed", target_id=enemy["id"])
    assert (records[-1]["advantage"], records[-1]["disadvantage"]) == expected
    turn(room, enemy)
    enemy_expected = (True, True) if caster_sense is None else (False, True)
    context = tactical.attack_context(room, enemy, caster["id"], "longsword")
    assert (context["advantage"], context["disadvantage"]) == enemy_expected


@pytest.mark.parametrize("sense,advantage,disadvantage", [
    (None, False, False), ("darkvision", False, False),
    ("truesight", True, False), ("blindsight", True, False),
])
def test_darkness_attack_commands_resolve_visibility_modifiers(sense, advantage, disadvantage, monkeypatch):
    room, caster, enemy = prepare()
    room["combat"]["positions"][enemy["id"]] = dict(x=2, y=1)
    caster["dnd"]["senses"] = {sense: 60} if sense else {}
    command(room, caster, "cast", spell="darkness", slot_level=2, target_point=dict(x=2, y=1))
    dice(monkeypatch, 1)
    recorded = []
    original = dnd.d20

    def record(*args, **kwargs):
        result = original(*args, **kwargs)
        if len(args) > 2 and args[2] == "attack":
            recorded.append(result)
        return result

    monkeypatch.setattr(dnd, "d20", record)
    turn(room, caster)
    command(room, caster, "attack", target_id=enemy["id"], weapon="unarmed")
    assert recorded[-1]["advantage"] is advantage
    assert recorded[-1]["disadvantage"] is disadvantage
    turn(room, enemy)
    command(room, enemy, "attack", target_id=caster["id"], weapon="longsword")
    assert not recorded[-1]["advantage"]
    assert recorded[-1]["disadvantage"] is bool(sense in {"truesight", "blindsight"})
