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
        assert client.post(path+"?expected_key=stale", headers=host).status_code == 409
        assert not calls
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
        room["scene_visual"] = {"time_of_day":"night", "weather":"rain", "visual_description":"灯火"}
        key = client.get(path, headers=host).json()["key"]
        assert key != ready["key"]
        assert client.post(path+"?expected_key="+key, headers=host).json()["status"] == "generating"
        for _ in range(30):
            if client.get(path, headers=player).json()["status"] == "ready":
                break
            time.sleep(.02)
        assert client.post(path, headers=host).json()["status"] == "ready"
        assert calls == ["渡鸦旅店"] * 2
        del room["scene_visual"]
        assert client.post(path, headers=host).json() == ready
        room["story_location"]["location"] = "三猪小径"
        next_place = client.get(path, headers=player).json()
        assert next_place["status"] == "missing"
        assert next_place["key"] != ready["key"]


def test_keeper_sets_only_public_scene_metadata():
    room = {}
    command = coc7.KeeperCommand.validate_python({"op":"set_scene","location":" 老码头 "})
    assert coc7.execute(room, command) == {"story_location":{"location":"老码头","plane":""}}


def test_public_visual_variants_and_redraw_replay():
    from app import story_rulings
    room = dict(name="旅途", ruleset="dnd2024", events=[], characters=[], round=1)
    def register(identifier, **fields):
        args = dict(ruling_id=identifier, reason="改变场景", narration="抵达。",
                    changes=[dict(type="scene", location="南门", **fields)])
        story_rulings.apply(room, args, publish_narration=False)
        return scene_art.cache_key(scene_art.scene(room))

    original = register("first", visual_description="远处是石桥", weather="cloudy")
    assert room["scene_visual"]["time_of_day"] == "morning"
    assert register("polish", visual_description="石桥在远处") == original
    room["elapsed_hours"] = 14
    assert scene_art.cache_key(scene_art.scene(room)) == original
    night = register("dark", time_of_day="night")
    assert night != original
    rain = register("rain", weather="rain")
    assert rain != night
    changed = register("flood", redraw=True, visual_description="桥已被冲走")
    assert changed != rain
    assert register("flood", redraw=True, visual_description="桥已被冲走") == changed
    assert register("dry", weather="cloudy") != night
    assert register("wet", weather="rain") == changed
    assert "redraw" not in room["scene_visual"]
    prompt = scene_art.prompt_for(scene_art.scene(room))
    assert all(x in prompt for x in ("南门", "桥已被冲走", "night", "rain"))


def test_keeper_art_does_not_leak_other_locations_or_private_information():
    room = {"ruleset":"coc7","events":[dict(kind="coc_clue",text="密道",audience="private")]}
    def set_scene(name, **fields):
        command = coc7.KeeperCommand.validate_python(dict(op="set_scene",location=name,**fields))
        coc7.execute(room, command)
        return scene_art.scene(room)
    outside = set_scene("码头", weather="fog", visual_description="桅杆",time_of_day="night")
    inside = set_scene("酒馆", time_of_day="indoor", visual_description="壁炉")
    prompt = scene_art.prompt_for(inside)
    assert "壁炉" in prompt and all(s not in prompt for s in ("密道","桅杆","fog"))
    assert scene_art.cache_key(set_scene("码头",weather="fog",time_of_day="night")) == scene_art.cache_key(outside)
