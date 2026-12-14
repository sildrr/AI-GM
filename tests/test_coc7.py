"""CoC short scenario through account ownership, private clues and Keeper turns."""

from fastapi.testclient import TestClient

from app import coc7, knowledge, models
from app.main import create_app
from test_main_battle_flow import wait_room

ATTRIBUTES = dict.fromkeys(coc7.ATTRIBUTES, 50)


def build(client, path, cid, *, dex):
    response = client.put(f"{path}/coc/investigators/{cid}", json={
        "occupation": "调查记者", "attributes": ATTRIBUTES | {"dex": dex},
        "skills": {"locksmith": 60, "jump": 40}, "luck": 50,
    })
    assert response.is_success, response.text


def act(client, path, cid, text, key):
    room = client.get(path).json()
    actor = next(c for c in room["characters"] if c["id"] == cid)
    return client.post(f"{path}/actions", json={
        "character_id": cid, "version": actor["control_version"], "text": text, "request_id": key,
    })


def decide(client, path, choice, key, **fields):
    check = client.get(path).json()["coc_pending"]
    return client.post(f"{path}/coc/decision", json={
        "id": check["id"], "control_version": check["control_version"],
        "choice": choice, "request_id": key, **fields,
    })


def test_coc_short_adventure_through_growth(tmp_path, monkeypatch):
    app = create_app(tmp_path)
    faces = iter([74, 19, 80, 20, 22, 67, 45, 65, 80, 75])
    monkeypatch.setattr(coc7, "roll_percentile", lambda mod=0: {"total": next(faces), "tens": [], "units": 0})
    monkeypatch.setattr(coc7.rules, "roll", lambda notation: {"total": 6 if notation == "1d6" else 4})
    with TestClient(app) as host, TestClient(app) as guest:
        assert host.post("/api/auth/register", json={"username":"host", "password":"password123"}).is_success
        assert guest.post("/api/auth/register", json={"username":"guest", "password":"password123"}).is_success
        opened = host.post("/api/rooms", json={
            "name": coc7.DEMO_TITLE, "ruleset": "coc7", "coc_example": True, "character_name": "林",
        })
        assert opened.is_success, opened.text
        initial = opened.json()
        rid, lead = initial["id"], initial["characters"][0]["id"]
        path = f"/api/rooms/{rid}"
        add = host.post(f"{path}/characters", json={"name": "夏"})
        assert add.is_success, add.text
        second = add.json()["character_id"]
        invite = host.post(f"{path}/invites/{second}").json()["code"]
        assert guest.post("/api/join", json={"code": invite}).is_success
        assert host.post(f"{path}/turn").status_code == 409
        build(host, path, lead, dex=40)
        build(guest, path, second, dex=70)
        assert host.get("/api/bootstrap").json()["rooms"][0]["ruleset"] == "coc7"
        assert guest.get(path).json()["characters"][0]["coc"] == {"configured": True}

        def turn(target=None):
            reply = host.post(f"{path}/turn")
            assert reply.is_success, reply.text
            return wait_room(app, rid, lambda r: not r["busy"] and (target is None or r["round"] == target))

        turn(2)
        assert act(host, path, lead, "翻找登记簿", "investigate-lin").is_success
        assert act(guest, path, second, "在阁楼检查蜡筒", "investigate-xia").is_success
        turn(3)
        own = lambda client: [e["text"] for e in client.get(path).json()["events"] if e["kind"]=="coc_clue"]
        assert own(host) == ["登记簿上每次多响一声都对应涨潮。"]
        assert own(guest) == ["蜡筒倒放时，修钟人反复说着「铜钟下面」。"]
        turn()
        assert guest.get(path).json()["coc_pending"] == {"can_answer": False}
        assert decide(host, path, "roll", "first-lock").is_success
        pushed = host.get(path).json()["coc_pending"]
        assert pushed["stage"] == "push" and "惊动钟室看守" in pushed["push_consequence"]
        assert decide(host, path, "push", "no-approach").status_code == 400
        assert decide(host, path, "push", "second-lock", approach="用一根细铁丝从另一侧拨动锁舌").is_success
        wait_room(app, rid, lambda r: r["round"] == 4 and not r["busy"])
        turn()
        assert decide(host, path, "roll", "san-roll").is_success
        live = wait_room(app, rid, lambda r: r["round"] == 5 and not r["busy"])
        assert live["characters"][0]["coc"]["san"] == 44
        assert live["characters"][0]["coc"]["madness"]["kind"] == "幻觉"
        assert live["coc_conflict"]["order"] == [second, lead]
        custom = host.post(f"{path}/coc/keeper", json={
            "op":"madness", "actor_id":lead, "kind":"恐惧", "text":"一听到哨响便下意识捂住耳朵。",
        })
        assert custom.is_success, custom.text
        assert act(host, path, lead, "抢先行动", "too-early").status_code == 409
        assert act(guest, path, second, "追向闸门", "first-chase").is_success
        turn()
        assert decide(guest, path, "roll", "roll-first-chase").is_success
        wait_room(app, rid, lambda r: r["round"] == 6 and not r["busy"])
        assert host.get(path).json()["coc_current"] == lead
        assert act(host, path, lead, "翻过缺口", "second-chase").is_success
        turn()
        assert decide(host, path, "roll", "roll-second-chase").is_success
        done = wait_room(app, rid, lambda r: r["round"] == 7 and not r["busy"])
        assert not done.get("coc_conflict") and not done["error"]
        checkpoints = host.get(path + "/checkpoints").json()["checkpoints"]
        assert [row["scene_round"] for row in checkpoints] == [6, 3, 2, 1]
        assert done["characters"][0]["coc"]["skills"]["locksmith"] == 64
        assert not any(c["coc"]["marked"] for c in done["characters"])
        exported = host.get(f"{path}/export").json()
        restored = host.post("/api/restore", json={"name": "恢复的调查", "bundle": exported, "dm_profile": "demo"})
        assert restored.is_success, restored.text
        assert restored.json()["ruleset"] == "coc7"
        assert restored.json()["characters"][0]["coc"]["skills"]["locksmith"] == 64


