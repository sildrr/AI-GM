"""Main campaign story -> atomic tactical combat -> exactly-once DM aftermath."""

import asyncio
import copy
import json
import time
import pytest
from fastapi.testclient import TestClient
from app import commerce, inventory, models, tactical, dnd2024 as dnd
from app.main import create_app
from party_fixture import add_test_teammates
from app.store import emit, uid


def ready(app, client):
    client.post(
        "/api/auth/register", json=dict(username="host", password="test-password")
    )
    room = client.post("/api/rooms", json=dict(name="主流程测试")).json()
    rid = room["id"]
    app.state.store.put("profiles", dict(id="fake", model="test", tools=True))
    with app.state.store.edit(rid) as live:
        live.update(party_confirmed=True, character_creation_ids=[], dm_profile="fake")
        add_test_teammates(live, "fake")
        for c in live["characters"]:
            c["dnd"]["configured"] = True
            c["profile_id"] = "fake"
        emit(live, "narration", "你们走到山路岔口，前方传来脚步声。", "DM", round=1)
        live["round"] = 2
    return rid


def wait_room(app, rid, predicate):
    for _ in range(200):
        room = app.state.store.get("rooms", rid)
        if predicate(room):
            return room
        time.sleep(0.005)
    raise AssertionError("room did not reach expected state")


def create_call(room, key="encounter"):
    config = tactical.example(room)
    config.pop("op")
    return dict(
        id=key,
        type="function",
        function=dict(name="create_battle", arguments=json.dumps(config)),
    )


def settlement_call(**changes):
    arguments = dict(completed_quests=[], rewards=[], elapsed_seconds=0) | changes
    return dict(
        role="assistant",
        tool_calls=[dict(
            id="settlement",
            type="function",
            function=dict(name="settle_scene", arguments=json.dumps(arguments)),
        )],
    )


def test_dm_story_focus_calls_only_named_ai_and_host_can_change_it(tmp_path, monkeypatch):
    app = create_app(tmp_path, battle_lab=False)
    calls = []
    final_prompts = []

    async def fake(profile, messages, tools=None):
        if messages[0]["content"].startswith("本次唯一指定角色"):
            identity = json.loads(messages[0]["content"].splitlines()[0].split("：", 1)[1])
            calls.append(identity["id"])
            return dict(content="我停在门边继续听。")
        if tools and tools[0]["function"]["name"] == "settle_scene":
            room = app.state.store.get("rooms", rid)
            return settlement_call(focus_actor_ids=[deepseek] if room["round"] == 2 else [])
        if not tools:
            final_prompts.append(messages[-1]["content"])
        return dict(content="门内传来一声低语。")

    monkeypatch.setattr(models, "complete", fake)
    with TestClient(app) as client:
        rid = ready(app, client)
        initial = app.state.store.get("rooms", rid)
        human, claude, deepseek = [c["id"] for c in initial["characters"]]
        path = f"/api/rooms/{rid}"
        assert client.post(path + "/turn").is_success
        room = wait_room(app, rid, lambda row: not row["busy"])
        assert calls == [claude, deepseek]
        assert "下一次只向这些队员交还选择权" in final_prompts[-1]
        assert client.get(path).json()["story_focus_actor_ids"] == [deepseek]

        action = dict(character_id=human, text="我提醒他别开门。", version=initial["characters"][0]["control_version"],
                      request_id="interruption-test", scene_round=room["round"])
        assert client.post(path + "/actions", json=action).status_code == 409
        assert client.post(path + "/actions", json=action | {"interrupt": True}).is_success
        calls.clear()
        assert client.post(path + "/turn").is_success
        room = wait_room(app, rid, lambda row: not row["busy"])
        assert calls == [deepseek]
        assert any(e.get("interrupt") for e in room["events"])
        assert client.get(path).json()["story_focus_actor_ids"] == []

        focus = dict(scene_round=room["round"], actor_ids=[human])
        assert client.put(path + "/story-focus", json=focus).is_success
        assert client.post(path + "/turn").status_code == 409
        assert client.put(path + "/story-focus", json=focus | {"actor_ids": []}).is_success
        assert client.get(path).json()["story_focus_actor_ids"] == []


@pytest.mark.parametrize("empty_attempts", [1, 2])
def test_focused_ai_retries_empty_action_without_advancing_the_dm(tmp_path, monkeypatch, empty_attempts):
    app = create_app(tmp_path, battle_lab=False)
    decisions = []
    main_dm = []

    async def fake(profile, messages, tools=None):
        if messages[0]["content"].startswith("本次唯一指定角色"):
            assert "DM 正在等你本人决定" in str(messages)
            decisions.append(messages[-1]["content"])
            if len(decisions) <= empty_attempts:
                raise models.EmptyCompletedReply("模型返回了空内容。")
            return dict(content="我先退回去，把听到的消息告诉同伴。")
        main_dm.append(messages[-1]["content"])
        if tools and tools[0]["function"]["name"] == "settle_scene":
            return settlement_call()
        return dict(content="她把消息告诉了同伴。")

    monkeypatch.setattr(models, "complete", fake)
    with TestClient(app) as client:
        rid = ready(app, client)
        path = f"/api/rooms/{rid}"
        initial = app.state.store.get("rooms", rid)
        targeted = initial["characters"][2]["id"]
        assert client.put(path + "/story-focus", json={
            "scene_round": initial["round"], "actor_ids": [targeted],
        }).is_success
        assert client.post(path + "/turn").is_success
        result = wait_room(app, rid, lambda row: not row["busy"])
        assert "上一条回复没有可执行的行动" in decisions[1]
        if empty_attempts == 2:
            assert result["round"] == initial["round"] and "仍在等待该角色回应" in result["error"]
            assert not main_dm
            assert not any(e["kind"] == "action" for e in result["events"])
            assert client.get(path).json()["story_focus_actor_ids"] == [targeted]
            assert client.post(path + "/turn").is_success
            result = wait_room(app, rid, lambda row: not row["busy"])
        assert len(decisions) == empty_attempts + 1
        actions = [e for e in result["events"] if e["kind"] == "action"]
        assert len(actions) == 1 and actions[0]["character_id"] == targeted
        assert actions[0]["text"] == "我先退回去，把听到的消息告诉同伴。"
        assert not result["error"] and result["round"] == initial["round"] + 1


