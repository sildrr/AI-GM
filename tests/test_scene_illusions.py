"""Narrative illusions can change the opening layout without adding combat spells."""

import json

import pytest

from app import (
    battlefield as grid,
    dnd2024 as dnd,
    models,
    scene_illusions as illusions,
    tactical,
)
from app.combat_v2.content import REGISTRY
from app.combat_v2.geometry import open_cell
from app.combat_v2 import session
from app.combat_v2.interface import Command
from app.combat_v2.party import place_scene_entities
from app.story_powers import DECISION
from test_combat_v2_actions import point, scene
from test_main_battle_flow import wait_room
from test_table_play import game, sheet, table, view


def cell(x, y):
    return dict(x=x, y=y)


def test_main_narrative_illusion_moves_guard_and_projects_remaining_bridge(
    game, monkeypatch
):
    app, host, rid = game
    with app.state.store.edit(rid) as live:
        actor = live["characters"][0]
        wizard = sheet(actor, "wizard", 14, "illusionist")
        wizard["prepared"] = ["silent-image"]
        slot_count = wizard["slots"]["1"]["remaining"]
        actor_id = actor["id"]
        request = dict(
            actor_id=actor_id, version=actor["control_version"], description="使用幻术"
        )

    async def complete(profile, messages, tools=None):
        live = app.state.store.get("rooms", rid)
        job = live.get("story_power")
        if not job:
            if any(t["function"]["name"] == "create_battle" for t in tools or []):
                assert "守卫离开原岗，跑到井边" in messages[-1]["content"]
                assert "可带入战场的场景实体" in messages[-1]["content"]
                ref = next(iter(live["story_illusions"]))
                command = tactical.example(live)
                command["placements"][-1].update(x=4, y=4)
                command["map"]["blocked_ground"] = [cell(3, 3), cell(4, 3)]
                command["scene_placements"] = [
                    dict(ref=ref, cells=[cell(3, 3), cell(4, 3)])
                ]
                command.pop("op")
                return dict(tool_calls=[call("create_battle", command)])
            return dict(content="我跟上队伍。")
        key = job["power_id"]
        if tools:
            decision = dict(allowed=True, reason="符合当前情景", checks=[])
            if key == "silent-image":
                decision["illusion_object"] = dict(name="木桥", kind="bridge")
            return dict(tool_calls=[call(DECISION, decision)])
        return dict(
            content={
                illusions.MINOR: "脚步声从井边传来，守卫离开原岗，跑到井边。",
                "silent-image": "沟渠上浮现一座木桥的影像。",
                illusions.REALITY: "木板变得结实，可以从沟渠上走过去。",
            }[key]
        )

    def call(name, data):
        return dict(
            id=name,
            type="function",
            function=dict(name=name, arguments=json.dumps(data)),
        )

    def power(key, slot=0, kind="spell", option=None):
        response = table(
            host,
            rid,
            "story-power",
            key,
            **request,
            power_id=key,
            slot=slot,
            kind=kind,
            option=option,
        )
        assert response.is_success, response.text
        return wait_room(
            app, rid, lambda room: not room["busy"] and not room.get("story_power")
        )

    monkeypatch.setattr(models, "complete", complete)
    monkeypatch.setattr(app.state.engine.battles, "kick", lambda rid: None)
    spells = {
        row["id"]: row for row in view(host, rid)["characters"][0]["table"]["spells"]
    }
    assert (
        spells[illusions.MINOR]["scope"] == spells["silent-image"]["scope"] == "story"
    )
    for key in ("spell.minor-illusion", "spell.silent-image", illusions.REALITY):
        assert key not in REGISTRY.actions

    room = power(illusions.MINOR)
    assert not room.get("story_illusions")
    assert room["characters"][0]["dnd"]["slots"]["1"]["remaining"] == slot_count
    room = power("silent-image", 1)
    ref = next(iter(room["story_illusions"]))
    feature = next(
        row
        for row in view(host, rid)["characters"][0]["table"]["features"]
        if row["id"] == illusions.REALITY
    )
    assert feature["available"] and feature["options"][0]["id"] == ref
    room = power(illusions.REALITY, kind="feature", option=ref)
    assert room["characters"][0]["dnd"]["slots"]["1"]["remaining"] == slot_count - 1
    assert illusions.active_entities(room)[0]["remaining_seconds"] == 60
    with app.state.store.edit(rid) as live:
        live["elapsed_hours"] = 12 / 3600
    assert host.post(f"/api/rooms/{rid}/turn").is_success
    room = wait_room(app, rid, lambda room: not room["busy"] and room.get("combat"))
    terrain = room["combat"]["map"]
    guard = next(
        enemy for enemy in room["combat"]["enemies"] if enemy["name"] == "通道守卫"
    )
    assert room["combat"]["positions"][guard["id"]] == cell(4, 4)
    assert terrain["scene_entities"][0]["rounds"] == 8
    state = session.load(room)
    gap = point(4, 3)
    expires_round = state.round + 8
    assert state.objects[ref].expires_round == expires_round
    assert open_cell(state, gap)
    for _ in range(len(state.order) * 8):
        assert ref in state.objects and open_cell(state, gap)
        outcome = session.execute(
            room,
            session.reserve_controller(state),
            Command(encounter_id=state.id, revision=state.revision, op="end_turn"),
        )
        state = outcome.state
        if state.round == expires_round:
            break
    assert state.round == expires_round
    assert ref not in session.load(room).objects
    assert not open_cell(state, gap)
    assert any(event["kind"] == "object_expired" and event["target"] == ref for event in outcome.events)


