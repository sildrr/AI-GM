import asyncio
import json

import httpx
import pytest

from app import models, scene_settlement
from test_anthropic import EventStream, install

PROFILE = dict(
    id="gpt",
    model="gpt-6.2-sol",
    base_url="https://example.com/v1",
    api_key="secret-key",
    protocol="responses",
)


def test_responses_native_tool_reference_and_result_round_trip(monkeypatch):
    seen = []
    call = dict(
        type="function_call",
        id="fc_1",
        call_id="call_native",
        name="settle_scene",
        arguments='{"completed_quests":[],"rewards":[],"elapsed_seconds":30}',
    )
    reason = dict(type="reasoning", id="rs_1", summary=[], encrypted_content="opaque")

    def respond(request):
        body = json.loads(request.content)
        seen.append(body)
        assert request.url.path == "/v1/responses"
        assert request.headers["authorization"] == "Bearer secret-key"
        assert body["store"] is False
        assert isinstance(body["input"], list)
        assert "messages" not in body and "max_tokens" not in body
        if len(seen) == 1:
            assert body["input"][0]["role"] == "system"
            assert body["tool_choice"] == {"type": "function", "name": "settle_scene"}
            assert body["tools"][0]["strict"] is False
            assert body["max_output_tokens"] == 4096
            events = [
                dict(type="response.output_item.done", output_index=0, item=call),
                dict(
                    type="response.completed",
                    response=dict(status="completed", output=[reason, call]),
                ),
            ]
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                stream=EventStream(events),
            )
        assert body["input"][2] == reason
        assert body["input"][3]["call_id"] == "call_native"
        assert body["input"][4] == dict(
            type="function_call_output", call_id="call_native", output="settled"
        )
        return httpx.Response(
            200,
            json=dict(
                status="completed",
                output=[
                    dict(
                        type="message",
                        content=[dict(type="output_text", text="门开了。")],
                    ),
                ],
            ),
        )

    install(monkeypatch, respond)
    messages = [
        dict(role="system", content="你是DM。"),
        dict(role="user", content="结算这一幕。"),
    ]
    first = asyncio.run(models.complete(PROFILE, messages, [scene_settlement.TOOL]))
    assert first["tool_calls"][0]["id"] == "call_native"
    messages += [
        models.assistant_message(first),
        dict(role="tool", tool_call_id="call_native", content="settled"),
    ]
    assert (
        asyncio.run(models.complete(PROFILE | {"stream": False}, messages))["content"]
        == "门开了。"
    )


def test_responses_broken_stream_does_not_return_partial_tool(monkeypatch):
    events = [
        dict(
            type="response.output_item.done",
            output_index=0,
            item=dict(
                type="function_call",
                call_id="call_native",
                name="roll_dice",
                arguments='{"notation":"d20"}',
            ),
        ),
    ]
    install(
        monkeypatch,
        lambda request: httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            stream=EventStream(events),
        ),
    )
    with pytest.raises(models.ModelError, match="完成前断开"):
        asyncio.run(models.complete(PROFILE, [dict(role="user", content="掷骰")]))


def test_responses_failure_after_http_200_logs_redacted_provider_error(tmp_path, monkeypatch):
    from app.diagnostics import model_scope

    events = [
        dict(type="response.output_text.delta", delta="未完成"),
        dict(type="response.failed", response=dict(status="failed", error=dict(
            code="server_error", message="upstream problem secret-key",
        ))),
    ]
    install(monkeypatch, lambda request: httpx.Response(
        200, headers={"content-type": "text/event-stream"}, stream=EventStream(events),
    ))
    with model_scope(tmp_path, "test-room", "dm"):
        with pytest.raises(models.ModelError, match="上游暂时不可用.*诊断编号") as exc:
            asyncio.run(models.complete(PROFILE, [dict(role="user", content="继续")]))
    raw = (tmp_path / "logs/model-requests.jsonl").read_text()
    assert "secret-key" not in raw and "未完成" not in raw
    finish = json.loads(raw.splitlines()[-1])
    assert finish["request_id"] in str(exc.value)
    assert finish["http_status"] == 200 and finish["finish_reason"] == "failed"
    assert finish["detail"]["provider_error"] == {
        "event": "response.failed", "code": "server_error", "message": "upstream problem [已脱敏]",
    }