def test_story_check_ai_rule_choice_resumes_dm_with_final_roll(tmp_path, monkeypatch):
    app = create_app(tmp_path, battle_lab=False)
    received = []
    choices = []
    def tool_call(name, arguments):
        return dict(tool_calls=[dict(
            id=name, type="function", function=dict(name=name, arguments=json.dumps(arguments)),
        )])

    async def fake(profile, messages, tools=None):
        names = [tool["function"]["name"] for tool in tools or []]
        if "choose_rule" in names:
            window = json.loads(messages[-1]["content"])["window"]
            choices.append(window["definition_id"])
            return tool_call("choose_rule", {"choice": "0"})
        if "本次唯一指定角色" in messages[0]["content"]:
            return dict(content="我观察路上的痕迹。")
        if "settle_scene" in names:
            return settlement_call()
        if not tools:
            return dict(content="队友看到了路上的足迹。")
        if choices:
            received.extend(json.loads(messages[-1]["content"].split("\n", 1)[1]))
            return dict(content="队友看到了路上的足迹。")
        return tool_call("dnd_resolve", {"command": {"op": "check", "actor_id": companion_id,
                                                      "skill": "perception", "dc": 10}})

    monkeypatch.setattr(models, "complete", fake)
    from vendor.otgm.scripts import dice

    faces = iter([4, 17])
    monkeypatch.setattr(dice, "roll_dice", lambda count, sides: [next(faces)] * count)
    with TestClient(app) as host:
        rid = ready(app, host)
        with app.state.store.edit(rid) as room:
            companion = room["characters"][-1]
            companion_id = companion["id"]
            companion["dnd"]["heroic_inspiration"] = True
        assert host.post(f"/api/rooms/{rid}/turn").is_success
        done = wait_room(app, rid, lambda room: room["round"] == 3 and not room["busy"])
        assert choices == ["story-check.heroic-inspiration"]
        assert len(received) == 1 and received[0]["result"]["natural"] == 17
        assert not done["pending_checks"] and not done["characters"][-1]["dnd"]["heroic_inspiration"]


def test_empty_completed_companion_reply_follows_the_party_and_reaches_dm(tmp_path, monkeypatch):
    app = create_app(tmp_path, battle_lab=False)
    calls = []

    async def fake(profile, messages, tools=None):
        if "本次唯一指定角色" in messages[0]["content"]:
            calls.append("companion")
            raise models.EmptyCompletedReply("模型返回了空内容。")
        if any(tool["function"]["name"] == "settle_scene" for tool in tools or []):
            return settlement_call()
        calls.append("dm")
        return dict(content="队伍沿着山路继续。")

    monkeypatch.setattr(models, "complete", fake)
    with TestClient(app) as host:
        rid = ready(app, host)
        assert host.post(f"/api/rooms/{rid}/turn").is_success
        done = wait_room(app, rid, lambda room: not room["busy"])
        assert calls[0] == "companion" and "dm" in calls
        assert not done["error"] and done["round"] == 3
        actions = [event for event in done["events"] if event["kind"] == "action"]
        assert actions and all("跟随队伍已确定的安排" in action["text"] for action in actions)


