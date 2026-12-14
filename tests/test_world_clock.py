import json

from fastapi.testclient import TestClient

from app import scene_settlement, world_clock
from app.engine import context
from app.main import create_app


def test_clock_rolls_over_at_midnight_without_changing_elapsed_time():
    room = {"elapsed_hours": 9.5}
    world_clock.calibrate(room, 2, "23:59")
    assert room["elapsed_hours"] == 9.5
    assert world_clock.view(room)["label"] == "第 2 天 晚上 23:59"
    room["elapsed_hours"] += 1 / 60
    assert world_clock.view(room)["label"] == "第 3 天 凌晨 00:00"


def test_room_frontend_and_dm_share_clock_and_restore_keeps_calibration(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as host:
        host.post("/api/auth/register", json={"username": "host", "password": "password123"})
        room = host.post("/api/rooms", json={"name": "世界时间测试"}).json()
        path = f"/api/rooms/{room['id']}"
        assert room["world_clock"]["label"] == "第 1 天 上午 08:00"
        with app.state.store.edit(room["id"]) as live:
            live["elapsed_hours"] = 10
        assert host.post(path + "/settings", json={
            "dm_profile": "demo", "world_clock": {"day": 3, "time": "16:00"},
        }).is_success
        live = app.state.store.get("rooms", room["id"])
        assert live["elapsed_hours"] == 10
        label = host.get(path).json()["world_clock"]["label"]
        assert label == "第 3 天 下午 16:00"
        assert label in context(live)
        assert json.loads(scene_settlement.status(live))["世界时间"] == label
        bundle = host.get(path + "/export").json()
        restored = host.post("/api/restore", json={"name": "副本", "bundle": bundle, "dm_profile": "demo"}).json()
        assert restored["elapsed_hours"] == 10
        assert restored["world_clock"]["label"] == label
