"""Exploration adjudication is atomic, auditable and unavailable during combat."""

import copy, json
import pytest
from app import story_rulings as story, dnd2024 as dnd, rule_runtime as runtime
from test_battle_improvements import setup


def scene():
    room, c = setup()
    room["host"] = "host"
    room["combat"]["active"] = False
    return room, c


def payload(changes):
    return dict(
        ruling_id="bridge-incident-1",
        reason="通过桥梁，触发已有陷阱并获得神殿祝福",
        narration="你们抵达桥对岸，神殿赐福的光辉环绕着你。",
        changes=changes,
    )


def test_story_changes_commit_together_and_retry_does_not_apply_twice():
    room, c = scene()
    hp = c["hp"]
    args = payload(
        [
            dict(type="hp", actor_id=c["id"], amount=-2),
            dict(
                type="condition",
                actor_id=c["id"],
                condition="poisoned",
                operation="add",
            ),
            dict(type="scene", location="神殿", plane="feywild"),
            dict(
                type="effect",
                actor_id=c["id"],
                effect_ref="temple-blessing",
                name="神殿祝福",
                statistic="ac",
                amount=2,
                duration_seconds=60,
            ),
        ]
    )
    base = c["ac"]
    result = story.apply(room, args)
    assert c["hp"] == hp - 2 and "poisoned" in c["conditions"] and c["ac"] == base + 2
    assert room["story_location"]["plane"] == "feywild"
    saved = copy.deepcopy(room)
    assert story.apply(room, args) == result and room == saved
    with pytest.raises(ValueError, match="编号"):
        story.apply(room, dict(args, narration="更改内容"))
    assert room == saved
    dnd.refresh(c)
    dnd.refresh(c)
    assert c["ac"] == base + 2


def test_story_invalid_later_change_rolls_back_hp_scene_and_narration():
    room, c = scene()
    before = copy.deepcopy(room)
    with pytest.raises(ValueError, match="资源"):
        story.apply(
            room,
            payload(
                [
                    dict(type="hp", actor_id=c["id"], amount=-2),
                    dict(
                        type="resource",
                        actor_id=c["id"],
                        resource_id="fighter.second_wind",
                        amount=-99,
                    ),
                ]
            ),
        )
    assert room == before


def test_story_tool_rejects_combat_unknown_fields_and_pending_checks():
    room, c = setup()
    before = copy.deepcopy(room)
    with pytest.raises(ValueError, match="战斗"):
        story.apply(room, payload([]))
    assert room == before
    room, c = scene()
    room["pending_checks"] = [dict(id="waiting")]
    with pytest.raises(ValueError, match="检定"):
        story.apply(room, payload([]))
    room.pop("pending_checks")
    with pytest.raises(ValueError):
        story.apply(room, dict(payload([]), grants=["anything"]))


def test_story_effect_is_saved_and_expires_during_combat_rounds():
    room, c = scene()
    base = c["ac"]
    story.apply(
        room,
        payload(
            [
                dict(
                    type="effect",
                    actor_id=c["id"],
                    effect_ref="blessing",
                    name="短时赐福",
                    statistic="ac",
                    amount=2,
                    duration_seconds=6,
                )
            ]
        ),
    )
    restored = json.loads(json.dumps(room))
    story.restore(restored, room)
    pc = restored["characters"][0]
    restored["combat"]["active"] = True
    story.expire(restored, "turn_start", pc["id"])
    assert pc["ac"] == base + 2
    restored["combat"]["round"] += 1
    story.expire(restored, "turn_start", pc["id"])
    assert pc["ac"] == base


def test_story_time_advance_expires_effects_and_records_consumption():
    from app import inventory as inv

    room, c = scene()
    inv.ensure_room(room)
    ids = inv.add(room, inv.items(c), "coin-gp", 2)
    story.apply(
        room,
        payload(
            [
                dict(type="consume_item", actor_id=c["id"], item_id=ids[0], quantity=1),
                dict(type="advance_time", seconds=10),
            ]
        ),
    )
    assert (
        sum(i["quantity"] for i in inv.items(c) if i["definition_id"] == "coin-gp") == 1
    )
    assert room["elapsed_hours"] == 10 / 3600