def test_main_story_battle_aftermath_and_resume_with_resources_preserved(
    tmp_path, monkeypatch
):
    app = create_app(tmp_path, battle_lab=False)
    seen = []

    async def fake(profile, messages, tools=None):
        names = [t["function"]["name"] for t in tools or []]
        seen.append(names)
        if "本次唯一指定角色" in messages[0]["content"]:
            return dict(role="assistant", content="我留意前方的动静。")
        if "create_battle" in names:
            room = app.state.store.get("rooms", rid)
            return dict(role="assistant", content=None, tool_calls=[create_call(room)])
        if "settle_scene" in names:
            return settlement_call()
        assert "服务器战果" in " ".join(m.get("content") or "" for m in messages)
        return dict(
            role="assistant", content="守卫倒下了，路已畅通。你们准备继续前进吗？"
        )

    monkeypatch.setattr(models, "complete", fake)
    real_kick = app.state.engine.battles.kick
    monkeypatch.setattr(app.state.engine.battles, "kick", lambda rid: None)
    with TestClient(app) as client:
        rid = ready(app, client)
        prefix = "/api/rooms/" + rid
        assert client.post(prefix + "/turn").status_code == 200
        room = wait_room(
            app,
            rid,
            lambda r: bool((r.get("combat") or {}).get("map")) and not r["busy"],
        )
        assert not room.get("battle_lab") and dnd.active(room)
        assert len([e for e in room["events"] if e["kind"] == "action"]) == 2
        assert client.get(prefix).json()["phase"] == "battle"
        c = room["characters"][0]
        cid = c["id"]
        assert (
            client.post(
                prefix + "/actions",
                json=dict(
                    character_id=cid,
                    version=c["control_version"],
                    request_id="story-in-combat",
                    text="继续走",
                ),
            ).status_code
            == 409
        )
        assert client.post(prefix + "/turn").status_code == 409
        with app.state.store.edit(rid) as live:
            state = live["combat_v2"]["state"]
            state["turn_index"] = state["order"].index(cid)
            survivor = live["characters"][1]["id"]
            state["creatures"][survivor].update(hp=0, stable=True, unconscious=True, prone=True)
            for enemy_id in live["combat_v2"]["enemies"]:
                state["creatures"][enemy_id]["hp"] = 0
                state["creatures"][enemy_id]["dead"] = True
        before = app.state.store.get("rooms", rid)
        party = copy.deepcopy(before["characters"])
        monkeypatch.setattr(app.state.engine.battles, "kick", real_kick)
        response = client.post(
            prefix + "/combat-v2/command",
            json=dict(
                encounter_id=before["combat"]["encounter_id"],
                op="end_turn", revision=before["combat_v2"]["state"]["revision"],
            ),
        )
        assert response.status_code == 200
        saved = wait_room(
            app, rid, lambda r: (r.get("combat") or {}).get("story_status") == "done"
        )
        assert saved["combat"]["outcome"] == "victory" and not dnd.active(saved)
        checkpoints = client.get(prefix + "/checkpoints").json()["checkpoints"]
        assert checkpoints[0]["scene_round"] == saved["round"] - 1
        assert checkpoints[0]["event_seq"] == saved["events"][-1]["seq"]
        for old, current in zip(party, saved["characters"]):
            assert current["hp"] == (1 if current["id"] == survivor else old["hp"])
            assert current["dnd"]["slots"] == old["dnd"]["slots"]
            assert all(current["dnd"]["resources"].get(key) == value for key, value in old["dnd"]["resources"].items())
        recovered = saved["characters"][1]
        assert recovered["dnd"]["death"] == dict(stable=False, dead=False, successes=0, failures=0)
        assert "unconscious" not in recovered["conditions"]
        assert len([e for e in saved["events"] if e.get("operation") == "post_battle_recovery"]) == 1
        assert client.get(prefix).json()["phase"] == "story"
        assert len([e for e in saved["events"] if e["kind"] == "action"]) == 2
        results = [e for e in saved["events"] if e.get("battle_result")]
        assert len(results) == 1 and results[0]["battle_result"]["outcome"] == "victory"
        client.post(prefix + "/battle/retry")
        assert (
            len(
                [
                    e
                    for e in app.state.store.get("rooms", rid)["events"]
                    if e.get("battle_result")
                ]
            )
            == 1
        )
        assert (
            client.post(
                prefix + "/actions",
                json=dict(
                    character_id=cid,
                    version=c["control_version"],
                    request_id="after-combat-action",
                    text="检查前方的道路",
                ),
            ).status_code
            == 200
        )


@pytest.mark.parametrize("submit_settlement", [True, False])
def test_main_dm_can_narrate_without_starting_battle(tmp_path, monkeypatch, submit_settlement):
    app = create_app(tmp_path, battle_lab=False)

    async def fake(profile, messages, tools=None):
        if tools:
            names = [t["function"]["name"] for t in tools]
            if "settle_scene" in names:
                return settlement_call() if submit_settlement else dict(content="仅返回正文")
            assert "create_battle" in names
            assert "不需要时不要调用" in messages[0]["content"]
        return dict(role="assistant", content="路边的旅人向你们挥手问候。")

    monkeypatch.setattr(models, "complete", fake)
    with TestClient(app) as client:
        rid = ready(app, client)
        assert client.post("/api/rooms/" + rid + "/turn").status_code == 200
        room = wait_room(app, rid, lambda r: not r["busy"])
        assert not room.get("combat")
        if submit_settlement:
            assert not room["error"] and room["events"][-1]["kind"] == "narration"
        else:
            assert "本幕结算未通过" in room["error"]
            assert room["round"] == 2
            assert len([event for event in room["events"] if event["kind"] == "narration"]) == 1


