from fastapi.testclient import TestClient

from app import dnd2024, story_focus
from app.main import character, create_app
from app.store import emit


def test_advances_once_after_the_last_required_human_and_persists_portrait(tmp_path, monkeypatch):
    app = create_app(data_dir=tmp_path, battle_lab=False)
    launches = []
    monkeypatch.setattr(app.state.engine, "launch", lambda rid, run: launches.append((rid, run)))
    store = app.state.store

    with TestClient(app) as client:
        def member(username):
            client.cookies.clear()
            response = client.post("/api/auth/register", json={
                "username": username, "password": "story-test-password", "display_name": username,
            })
            assert response.status_code == 200
            token = response.cookies["gm_session"]
            return app.state.accounts.session(token), {"Cookie": f"gm_session={token}"}

        first, first_headers = member("story-host")
        second, second_headers = member("story-guest")
        response = client.post("/api/rooms", headers=first_headers, json={
            "name": "自动剧情测试", "character_name": "甲", "ruleset": "dnd2024",
        })
        assert response.status_code == 200, response.text
        rid = response.json()["id"]
        with store.edit(rid) as room:
            first_id = room["characters"][0]["id"]
            second_actor = character("乙", "游侠", second, "demo", "human")
            dnd2024.initialize(second_actor)
            second_id = second_actor["id"]
            room["characters"].append(second_actor)
            room["members"].append(second)
            room["party_confirmed"] = True
            room["character_creation_ids"] = []
            emit(room, "narration", "你们抵达城门。", "DM", round=room["round"])
            current_round = room["round"]

        base = f"/api/rooms/{rid}"
        portrait = base + f"/characters/{first_id}/portrait"
        assert client.put(portrait, headers=second_headers, json={"style":"female"}).status_code == 403
        assert client.put(portrait, headers=first_headers, json={"style":"female"}).status_code == 200
        assert store.get("rooms",rid)["characters"][0]["portrait_style"] == "female"

        def respond(headers, identifier, key):
            return client.post(base + "/actions", headers=headers, json={
                "character_id":identifier,"version":0,"request_id":key,
                "scene_round":current_round,"text":"我调查城门。",
            })

        assert respond(first_headers,first_id,"first-action").json()["advanced"] is False
        assert not launches
        live = client.get(base, headers=first_headers).json()
        assert live["story_waiting_actor_ids"] == [second_id]
        assert respond(second_headers,second_id,"second-action").json()["advanced"] is True
        assert len(launches)==1 and launches[0][1]==store.get("rooms",rid)["run_id"]
        assert respond(second_headers,second_id,"second-action").json()["duplicate"] is True
        assert len(launches)==1


def test_story_focus_and_coc_conflict_select_the_required_participants():
    first = {"id":"first","name":"甲","owner":"one","mode":"human","hp":10,"conditions":[]}
    second = {"id":"second","name":"乙","owner":"two","mode":"human","hp":10,"conditions":[]}
    room = {"ruleset":"dnd2024","round":2,"events":[],"characters":[first,second]}
    story_focus.set_current(room,["second"])
    assert story_focus.response_state(room) == (["second"],["second"])
    room["events"].append({"round":2,"character_id":"second","kind":"narration","operation":"story_power"})
    assert story_focus.response_state(room) == (["second"],[])
    for actor in [first,second]:
        actor["coc"]={"dead":False}
    room.update(ruleset="coc7",coc_conflict={"order":["second","first"],"index":0})
    assert story_focus.response_state(room) == (["second"],["second"])