def test_dm_reuses_catalog_and_cache_key_across_phases_with_tool_limits(
    tmp_path, monkeypatch
):
    from app.dnd2024 import RULESET
    from app.engine import Engine, story_tools
    from app.store import Store

    room = {"id": "room-cache-test", "ruleset": RULESET}
    store = Store(tmp_path / "game.sqlite3")
    store.put("rooms", room)
    engine = Engine(store)
    requests = []

    def respond(request):
        body = json.loads(request.content)
        requests.append(body)
        return httpx.Response(
            200,
            json=dict(
                status="completed",
                output=[
                    dict(
                        type="message",
                        content=[dict(type="output_text", text="完成。")],
                    )
                ],
                usage={
                    "input_tokens": 2500,
                    "input_tokens_details": {
                        "cached_tokens": 1536,
                        "cache_write_tokens": 128,
                    },
                },
            ),
        )

    install(monkeypatch, respond)
    history = [dict(role="system", content="主持", _cache_prefix=True), dict(role="user", content="继续")]
    for purpose, tools in (
        ("dm", story_tools(room)),
        ("scene_settlement", [scene_settlement.TOOL]),
        ("scene_narration", None),
        ("pc_action", None),
    ):
        asyncio.run(engine.complete(room["id"], purpose, PROFILE, history, tools))
    adjudication, settlement, narration, player = requests
    assert adjudication["tools"] == settlement["tools"] == narration["tools"]
    assert (
        adjudication["prompt_cache_key"]
        == settlement["prompt_cache_key"]
        == narration["prompt_cache_key"]
    )
    assert room["id"] not in adjudication["prompt_cache_key"]
    assert adjudication["tool_choice"]["type"] == "allowed_tools"
    assert "settle_scene" not in {
        t["name"] for t in adjudication["tool_choice"]["tools"]
    }
    assert settlement["tool_choice"] == {"type": "function", "name": "settle_scene"}
    assert narration["tool_choice"] == "none"
    assert "prompt_cache_key" not in player and "tools" not in player
    logs = [
        json.loads(line)
        for line in (tmp_path / "logs/model-requests.jsonl").read_text().splitlines()
    ]
    end = next(
        row
        for row in logs
        if row["event"] == "finish" and row["purpose"] == "scene_narration"
    )
    assert (end["input_tokens"], end["cached_tokens"], end["cache_write_tokens"]) == (
        2500,
        1536,
        128,
    )
    assert end["tools"] == 0 and end["tool_catalog_count"] == len(narration["tools"])
    dm_logs = [row for row in logs if row["event"] == "finish" and "dm_tools_hash" in row]
    assert len(dm_logs) == 3
    for field in ("dm_cache_key_hash", "dm_tools_hash", "cache_prefix_hash"):
        assert len({row[field] for row in dm_logs}) == 1
    assert len({row["dm_tool_choice_hash"] for row in dm_logs}) == 3
    assert all(row["cache_usage_reported"] and row["dm_stable_prefix_items"] == 1 for row in dm_logs)


def test_dm_history_keeps_finished_batches_stable_as_clock_and_actions_change():
    from app.dnd2024 import RULESET
    from app.engine import dm_context_messages

    room = dict(
        id="cache-test", name="测试战役", premise="公开背景", gm_notes="秘密",
        ruleset=RULESET, characters=[], round=4, elapsed_hours=8,
        events=[
            dict(seq=i, actor="DM", kind="narration", round=3, audience="public", text=f"事件 {i} 结束")
            for i in range(1, 34)
        ],
    )
    first = dm_context_messages(room, PROFILE, "主持")
    room["elapsed_hours"] = 16
    room["events"].append(dict(seq=34, actor="玩家", kind="action", round=4, audience="public", text="去旅店"))
    latest = dm_context_messages(room, PROFILE, "主持")
    assert first[:-1] == latest[:-1]
    assert len(latest) == 5
    assert "[16]" in latest[2]["content"] and "[32]" in latest[3]["content"]
    assert '"世界累计小时": 16' in latest[-1]["content"]
    assert "[33]" in latest[-1]["content"] and "去旅店" in latest[-1]["content"]
    room["events"].extend(
        dict(seq=i, actor="DM", kind="narration", round=4, audience="public", text=f"事件 {i} 结束")
        for i in range(35, 133)
    )
    room["round"] = 5
    rotated = dm_context_messages(room, PROFILE, "主持")
    assert rotated[:2] == first[:2]
    assert "[32]" not in rotated[2]["content"] and "[33]" in rotated[2]["content"]
    assert "[132]" in rotated[-1]["content"]