def test_bound_adventure_route_guidance_and_clock_reach_the_right_dm_requests(tmp_path, monkeypatch):
    from app import knowledge

    app = create_app(tmp_path, battle_lab=False)
    calls = {}

    async def fake(profile, messages, tools=None):
        names = [tool["function"]["name"] for tool in tools or []]
        if "create_battle" in names:
            calls["draft"] = "\n".join(message.get("content") or "" for message in messages)
            return dict(content="清晨六点零八分，你们推开农场的门。")
        if "settle_scene" in names:
            return settlement_call(elapsed_seconds=120)
        if "写本幕最终公开叙述" in messages[-1]["content"]:
            calls["final"] = messages[-1]["content"]
            return dict(content="你们推开农场的门，奎琳迎了出来。")
        return dict(content="我找奎琳打听附近可查的线索。")

    monkeypatch.setattr(models, "complete", fake)
    with TestClient(app) as client:
        rid = ready(app, client)
        with app.state.store.edit(rid) as live:
            live["adventure"] = knowledge.selection("lost-mine-of-phandelver")
        assert client.post(f"/api/rooms/{rid}/turn").is_success
        room = wait_room(app, rid, lambda r: not r["busy"])
        assert not room["error"]
        assert "队伍等级、伤势和资源" in calls["draft"]
        assert "找里多斯问路无需挑战毒牙" in calls["draft"]
        assert "只问尚未决定的风险" in calls["draft"]
        assert "删去草稿中与玩家决定无关的精确报时" in calls["final"]
        assert "约定时刻、倒计时、轮值交接" in calls["final"]
        assert "第 1 天 上午 08:02" in calls["final"]


def test_scene_settlement_retries_with_the_bad_field_and_ignores_top_level_reason(tmp_path, monkeypatch):
    app = create_app(tmp_path, battle_lab=False)
    attempts = []

    async def fake(profile, messages, tools=None):
        names = [tool["function"]["name"] for tool in tools or []]
        if "settle_scene" in names:
            attempts.append(messages[-1]["content"])
            if len(attempts) == 1:
                return settlement_call(elapsed_seconds="30", reason="本幕只经过了半分钟")
            return settlement_call(elapsed_seconds=30, elapsed_reason="一段简短交谈",
                                   reason="本幕只经过了半分钟")
        return dict(content="一道风穿过山路。")

    monkeypatch.setattr(models, "complete", fake)
    with TestClient(app) as client:
        rid = ready(app, client)
        assert client.post(f"/api/rooms/{rid}/turn").is_success
        room = wait_room(app, rid, lambda r: not r["busy"])
        assert not room["error"]
        assert len(attempts) == 2 and "elapsed_seconds" in attempts[1]
        receipts = [event["receipt"] for event in room["events"] if event["kind"] == "scene_settlement"]
        assert len(receipts) == 1 and receipts[0]["elapsed_seconds"] == 30
        assert receipts[0]["elapsed_reason"] == "一段简短交谈"
        assert "reason" not in receipts[0]


@pytest.mark.parametrize(("changes", "expected_error"), [
    ({}, None),
    ({"elapsed_seconds": "30"}, "elapsed_seconds"),
    ({"delivered_quest_rewards": ["missing-quest"]}, "必须引用登记了 delivery 的任务"),
])
def test_scene_settlement_defers_invalid_optional_memory_only(tmp_path, monkeypatch, changes, expected_error):
    app = create_app(tmp_path, battle_lab=False)
    attempts = []

    async def fake(profile, messages, tools=None):
        names = [tool["function"]["name"] for tool in tools or []]
        if "settle_scene" in names:
            attempts.append(messages[-1]["content"])
            arguments = dict(
                elapsed_seconds=30,
                story_memory_updates=[dict(key="npc-answer", kind="clue", status="confirmed",
                                           text="窗后有人回答了。", source_seqs=[source_seq])],
            )
            return settlement_call(**(arguments | changes))
        return dict(content="屋里传来人声。")

    monkeypatch.setattr(models, "complete", fake)
    with TestClient(app) as client:
        rid = ready(app, client)
        with app.state.store.edit(rid) as live:
            source_seq = emit(live, "action", "我敲了敲门。", round=1)["seq"]
        assert client.post(f"/api/rooms/{rid}/turn").is_success
        room = wait_room(app, rid, lambda r: not r["busy"])
        assert len(attempts) == 2
        assert not room.get("story_memory")
        receipts = [event["receipt"] for event in room["events"] if event["kind"] == "scene_settlement"]
        if expected_error is None:
            assert not room["error"]
            assert "可以省略 story_memory_updates" in attempts[1]
            assert len(receipts) == 1 and receipts[0]["elapsed_seconds"] == 30
            assert receipts[0]["story_memory_deferred"] is True
            assert room["events"][-1]["kind"] == "narration"
        else:
            assert expected_error in room["error"]
            assert not receipts


def test_scene_time_status_reports_seconds_already_recorded_since_prior_settlement():
    from app import scene_settlement

    room = dict(round=3, elapsed_hours=8 + 90 / 3600, events=[
        dict(kind="scene_settlement", round=2, receipt=dict(world_elapsed_hours=8)),
        dict(kind="action", round=3),
    ])
    key = "自上次场景结算后已入账秒数"
    assert json.loads(scene_settlement.status(room, before_settlement=True))[key] == 90
    assert key not in json.loads(scene_settlement.status(room))


