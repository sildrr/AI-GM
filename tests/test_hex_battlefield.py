"""Six-neighbor movement and continuous obstacles share authoritative geometry."""

import copy
import math
import random
import pytest
from fastapi.testclient import TestClient
from app import battlefield as grid, dnd2024 as dnd, tactical
from app.main import create_app
from test_battle_improvements import setup, command


def board(obstacles=()):
    return grid.validate(
        dict(
            width=8,
            height=8,
            regions=[
                dict(id="floor", runs=[[y, 0, 8] for y in range(8)], elevation_ft=0)
            ],
            transitions=[],
            obstacles=list(obstacles),
        )
    )


def wall(kind="wall", **kw):
    return dict(
        id="barrier",
        kind=kind,
        **{"from": dict(x=21.25, y=0), "to": dict(x=21.25, y=36)},
        **kw
    )


@pytest.mark.parametrize("row", [2, 3])
def test_every_neighbor_costs_five_and_is_five_feet_away(row):
    m = board()
    p = dict(x=3, y=row)
    assert len(grid.adjacent(m, p)) == 6
    for q in grid.adjacent(m, p):
        assert grid.distance(m, p, q) == 5
        assert grid.path(m, p, q) == ([q], 5)
    assert grid.path(m, dict(x=1, y=1), dict(x=3, y=3))[1] == 15


@pytest.mark.parametrize(
    "kind,visible", [("wall", False), ("window", True), ("door", False)]
)
def test_straight_wall_and_window_do_not_follow_hex_edges(kind, visible):
    m = board([wall(kind)])
    a, b = dict(x=3, y=2), dict(x=4, y=2)
    assert not grid.edge(m, a, b, "movement")
    assert grid.visible(m, a, b) == visible
    with pytest.raises(ValueError, match="不可达"):
        grid.path(m, a, b)


def test_open_door_allows_movement_and_vision():
    m = board([wall("door", is_open=True)])
    a, b = dict(x=3, y=2), dict(x=4, y=2)
    assert grid.path(m, a, b) == ([b], 5)
    assert grid.visible(m, a, b)


def test_door_opening_requires_gap_in_wall():
    m = board([wall("door", is_open=True), dict(wall(), id="solid")])
    assert not grid.visible(m, dict(x=3, y=2), dict(x=4, y=2))


def test_oblique_wall_and_endpoint_touch_are_blocking():
    m = board(
        [
            dict(
                id="slant",
                kind="wall",
                **{"from": dict(x=18.75, y=0), "to": dict(x=23.75, y=30)}
            )
        ]
    )
    assert not grid.edge(m, dict(x=3, y=2), dict(x=4, y=2), "movement")
    assert grid.intersection(
        dict(x=0, y=0), dict(x=10, y=0), dict(x=5, y=0), dict(x=5, y=10)
    ) == (0.5, 0.5)
    assert grid.intersection(
        dict(x=0, y=0), dict(x=10, y=0), dict(x=5, y=0), dict(x=15, y=0)
    ) == (0.5, 1)


def test_finite_height_blocks_feet_but_not_eyes():
    m = board([wall(height_ft=2)])
    a, b = dict(x=3, y=2), dict(x=4, y=2)
    assert not grid.edge(m, a, b, "movement")
    assert grid.visible(m, a, b)
    m["obstacles"][0]["base_elevation_ft"] = 10
    assert grid.edge(m, a, b, "movement")


def test_hex_line_supercover_matches_brute_force_including_vertex_touches():
    m = board()
    rng = random.Random(17)
    for _ in range(100):
        a, b = ({k: rng.randrange(8) for k in ("x", "y")} for _ in range(2))
        if a == b:
            continue
        actual = {(p["x"], p["y"]) for _, _, p in grid.trace_cells(m, a, b)}
        expected = {
            (x, y)
            for y in range(8)
            for x in range(8)
            if grid.clip_hex(grid.center(a), grid.center(b), dict(x=x, y=y)) is not None
        }
        assert actual == expected


