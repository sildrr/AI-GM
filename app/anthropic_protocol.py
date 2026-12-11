"""Translate our internal chat/tool history to native Claude Messages."""

import copy
import json
import time
from hashlib import sha256

from .diagnostics import capture_provider_error


def request_body(profile, messages, tools, streaming, *, cache_prefix=False):
    breakpoint = {"type": "ephemeral"}
    explicit = cache_prefix and any(m.get("_cache_prefix") for m in messages)
    turns, system = [], []
    for message in messages:
        role = message["role"]
        if role == "system":
            system.append(message.get("content") or "")
            continue
        if role == "tool":
            role, blocks = "user", [
                dict(
                    type="tool_result",
                    tool_use_id=message["tool_call_id"],
                    content=message.get("content") or "",
                )
            ]
        elif role == "assistant" and message.get("_anthropic_content"):
            blocks = copy.deepcopy(message["_anthropic_content"])
        else:
            blocks = (
                [dict(type="text", text=message["content"])]
                if message.get("content")
                else []
            )
            if data := message.get("_image_data"):
                blocks.append(dict(type="image", source=dict(type="base64", media_type="image/jpeg", data=data)))
            for call in message.get("tool_calls") or []:
                function = call["function"]
                blocks.append(
                    dict(
                        type="tool_use",
                        id=call["id"],
                        name=function["name"],
                        input=json.loads(function["arguments"]),
                    )
                )
        if not blocks:
            continue
        if explicit and message.get("_cache_prefix"):
            blocks[-1]["cache_control"] = breakpoint
        if turns and turns[-1]["role"] == role:
            turns[-1]["content"].extend(blocks)
        else:
            turns.append(dict(role=role, content=blocks))
    body = dict(
        model=profile["model"], messages=turns, max_tokens=1800, stream=streaming
    )
    if system:
        prompt = "\n\n".join(system)
        body["system"] = (
            [dict(type="text", text=prompt, cache_control=breakpoint)]
            if cache_prefix and not explicit and prompt else prompt
        )
    if tools and profile.get("tools", True):
        body["tools"] = [
            dict(
                name=t["function"]["name"],
                description=t["function"]["description"],
                input_schema=t["function"]["parameters"],
            )
            for t in tools
        ]
    return body


def cache_breakpoint_hashes(body):
    """Fingerprint each native prefix without including the breakpoint markers."""
    digest = sha256()
    hashes = []

    def add(value):
        digest.update(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode() + b"\n")

    def add_block(block):
        add({key: value for key, value in block.items() if key != "cache_control"})
        if "cache_control" in block:
            hashes.append(digest.hexdigest()[:16])

    add([body["model"], body.get("tools"), body.get("tool_choice")])
    system = body.get("system", [])
    for block in system if isinstance(system, list) else [dict(type="text", text=system)]:
        add_block(block)
    for turn in body["messages"]:
        add(turn["role"])
        for block in turn["content"]:
            add_block(block)
    return hashes


def response_message(data):
    blocks = data["content"]
    message = dict(
        role="assistant", content="", _anthropic_content=copy.deepcopy(blocks)
    )
    calls = []
    for block in blocks:
        if block["type"] == "text":
            message["content"] += block["text"]
        elif block["type"] == "tool_use":
            if (
                not block.get("id")
                or not block.get("name")
                or not isinstance(block.get("input"), dict)
            ):
                raise ValueError("incomplete tool use")
            calls.append(
                dict(
                    id=block["id"],
                    type="function",
                    function=dict(
                        name=block["name"],
                        arguments=json.dumps(block["input"], ensure_ascii=False),
                    ),
                )
            )
    if calls:
        message["tool_calls"] = calls
    if not message["content"] and not calls:
        raise ValueError("empty message")
    return message