def test_long_term_memory_is_in_dynamic_state_and_survives_history_rotation():
    from app.dnd2024 import RULESET
    from app.engine import context, dm_context_messages
    from app.story_memory import MemoryUpdate, restore, save, validate

    events = [
        dict(seq=i, actor="DM", kind="narration", audience="public", round=3, text=f"普通事件 {i}")
        for i in range(1, 134)
    ]
    events[0].update(kind="action", text="我们决定追查两位矮人的下落")
    events[1].update(audience="character:someone", text="角色私下收到的线索")
    character = dict(id="pc", name="队友", role="战士", persona="谨慎",
                     conditions=[], hp=10, max_hp=10, ac=12, handoff="")
    room = dict(id="room", name="测试战役", premise="", gm_notes="", characters=[character],
                ruleset=RULESET, round=4, events=events)
    initial = dm_context_messages(room, PROFILE, "主持")
    goal = MemoryUpdate(key="find-brothers", kind="goal", status="active",
                        text="寻找矮人兄弟以追查甘德伦", source_seqs=[1])
    invalid = MemoryUpdate(key="secret", kind="clue", status="confirmed", text="私密线索", source_seqs=[2])
    with pytest.raises(ValueError, match="来源 #2"):
        validate(room, [goal, invalid])
    assert "story_memory" not in room
    validate(room, [goal])
    assert len(save(room, [goal])) == 1 and save(room, [goal]) == []
    updated = dm_context_messages(room, PROFILE, "主持")
    assert updated[:-1] == initial[:-1]
    assert "[1]" not in " ".join(message["content"] for message in initial)
    assert '"source_seqs": [1]' in updated[-1]["content"]
    assert goal.text not in context(room, character)

    restored = dict(room)
    memory = restored.pop("story_memory")
    restore(restored, memory)
    assert restored["story_memory"] == memory


def test_dm_cached_catalog_still_rejects_out_of_stage_tool(monkeypatch):
    from app.responses_protocol import DmCache

    tool = scene_settlement.TOOL
    install(
        monkeypatch,
        lambda request: httpx.Response(
            200,
            json=dict(
                status="completed",
                output=[
                    dict(
                        type="function_call",
                        call_id="call_forbidden",
                        name="settle_scene",
                        arguments='{"completed_quests":[],"rewards":[],"elapsed_seconds":999}',
                    )
                ],
            ),
        ),
    )
    with pytest.raises(models.ModelError, match="本阶段不可用"):
        asyncio.run(
            models.complete(
                PROFILE,
                [dict(role="user", content="仅续写")],
                dm_cache=DmCache("fake", [tool]),
            )
        )