@pytest.mark.parametrize(
    "mutation",
    [
        lambda m: m.update(grid_type="hex"),
        lambda m: m.update(boundaries=[]),
        lambda m: m["regions"][0].update(rect=[0, 0, 8, 8]),
        lambda m: m["regions"][0]["runs"].pop(),
        lambda m: m.update(obstacles=[wall(height_ft=float("nan"))]),
        lambda m: m.update(obstacles=[wall("door", is_open=True, locked=True)]),
    ],
)
def test_invalid_and_old_square_maps_rejected(mutation):
    m = board()
    mutation(m)
    with pytest.raises(ValueError):
        grid.validate(m)


def near_door(room, c):
    # Open, same-height door at y=18.5, actor centered at (50,15.88).
    room["combat"]["positions"][c["id"]] = dict(x=9, y=3)
    return next(w for w in room["combat"]["map"]["obstacles"] if w["kind"] == "door")


def test_door_commands_consume_action_and_preserve_other_resources():
    room, c = setup()
    door = near_door(room, c)
    before = copy.deepcopy(room["combat"]["budgets"][c["id"]])
    result = command(room, c, "door", obstacle_id=door["id"], open=False)
    assert not door["is_open"] and result["open"] is False
    assert room["combat"]["budgets"][c["id"]] == before | dict(action=0)
    with pytest.raises(ValueError, match="资源"):
        command(room, c, "door", obstacle_id=door["id"], open=True)
    assert not door["is_open"]


def test_door_range_lock_and_units_on_segment():
    room, c = setup()
    door = next(w for w in room["combat"]["map"]["obstacles"] if w["kind"] == "door")
    with pytest.raises(ValueError, match="5英尺"):
        command(room, c, "door", obstacle_id=door["id"], open=False)
    near_door(room, c)
    door.update(is_open=False, locked=True)
    with pytest.raises(ValueError, match="锁定"):
        command(room, c, "door", obstacle_id=door["id"], open=True)
    door.update(is_open=True, locked=False)
    center = grid.center(room["combat"]["positions"][c["id"]])
    door["from"]["y"] = door["to"]["y"] = center["y"]
    with pytest.raises(ValueError, match="夹住"):
        command(room, c, "door", obstacle_id=door["id"], open=False)
    assert room["combat"]["budgets"][c["id"]]["action"] == 1


def test_door_api_checks_ownership_and_request_idempotency(tmp_path, monkeypatch):
    app = create_app(tmp_path, battle_lab=True)
    monkeypatch.setattr(app.state.engine.battles, "kick", lambda rid: None)
    with TestClient(app) as client:
        client.post(
            "/api/auth/register", json=dict(username="host", password="test-password")
        )
        r = client.post("/api/rooms", json=dict(name="hex doors")).json()
        rid = r["id"]
        cid = r["characters"][0]["id"]
        prefix = "/api/rooms/" + rid
        assert client.post(prefix + "/battle/example").status_code == 200
        with app.state.store.edit(rid) as live:
            live["combat"]["index"] = live["combat"]["order"].index(cid)
            near_door(live, live["characters"][0])
        live = app.state.store.get("rooms", rid)
        payload = dict(
            request_id="close-gate",
            command=dict(
                op="door",
                actor_id=cid,
                turn_id=tactical.turn_id(live),
                obstacle_id="gate",
                open=False,
            ),
        )
        assert client.post(prefix + "/dnd/command", json=payload).status_code == 200
        assert client.post(prefix + "/dnd/command", json=payload).status_code == 200
        saved = app.state.store.get("rooms", rid)
        assert saved["combat"]["budgets"][cid]["action"] == 0
        assert len([e for e in saved["events"] if e.get("operation") == "door"]) == 1
        client.post("/api/auth/logout")
        client.post(
            "/api/auth/register",
            json=dict(username="outsider", password="test-password"),
        )
        response = client.post(
            prefix + "/dnd/command", json=payload | dict(request_id="outsider")
        )
        assert response.status_code in (403, 404)
