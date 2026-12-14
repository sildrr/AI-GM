import asyncio
import time
import pytest

from fastapi.testclient import TestClient

from app import main, model_retry, models
from app.engine import Engine
from app.model_failover import ModelFailover
from app.store import Store
from test_main_battle_flow import ready, settlement_call, wait_room


def test_failover_prefers_working_backup_and_reprobes_primary(tmp_path, monkeypatch):
    from app import model_failover

    clock = [100.0]
    monkeypatch.setattr(model_failover, "monotonic", lambda: clock[0])
    store = Store(tmp_path / "game.sqlite3")
    primary = dict(id="main", name="主", model="claude-test", protocol="anthropic",
                   base_url="https://primary.example", fallback_profile_id="backup")
    store.put("profiles", dict(id="backup", name="备", model="claude-test", protocol="anthropic"))
    router = ModelFailover(store)
    calls = []
    history = [{"role": "assistant", "content": "保留正文", "_anthropic_content": [{"type": "thinking"}]}]

    async def request(profile, messages):
        calls.append(profile["id"])
        if profile["id"] == "main" and clock[0] < 400:
            raise models.RetryableModelError("暂不可用")
        assert messages[0]["content"] == "保留正文"
        assert ("_anthropic_content" in messages[0]) == (profile["id"] == "main")
        return {"content": "OK"}

    assert asyncio.run(router.call(primary, history, request))["_endpoint_route"] == "backup"
    assert asyncio.run(router.call(primary, history, request))["_endpoint_route"] == "backup"
    clock[0] = 400
    assert asyncio.run(router.call(primary, history, request))["_endpoint_route"] == "primary"
    assert calls == ["main", "backup", "backup", "main"]

    async def down(profile, messages):
        if profile["id"] == "main":
            raise models.RetryableModelError("主线超时")
        raise models.ModelError("令牌被拒", failover=True)

    with pytest.raises(models.RetryableModelError, match="主备接口均未完成请求"):
        asyncio.run(router.call(primary, history, down))


@pytest.mark.parametrize("backup_initially_down", [False, True])
def test_campaign_shows_backup_attempt_before_any_retry_wait(tmp_path, monkeypatch, backup_initially_down):
    monkeypatch.setattr(model_retry, "INTERVAL_SECONDS", .1)
    store = Store(tmp_path / "game.sqlite3")
    room = dict(id="campaign", revision=0, paused=False, run_id="run")
    store.put("rooms", room)
    primary = dict(id="main", name="主接口", model="test", base_url="https://primary.example",
                   fallback_profile_id="backup")
    store.put("profiles", primary)
    store.put("profiles", dict(id="backup", name="备用接口", model="test"))
    engine = Engine(store)
    calls = []

    async def scenario():
        backup_started = asyncio.Event()
        release_backup = asyncio.Event()

        async def complete(profile, messages, tools=None):
            calls.append(profile["id"])
            if profile["id"] == "main":
                raise models.ModelError("HTTP 401", failover=True)
            if calls.count("backup") == 1:
                backup_started.set()
                await release_backup.wait()
                if backup_initially_down:
                    raise models.RetryableModelError("HTTP 503")
            return {"content": "OK"}

        monkeypatch.setattr(models, "complete", complete)
        task = asyncio.create_task(engine.complete(room["id"], "pc_action", primary, []))
        async with asyncio.timeout(2):
            await backup_started.wait()
            status = next(iter(store.get("rooms", room["id"])["model_retries"].values()))
            assert status["status"] == "testing" and status["route"] == "backup"
            assert "retry_at" not in status
            assert calls == ["main", "backup"]
            release_backup.set()
            if backup_initially_down:
                await asyncio.sleep(0)
                status = next(iter(store.get("rooms", room["id"])["model_retries"].values()))
                assert status["status"] == "waiting" and status["both_routes_failed"]
                assert status["retry_at"] and "HTTP 401" in status["error"] and "HTTP 503" in status["error"]
            assert (await task)["_endpoint_route"] == "backup"
        assert not store.get("rooms", room["id"]).get("model_retries")

    asyncio.run(scenario())
    assert calls == ["main", "backup"] * (2 if backup_initially_down else 1)


