"""Slow/fragmented compatible gateway responses and diagnostic privacy."""

import asyncio
import json
import stat

import httpx
import pytest
from fastapi.testclient import TestClient

from app import models
from app.diagnostics import model_scope
from app.main import create_app

PROFILE = dict(
    id="slow-model",
    base_url="https://example.com/v1",
    model="model",
    api_key="secret-key",
)


def packet(delta=None, finish=None, **extra):
    return (
        "data: "
        + json.dumps(
            dict(
                choices=[dict(index=0, delta=delta or {}, finish_reason=finish)],
                **extra
            ),
            ensure_ascii=False,
        )
        + "\r\n\r\n"
    ).encode()


@pytest.mark.parametrize("terminal", ["stop", "length", None])
def test_reasoning_only_stream_is_an_empty_reply_only_after_normal_stop(monkeypatch, terminal):
    chunks = [packet({"reasoning_content": "内部思考"})]
    if terminal:
        chunks.append(packet(finish=terminal))
    install(monkeypatch, lambda request: httpx.Response(
        200, headers={"content-type": "text/event-stream"}, stream=Stream(chunks),
    ))
    with pytest.raises(models.ModelError) as exc:
        asyncio.run(models.complete(PROFILE, [dict(role="user", content="继续")]))
    assert isinstance(exc.value, models.EmptyCompletedReply) == (terminal == "stop")


class Stream(httpx.AsyncByteStream):
    def __init__(self, chunks):
        self.chunks = chunks
        self.closed = False

    async def __aiter__(self):
        for chunk in self.chunks:
            yield chunk

    async def aclose(self):
        self.closed = True


def install(monkeypatch, handler):
    actual = httpx.AsyncClient
    monkeypatch.setattr(
        models.httpx,
        "AsyncClient",
        lambda **kw: actual(transport=httpx.MockTransport(handler), **kw),
    )


@pytest.mark.parametrize(("status", "error", "kind"), [
    (400, {"message": "unknown provider for model claude-sonnet-5.5"}, models.RetryableModelError),
    (400, {"code": "protocol_not_supported"}, models.ModelError),
    (401, {"message": "Authentication failed"}, models.ModelError),
    (429, {"message": "rate limited"}, models.RetryableModelError),
    (503, {"message": "unavailable"}, models.RetryableModelError),
])
def test_gateway_retry_classification(monkeypatch, status, error, kind):
    install(monkeypatch, lambda request: httpx.Response(status, json={"error": error}))
    with pytest.raises(kind) as result:
        asyncio.run(models.complete(PROFILE, [dict(role="user", content="OK")]))
    assert type(result.value) is kind


def test_stream_reassembles_utf8_and_indexed_tool_arguments_with_private_logs(
    monkeypatch, tmp_path
):
    seen = []
    wire = (
        b": keepalive\r\n\r\n"
        + packet({"reasoning_content": "private reasoning"})
        + packet(
            {
                "content": "秘密剧情 secret-key " + PROFILE["base_url"],
                "tool_calls": [
                    dict(
                        index=1,
                        id="call-b",
                        function=dict(name="lookup_rules", arguments='{"query":'),
                    )
                ],
            }
        )
        + packet(
            {
                "tool_calls": [
                    dict(
                        index=0,
                        id="call-a",
                        function=dict(name="roll_dice", arguments='{"notation":'),
                    )
                ]
            }
        )
        + packet(
            {
                "tool_calls": [
                    dict(index=1, function=dict(arguments='"fire"}')),
                    dict(index=0, function=dict(arguments='"d20"}')),
                ]
            }
        )
        + packet(finish="tool_calls")
        + b"data: [DONE]\r\n\r\n"
    )
    stream = Stream([wire[i : i + 7] for i in range(0, len(wire), 7)])

    def handle(request):
        seen.append(request)
        return httpx.Response(
            200,
            headers={
                "content-type": "text/event-stream",
                "x-request-id": "upstream-123",
            },
            stream=stream,
        )

    install(monkeypatch, handle)
    with model_scope(tmp_path, "test2-id", "dm"):
        result = asyncio.run(
            models.complete(
                PROFILE, [{"role": "user", "content": "private prompt"}], models.TOOLS
            )
        )
    assert stream.closed and result["content"] == "秘密剧情 secret-key " + PROFILE["base_url"]
    assert [c["id"] for c in result["tool_calls"]] == ["call-a", "call-b"]
    assert json.loads(result["tool_calls"][0]["function"]["arguments"]) == {
        "notation": "d20"
    }
    request = seen[0]
    assert json.loads(request.content)["stream"] is True
    assert request.extensions["timeout"]["read"] == 300
    assert request.extensions["timeout"]["connect"] == 15
    path = tmp_path / "logs/model-requests.jsonl"
    text = path.read_text()
    assert all(
        s not in text
        for s in [
            "secret-key",
            "private prompt",
            "private reasoning",
            "https://",
        ]
    )
    start, end = map(json.loads, text.splitlines())
    assert start["purpose"] == "dm" and start["room_id"] == "test2-id"
    assert end["request_id"] == start["request_id"] == result["_request_id"]
    assert end["outcome"] == "success" and end["provider_request_id"] == "upstream-123"
    assert end["chunks"] == 5 and end["tool_calls"] == 2
    assert end["detail"] == {
        "content": "秘密剧情 [已脱敏] [已脱敏]",
        "tool_calls": [
            dict(id="call-a", name="roll_dice", arguments={"notation": "d20"}),
            dict(id="call-b", name="lookup_rules", arguments={"query": "fire"}),
        ],
    }
    assert end["first_delta_seconds"] <= end["elapsed_seconds"]
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


