"""Google Gemini generateContent transport and tool history."""

import json
import time
from urllib.parse import quote
from uuid import uuid4


def endpoint(model, streaming):
    model = quote(model.removeprefix("models/"), safe="")
    method = "streamGenerateContent?alt=sse" if streaming else "generateContent"
    return f"/models/{model}:{method}"


def request_body(profile, messages, tools, limit, required_tools):
    contents, system, calls_by_id = [], [], {}
    for message in messages:
        role, text = message["role"], message.get("content")
        if role in {"system", "developer"}:
            if text:
                system.append({"text": text})
        elif role == "tool":
            call_id = message["tool_call_id"]
            try:
                result = json.loads(text)
            except (TypeError, ValueError):
                result = text
            call = calls_by_id[call_id]
            part = {"functionResponse": {
                "name": call["name"],
                "response": result if isinstance(result, dict) else {"result": result},
                **({"id": call["id"]} if call.get("id") else {}),
            }}
            if contents and "functionResponse" in contents[-1]["parts"][-1]:
                contents[-1]["parts"].append(part)
            else:
                contents.append({"role": "user", "parts": [part]})
        elif role == "assistant":
            parts = message.get("_gemini_parts")
            calls = message.get("tool_calls") or []
            if parts:
                native_calls = (p["functionCall"] for p in parts if p.get("functionCall") and not p.get("thought"))
                calls_by_id.update((call["id"], native) for call, native in zip(calls, native_calls, strict=True))
            else:
                parts = [{"text": text}] if text else []
                for call in calls:
                    function = call["function"]
                    native = {"name": function["name"], "args": json.loads(function["arguments"])}
                    calls_by_id[call["id"]] = native
                    parts.append({"functionCall": native})
            if parts:
                contents.append({"role": "model", "parts": parts})
        elif data := message.get("_image_data"):
            parts = [{"text": text}, {"inlineData": {"mimeType": "image/jpeg", "data": data}}]
            if contents and contents[-1]["role"] == "user":
                contents[-1]["parts"].extend(parts)
            else:
                contents.append({"role": "user", "parts": parts})
        elif text:
            contents.append({"role": "user", "parts": [{"text": text}]})

    body = {"contents": contents, "generationConfig": {"maxOutputTokens": limit}}
    if tools and profile.get("tools", True):
        declarations = []
        for tool in tools:
            function = tool["function"]
            declaration = {key: function[key] for key in ("name", "description") if key in function}
            if schema := function.get("parameters"):
                declaration["parametersJsonSchema"] = schema
            declarations.append(declaration)
        body["tools"] = [{"functionDeclarations": declarations}]
        if len(declarations) == 1 and declarations[0]["name"] in required_tools:
            # Gemini's constrained decoder (ANY) rejects complex combat and
            # settlement schemas. Callers still validate the required tool.
            name = declarations[0]["name"]
            system.append({"text": f"本次必须调用 {name} 恰好一次，提交完整参数。"})
    if system:
        body["systemInstruction"] = {"parts": system}
    return body


def _accumulate(data, parts, stats):
    from .models import ModelError

    if data.get("error") or (data.get("promptFeedback") or {}).get("blockReason"):
        raise ModelError("Gemini 拒绝生成或返回错误。")
    usage = data.get("usageMetadata") or {}
    for key, label in (
        ("promptTokenCount", "input_tokens"), ("candidatesTokenCount", "output_tokens"),
        ("cachedContentTokenCount", "cached_input_tokens"), ("thoughtsTokenCount", "reasoning_tokens"),
    ):
        if key in usage:
            stats[label] = usage[key]
    for candidate in data.get("candidates") or []:
        if candidate.get("index", 0) != 0:
            continue
        # The proxy can end an SSE response with an empty text part. Replaying
        # that part as input fails Gemini's required Part data validation.
        parts.extend(
            part for part in (candidate.get("content") or {}).get("parts") or []
            if part != {"text": ""}
        )
        if candidate.get("finishReason"):
            stats["finish_reason"] = candidate["finishReason"]


def _message(parts, stats):
    from .models import ModelError, RetryableModelError, check_finish_reason

    reason = stats.get("finish_reason")
    if reason == "MAX_TOKENS":
        check_finish_reason("max_tokens")
    if not reason:
        raise RetryableModelError("Gemini 响应在完成前断开，未提交本次输出。")
    if reason != "STOP":
        raise ModelError("Gemini 未正常完成输出，本次结果未提交，可重试。")
    calls, text = [], []
    for part in parts:
        if part.get("thought"):
            continue
        if "text" in part:
            text.append(part["text"])
        if call := part.get("functionCall"):
            args = call.get("args", {})
            if not call.get("name") or not isinstance(args, dict) or call.get("partialArgs") or call.get("willContinue"):
                raise ModelError("Gemini 返回了不完整的工具调用，本次结果未提交，可重试。")
            calls.append({
                "id": uuid4().hex,
                "type": "function",
                "function": {"name": call["name"], "arguments": json.dumps(args, ensure_ascii=False)},
            })
    content = "".join(text)
    if not content and not calls:
        raise ModelError("模型返回了空内容。")
    message = {"role": "assistant", "content": content, "_gemini_parts": parts}
    if calls:
        message["tool_calls"] = calls
    return message


def response_message(data, stats):
    parts = []
    _accumulate(data, parts, stats)
    return _message(parts, stats)


async def read_stream(response, stats):
    parts, pending = [], []

    def consume():
        stats["chunks"] += 1
        stats.setdefault("first_event_seconds", round(time.monotonic() - stats["started"], 3))
        _accumulate(json.loads("\n".join(pending)), parts, stats)
        pending.clear()

    async for line in response.aiter_lines():
        if line.startswith("data:"):
            pending.append(line[5:].lstrip(" "))
        elif not line and pending:
            consume()
            if stats.get("finish_reason"):
                break
    if pending:
        consume()
    return _message(parts, stats)
