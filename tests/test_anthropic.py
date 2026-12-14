"""Native Claude text/tool round trips, checkpoints and error classification."""

import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app import anthropic_protocol as adapter, models
from app.diagnostics import model_scope
from app.main import create_app

CLIENT = httpx.AsyncClient

PROFILE = dict(
    id="claude",
    model="claude-opus-5-5",
    base_url="https://example.com/v1",
    api_key="secret-key",
    protocol="anthropic",
)


def install(monkeypatch, handler):
    actual = CLIENT
    monkeypatch.setattr(
        models.httpx,
        "AsyncClient",
        lambda **kw: actual(transport=httpx.MockTransport(handler), **kw),
    )


@pytest.mark.parametrize("tool_name", ["battle_act", "settle_scene", "adjudicate_story_power"])
def test_sonnet_55_allows_tool_selection(monkeypatch, tool_name):
    def respond(request):
        body = json.loads(request.content)
        assert body["tool_choice"] == {"type": "auto", "disable_parallel_tool_use": True}
        assert body["tools"][0]["name"] == tool_name
        return httpx.Response(200, json=dict(
            stop_reason="tool_use",
            content=[dict(type="tool_use", id="call-1", name=tool_name, input={})],
        ))

    install(monkeypatch, respond)
    tool = dict(type="function", function=dict(
        name=tool_name, description="test", parameters={"type": "object"},
    ))
    profile = PROFILE | dict(model="claude-sonnet-5-5", stream=False)
    message = asyncio.run(models.complete(profile, [{"role": "user", "content": "Use the tool"}], [tool]))
    assert message["tool_calls"][0]["function"]["name"] == tool_name


def test_native_json_and_tool_results_translate_to_messages(monkeypatch):
    seen = []

    def respond(request):
        body = json.loads(request.content)
        seen.append(body)
        assert request.url.path == "/v1/messages"
        assert request.headers["x-api-key"] == "secret-key"
        assert request.headers["anthropic-version"] == "2023-06-01"
        assert "authorization" not in request.headers
        if len(seen) == 1:
            assert body["system"] == "private system"
            assert (
                body["tools"][0]["input_schema"]
                == models.TOOLS[0]["function"]["parameters"]
            )
            return httpx.Response(
                200,
                json=dict(
                    type="message",
                    stop_reason="tool_use",
                    content=[
                        dict(
                            type="tool_use",
                            id="call-1",
                            name="roll_dice",
                            input=dict(notation="d20"),
                        )
                    ],
                ),
            )
        assert body["messages"][-1] == dict(
            role="user",
            content=[
                dict(type="tool_result", tool_use_id="call-1", content='{"total":12}'),
                dict(type="text", text="continue"),
            ],
        )
        assert body["messages"][-2]["content"][0]["type"] == "tool_use"
        return httpx.Response(
            200,
            json=dict(
                type="message",
                stop_reason="end_turn",
                content=[dict(type="text", text="OK")],
            ),
        )

    install(monkeypatch, respond)
    messages = [
        dict(role="system", content="private system"),
        dict(role="user", content="roll"),
    ]
    first = asyncio.run(
        models.complete(PROFILE | dict(stream=False), messages, models.TOOLS[:1])
    )
    messages += [
        models.assistant_message(first),
        dict(role="tool", tool_call_id="call-1", content='{"total":12}'),
        dict(role="user", content="continue"),
    ]
    assert (
        asyncio.run(models.complete(PROFILE, messages, models.TOOLS[:1]))["content"]
        == "OK"
    )


class EventStream(httpx.AsyncByteStream):
    def __init__(self, events):
        self.events = events
        self.closed = False

    async def __aiter__(self):
        for event in self.events:
            wire = (
                "event: "
                + event["type"]
                + "\ndata: "
                + json.dumps(event, ensure_ascii=False)
                + "\n\n"
            ).encode()
            for i in range(0, len(wire), 5):
                yield wire[i : i + 5]
        if self.events[-1]["type"] == "message_stop":
            raise AssertionError("must not wait for connection close")

    async def aclose(self):
        self.closed = True


def native_events():
    return [
        dict(type="message_start", message=dict(content=[])),
        dict(
            type="content_block_start",
            index=0,
            content_block=dict(type="thinking", thinking="", signature=""),
        ),
        dict(
            type="content_block_delta",
            index=0,
            delta=dict(type="thinking_delta", thinking="private thought"),
        ),
        dict(
            type="content_block_delta",
            index=0,
            delta=dict(type="signature_delta", signature="signed"),
        ),
        dict(type="content_block_stop", index=0),
        dict(
            type="content_block_start",
            index=1,
            content_block=dict(type="text", text=""),
        ),
        dict(
            type="content_block_delta",
            index=1,
            delta=dict(type="text_delta", text="你好"),
        ),
        dict(type="content_block_stop", index=1),
        dict(
            type="content_block_start",
            index=2,
            content_block=dict(
                type="tool_use", id="call-2", name="roll_dice", input={}
            ),
        ),
        dict(
            type="content_block_delta",
            index=2,
            delta=dict(type="input_json_delta", partial_json='{"notation":'),
        ),
        dict(
            type="content_block_delta",
            index=2,
            delta=dict(type="input_json_delta", partial_json='"d20"}'),
        ),
        dict(type="content_block_stop", index=2),
        dict(type="message_delta", delta=dict(stop_reason="tool_use")),
        dict(type="message_stop"),
    ]