@pytest.mark.parametrize("streaming", [True, False])
def test_json_gateway_compatibility_and_custom_timeout(monkeypatch, streaming):
    def handle(request):
        assert json.loads(request.content)["stream"] is streaming
        assert request.extensions["timeout"]["read"] == 600
        return httpx.Response(
            200, json={"choices": [{"message": {"role": "assistant", "content": "OK"}}]}
        )

    install(monkeypatch, handle)
    assert (
        asyncio.run(
            models.complete(PROFILE | dict(stream=streaming, timeout_seconds=600), [])
        )["content"]
        == "OK"
    )


@pytest.mark.parametrize(
    "tail",
    [
        b"",
        packet(
            {
                "tool_calls": [
                    dict(
                        index=0,
                        id="partial",
                        function=dict(name="roll_dice", arguments='{"notation":'),
                    )
                ]
            }
        ),
    ],
)
def test_incomplete_stream_never_returns_partial_output_or_tools(monkeypatch, tmp_path, tail):
    install(
        monkeypatch,
        lambda request: httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            stream=Stream([packet({"content": "partial"}) + tail]),
        ),
    )
    with model_scope(tmp_path, "room", "dm"), pytest.raises(
        models.ModelError, match="完成前断开"
    ):
        asyncio.run(models.complete(PROFILE, []))
    end = json.loads((tmp_path / "logs/model-requests.jsonl").read_text().splitlines()[-1])
    assert end["outcome"] == "error" and end["detail"]["content"] == "partial"
    if tail:
        assert end["detail"]["tool_calls"][0]["arguments"] == '{"notation":'


def test_finish_reason_at_eof_without_done_is_accepted(monkeypatch):
    install(
        monkeypatch,
        lambda request: httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            stream=Stream([packet({"content": "OK"}, finish="stop").rstrip()]),
        ),
    )
    assert asyncio.run(models.complete(PROFILE, []))["content"] == "OK"


def cache_messages(live):
    return [
        {"role": "system", "content": "战斗规则"},
        {"role": "user", "content": "固定战场地图", "_cache_prefix": True},
        {"role": "user", "content": live},
    ]


def test_deepseek_cache_usage_arrives_after_the_terminal_choice(monkeypatch, tmp_path):
    values = iter([0, 1024, None])

    def handle(request):
        data = json.loads(request.content)
        assert data["stream_options"] == {"include_usage": True}
        assert data["messages"][1] == {"role": "user", "content": "固定战场地图"}
        hit = next(values)
        stream = [
            packet({"reasoning_content": "不记录推理内容"}),
            packet({"content": "OK"}, finish="stop"),
        ]
        if hit is not None:
            usage = {"prompt_tokens": 1500, "completion_tokens": 12,
                     "prompt_cache_hit_tokens": hit, "prompt_cache_miss_tokens": 1500 - hit}
            stream.append(f"data: {json.dumps(dict(usage=usage, choices=[]))}\n\n".encode())
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=Stream(stream))

    install(monkeypatch, handle)
    with model_scope(tmp_path, "room", "battle_v2"):
        for i in range(3):
            result = asyncio.run(models.complete(
                PROFILE | {"model": "deepseek-v4-flash"},
                cache_messages(f"动态战况 {i}"), companion_cache=True,
            ))
            assert result["content"] == "OK"
    log = (tmp_path / "logs/model-requests.jsonl").read_text()
    assert "不记录推理内容" not in log
    end = [row for line in log.splitlines() if (row := json.loads(line))["event"] == "finish"]
    assert [row.get("cached_tokens") for row in end] == [0, 1024, None]
    assert [row["cache_usage_reported"] for row in end] == [True, True, False]
    assert end[1]["cache_miss_tokens"] == 476 and end[1]["reasoning_chars"] > 0
    assert len({row["cache_prefix_hash"] for row in end}) == 1


