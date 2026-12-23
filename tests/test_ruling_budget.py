import asyncio
import json

import httpx
import pytest

from app import models, story_powers
from app.engine import Engine
from test_models import packet


def request_ruling(monkeypatch, tmp_path, requests, reasons, *, stream=True, model="deepseek-flash", purpose="story_power_ruling"):
    def respond(request):
        requests.append(json.loads(request.content))
        finish = reasons[len(requests)-1]
        args = '{"allowed":true,"reason":"可触及"}' if finish == "tool_calls" else '{"allowed":'
        call = dict(index=0, id="call1", type="function", function=dict(name=story_powers.DECISION, arguments=args))
        msg = dict(content="", tool_calls=[call])
        if stream:
            return httpx.Response(200, headers={"content-type":"text/event-stream"},
                                  content=packet(dict(reasoning_content="...")) + packet(msg,finish))
        return httpx.Response(200, json=dict(choices=[dict(message=msg,finish_reason=finish)]))

    actual = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: actual(transport=httpx.MockTransport(respond), **kw))
    from app.store import Store
    engine = Engine(Store(tmp_path/"test.sqlite3"))
    profile = dict(id="test", model=model, protocol="openai", base_url="https://example.org/v1", stream=stream)
    messages = [dict(role="user", content="掀起兜帽")]
    tools = [story_powers.tool()] if purpose == "story_power_ruling" else None
    answer = asyncio.run(engine.complete_at_endpoint("r", purpose, profile, messages, tools))
    assert "disable_thinking" not in profile
    return answer


@pytest.mark.parametrize("stream", [True, False])
def test_truncated_call_retries_original_once(monkeypatch, tmp_path, stream):
    bodies = []
    answer = request_ruling(monkeypatch, tmp_path, bodies, ["length", "tool_calls"], stream=stream)
    assert story_powers.reply_decision(answer, True).allowed
    first, second = bodies
    assert first["max_tokens"] == 6144 and "thinking" not in first
    assert second == dict(first, max_tokens=4096, thinking={"type":"disabled"})


@pytest.mark.parametrize("model,purpose,reason,n,limit", [
    ("deepseek-flash", "story_power_ruling", "length", 2, 6144),
    ("deepseek-flash", "story_power_ruling", "model_context_window_exceeded", 1, 6144),
    ("deepseek-flash", "story_power_narration", "length", 1, 1800),
    ("deepseek-v4-flash", "story_power_ruling", "length", 1, 1800),
])
def test_retry_bounded_and_scoped(monkeypatch, tmp_path, model, purpose, reason, n, limit):
    bodies = []
    with pytest.raises(models.ModelError, match="长度上限|上下文"):
        request_ruling(monkeypatch, tmp_path, bodies, [reason]*n, purpose=purpose, model=model)
    assert len(bodies) == n and bodies[0]["max_tokens"] == limit