def test_coc_keeper_tool_resumes_after_human_roll(tmp_path, monkeypatch):
    import json
    app = create_app(tmp_path)
    phases = []

    async def fake(profile, messages, tools):
        assert tools[0]["function"]["name"] == "coc_resolve"
        if not phases:
            phases.append("check")
            return {"tool_calls":[{"id":"check-1", "type":"function", "function":{
                "name":"coc_resolve", "arguments":json.dumps({"command":{
                    "op":"check", "actor_id":cid, "key":"str", "reason":"推开门",
                }}),
            }}]}
        assert messages[-1]["role"] == "tool" and messages[-1]["tool_call_id"] == "check-1"
        assert json.loads(messages[-1]["content"])["success"]
        phases.append("narrate")
        return {"content":"门开了。"}

    monkeypatch.setattr(models, "complete", fake)
    monkeypatch.setattr(coc7, "roll_percentile", lambda mod=0: {"total": 20})
    with TestClient(app) as host:
        host.post("/api/auth/register", json={"username":"host", "password":"password123"})
        app.state.store.put("profiles", {"id":"kp", "model":"test", "tools":True})
        room = host.post("/api/rooms", json={"name":"CoC", "ruleset":"coc7", "dm_profile":"kp"}).json()
        rid, cid = room["id"], room["characters"][0]["id"]
        path = f"/api/rooms/{rid}"
        build(host, path, cid, dex=50)
        assert host.post(f"{path}/turn").is_success
        wait_room(app, rid, lambda r: not r["busy"] and r.get("coc_pending"))
        assert decide(host, path, "roll", "strength-roll").is_success
        assert wait_room(app, rid, lambda r: r["round"] == 2 and not r["busy"])["events"][-1]["text"] == "门开了。"
        assert phases == ["check", "narrate"]