def test_claude_cache_breakpoint_excludes_the_dynamic_battle_snapshot(monkeypatch, tmp_path):
    def event(data):
        return f"data: {json.dumps(data)}\n\n".encode()

    def handle(request):
        assert json.loads(request.content)["messages"] == [
            {"role": "user", "content": [
                {"type": "text", "text": "固定战场地图", "cache_control": {"type": "ephemeral"}},
                {"type": "text", "text": "当前回合"},
            ]},
        ]
        chunks = [
            {"type": "message_start", "message": {"content": [], "usage": {
                "input_tokens": 17, "cache_read_input_tokens": 1100, "cache_creation_input_tokens": 100,
            }}},
            {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": "OK"}},
            {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 4}},
            {"type": "message_stop"},
        ]
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=Stream([event(c) for c in chunks]))

    install(monkeypatch, handle)
    with model_scope(tmp_path, "room", "battle_v2"):
        assert asyncio.run(models.complete(
            PROFILE | {"model": "claude-sonnet-5-5", "protocol": "anthropic"},
            cache_messages("当前回合"), companion_cache=True,
        ))["content"] == "OK"
    end = json.loads((tmp_path / "logs/model-requests.jsonl").read_text().splitlines()[-1])
    assert end["cache_usage_reported"] is True
    assert end["cache_breakpoint_hashes"] == [end["cache_prefix_hash"]]
    assert (end["input_tokens"], end["cached_tokens"], end["cache_write_tokens"], end["output_tokens"]) == (1217, 1100, 100, 4)


def test_claude_story_cache_retains_prefix_when_history_grows_and_static_on_rotation():
    from app.anthropic_protocol import cache_breakpoint_hashes, request_body
    from app.engine import pc_messages

    profile = PROFILE | {"model": "claude-sonnet-5-5", "protocol": "anthropic"}
    character = dict(id="pc", name="队友", role="调查员", persona="谨慎",
                     conditions=[], hp=10, max_hp=10, ac=12, handoff="")
    room = dict(name="测试战役", premise="固定背景", characters=[character])
    events = [
        dict(seq=i, actor="DM", kind="narration", text=f"事件 {i}", audience="public")
        for i in range(1, 133)
    ]

    def build(count):
        room["events"] = events[:count]
        room["elapsed_hours"] = count / 60
        messages, tools = pc_messages(room, character, profile, False)
        body = request_body(profile, messages, tools, True, cache_prefix=True)
        return cache_breakpoint_hashes(body), body["messages"][0]["content"]

    before, first = build(119)
    grown, second = build(121)
    rotated, third = build(132)
    assert len(before) == len(grown) == len(rotated) == 4
    assert before[0] == grown[0] == rotated[0]
    assert before[-2:] == grown[1:-1]
    assert before[-1] != grown[-1] and not set(grown[1:]).intersection(rotated[1:])
    assert first[-1] != second[-1] and all("cache_control" not in blocks[-1] for blocks in (first, second, third))
    assert "[121]" in second[-1]["text"]
    assert "[32]" not in third[1]["text"] and "[33]" in third[1]["text"]