def test_story_resumes_after_connection_recovers_without_repeating_settlement(tmp_path, monkeypatch):
    app = main.create_app(tmp_path)
    monkeypatch.setattr(model_retry, "INTERVAL_SECONDS", .20)
    attempts = []

    async def complete(profile, messages, tools=None):
        if tools:
            if tools[0]["function"]["name"] == "settle_scene":
                return settlement_call(elapsed_seconds=30)
            return {"content": "草稿"}
        attempts.append(messages[-1]["content"])
        if len(attempts) == 1:
            raise models.RetryableModelError("上游暂时不可用")
        return {"content": "灯亮起来了。"}

    monkeypatch.setattr(models, "complete", complete)
    with TestClient(app) as host:
        rid = ready(app, host)
        turn = f"/api/rooms/{rid}/turn"
        assert host.post(turn).is_success
        waiting = wait_room(app, rid, lambda room: bool(room.get("model_retries")))
        retry = next(iter(waiting["model_retries"].values()))
        assert waiting["busy"] and retry["retry_at"] and retry["status"] == "waiting"
        done = wait_room(app, rid, lambda room: not room["busy"])
        assert attempts[0] == attempts[1]
        assert len([e for e in done["events"] if e["kind"] == "scene_settlement"]) == 1
        assert done["elapsed_hours"] == 30 / 3600
        assert not done.get("model_retries")
        assert done["events"][-1]["text"] == "灯亮起来了。"


def test_pause_stops_a_waiting_story_request(tmp_path, monkeypatch):
    app = main.create_app(tmp_path)
    calls = []
    monkeypatch.setattr(model_retry, "INTERVAL_SECONDS", .4)

    async def complete(profile, messages, tools=None):
        calls.append(1)
        raise models.RetryableModelError("连接中断")

    monkeypatch.setattr(models, "complete", complete)
    with TestClient(app) as host:
        rid = ready(app, host)
        path = f"/api/rooms/{rid}"
        assert host.post(path + "/turn").is_success
        wait_room(app, rid, lambda room: bool(room.get("model_retries")))
        assert host.post(path + "/pause").is_success
        done = wait_room(app, rid, lambda room: room["paused"] and not room.get("model_retries"))
        assert not done["busy"]
        time.sleep(.45)
        assert len(calls) == 1


def test_connection_tests_can_retry_and_stop_in_background(tmp_path, monkeypatch):
    app = main.create_app(tmp_path)
    calls = []
    monkeypatch.setattr(model_retry, "INTERVAL_SECONDS", .13)

    async def complete(profile, messages):
        calls.append(profile["model"])
        if profile["model"] == "waiting" or len(calls) == 1:
            raise models.RetryableModelError("连接中断")
        return {"content": "OK"}

    monkeypatch.setattr(main, "complete", complete)
    with TestClient(app) as host:
        host.post("/api/auth/register", json={"username": "host", "password": "password123"})
        for model in ("recovers", "waiting"):
            app.state.store.put("profiles", dict(id=model, model=model))
        path = "/api/profiles"

        def get_status(pid, status):
            for _ in range(100):
                statuses = host.get(path + "/tests").json()["tests"]
                if statuses[pid]["status"] == status:
                    return statuses[pid]
                time.sleep(.015)
            raise AssertionError(statuses)

        assert host.post(path + "/recovers/test").json()["status"] == "testing"
        assert get_status("recovers", "waiting")["retry_at"]
        assert get_status("recovers", "success")["text"] == "OK"
        assert host.post(path + "/waiting/test").is_success
        get_status("waiting", "waiting")
        assert host.delete(path + "/waiting/test").is_success
        time.sleep(.16)
        assert calls == ["recovers", "recovers", "waiting"]
        assert "waiting" not in host.get(path + "/tests").json()["tests"]
