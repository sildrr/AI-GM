import asyncio
import json

import httpx
import pytest

from app import models
from test_models import PROFILE, Stream, install


PROFILE = PROFILE | {"protocol": "gemini", "base_url": "https://example.com/v1beta", "model": "gemini-test"}
SETTLE = {"function": {"name": "settle_scene", "parameters": {"type": "object"}}}


def chunk(parts, finish=None):
    return {"candidates": [{"content": {"parts": parts}, "finishReason": finish}]}


def stream(*chunks):
    return httpx.Response(
        200, headers={"content-type": "text/event-stream"},
        stream=Stream([f"data: {json.dumps(data)}\n\n".encode() for data in chunks]),
    )


def test_native_gemini_stream_and_followup_preserve_thought_signature(monkeypatch):
    thought = {"text": "内部内容", "thought": True}
    call = {
        "functionCall": {"id": "google-call", "name": "settle_scene", "args": {}},
        "thoughtSignature": "opaque",
    }
    messages = [{"role": "system", "content": "系统"}, {"role": "user", "content": "完成结算"}]

    def handle(request):
        assert request.headers["x-goog-api-key"] == "secret-key"
        assert "authorization" not in request.headers
        body = json.loads(request.content)
        instructions = body["systemInstruction"]["parts"]
        assert instructions[0] == {"text": "系统"}
        assert "messages" not in body and "max_tokens" not in body
        if request.url.params:
            assert request.url.path == "/v1beta/models/gemini-test:streamGenerateContent"
            assert request.url.params["alt"] == "sse"
            assert body["tools"][0]["functionDeclarations"][0]["parametersJsonSchema"] == {"type": "object"}
            assert "settle_scene" in instructions[-1]["text"]
            assert "toolConfig" not in body
            return stream(chunk([thought]), chunk([call]), chunk([{"text": ""}], "STOP"))
        assert request.url.path == "/v1beta/models/gemini-test:generateContent"
        assert body["contents"][-2:] == [
            {"role": "model", "parts": [thought, call]},
            {"role": "user", "parts": [{"functionResponse": {
                "id": "google-call", "name": "settle_scene", "response": {"ok": True},
            }}]},
        ]
        return httpx.Response(200, json=chunk([{"text": "已完成"}], "STOP"))

    install(monkeypatch, handle)

    async def complete():
        first = await models.complete(PROFILE, messages, [SETTLE])
        assert first["content"] == ""
        tool = first["tool_calls"][0]
        assert tool["function"] == {"name": "settle_scene", "arguments": "{}"}
        followup = messages + [
            models.assistant_message(first),
            {"role": "tool", "tool_call_id": tool["id"], "content": '{"ok":true}'},
        ]
        final = await models.complete(PROFILE | {"stream": False}, followup)
        assert final["content"] == "已完成"

    asyncio.run(complete())


@pytest.mark.parametrize("finish", [None, "MAX_TOKENS"])
def test_native_gemini_does_not_return_tools_from_an_incomplete_stream(monkeypatch, finish):
    install(monkeypatch, lambda request: stream(chunk([
        {"functionCall": {"name": "settle_scene", "args": {}}},
    ], finish)))
    with pytest.raises(models.ModelError):
        asyncio.run(models.complete(PROFILE, [{"role": "user", "content": "结算"}], [SETTLE]))


@pytest.mark.parametrize("model, budget", [("gemini-4-hydrogen", 8192), ("gemini-test", 1800)])
def test_hydrogen_reserves_room_for_thinking(monkeypatch, model, budget):
    def handle(request):
        assert json.loads(request.content)["generationConfig"]["maxOutputTokens"] == budget
        return stream(chunk([{"text": "已完成"}], "STOP"))

    install(monkeypatch, handle)
    asyncio.run(models.complete(PROFILE | {"model": model}, [{"role": "user", "content": "行动"}]))