def test_scene_settlement_uses_promised_gold_when_the_dm_returns_no_rewards(tmp_path, monkeypatch):
    app = create_app(tmp_path, battle_lab=False)

    async def fake(profile, messages, tools=None):
        if messages[0]["content"].startswith("本次唯一指定角色"):
            return dict(content="我帮忙卸货。")
        names = [tool["function"]["name"] for tool in tools or []]
        if "settle_scene" in names:
            assert '"items_each"' in messages[-1]["content"]
            return settlement_call(
                completed_quests=[dict(quest_ref="delivery", reason="巴森已签收")],
                elapsed_seconds=900,
            )
        if tools:
            return dict(content="巴森签收整车物资。")
        assert '"definition_id": "coin-gp"' in messages[-1]["content"]
        return dict(content="巴森数出约定的金币，交给你们。")

    monkeypatch.setattr(models, "complete", fake)
    with TestClient(app) as client:
        rid = ready(app, client)
        with app.state.store.edit(rid) as live:
            commerce.record_quest(live, dict(quest_ref="delivery", name="送货", reward={
                "trigger": "completion", "items_each": [{"definition_id": "coin-gp", "quantity": 10}],
            }))
        assert client.post(f"/api/rooms/{rid}/turn").is_success
        room = wait_room(app, rid, lambda r: not r["busy"])
        assert not room["error"]
        receipt = next(event["receipt"] for event in room["events"] if event["kind"] == "scene_settlement")
        assert receipt["elapsed_seconds"] == 900
        assert len(receipt["rewards"][0]["items"]["allocations"]) == len(room["characters"])
        assert room["events"][-1]["text"] == "巴森数出约定的金币，交给你们。"


@pytest.mark.parametrize("protocol", ["openai", "responses"])
def test_scene_settlement_is_atomic_and_narration_retry_does_not_pay_again(
    tmp_path, monkeypatch, protocol
):
    from app.responses_protocol import request_body

    app = create_app(tmp_path, battle_lab=False)
    # Keep the next AI-only scene out of this single-scene retry fixture.
    monkeypatch.setattr(app.state.engine, "continue_ai_focus", lambda room: None)
    settlement_attempts = []
    narration_attempts = []
    phase_inputs = {}

    async def fake(profile, messages, tools=None, *, dm_cache=None):
        names = [tool["function"]["name"] for tool in tools or []]
        if messages[0]["content"].startswith("本次唯一指定角色"):
            return dict(content="我帮忙卸货。")
        if dm_cache:
            wire = request_body(profile, messages, tools, True, 4096, dm_cache)
            phase_inputs.setdefault(tuple(names), []).append(wire["input"])
        if "create_battle" in names:
            return dict(content="巴森交付了金币。")
        live = app.state.store.get("rooms", rid)
        if names == ["settle_scene"]:
            settlement_attempts.append(1)
            assert live["quests"]["delivery"]["status"] == "active"
            assert not live.get("reward_ledger")
            allocations = [
                dict(recipient_id=member["id"], items=[dict(
                    definition_id="coin-gp", quantity=10,
                )])
                for member in live["characters"]
            ]
            if len(settlement_attempts) == 1:
                allocations[-1]["items"][0]["definition_id"] = "missing-item"
            else:
                assert "结算校验失败" in messages[-1]["content"]
            return settlement_call(
                completed_quests=[dict(quest_ref="delivery", reason="货已验收")],
                rewards=[dict(
                    source=dict(type="quest", id=quest["id"]),
                    allocations=allocations, reason="送货报酬",
                )],
                elapsed_seconds=1800,
                focus_actor_ids=[live["characters"][1]["id"]],
                story_memory_updates=[dict(key="delivery-completed", kind="milestone", status="confirmed",
                                           text="队伍已经送达补给", source_seqs=[
                                               next(e["seq"] for e in live["events"] if e["kind"] == "narration")
                                           ])],
            )
        narration_attempts.append(1)
        assert "服务器结算回执" in messages[-1]["content"]
        reference, narration_prompt = messages[-1]["content"].rsplit("\n公开正文要求：\n", 1)
        assert "当前结算状态" in reference
        assert "删除草稿中遗留的结算汇报" in narration_prompt
        assert "没有变化的字段直接略过" in narration_prompt
        assert live["elapsed_hours"] == 8.5
        assert live["quests"]["delivery"]["status"] == "completed"
        assert all(inventory.balance(live, inventory.items(member)) == 1000
                   for member in live["characters"])
        if len(narration_attempts) == 1:
            raise models.ModelError("叙述中断")
        return dict(content="三名队员各收下十枚金币。")

    monkeypatch.setattr(models, "complete", fake)
    with TestClient(app) as client:
        rid = ready(app, client)
        app.state.store.put("profiles", dict(id="fake", model="test", tools=True, protocol=protocol))
        with app.state.store.edit(rid) as live:
            quest = commerce.record_quest(live, dict(quest_ref="delivery", name="送货"))
            live["elapsed_hours"] = 8
        endpoint = f"/api/rooms/{rid}/turn"
        assert client.post(endpoint).status_code == 200
        failed = wait_room(app, rid, lambda row: not row["busy"])
        assert failed["error"] == "叙述中断"
        assert not failed.get("story_focus")
        assert failed["story_memory"]["delivery-completed"]["updated_round"] == 2
        assert len([e for e in failed["events"] if e["kind"] == "narration"]) == 1
        assert client.post(endpoint).status_code == 200
        saved = wait_room(app, rid, lambda row: not row["busy"])
        assert not saved["error"] and saved["elapsed_hours"] == 8.5
        assert saved["events"][-1]["text"] == "三名队员各收下十枚金币。"
        assert saved["story_focus"] == {"round": saved["round"], "actor_ids": [saved["characters"][1]["id"]]}
        assert saved["story_memory"] == failed["story_memory"]
        assert len(settlement_attempts) == len(narration_attempts) == 2
        assert len([e for e in saved["events"] if e["kind"] == "scene_settlement"]) == 1
        assert len([e for e in saved["events"] if e["kind"] == "reward"]) == 3
        if protocol == "responses":
            main = next(rows[0] for names, rows in phase_inputs.items() if "create_battle" in names)
            settled = phase_inputs[("settle_scene",)][-1]
            narration, retried = phase_inputs[()]
            assert settled[:len(main)] == main
            assert narration[:len(settled)] == settled
            assert narration[-3]["type"] == "function_call"
            assert narration[-2]["type"] == "function_call_output"
            assert narration[-2]["call_id"] == narration[-3]["call_id"]
            assert narration == retried