def test_shared_responses_profile_scopes_and_tool_boundaries(tmp_path, monkeypatch):
    from app import story_powers
    from app.combat_v2.automation import TOOL
    from app.engine import Engine
    from app.store import Store

    seen = []

    def respond(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json=dict(
            status="completed", output=[dict(type="message", content=[dict(type="output_text", text="ok")])],
            usage=dict(input_tokens=3000, input_tokens_details=dict(cached_tokens=1024)),
        ))

    install(monkeypatch, respond)
    engine = Engine(Store(tmp_path / "game.sqlite3"))
    def ask(purpose, tools=None, *, rid="room-id", profile=PROFILE, **scope):
        messages = [dict(role="system", content="固定"), dict(role="user", content=str(len(seen)))]
        asyncio.run(engine.complete_once(rid, purpose, profile, messages, tools, **scope))
        return seen[-1]["prompt_cache_key"]

    pc = ask("pc_action", character_id="one")
    assert pc == ask("pc_action", character_id="one", scene_round=3)
    keys = [
        pc, ask("pc_action", character_id="two"),
        ask("pc_action", character_id="one", rid="other"),
        ask("pc_action", character_id="one", profile=PROFILE | {"id":"backup"}),
        ask("companion_chat", companion_id="gpt"),
        ask("story_power_narration"),
        ask("story_power_ruling", [story_powers.tool()]),
        ask("battle_v2", [TOOL], encounter_id="b1"),
        ask("battle_v2", [TOOL], encounter_id="b1", character_id="one"),
        ask("battle_v2", [TOOL], encounter_id="b2", character_id="one"),
    ]
    assert len(set(keys)) == len(keys)
    assert all("room-id" not in key and "secret-key" not in key and len(key) <= 64 for key in keys)
    assert all("tools" not in body for body in seen[:-4])
    for body, name in zip(seen[-4:], ["adjudicate_story_power", *["battle_act"] * 3]):
        assert [t["name"] for t in body["tools"]] == [name]
        assert body["tool_choice"] == {"type":"function", "name":name}
        assert body["parallel_tool_calls"] is False
    logs = [json.loads(line) for line in (tmp_path/"logs/model-requests.jsonl").read_text().splitlines()]
    ends = [row for row in logs if row["event"]=="finish"]
    assert ends[0]["cache_key_hash"] == ends[1]["cache_key_hash"]
    assert ends[-1]["cache_scope"]=="pc-battle" and ends[-3]["cache_scope"]=="dm-battle"
    assert all(r["cached_tokens"]==1024 and r["cache_stable_items"]==1 for r in ends)


def test_responses_private_and_public_prefixes_survive_changes():
    from app import companion_chat, story_powers
    from app.engine import pc_messages
    from app.store import emit

    actor = dict(id="one", name="塔琳", role="盗贼", persona="谨慎", handoff="", companion_id="gpt",
                 hp=20,max_hp=20,ac=13,conditions=[])
    room = dict(id="r", name="酒馆", premise="门开了", gm_notes="隐藏真相", ruleset="dnd2024",
                characters=[actor], round=2, elapsed_hours=2, events=[])
    emit(room,"world_fact","仅角色知道",audience="character:one")
    emit(room,"world_fact","别人秘密",audience="character:two")
    emit(room,"narration","羊来了",round=1)
    first = pc_messages(room,actor,PROFILE,False)[0]
    chat = companion_chat.messages_for(room,dict(discuss=False), "gpt", cache=True)
    def power(extra):
        return story_powers.power_messages(room,PROFILE,"主持","用途",{},extra_rules=extra)
    ruling = power("只核对自愿")
    actor["hp"]=12
    room["elapsed_hours"]=5
    emit(room,"action","我看看卷轴",round=2)
    second=pc_messages(room,actor,PROFILE,False)[0]
    assert first[:-1]==second[:-1] and first[-1]!=second[-1]
    assert "仅角色知道" in str(second) and "别人秘密" not in str(second)
    assert "隐藏真相" not in str(second+chat) and "仅角色知道" not in str(chat)
    assert "隐藏真相" in str(ruling)
    assert "我看看卷轴" in second[-1]["content"]
    changed=power("只核对距离")
    assert ruling[:-2]==changed[:-2] and ruling[-2]["role"]=="system"
    assert "规则角色卡" not in str(story_powers.power_messages(room,PROFILE,"主持","叙事",{},scene_only=True))
    legacy=story_powers.power_messages(room,{"protocol":"anthropic"},"主持","测试",{},extra_rules="说明")
    assert len(legacy)==2 and legacy[0]["content"]=="主持说明"


@pytest.mark.parametrize("message, expected", [
    ("请使用标准 Codex 客户端请求。secret-key", "应用 API 权限"),
    ("Please use the standard Codex client", "应用 API 权限"),
    ("Forbidden", "模型服务拒绝访问"),
])
def test_responses_403_client_policy(monkeypatch, message, expected):
    install(monkeypatch, lambda request: httpx.Response(
        403, json={"error": {"message": message, "type": "packy_api_error"}},
    ))
    with pytest.raises(models.ModelError, match=expected) as exc:
        asyncio.run(models.complete(PROFILE, [dict(role="user", content="继续")]))
    assert exc.value.failover
    assert "诊断编号" in str(exc.value) and "secret-key" not in str(exc.value)
    assert not isinstance(exc.value, models.RetryableModelError)