def real_object(room, key, kind, owner="caster"):
    illusions.record_image(
        room,
        dict(id=key, actor_id=owner, power_id="silent-image", slot=1),
        illusions.Image(name=key, kind=kind),
    )
    illusions.realize(room, dict(actor_id=owner, option=key))


def test_battle_rejects_fabrication_and_passage_toggles_using_an_action(game):
    app, host, rid = game
    room = app.state.store.get("rooms", rid)
    start = tactical.example(room)
    start["scene_placements"] = [dict(ref="fabricated", cells=[cell(2, 1)])]
    with pytest.raises(ValueError, match="不存在"):
        dnd.execute(room, start)
    assert not room.get("combat")
    actor = room["characters"][0]["id"]
    real_object(room, "door", "passage", actor)
    real_object(room, "wall", "barrier", room["characters"][1]["id"])
    door, wall = cell(2, 1), cell(2, 2)
    start["map"]["blocked_ground"] = [door]
    start["scene_placements"] = [
        dict(ref="door", cells=[door]),
        dict(ref="wall", cells=[wall]),
    ]
    dnd.execute(room, start)
    terrain = room["combat"]["map"]
    assert grid.standable(terrain, door)
    assert not grid.standable(terrain, wall)
    assert not grid.visible(terrain, cell(1, 2), cell(3, 2))
    room["combat"]["index"] = room["combat"]["order"].index(actor)
    room["combat"]["serial"] += 1
    tactical.prepare_turn(room, dnd.execute)
    dnd.execute(
        room,
        dict(
            op="door",
            actor_id=actor,
            turn_id=tactical.turn_id(room),
            obstacle_id="door",
            open=False,
        ),
    )
    assert not grid.standable(room["combat"]["map"], door)


def test_v2_uses_ordinary_timed_object_for_projected_bridge():
    room = {}
    real_object(room, "bridge", "bridge")
    state, actor, _, _ = scene()
    gap = point(2)
    next(tile for tile in state.cells if tile.location == gap).surface = "gap"
    assert not open_cell(state, gap, actor)
    mapped = place_scene_entities(
        room, state, [dict(ref="bridge", cells=[gap.model_dump()])]
    )
    obj = mapped.objects["bridge"]
    assert obj.supports_ground and obj.expires_round == state.round + 10
    assert open_cell(mapped, gap, mapped.creatures[actor.id])
    assert "bridge" not in state.objects