@pytest.mark.parametrize(("retry_dm", "cancel_last"), [(False, False), (True, False), (False, True)])
def test_last_player_check_resumes_same_scene_before_more_party_actions(
    tmp_path, monkeypatch, retry_dm, cancel_last
):
    app = create_app(tmp_path, battle_lab=False)
    calls = []
    checked = []
    received = []

    def check_call(actor_id, skill, dc):
        return dict(
            id=f"check-{actor_id}",
            type="function",
            function=dict(
                name="dnd_resolve",
                arguments=json.dumps(dict(command=dict(
                    op="check", actor_id=actor_id, skill=skill, dc=dc,
                ))),
            ),
        )

    async def fake(profile, messages, tools=None):
        prompt = messages[-1]["content"]
        if "本次唯一指定角色" in messages[0]["content"]:
            calls.append("companion")
            return dict(content="我跟在两人身后。")
        names = [tool["function"]["name"] for tool in tools or []]
        if "settle_scene" in names:
            calls.append("settle")
            return settlement_call()
        if not tools:
            calls.append("publish")
            return dict(content="艾林看清了桥上的暗哨。")
        if "request" not in calls:
            calls.append("request")
            return dict(tool_calls=[
                check_call(host_actor, "perception", 12),
                check_call(guest_actor, "stealth", 40),
            ])
        calls.append("resume")
        received.append(json.loads(prompt.split("\n", 1)[1]))
        assert any(
            message["role"] == "user" and "先不要惊动桥上的人" in message["content"]
            for message in messages
        )
        assert any(
            message["role"] == "tool" and "waiting_for_player" in message["content"]
            for message in messages
        )
        if retry_dm and calls.count("resume") == 1:
            raise models.ModelError("继续叙述失败")
        return dict(content="艾林看清了桥上的暗哨。")

    monkeypatch.setattr(models, "complete", fake)
    with TestClient(app) as host, TestClient(app) as guest:
        rid = ready(app, host)
        path = f"/api/rooms/{rid}"
        initial = host.get(path).json()
        host_actor, guest_actor = [character["id"] for character in initial["characters"][:2]]
        assert guest.post("/api/auth/register", json=dict(
            username="player", password="test-password",
        )).is_success
        invite = host.post(f"{path}/invites/{guest_actor}").json()["code"]
        assert guest.post("/api/join", json=dict(code=invite)).is_success
        assert host.post(f"{path}/turn").is_success
        paused = wait_room(app, rid, lambda room: not room["busy"])
        first, last = paused["pending_checks"]
        assert calls == ["companion", "request"]
        assert paused["round"] == 2 and len(paused["dm_checkpoint"]["messages"]) >= 5
        assert [e["text"] for e in paused["events"] if e["kind"] == "narration"] == [
            initial["events"][-1]["text"]
        ]
        assert guest.post(f"{path}/companion-chat", json=dict(
            op="message", request_id="talk-while-checking", text="先不要惊动桥上的人。",
        )).is_success

        def resolve(client, request, operation="resolve_check"):
            return client.post(f"{path}/dnd/command", json=dict(
                request_id=f"resolve-{request['id']}",
                command=dict(op=operation, check_id=request["id"]),
            ))

        last_client, last_operation = (host, "cancel_check") if cancel_last else (guest, "resolve_check")
        for client, request, operation in [
            (host, first, "resolve_check"), (last_client, last, last_operation),
        ]:
            response = resolve(client, request, operation)
            assert response.is_success, response.text
            checked.append(dict(
                check_id=request["id"], actor_id=request["actor_id"],
                label=request["label"], result=response.json(),
            ))
            if request is first:
                assert calls == ["companion", "request"]
                assert host.post(f"{path}/turn").status_code == 409

        saved = wait_room(app, rid, lambda room: not room["busy"])
        if retry_dm:
            assert saved["error"] == "继续叙述失败" and saved["round"] == 2
            assert host.post(f"{path}/turn").is_success
            saved = wait_room(app, rid, lambda room: not room["busy"])
        assert not saved["error"] and saved["round"] == 3
        assert calls == [
            "companion", "request", "resume", *(["resume"] if retry_dm else []),
            "settle", "publish",
        ]
        assert received == [checked] * (2 if retry_dm else 1)
        assert saved["events"][-1]["text"] == "艾林看清了桥上的暗哨。"
        assert resolve(last_client, last, last_operation).json() == checked[-1]["result"]
        assert sum(e.get("operation") == "check" for e in saved["events"]) == (
            1 if cancel_last else 2
        )