def test_native_stream_logs_text_and_tools_without_signed_thinking_blocks(
    monkeypatch, tmp_path
):
    stream = EventStream(native_events())
    install(
        monkeypatch,
        lambda request: httpx.Response(
            200, headers={"content-type": "text/event-stream"}, stream=stream
        ),
    )
    with model_scope(tmp_path, "room", "dm"):
        response = asyncio.run(
            models.complete(
                PROFILE, [dict(role="user", content="private prompt")], models.TOOLS
            )
        )
    assert stream.closed and response["content"] == "你好"
    assert json.loads(response["tool_calls"][0]["function"]["arguments"]) == dict(
        notation="d20"
    )
    history = [
        dict(role="user", content="roll"),
        models.assistant_message(response),
        dict(role="tool", tool_call_id="call-2", content="12"),
    ]
    body = adapter.request_body(PROFILE, history, models.TOOLS, True)
    assert body["messages"][1]["content"][0] == dict(
        type="thinking", thinking="private thought", signature="signed"
    )
    text = (tmp_path / "logs/model-requests.jsonl").read_text()
    assert all(
        secret not in text
        for secret in [
            "private thought",
            "private prompt",
            "secret-key",
            "signed",
        ]
    )
    end = json.loads(text.splitlines()[-1])
    assert end["protocol"] == "anthropic"
    assert end["detail"] == dict(
        content="你好",
        tool_calls=[dict(id="call-2", name="roll_dice", arguments=dict(notation="d20"))],
    )


@pytest.mark.parametrize(
    "events",
    [
        native_events()[:11],
        native_events()[:-1],
        [dict(type="error", error=dict(type="overloaded_error", message="secret-key"))],
    ],
)
def test_native_broken_or_error_stream_never_returns_partial_output(
    monkeypatch, events
):
    install(
        monkeypatch,
        lambda request: httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            stream=EventStream(events),
        ),
    )
    with pytest.raises(models.ModelError) as exc:
        asyncio.run(models.complete(PROFILE, [dict(role="user", content="hello")]))
    assert "secret-key" not in str(exc.value)


def test_protocol_and_upstream_failures_are_distinct_and_private(monkeypatch):
    install(
        monkeypatch,
        lambda request: httpx.Response(
            400,
            json={"error": {"code": "protocol_not_supported", "message": "secret-key"}},
        ),
    )
    with pytest.raises(models.ModelError, match="接口协议") as exc:
        asyncio.run(models.complete(PROFILE, [dict(role="user", content="hi")]))
    assert "secret-key" not in str(exc.value)
    install(
        monkeypatch,
        lambda request: httpx.Response(503, json={"error": {"message": "secret-key"}}),
    )
    with pytest.raises(models.ModelError, match="上游服务暂时不可用") as exc:
        asyncio.run(models.complete(PROFILE, [dict(role="user", content="hi")]))
    assert "secret-key" not in str(exc.value)


@pytest.mark.parametrize("status", [200, 401])
def test_claude_provider_authentication_error_keeps_redacted_detail(tmp_path, monkeypatch, status):
    error = dict(type="authentication_error", message="provider rejected secret-key")
    body = dict(type="error", error=error)
    install(monkeypatch, lambda request: httpx.Response(
        200, headers={"content-type": "text/event-stream"}, stream=EventStream([body]),
    ) if status == 200 else httpx.Response(status, json=body))
    with model_scope(tmp_path, "test-room", "pc_action"):
        with pytest.raises(models.ModelError, match="拒绝认证.*诊断编号") as exc:
            asyncio.run(models.complete(PROFILE, [dict(role="user", content="hello")]))
    raw = (tmp_path / "logs/model-requests.jsonl").read_text()
    assert "secret-key" not in raw and "secret-key" not in str(exc.value)
    row = json.loads(raw.splitlines()[-1])
    assert row["http_status"] == status and row["request_id"] in str(exc.value)
    assert row["detail"]["provider_error"] == {
        "event": "error" if status == 200 else "http_error",
        "type": "authentication_error", "message": "provider rejected [已脱敏]",
    }


def test_protocol_persists_and_legacy_profiles_default_to_openai(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as client:
        client.post(
            "/api/auth/register", json=dict(username="host", password="test-password")
        )
        form = dict(
            name="Claude",
            model=PROFILE["model"],
            base_url=PROFILE["base_url"],
            protocol="anthropic",
        )
        saved = client.post("/api/profiles", json=form).json()
        assert saved["protocol"] == "anthropic"
        assert app.state.store.get("profiles", saved["id"])["protocol"] == "anthropic"
        assert (
            client.post(
                "/api/profiles", json=form | dict(protocol="unknown")
            ).status_code
            == 422
        )
        form.pop("protocol")
        assert client.post("/api/profiles", json=form).json()["protocol"] == "openai"