def read_usage(data, stats):
    usage = data.get("usage") or {}
    for key, name in (
        ("input_tokens", "uncached_input_tokens"),
        ("output_tokens", "output_tokens"),
        ("cache_read_input_tokens", "cached_tokens"),
        ("cache_creation_input_tokens", "cache_write_tokens"),
    ):
        if type(value := usage.get(key)) is int and value >= 0:
            stats[name] = value
    if "uncached_input_tokens" in stats:
        stats["input_tokens"] = sum(
            stats.get(key, 0) for key in ("uncached_input_tokens", "cached_tokens", "cache_write_tokens")
        )


async def event_data(response):
    pending = []
    async for line in response.aiter_lines():
        if not line:
            if pending:
                yield "\n".join(pending)
                pending.clear()
        elif line.startswith("data:"):
            pending.append(line[5:].lstrip(" "))
    if pending:
        yield "\n".join(pending)


async def _events(response):
    async for data in event_data(response):
        yield json.loads(data)


def raise_provider_error(data, stats, *, streaming=False):
    from .models import ModelError, RetryableModelError

    stats["finish_reason"] = "failed"
    capture_provider_error(stats, "error", data.get("error"))
    error_type = stats["provider_error"].get("type")
    if error_type in {"authentication_error", "permission_error"}:
        raise ModelError("Claude 服务拒绝认证或访问，本次输出未提交。")
    if error_type in {"overloaded_error", "rate_limit_error", "api_error"}:
        raise RetryableModelError("Claude 上游暂时不可用，未完成的输出未提交。")
    origin = "流式失败" if streaming else "请求失败"
    raise ModelError(f"Claude 服务返回了{origin}，本次输出未提交。")


async def read_stream(response, stats):
    from .models import check_finish_reason, ModelError, RetryableModelError

    blocks, inputs, stopped = {}, {}, False
    kind = None
    completed_blocks = set()
    async for event in _events(response):
        stats["chunks"] += 1
        stats.setdefault(
            "first_event_seconds", round(time.monotonic() - stats["started"], 3)
        )
        kind = event.get("type")
        if kind == "error":
            raise_provider_error(event, stats, streaming=True)
        if kind == "message_start":
            read_usage(event["message"], stats)
            blocks.update(
                enumerate(copy.deepcopy(event["message"].get("content") or []))
            )
        elif kind == "content_block_start":
            stats.setdefault(
                "first_delta_seconds", round(time.monotonic() - stats["started"], 3)
            )
            if event["content_block"].get("type") == "tool_use":
                stats.setdefault("first_tool_delta_seconds", round(time.monotonic() - stats["started"], 3))
            blocks[event["index"]] = copy.deepcopy(event["content_block"])
        elif kind == "content_block_delta":
            index, delta = event["index"], event["delta"]
            block = blocks[index]
            if delta["type"] == "text_delta":
                block["text"] += delta["text"]
            elif delta["type"] == "input_json_delta":
                inputs[index] = inputs.get(index, "") + delta["partial_json"]
            elif delta["type"] == "thinking_delta":
                stats["reasoning_chars"] = stats.get("reasoning_chars", 0) + len(delta["thinking"])
                block["thinking"] = block.get("thinking", "") + delta["thinking"]
            elif delta["type"] == "signature_delta":
                block["signature"] = block.get("signature", "") + delta["signature"]
        elif kind == "content_block_stop":
            completed_blocks.add(event["index"])
            # Parse only after the terminal reason is known: a truncated JSON
            # must be reported as output exhaustion, never a connection failure.
            pass
        elif kind == "message_delta":
            read_usage(event, stats)
            stats["finish_reason"] = event.get("delta", {}).get("stop_reason")
        elif kind == "message_stop":
            stopped = True
            break
    check_finish_reason(stats.get("finish_reason"))
    if not stopped:
        capture_provider_error(stats, "stream_incomplete", None)
        if isinstance(kind, str):
            stats["provider_error"]["last_stream_event"] = kind[:80]
        raise RetryableModelError("Claude 响应流在完成前断开，本次输出未提交，可以重试。")
    if not set(inputs).issubset(completed_blocks):
        raise ValueError("incomplete Claude stream")
    for index, raw in inputs.items():
        blocks[index]["input"] = json.loads(raw)
    return response_message(dict(content=[blocks[i] for i in sorted(blocks)]))