def test_invalid_create_battle_rolls_back_and_cannot_bypass_map_contract(
    tmp_path, monkeypatch
):
    app = create_app(tmp_path, battle_lab=False)
    with TestClient(app) as client:
        rid = ready(app, client)
        with app.state.store.edit(rid) as live:
            live.update(busy=True, run_id="validation")
        before = app.state.store.get("rooms", rid)
        args = json.loads(create_call(before)["function"]["arguments"])
        args["placements"].pop()
        with pytest.raises(ValueError):
            app.state.engine.apply_tool(rid, "validation", "create_battle", args, "bad")
        assert app.state.store.get("rooms", rid) == before
        result = app.state.engine.apply_tool(
            rid,
            "validation",
            "dnd_resolve",
            dict(command=dict(op="start_combat", enemies=[])),
            "bypass",
        )
        assert "create_battle" in result["error"]
        assert not app.state.store.get("rooms", rid).get("combat")


def test_aftermath_failure_retries_without_replaying_party_or_battle(
    tmp_path, monkeypatch
):
    app = create_app(tmp_path, battle_lab=False)
    attempts = []

    async def fake(profile, messages, tools=None):
        attempts.append(1)
        if len(attempts) == 1:
            raise models.ModelError("战后模型暂时不可用")
        if len(attempts) == 2:
            return dict(
                role="assistant",
                _request_id="aftermath-request",
                tool_calls=[
                    dict(
                        id="lookup",
                        function=dict(name="lookup_items", arguments='{"query":"shortbow"}'),
                    ),
                    dict(
                        id="invalid",
                        function=dict(name="grant_rewards", arguments="{"),
                    ),
                ],
            )
        if any(t["function"]["name"] == "settle_scene" for t in tools or []):
            return settlement_call()
        return dict(role="assistant", content="你们已脱离战斗，下一步如何行动？")

    monkeypatch.setattr(models, "complete", fake)
    with TestClient(app) as client:
        rid = ready(app, client)
        with app.state.store.edit(rid) as live:
            dnd.execute(live, tactical.example(live))
            live["combat"].update(active=False, outcome="victory")
        before = app.state.store.get("rooms", rid)
        client.post("/api/rooms/" + rid + "/battle/retry")
        failed = wait_room(app, rid, lambda r: bool(r["error"]))
        assert failed["combat"]["story_status"] == "pending" and not failed["busy"]
        assert client.post("/api/rooms/" + rid + "/turn").status_code == 200
        saved = wait_room(app, rid, lambda r: r["combat"].get("story_status") == "done")
        assert len(attempts) == 5 and saved["characters"] == before["characters"]
        assert (
            len([e for e in saved["events"] if e.get("operation") == "start_combat"])
            == 1
        )
        assert len([e for e in saved["events"] if e.get("battle_result")]) == 1
        assert not any(e["kind"] == "action" for e in saved["events"])
        logs = (tmp_path / "logs/model-requests.jsonl").read_text().splitlines()
        lookup, invalid = [row for row in map(json.loads, logs) if row["event"] == "tool_result"]
        for row in (lookup, invalid):
            assert row["event"] == "tool_result" and row["purpose"] == "battle_aftermath"
            assert row["request_id"] == "aftermath-request"
            assert row["encounter_id"] == saved["combat"]["encounter_id"]
            assert row["tool_round"] == 1
        assert lookup["tool_call_id"] == "lookup"
        assert lookup["detail"]["items"][0]["id"] == "shortbow"
        assert invalid["tool_call_id"] == "invalid"
        assert invalid["detail"]["error"]


def test_main_restores_hex_save_without_inheriting_laboratory_identity(
    tmp_path, monkeypatch
):
    app = create_app(tmp_path, battle_lab=False)
    monkeypatch.setattr(app.state.engine.battles, "kick", lambda rid: None)
    with TestClient(app) as client:
        rid = ready(app, client)
        with app.state.store.edit(rid) as live:
            dnd.execute(live, tactical.example(live))
            live["battle_lab"] = True
        bundle = client.get("/api/rooms/" + rid + "/export").json()
        response = client.post(
            "/api/restore", json=dict(bundle=bundle, name="地图副本", dm_profile="fake")
        )
        assert response.status_code == 200
        restored = response.json()
        assert not restored.get("battle_lab") and restored["combat"]["map"]
        assert (
            client.get("/api/rooms/" + restored["id"] + "/battle/view").status_code
            == 200
        )


