import base64
import time

from fastapi import FastAPI, Header, HTTPException
from fastapi.testclient import TestClient

from app import coc7, scene_art


def test_scene_art_deduplicates_jobs_and_restricts_access(tmp_path, monkeypatch):
    calls = []
    room = {
        "name": "渡鸦旅店的来信", "ruleset": "dnd2024", "dm_profile": "dm",
        "events": [{"kind": "narration"}],
        "story_location": {"location": "渡鸦旅店", "plane": "material"},
    }
    image = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+r36cAAAAASUVORK5CYII="
    )

    async def generate(_profile, place):
        import asyncio

        calls.append(place["location"])
        await asyncio.sleep(.05)
        return image, scene_art.image_kind(image)

    class Store:
        path = tmp_path / "game.sqlite3"

        def get(self, collection, key):
            assert (collection,key) == ("profiles", scene_art.PROFILE_ID)
            return {"api_key":"test-token"}

    def member_for(authorization: str = Header()):
        return authorization

    def room_for(rid, member, host=False):
        if rid != "room" or member not in {"host", "player"} or (host and member != "host"):
            raise HTTPException(403)
        return room

    monkeypatch.setattr(scene_art, "generate", generate)
    app = FastAPI()
    app.include_router(scene_art.router(Store(), member_for, room_for))
    path = "/api/rooms/room/scene-art"
    host = {"Authorization":"host"}
    player = {"Authorization":"player"}
    with TestClient(app) as client:
        assert client.post(path, headers=player).status_code == 403
        pending = client.post(path, headers=host).json()
        assert pending["status"] == "generating"
        assert client.post(path, headers=host).json()["key"] == pending["key"]
        for _ in range(30):
            ready = client.get(path, headers=player).json()
            if ready["status"] == "ready":
                break
            time.sleep(.02)
        assert ready["status"] == "ready"
        room["events"].append({"kind":"action"})
        assert client.post(path, headers=host).json() == ready
        assert calls == ["渡鸦旅店"]
        assert client.get(ready["url"], headers=player).content == image
        assert client.get(ready["url"], headers={"Authorization":"other"}).status_code == 403
        room["story_location"]["location"] = "三猪小径"
        next_place = client.get(path, headers=player).json()
        assert next_place["status"] == "missing"
        assert next_place["key"] != ready["key"]


def test_keeper_sets_only_public_scene_metadata():
    room = {}
    command = coc7.KeeperCommand.validate_python({"op":"set_scene","location":" 老码头 "})
    assert coc7.execute(room, command) == {"story_location":{"location":"老码头","plane":""}}
