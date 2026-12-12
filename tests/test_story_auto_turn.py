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


def focused_scene(tmp_path, indexes):
    from app.playtest_scenarios import build_items_playtest

    app = create_app(data_dir=tmp_path, battle_lab=False)
    room = build_items_playtest("host", "demo")
    room.update(busy=True, run_id="scene")
    ids = [room["characters"][i]["id"] for i in indexes]
    emit(room, "scene_settlement", "本幕状态已结算。", audience="gm",
         round=room["round"], receipt={"focus_actor_ids": ids})
    app.state.store.put("rooms", room)
    return app.state.engine, room, ids


def test_ai_only_focus_runs_both_companions_once_then_waits_for_player(tmp_path):
    import asyncio

    engine, room, ids = focused_scene(tmp_path, [1, 2])
    rid = room["id"]

    async def play():
        await engine.commit_dm(rid, "scene", "两位队友如何回应？")
        engine.advance_story_if_ready(rid)  # a second notification cannot reserve again
        assert len(engine.tasks) == 1
        await asyncio.gather(*engine.tasks)

    asyncio.run(play())
    live = engine.store.get("rooms", rid)
    assert not live["error"] and not live["busy"]
    assert live["round"] == room["round"] + 2
    assert [e["character_id"] for e in live["events"]
            if e["kind"] == "action" and e.get("round") == room["round"] + 1] == ids
    assert not story_focus.current(live)


def test_ai_focus_guards_and_mixed_party(tmp_path, monkeypatch):
    import asyncio

    engine, room, ids = focused_scene(tmp_path, [0, 1])
    rid = room["id"]
    launches = []
    monkeypatch.setattr(engine, "launch", lambda rid, run: launches.append(run))
    asyncio.run(engine.commit_dm(rid, "scene", "两人如何回应？"))
    assert not launches
    live = engine.store.get("rooms", rid)
    story_focus.set_current(live, ids[1:])
    for blocker in [dict(paused=True), dict(error="等待重试"), dict(pending_checks=[{}]),
                    dict(rest_vote={"pending": True}), dict(pending_trade={"status": "open"})]:
        engine.store.put("rooms", live | blocker)
        engine.advance_story_if_ready(rid)
        assert not launches
    engine.store.put("rooms", live)
    engine.advance_story_if_ready(rid)
    assert len(launches) == 1
    live.pop("story_focus")
    live["characters"][0]["mode"] = "ai"
    engine.store.put("rooms", live)
    engine.advance_story_if_ready(rid)
    assert len(launches) == 1


def test_ai_focus_after_battle(tmp_path, monkeypatch):
    import asyncio

    engine, room, ids = focused_scene(tmp_path, [1])
    rid = room["id"]
    with engine.store.edit(rid) as live:
        live["combat"] = dict(encounter_id="battle", map={"width": 5}, active=False, outcome="victory",
                              round=2, enemies=[], story_status="pending")
    launches = []
    monkeypatch.setattr(engine, "launch", lambda rid, run: launches.append(run))
    asyncio.run(engine.aftermath(rid, "scene"))
    live = engine.store.get("rooms", rid)
    assert not live["error"] and story_focus.current(live) == ids
    assert launches == [live["run_id"]]


def test_ai_focus_waits_for_check_review(tmp_path, monkeypatch):
    import asyncio

    engine, room, ids = focused_scene(tmp_path, [1])
    rid = room["id"]
    engine.store.put("profiles", dict(id="test", tools=False))
    with engine.store.edit(rid) as live:
        live["dm_profile"] = "test"
    launches = []
    monkeypatch.setattr(engine, "launch", lambda rid, run: launches.append(run))

    async def no_check(*args, **kwargs):
        assert not launches
        return {"content": '{"checks":[]}'}

    async def play():
        monkeypatch.setattr(engine, "complete", no_check)
        await engine.commit_dm(rid, "scene", "如果继续调查，需要一次检定。你准备怎么做？")
        assert not launches
        await asyncio.gather(*engine.tasks)

    asyncio.run(play())
    live = engine.store.get("rooms", rid)
    assert live["events"][-1]["kind"] == "check_review"
    assert launches == [live["run_id"]]