def test_scene_branch_rebuilds_model_context_from_the_checkpoint(tmp_path, monkeypatch):
    app = create_app(tmp_path, battle_lab=False)
    drafts = []

    async def fake(profile, messages, tools=None):
        names = [tool["function"]["name"] for tool in tools or []]
        if "create_battle" in names:
            drafts.append(json.dumps(messages, ensure_ascii=False))
            return dict(content="请决定走哪条路。")
        if "settle_scene" in names:
            return settlement_call(elapsed_seconds=120)
        if "写本幕最终公开叙述" in messages[-1]["content"]:
            return dict(content="路牌指向两条路，队伍停下来商量。")
        return dict(content="我看看路牌。")

    def chat_row(seq, text):
        return dict(seq=seq, kind="human", name="主持", text=text, at="2026-12-01T12:00:00Z")

    monkeypatch.setattr(models, "complete", fake)
    with TestClient(app) as host:
        rid = ready(app, host)
        path = f"/api/rooms/{rid}"
        store = app.state.store
        with store.edit(rid) as live:
            cid = live["characters"][1]["id"]
            event = emit(live, "world_fact", "回档前的线索", audience="gm")
            emit(live, "world_fact", "回档前的私发线索", audience=f"character:{cid}")
            memory = dict(key="old-clue", kind="clue", status="confirmed", text="回档前的长期记忆",
                          source_seqs=[event["seq"]], updated_round=1)
            live["story_memory"] = {memory["key"]: memory}
            live["companion_chat"] = dict(
                messages=[chat_row(1, "回档前的桌外讨论")], guests={}, requests={}, job=None,
            )
        assert host.post(path + "/turn").is_success
        past = wait_room(app, rid, lambda room: not room["busy"])
        assert past["round"] == 3 and not past["error"]
        seq = past["events"][-1]["seq"]
        checkpoints = host.get(path + "/checkpoints").json()["checkpoints"]
        assert [row["scene_round"] for row in checkpoints] == [2, 1]
        assert checkpoints[0]["event_seq"] == seq

        player = TestClient(app)
        assert player.post("/api/auth/register", json=dict(username="player", password="test-password")).is_success
        invite = host.post(path + f"/invites/{cid}", json={}).json()["code"]
        assert player.post("/api/join", json=dict(code=invite)).is_success

        with store.edit(rid) as live:
            live["characters"][0]["hp"] -= 3
            live["characters"][1]["handoff"] = "原分支后续的托管交代"
            live["elapsed_hours"] += 1
            live["story_location"] = dict(location="原分支后续的地点")
            live["gm_notes"] = "原分支后续的主持备忘"
            live["recaps"][live["host"]] = dict(text="原分支后续的摘要")
            live["companion_chat"]["messages"].append(chat_row(2, "原分支后续的桌外讨论"))
            secret = emit(live, "world_fact", "原分支后续的私发线索", audience=f"character:{cid}")
            live["story_memory"]["future-clue"] = dict(
                memory, key="future-clue", text="原分支后续的长期记忆", source_seqs=[secret["seq"]], updated_round=3,
            )
            emit(live, "narration", "原分支后续的叙事", "DM", round=3)
            live["round"] = 4
            live["dm_checkpoint"] = dict(round=4, messages=[dict(role="user", content="原分支后续的模型请求")])

        request = dict(request_id="fork-scene-001")
        endpoint = path + f"/checkpoints/{seq}/branch"
        assert player.get(path + "/checkpoints").status_code == 403
        assert player.post(endpoint, json=request).status_code == 403
        assert host.post(path + "/checkpoints/9999/branch", json=request).status_code == 404
        after = store.get("rooms", rid)
        result = host.post(endpoint, json=request)
        assert result.is_success
        branch_id = result.json()["room_id"]
        assert host.post(endpoint, json=request).json()["room_id"] == branch_id
        branch_path = f"/api/rooms/{branch_id}"
        branch = store.get("rooms", branch_id)
        assert branch["round"] == 3
        assert branch["events"] == past["events"]
        assert branch["story_memory"] == past["story_memory"]
        assert branch["elapsed_hours"] == past["elapsed_hours"]
        assert branch["characters"][0]["hp"] == past["characters"][0]["hp"]
        assert branch["companion_chat"]["messages"] == past["companion_chat"]["messages"]
        assert branch["recaps"] == {} and "dm_checkpoint" not in branch
        assert store.get("rooms", rid) == after
        player_view = player.get(branch_path).json()
        assert any(c["id"] == cid and c["can_control"] for c in player_view["characters"])
        assert any(e["text"] == "回档前的私发线索" for e in player_view["events"])
        assert "原分支后续" not in json.dumps(player_view, ensure_ascii=False)

        assert host.post(branch_path + "/turn").is_success
        continued = wait_room(app, branch_id, lambda room: not room["busy"])
        assert continued["round"] == 4 and not continued["error"]
        assert "回档前的线索" in drafts[-1]
        assert "回档前的长期记忆" in drafts[-1]
        assert "回档前的桌外讨论" in drafts[-1]
        assert "原分支后续" not in drafts[-1]
        assert len(host.get(branch_path + "/checkpoints").json()["checkpoints"]) == 3

        assert host.delete(path).is_success
        assert store.checkpoints(rid) == []
        nested = host.post(branch_path + f"/checkpoints/{seq}/branch", json=dict(request_id="fork-scene-002"))
        assert nested.is_success
        assert store.get("rooms", nested.json()["room_id"])["events"] == past["events"]


def test_scene_checkpoints_skip_active_conflict_and_reject_changed_past(tmp_path):
    app = create_app(tmp_path, battle_lab=False)
    with TestClient(app) as host:
        rid = ready(app, host)
        path = f"/api/rooms/{rid}"
        with app.state.store.edit(rid) as room:
            room["combat_v2"] = dict(active=True)
            emit(room, "narration", "战斗中交代形势。", "DM", round=2)
            room["round"] = 3
        checkpoints = host.get(path + "/checkpoints").json()["checkpoints"]
        assert len(checkpoints) == 1 and checkpoints[0]["scene_round"] == 1
        seq = checkpoints[0]["event_seq"]
        with app.state.store.edit(rid) as room:
            room["events"][0]["text"] = "被外部改写的旧事件"
        assert host.post(path + f"/checkpoints/{seq}/branch", json=dict(request_id="fork-scene-003")).status_code == 409
