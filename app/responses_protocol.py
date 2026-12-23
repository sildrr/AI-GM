"""OpenAI Responses transport for the app's chat and tool history."""

import json
import time
from dataclasses import dataclass
from hashlib import sha256
from itertools import takewhile

from .anthropic_protocol import _events


@dataclass(frozen=True)
class ResponsesCache:
    key: str
    tools: list
    scope: str = "dm"


# Existing callers pass the main DM tool catalog positionally.
DmCache = ResponsesCache


def capture_failure(event, stats):
    response = event.get("response")
    data = response if isinstance(response, dict) else event
    error = data.get("error")
    if isinstance(error, str):
        error = {"message": error}
    elif not isinstance(error, dict):
        error = data
    stats["finish_reason"] = "failed"
    stats["provider_error"] = {
        "event": event.get("type", "response.failed"),
        **{key: error[key][:600] for key in ("code", "message", "param")
           if isinstance(error.get(key), str)},
    }


def request_body(profile, messages, tools, streaming, limit, dm_cache=None):
    items = []
    for message in messages:
        role = message["role"]
        if role == "tool":
            items.append(
                dict(
                    type="function_call_output",
                    call_id=message["tool_call_id"],
                    output=message.get("content") or "",
                )
            )
            continue
        if role == "assistant":
            items.extend(message.get("_responses_reasoning", []))
        if content := message.get("content"):
            parts = [dict(type="output_text" if role == "assistant" else "input_text", text=content)]
            if data := message.get("_image_data"):
                parts.append(dict(type="input_image", image_url="data:image/jpeg;base64," + data, detail="high"))
            items.append(
                dict(
                    role=role,
                    content=parts,
                )
            )
        for call in message.get("tool_calls") or []:
            items.append(
                dict(type="function_call", call_id=call["id"], **call["function"])
            )
    body = dict(
        model=profile["model"],
        input=items,
        max_output_tokens=limit,
        stream=streaming,
        store=False,
        include=["reasoning.encrypted_content"],
    )
    if dm_cache:
        body["prompt_cache_key"] = dm_cache.key
    if dm_cache and dm_cache.tools and profile.get("tools", True):
        names = [tool["function"]["name"] for tool in tools or []]
        if names == ["settle_scene"]:
            body["tool_choice"] = dict(type="function", name="settle_scene")
            body["parallel_tool_calls"] = False
        elif names:
            body["tool_choice"] = dict(
                type="allowed_tools",
                mode="auto",
                tools=[dict(type="function", name=name) for name in names],
            )
        else:
            body["tool_choice"] = "none"
        tools = dm_cache.tools
    if tools and profile.get("tools", True):
        body["tools"] = [
            dict(type="function", strict=False, **tool["function"]) for tool in tools
        ]
    return body


def cache_diagnostics(body, messages, scope="dm"):
    def json_bytes(value):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()

    def fingerprint(value):
        return sha256(json_bytes(value)).hexdigest()[:16]

    digest = sha256()
    prefixes = []
    for item in body["input"]:
        digest.update(json_bytes(item) + b"\n")
        prefixes.append(digest.hexdigest()[:16])
    # Only leading text messages are marked. Each produces one input item.
    stable_items = sum(1 for _ in takewhile(lambda msg: msg.get("_cache_prefix"), messages))
    # Keep existing DM log fields for historical comparisons, without counting
    # companion calls as part of the main DM series.
    prefix = "dm_" if scope == "dm" else ""
    key_hash = fingerprint(body["prompt_cache_key"])
    result = dict(
        cache_strategy="responses_prefix",
        cache_scope=scope,
        cache_key_hash=key_hash,
        cache_stable_items=stable_items,
        **({"cache_prefix_hash": prefixes[stable_items - 1]} if stable_items else {}),
    )
    if scope == "dm":
        result["dm_cache_key_hash"] = key_hash
        result["dm_stable_prefix_items"] = stable_items
    result[prefix + "tools_hash"] = fingerprint(body.get("tools", []))
    result[prefix + "tool_choice_hash"] = fingerprint([body.get("tool_choice"), body.get("parallel_tool_calls")])
    result[prefix + "input_prefix_hashes"] = prefixes
    return result


def response_message(data, stats):
    from .models import ModelError, check_finish_reason

    usage = data.get("usage") or {}
    details = usage.get("input_tokens_details") or {}
    for key, fields in (
        ("input_tokens", usage),
        ("cached_tokens", details),
        ("cache_write_tokens", details),
    ):
        if type(value := fields.get(key)) is int and value >= 0:
            stats[key] = value
    if data.get("status") == "incomplete":
        reason = (data.get("incomplete_details") or {}).get("reason")
        stats["finish_reason"] = reason
        check_finish_reason(reason)
        raise ModelError("Responses 返回了未完成的输出，可以重试。")
    if data.get("status") != "completed":
        if data.get("status") == "failed" or data.get("error"):
            capture_failure(data, stats)
        raise ModelError("Responses 请求未完成，可以重试。")
    stats["finish_reason"] = "completed"
    text, calls, reasoning = [], [], []
    for item in data["output"]:
        match item["type"]:
            case "message":
                text.extend(
                    part["text"]
                    for part in item["content"]
                    if part["type"] == "output_text"
                )
            case "function_call":
                args = json.loads(item["arguments"])
                if (
                    not item.get("call_id")
                    or not item.get("name")
                    or not isinstance(args, dict)
                ):
                    raise ValueError("incomplete Responses tool call")
                calls.append(
                    dict(
                        id=item["call_id"],
                        type="function",
                        function=dict(name=item["name"], arguments=item["arguments"]),
                    )
                )
            case "reasoning" if item.get("encrypted_content"):
                reasoning.append(
                    {
                        key: item[key]
                        for key in ("type", "id", "summary", "encrypted_content")
                        if key in item
                    }
                )
    if not text and not calls:
        raise ModelError("模型返回了空内容。")
    message = dict(role="assistant", content="".join(text))
    if calls:
        message["tool_calls"] = calls
    if reasoning:
        message["_responses_reasoning"] = reasoning
    return message


async def read_stream(response, stats):
    from .models import ModelError, RetryableModelError

    done = {}
    async for event in _events(response):
        stats["chunks"] += 1
        elapsed = round(time.monotonic() - stats["started"], 3)
        stats.setdefault("first_event_seconds", elapsed)
        match event.get("type"):
            case "error" | "response.failed":
                capture_failure(event, stats)
                if stats["provider_error"].get("code") in {"server_error", "rate_limit_exceeded", "overloaded"}:
                    raise RetryableModelError("Responses 上游暂时不可用，未结算本次输出。")
                raise ModelError("Responses 流式请求失败，没有结算部分输出。")
            case (
                "response.output_text.delta" | "response.function_call_arguments.delta"
            ):
                stats.setdefault("first_delta_seconds", elapsed)
            case "response.output_item.done":
                done[event["output_index"]] = event["item"]
            case "response.completed" | "response.incomplete":
                data = event["response"]
                if not data.get("output") and done:
                    data = data | {"output": [done[i] for i in sorted(done)]}
                return response_message(data, stats)
    raise RetryableModelError("模型响应在完成前断开；未完成的输出未提交，可重试。")