def test_deadline_stops_continuous_keepalives_without_retry(monkeypatch, tmp_path):
    requests = []
    closed = []

    class Keepalive(httpx.AsyncByteStream):
        async def __aiter__(self):
            while True:
                yield b": keepalive\n\n"
                await asyncio.sleep(0.005)

        async def aclose(self):
            closed.append(True)

    def handle(request):
        requests.append(request)
        return httpx.Response(
            200, headers={"content-type": "text/event-stream"}, stream=Keepalive()
        )

    deadline = asyncio.timeout
    monkeypatch.setattr(models.asyncio, "timeout", lambda seconds: deadline(0.03))
    install(monkeypatch, handle)
    with model_scope(tmp_path, "room", "dm"), pytest.raises(
        models.ModelError, match="最长等待 300 秒"
    ) as exc:
        asyncio.run(models.complete(PROFILE, []))
    assert len(requests) == 1 and closed
    end = json.loads(
        (tmp_path / "logs/model-requests.jsonl").read_text().splitlines()[-1]
    )
    assert end["failure"] == "TimeoutError" and end["outcome"] == "error"
    assert end["request_id"] in str(exc.value)


def test_slow_first_response_read_timeout_is_logged_and_sanitized(
    monkeypatch, tmp_path
):
    def handle(request):
        raise httpx.ReadTimeout("secret-key private upstream detail", request=request)

    install(monkeypatch, handle)
    with model_scope(tmp_path, "room", "pc_action"), pytest.raises(
        models.ModelError
    ) as exc:
        asyncio.run(models.complete(PROFILE, []))
    text = (tmp_path / "logs/model-requests.jsonl").read_text()
    assert (
        "ReadTimeout" in text
        and "secret-key" not in text
        and "private upstream detail" not in text
    )
    assert "secret-key" not in str(exc.value)


def test_model_settings_validate_and_persist_stream_and_timeout(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as client:
        client.post(
            "/api/auth/register", json=dict(username="host", password="test-password")
        )
        form = dict(
            name="slow model",
            base_url=PROFILE["base_url"],
            model="model",
            api_key="secret-key",
            stream=False,
            timeout_seconds=600,
        )
        response = client.post("/api/profiles", json=form)
        assert response.status_code == 200
        saved = response.json()
        assert (
            saved["timeout_seconds"] == 600
            and saved["stream"] is False
            and "api_key" not in saved
        )
        assert app.state.store.get("profiles", saved["id"])["timeout_seconds"] == 600
        for invalid in [0, 901]:
            assert (
                client.post(
                    "/api/profiles", json=form | dict(timeout_seconds=invalid)
                ).status_code
                == 422
            )


def test_terminal_choice_finishes_without_waiting_for_gateway_disconnect(monkeypatch):
    class HeldOpen(httpx.AsyncByteStream):
        closed = False

        async def __aiter__(self):
            yield packet({"content": "OK"}, finish="stop")
            raise AssertionError("must stop reading after completed choice")

        async def aclose(self):
            self.closed = True

    stream = HeldOpen()
    install(
        monkeypatch,
        lambda request: httpx.Response(
            200, headers={"content-type": "text/event-stream"}, stream=stream
        ),
    )
    assert asyncio.run(models.complete(PROFILE, []))["content"] == "OK"
    assert stream.closed


def test_reimport_keeps_custom_transport_preferences(tmp_path):
    from app.config_import import import_opencode
    from app.store import Store

    store = Store(tmp_path / "game.sqlite3")
    config = tmp_path / "opencode.json"
    config.write_text(
        json.dumps(
            {
                "provider": {
                    "custom": {
                        "npm": "@ai-sdk/openai-compatible",
                        "options": {"baseURL": "https://example.com/v1"},
                        "models": {"model": {}},
                    }
                }
            }
        )
    )
    existing = import_opencode(store, config)[0]
    existing.update(stream=False, timeout_seconds=600, protocol="anthropic")
    store.put("profiles", existing)
    imported = import_opencode(store, config)[0]
    assert imported["stream"] is False and imported["timeout_seconds"] == 600
    assert imported["protocol"] == "anthropic"


def test_keeper_disables_parallel_tools_but_can_return_text(monkeypatch):
    from app.coc7 import TOOL

    def respond(request):
        payload = json.loads(request.content)
        assert payload["parallel_tool_calls"] is False
        assert payload.get("tool_choice") in {None, "auto"}
        return httpx.Response(200, json={"choices": [{
            "finish_reason": "stop", "message": {"role": "assistant", "content": "钟停了。"},
        }]})

    install(monkeypatch, respond)
    reply = asyncio.run(models.complete(PROFILE | {"stream": False},
        [{"role": "user", "content": "继续叙述"}], [TOOL]))
    assert reply["content"] == "钟停了。"