def test_host_can_send_private_clue_to_one_investigator(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as host, TestClient(app) as guest:
        for client, name in ((host, "host"), (guest, "guest")):
            assert client.post("/api/auth/register", json={"username": name, "password": "password123"}).is_success
        room = host.post("/api/rooms", json={"name": "密信", "ruleset": "coc7"}).json()
        path = f"/api/rooms/{room['id']}"
        target = host.post(path + "/characters", json={"name": "陈"}).json()["character_id"]
        invite = host.post(f"{path}/invites/{target}").json()["code"]
        assert guest.post("/api/join", json={"code": invite}).is_success
        endpoint = path + "/coc/keeper"
        clue = " 信封内侧有一个倒置的三角形。 "
        payload = {"op": "clue", "actor_id": target, "text": clue}
        assert guest.post(endpoint, json=payload).status_code == 403
        assert host.post(endpoint, json=payload | {"text": "   "}).status_code == 400
        assert host.post(endpoint, json=payload | {"actor_id": "unknown"}).status_code == 400
        assert host.post(endpoint, json=payload).is_success

        def clues(client):
            return [e["text"] for e in client.get(path).json()["events"] if e["kind"] == "coc_clue"]

        assert clues(host) == []
        assert clues(guest) == [clue.strip()]
        live = app.state.store.get("rooms", room["id"])
        assert clue.strip() in coc7.context(live)
        assert clue.strip() in coc7.context(live, coc7.actor(live, target))
        assert clue.strip() not in coc7.context(live, live["characters"][0])
        assert live["round"] == room["round"]


def test_coc_bound_module_is_available_to_keeper_and_host(tmp_path, monkeypatch):
    import json

    app = create_app(tmp_path)
    reads = []

    async def complete(profile, messages, tools):
        assert [tool["function"]["name"] for tool in tools] == ["coc_resolve", "lookup_library", "lookup_adventure_image"]
        if messages[-1]["role"] == "user":
            assert "Handout 1" in messages[-1]["content"]
            return {"tool_calls": [{"id": "library-read", "type": "function", "function": {
                "name": "lookup_library", "arguments": json.dumps({"query": "波士顿环球报"}),
            }}]}
        if "results" in (result := json.loads(messages[-1]["content"])):
            assert messages[-1]["tool_call_id"] == "library-read"
            reads.extend(result["results"])
            return {"tool_calls": [{"id": "library-image", "type": "function", "function": {
                "name": "lookup_adventure_image", "arguments": json.dumps({"image_id": "the-haunting:visual:p025"}),
            }}]}
        assert messages[-1]["tool_call_id"] == "library-image"
        assert result["image"]["locator"]["page"] == 25
        assert messages[-1]["_library_image"] == result["image"]["id"]
        return {"content": "诺特先生邀请你们调查老宅。"}

    monkeypatch.setattr(models, "complete", complete)
    with TestClient(app) as host, TestClient(app) as guest:
        for client, username in [(host, "host"), (guest, "guest")]:
            assert client.post("/api/auth/register", json={"username": username, "password": "password123"}).is_success
        app.state.store.put("profiles", {"id": "kp", "model": "test", "tools": True})
        common = {"name": "官方模组", "ruleset": "coc7", "dm_profile": "kp"}
        info = host.get("/api/library/adventures?ruleset=coc7").json()["adventures"]
        assert {item["id"] for item in info} == {"the-haunting", "the-dead-boarder", "the-lightless-beacon", "scritch-scratch"}
        assert "the-haunting" not in {item["id"] for item in host.get("/api/library/adventures").json()["adventures"]}
        assert host.post("/api/rooms", json=common | {"adventure_id": "lost-mine-of-phandelver"}).status_code == 400
        created = host.post("/api/rooms", json=common | {"adventure_id": "the-haunting"})
        assert created.is_success, created.text
        room = created.json()
        rid = room["id"]
        path = f"/api/rooms/{rid}"
        build(host, path, room["characters"][0]["id"], dex=50)
        second = host.post(f"{path}/characters", json={"name": "夏"}).json()["character_id"]
        invite = host.post(f"{path}/invites/{second}").json()["code"]
        assert guest.post("/api/join", json={"code": invite}).is_success
        build(guest, path, second, dex=60)

        library = f"{path}/library"
        index = host.get(f"{library}/adventure").json()
        assert any(item["locator"]["page"] == 25 for item in index["contents"])
        pdf = next(item for item in index["assets"] if item["kind"] == "source_pdf")
        response = host.get(f"{library}/assets/{pdf['id']}", headers={"Range": "bytes=0-4"})
        assert response.status_code == 206 and response.content == b"%PDF-"
        title = knowledge.collection("the-dead-boarder")["opening_document"]
        assert host.get(f"{library}/documents/{title}").status_code == 404
        for suffix in ("adventure", "search?q=Boston", f"documents/{index['contents'][0]['id']}", f"assets/{pdf['id']}"):
            assert guest.get(f"{library}/{suffix}").status_code == 403

        live = app.state.store.get("rooms", rid)
        assert "仅供GM参考的模组资料" not in coc7.context(live, live["characters"][0])
        assert knowledge.lookup(live, {"document_id": title}) == {"document": None}
        assert host.post(f"{path}/turn").is_success
        completed = wait_room(app, rid, lambda r: r["round"] == 2 and not r["busy"])
        assert reads and reads[0]["locator"]["page"] == 19
        assert all(item["collection_id"] == "the-haunting" for item in reads)
        assert completed["events"][-1]["text"] == "诺特先生邀请你们调查老宅。"
        assert knowledge.gm_context(completed)["opening"] is None


def test_percentile_shares_units_and_treats_zero_zero_as_100(monkeypatch):
    faces = iter([10, 10, 2, 10, 10, 2])
    monkeypatch.setattr(coc7.rules, "roll", lambda notation: {"total": next(faces)})
    assert coc7.roll_percentile(1) == {"units": 0, "tens": [0, 2], "total": 20}
    assert coc7.roll_percentile(-1)["total"] == 100


def test_occupation_catalog_can_be_edited_and_saved_with_private_persona(tmp_path):
    from app.coc_occupations import occupation_presets

    names = {"古董商", "作家", "医生", "记者", "警察", "私家侦探", "教授", "学生", "运动员", "司机", "演员", "律师"}
    presets = occupation_presets()
    assert {row["name"] for row in presets} == names and len(presets) == len(names)
    for row in presets:
        c = {}
        coc7.initialize(c)
        value = coc7.Build(occupation=row["name"], attributes=row["attributes"], skills=row["skills"], luck=row["luck"])
        coc7.build(c, value)
        assert c["coc"]["configured"] and c["coc"]["san"] == row["attributes"]["pow"]

    app = create_app(tmp_path)
    with TestClient(app) as host:
        assert host.post("/api/auth/register", json={"username":"host", "password":"password123"}).is_success
        room = host.post("/api/rooms", json={"name":"CoC", "ruleset":"coc7"}).json()
        path = f"/api/rooms/{room['id']}"
        cid = room["characters"][0]["id"]
        lawyer = next(row for row in room["coc_catalog"]["occupations"] if row["id"] == "lawyer")
        reply = host.put(f"{path}/coc/investigators/{cid}", json={
            "occupation":"公益律师", "attributes":lawyer["attributes"], "luck":lawyer["luck"],
            "skills":lawyer["skills"] | {"law":65, "persuade":65}, "persona":"总记得证人的名字。",
        })
        assert reply.is_success, reply.text
        c = host.get(path).json()["characters"][0]
        assert c["role"] == "公益律师" and c["persona"] == "总记得证人的名字。"
        assert c["coc"]["skills"]["law"] == c["coc"]["skills"]["persuade"] == 65


def test_legacy_investigator_keeps_skills_and_can_use_new_catalog_entries():
    c = {"coc": {"attributes": ATTRIBUTES, "skills": {"drive": 41}}}
    assert coc7.score_for(c, "law") == 5
    assert coc7.sheet_view(c["coc"])["skills"]["drive"] == 41
    assert c["coc"]["skills"] == {"drive": 41}


def test_keeper_retries_parallel_calls_and_bare_operation_without_applying_them(tmp_path, monkeypatch):
    import json

    app = create_app(tmp_path)
    attempts = []

    def call(identifier, name, payload):
        return {"id": identifier, "type": "function", "function": {
            "name": name, "arguments": json.dumps(payload),
        }}

    async def fake(profile, messages, tools):
        attempts.append(messages[-1]["content"])
        time = {"op": "advance_time", "minutes": 15, "reason": "返回镇上"}
        number = len(attempts)
        if number == 1:
            return {"tool_calls": [call("a", "coc_resolve", {"command": time}),
                                   call("b", "coc_resolve", {"command": time})]}
        if number == 2:
            assert "提交了 2 项调用" in attempts[-1]
            return {"tool_calls": [call("bare", "advance_time", time)]}
        if number == 3:
            assert "未声明的工具名" in attempts[-1]
            return {"tool_calls": [call("corrected", "coc_resolve", {"command": time})]}
        assert messages[-1]["tool_call_id"] == "corrected"
        return {"content": "你们回到了镇上。"}

    monkeypatch.setattr(models, "complete", fake)
    with TestClient(app) as host:
        host.post("/api/auth/register", json={"username":"host", "password":"password123"})
        app.state.store.put("profiles", {"id":"kp", "model":"test", "tools":True})
        room = host.post("/api/rooms", json={"name":"CoC", "ruleset":"coc7", "dm_profile":"kp"}).json()
        path = f"/api/rooms/{room['id']}"
        build(host, path, room["characters"][0]["id"], dex=50)
        assert host.post(f"{path}/turn").is_success
        saved = wait_room(app, room["id"], lambda r: not r["busy"])
        assert not saved["error"] and saved["elapsed_hours"] == 0.25
        assert saved["events"][-1]["text"] == "你们回到了镇上。"
        assert len(attempts) == 4
