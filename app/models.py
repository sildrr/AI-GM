import asyncio
import json
import re
import time
import uuid
from hashlib import sha256
import httpx
from .diagnostics import capture_provider_error, record
from . import anthropic_protocol, gemini_protocol, responses_protocol
from .creature_types import CREATURE_TYPES

DEFAULT_TIMEOUT = 300
REQUIRED_TOOLS = {"battle_act", "adjudicate_story_power", "settle_scene"}
USAGE_TAIL_TIMEOUT = 1.5


class ModelError(Exception):
    def __init__(self, message, *, failover=False, http_status=None):
        self.http_status = http_status
        super().__init__(message)
        self.failover = failover


class RetryableModelError(ModelError):
    """Connectivity or upstream availability failure before output was accepted."""


class EmptyCompletedReply(ModelError):
    """A normally ended reply with no public message or tool calls."""


class OutputTruncated(ModelError):
    """The provider stopped generation before completing the answer."""


def check_finish_reason(reason):
    if reason == "model_context_window_exceeded":
        raise ModelError("模型上下文超出容量，本次未完成输出未执行。")
    if reason in ("length", "max_tokens"):
        raise OutputTruncated("模型输出达到长度上限，结构化指令可能被截断；本次未完成输出未执行。")


def _message(data):
    choice = data["choices"][0]
    message = choice["message"]
    if (
        not isinstance(message, dict)
        or not message.get("content")
        and not message.get("tool_calls")
    ):
        if isinstance(message, dict) and choice.get("finish_reason") == "stop" and not message.get("refusal"):
            raise EmptyCompletedReply("模型返回了空内容。")
        raise ModelError("模型返回了空内容。")
    return message


def _response_detail(message):
    if not isinstance(message, dict):
        return None
    content = message.get("content")
    detail = {"content": content if isinstance(content, str) else None, "tool_calls": []}
    calls = message.get("tool_calls")
    if isinstance(calls, list):
        for call in calls:
            if not isinstance(call, dict):
                continue
            function = call.get("function")
            if not isinstance(function, dict):
                function = {}
            arguments = function.get("arguments")
            if isinstance(arguments, str):
                try:
                    arguments = json.loads(arguments)
                except (ValueError, RecursionError):
                    pass
            detail["tool_calls"].append(
                dict(id=call.get("id"), name=function.get("name"), arguments=arguments)
            )
    return detail


def companion_cache_protocol(profile):
    model = profile.get("model", "").casefold().rsplit("/", 1)[-1]
    protocol = profile.get("protocol", "openai")
    if protocol == "responses":
        return "responses_prefix"
    if protocol == "anthropic" and model.startswith("claude-"):
        return "anthropic_breakpoint"
    if protocol == "openai" and model.startswith("deepseek-"):
        return "deepseek_prefix"
    return None


def _chat_usage(data, stats):
    usage = data.get("usage") or {}
    for name, value in (
        ("input_tokens", usage.get("prompt_tokens")),
        ("output_tokens", usage.get("completion_tokens")),
        ("cached_tokens", usage.get("prompt_cache_hit_tokens", (usage.get("prompt_tokens_details") or {}).get("cached_tokens"))),
        ("cache_miss_tokens", usage.get("prompt_cache_miss_tokens")),
        ("reasoning_tokens", (usage.get("completion_tokens_details") or {}).get("reasoning_tokens")),
    ):
        if type(value) is int and value >= 0:
            stats[name] = value


async def _read_stream(response, stats, *, collect_usage=False):
    """Accumulate one complete SSE result; partial tools must never execute."""
    message = {"role": "assistant", "content": ""}
    stats["response"] = message
    calls = {}
    finished = done = False

    def consume(data):
        nonlocal finished, done
        if data.strip() == "[DONE]":
            finished = done = True
            return True
        chunk = json.loads(data)
        if chunk.get("error"):
            raise ModelError("模型流式响应报告错误；未完成的输出未提交，可重试。")
        stats["chunks"] += 1
        _chat_usage(chunk, stats)
        if "first_event_seconds" not in stats:
            stats["first_event_seconds"] = round(time.monotonic() - stats["started"], 3)
        for choice in chunk.get("choices", []):
            if choice.get("index", 0) != 0:
                continue
            delta = choice.get("delta") or {}
            if delta and "first_delta_seconds" not in stats:
                stats["first_delta_seconds"] = round(
                    time.monotonic() - stats["started"], 3
                )
            content = delta.get("content")
            if delta.get("refusal"):
                message["refusal"] = True
            if isinstance(reasoning := delta.get("reasoning_content"), str) and reasoning:
                stats["reasoning_chars"] = stats.get("reasoning_chars", 0) + len(reasoning)
            if content:
                if not isinstance(content, str):
                    raise ValueError("invalid content")
                message["content"] += content
            for part in delta.get("tool_calls") or []:
                stats.setdefault("first_tool_delta_seconds", round(time.monotonic() - stats["started"], 3))
                index = part["index"]
                target = calls.setdefault(
                    index,
                    {
                        "id": "",
                        "type": "function",
                        "function": {"name": "", "arguments": ""},
                    },
                )
                if part.get("id"):
                    target["id"] += part["id"]
                function = part.get("function") or {}
                target["function"]["name"] += function.get("name") or ""
                target["function"]["arguments"] += function.get("arguments") or ""
            if choice.get("finish_reason"):
                stats["finish_reason"] = choice["finish_reason"]
                finished = True
        # A terminal finish_reason completes the choice even if a gateway keeps
        # the HTTP connection open or omits [DONE]. Close it instead of waiting.
        return finished

    events = anthropic_protocol.event_data(response)
    async for data in events:
        if consume(data):
            break
    # Chat Completions emits its usage packet after the terminal choice.
    # Keep accepted output even if a compatible proxy omits that packet.
    if finished and not done and collect_usage and "cached_tokens" not in stats:
        try:
            async with asyncio.timeout(USAGE_TAIL_TIMEOUT):
                async for data in events:
                    if data.strip() == "[DONE]":
                        break
                    stats["chunks"] += 1
                    _chat_usage(json.loads(data), stats)
                    if "cached_tokens" in stats:
                        break
        except (TimeoutError, httpx.HTTPError, ValueError):
            pass
    if calls:
        message["tool_calls"] = [calls[index] for index in sorted(calls)]
    if not finished:
        raise RetryableModelError("模型响应在完成前断开，未完成的输出未提交。")
    check_finish_reason(stats.get("finish_reason"))
    for call in message.get("tool_calls", []):
        if not call["id"] or not call["function"]["name"]:
            raise ValueError("incomplete tool call")
        json.loads(call["function"]["arguments"])
    if not message["content"] and not calls:
        if stats.get("finish_reason") == "stop" and not message.get("refusal"):
            raise EmptyCompletedReply("模型返回了空内容。")
        raise ModelError("模型返回了空内容。")
    return message


def profile_vision(profile):
    if profile.get("vision") is True:
        return True
    if profile.get("vision") is False or profile.get("demo"):
        return False
    model = profile["model"].lower().split("/")[-1]
    return bool(re.match(
        r"^(gpt-(4o|4\.1|[56](?:[.\-]|$))|claude-(3|4|opus-|sonnet-|haiku-)|gemini-(2|3)|doubao-.*vision|qwen.*-vl)", model
    ))


def library_tool_message(call_id, result, *, visual_call=False):
    message = dict(role="tool", tool_call_id=call_id, content=json.dumps(result, ensure_ascii=False))
    if visual_call and (item := result.get("image")):
        message["_library_image"] = item["id"]
    return message


def library_image_messages(profile, messages):
    if not any(message.get("_library_image") for message in messages):
        return messages
    from . import knowledge

    enabled = profile_vision(profile)
    requested = dict.fromkeys(message["_library_image"] for message in reversed(messages)
                              if message.get("_library_image"))
    active = set(list(requested)[:3]) if enabled else set()
    last = {message["_library_image"]: index for index, message in enumerate(messages)
            if message.get("_library_image")}
    output, pending = [], []
    for index, message in enumerate(messages):
        if message["role"] != "tool" and pending:
            output.extend(pending)
            pending.clear()
        identifier = message.get("_library_image")
        if not identifier:
            output.append(message)
            continue
        copied = {key: value for key, value in message.items() if key != "_library_image"}
        payload = json.loads(copied["content"])
        if not enabled:
            payload["image_status"] = "当前模型未启用图像输入。可按页码查询文字。"
        elif identifier not in active or last[identifier] != index:
            payload["image_status"] = "查看本轮最新的图像附件，或再次打开此图。"
        elif data := knowledge.read_visual(identifier):
            payload["image_status"] = "已附图。"
            pending.append(dict(role="user", content=f"主持工具图片附件 {identifier} · {payload['image']['title']}",
                                _image_data=data))
        else:
            payload["image_status"] = "未能读取此图，仍可按页码查询文字。"
        copied["content"] = json.dumps(payload, ensure_ascii=False)
        output.append(copied)
    return output + pending


def chat_messages(messages):
    internal_fields = {"_anthropic_content", "_responses_reasoning", "_gemini_parts", "_cache_prefix", "_image_data",
                       "_endpoint_profile_id"}
    result = []
    for message in messages:
        row = {key: value for key, value in message.items() if key not in internal_fields}
        if data := message.get("_image_data"):
            row["content"] = [
                dict(type="text", text=message["content"]),
                dict(type="image_url", image_url=dict(url="data:image/jpeg;base64," + data)),
            ]
        result.append(row)
    return result


async def complete(profile, messages, tools=None, *, dm_cache=None, companion_cache=False, output_limit=None, short_table_reply=False):
    """Receive streaming or JSON completions within a configurable total deadline."""
    if profile.get("demo"):
        raise ModelError("演示模型只用于离线体验。")
    input_chars = len(json.dumps(messages, ensure_ascii=False))
    messages = library_image_messages(profile, messages)
    timeout = profile.get("timeout_seconds", DEFAULT_TIMEOUT)
    if type(timeout) not in (int, float) or not 30 <= timeout <= 900:
        timeout = DEFAULT_TIMEOUT
    streaming = profile.get("stream", True)
    # Encounter geometry is substantially larger than a narration/turn intent.
    tool_names = {t.get("function", {}).get("name") for t in tools or []}
    output_limit = output_limit or (
        8192
        if "create_battle" in tool_names
        else (
            4096
            if tool_names & {"grant_rewards", "open_trade", "register_item", "settle_scene"}
            else 1800
        )
    )
    # Gemini Hydrogen charges thinking and visible output against the same limit.
    if profile.get("protocol") == "gemini" and profile["model"].removeprefix("models/") == "gemini-4-hydrogen":
        output_limit = 4096 if short_table_reply else max(output_limit, 8192)
    body = {
        "model": profile["model"],
        "messages": messages,
        "max_tokens": output_limit,
        "stream": streaming,
    }
    if tools and profile.get("tools", True):
        body["tools"] = tools
    protocol = profile.get("protocol", "openai")
    cache_strategy = companion_cache_protocol(profile) if companion_cache else None
    collect_chat_usage = streaming and (
        cache_strategy == "deepseek_prefix"
        or (protocol == "openai" and profile["model"] == "deepseek-flash" and "adjudicate_story_power" in tool_names)
    )
    if protocol == "anthropic":
        body = anthropic_protocol.request_body(
            profile, messages, tools, streaming,
            cache_prefix=cache_strategy == "anthropic_breakpoint",
        )
    elif protocol == "responses":
        body = responses_protocol.request_body(
            profile, messages, tools, streaming, output_limit, dm_cache,
        )
    elif protocol == "gemini":
        body = gemini_protocol.request_body(profile, messages, tools, output_limit, REQUIRED_TOOLS)
    else:
        body["messages"] = chat_messages(messages)
        if profile.get("disable_thinking"):
            body["thinking"] = {"type": "disabled"}
        if collect_chat_usage:
            body["stream_options"] = {"include_usage": True}
    if protocol in {"openai", "anthropic"}:
        body["max_tokens"] = output_limit
    # Tactical decisions depend on the result of the preceding action; they
    # cannot be issued in parallel. Other DM tools keep their existing policy.
    declared = body.get("tools", [])
    if "coc_resolve" in tool_names and declared:
        if protocol == "anthropic":
            body["tool_choice"] = dict(type="auto", disable_parallel_tool_use=True)
        elif protocol in {"openai", "responses"}:
            body["parallel_tool_calls"] = False
    elif protocol != "gemini" and len(declared) == 1:
        name = declared[0].get("name") if protocol != "openai" else declared[0].get("function", {}).get("name")
        if name in REQUIRED_TOOLS:
            if protocol == "anthropic":
                body["tool_choice"] = (
                    dict(type="auto", disable_parallel_tool_use=True)
                    if profile["model"] == "claude-sonnet-5-5"
                    else dict(type="tool", name=name, disable_parallel_tool_use=True)
                )
            elif protocol == "responses":
                body["parallel_tool_calls"] = False
                body["tool_choice"] = dict(type="function", name=name)
            else:
                body["parallel_tool_calls"] = False
                body["tool_choice"] = dict(type="function", function=dict(name=name))
    endpoint = {"anthropic": "/messages", "responses": "/responses"}.get(protocol, "/chat/completions")
    if protocol == "gemini":
        endpoint = gemini_protocol.endpoint(profile["model"], streaming)
    headers = {"Content-Type": "application/json"}
    if profile.get("api_key"):
        if protocol == "anthropic":
            headers["x-api-key"] = profile["api_key"]
        elif protocol == "gemini":
            headers["x-goog-api-key"] = profile["api_key"]
        else:
            headers["Authorization"] = "Bearer " + profile["api_key"]
    if protocol == "anthropic":
        headers["anthropic-version"] = "2023-06-01"
    request_id = uuid.uuid4().hex
    stats = {"started": time.monotonic(), "chunks": 0}
    meta = dict(
        request_id=request_id,
        profile_id=profile.get("id"),
        stream=streaming,
        protocol=protocol,
        timeout_seconds=timeout,
        max_output_tokens=output_limit,
        **({"thinking_disabled": True} if profile.get("disable_thinking") else {}),
        messages=len(messages),
        input_chars=input_chars,
        **({"input_images": sum(bool(message.get("_image_data")) for message in messages)}
           if any(message.get("_image_data") for message in messages) else {}),
        tools=len(tool_names) if (dm_cache or protocol == "gemini") and profile.get("tools", True) else len(declared),
        **({"tool_catalog_count": len(declared), "prompt_cache_key_set": True} if dm_cache else {}),
    )
    if dm_cache and protocol == "responses":
        meta.update(responses_protocol.cache_diagnostics(body, messages, dm_cache.scope))
    elif cache_strategy == "anthropic_breakpoint":
        hashes = anthropic_protocol.cache_breakpoint_hashes(body)
        meta.update(cache_strategy=cache_strategy, cache_breakpoint_hashes=hashes)
        if hashes:
            meta["cache_prefix_hash"] = hashes[-1]
    elif cache_strategy:
        prefix_end = max((i for i, msg in enumerate(messages) if msg.get("_cache_prefix")), default=-1)
        prefix = messages[:prefix_end + 1] if prefix_end >= 0 else [m for m in messages if m["role"] == "system"]
        fingerprint = json.dumps(
            [profile["model"], declared, body.get("tool_choice"), prefix], ensure_ascii=False,
        )
        meta.update(cache_strategy=cache_strategy, cache_prefix_hash=sha256(fingerprint.encode()).hexdigest()[:16])
    record(event="start", **meta)
    outcome, failure = "error", None
    try:
        async with asyncio.timeout(timeout):
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(timeout, connect=15), follow_redirects=False
            ) as client:
                async with client.stream(
                    "POST",
                    profile["base_url"].rstrip("/") + endpoint,
                    headers=headers,
                    json=body,
                ) as response:
                    stats["http_status"] = response.status_code
                    provider_id = response.headers.get(
                        "x-request-id"
                    ) or response.headers.get("request-id")
                    if provider_id and re.fullmatch(
                        r"[a-zA-Z0-9_.:-]{1,160}", provider_id
                    ):
                        stats["provider_request_id"] = provider_id
                    if response.status_code >= 400:
                        await response.aread()
                        error = None
                        try:
                            data = response.json()
                            error = (
                                data.get("error", {}) if isinstance(data, dict) else {}
                            )
                            code = (
                                error.get("code") if isinstance(error, dict) else None
                            )
                            if isinstance(error, dict):
                                provider_ids = re.findall(
                                    r"\(request id: ([a-zA-Z0-9_.:-]{1,160})\)",
                                    str(error.get("message", "")),
                                )
                                if provider_ids:
                                    stats["provider_request_id"] = provider_ids[-1]
                        except ValueError:
                            code = None
                        if response.status_code in (401, 403):
                            capture_provider_error(stats, "http_error", error)
                            if response.status_code == 401:
                                raise ModelError("模型服务拒绝认证（HTTP 401）。", failover=True)
                            message = error.get("message") if isinstance(error, dict) else error
                            if isinstance(message, str) and re.search(
                                r"标准\s*Codex\s*客户端|standard\s+Codex\s+client", message, re.I
                            ):
                                stats["error_code"] = "client_restricted"
                                raise ModelError(
                                    "上游要求使用标准 Codex 客户端，已拒绝本次请求（HTTP 403）。"
                                    "请联系服务商确认应用 API 权限，或切换到支持应用调用的接口。",
                                    failover=True,
                                )
                            raise ModelError("模型服务拒绝访问（HTTP 403）。", failover=True)
                        if code == "protocol_not_supported":
                            stats["error_code"] = "protocol_not_supported"
                            raise ModelError(
                                "服务商不支持当前接口协议；请在模型设置中选择服务商支持的 Chat Completions、Messages、Responses 或 Gemini 原生接口。"
                            )
                        status = response.status_code
                        if status == 400 and isinstance(error, dict) and "unknown provider for model" in str(error.get("message", "")).lower():
                            raise RetryableModelError(f"上游暂无可用模型路由（HTTP 400）。诊断编号：{request_id}")
                        if status >= 500 or status in (408, 425, 429):
                            hint = "模型服务限流或额度不足" if status == 429 else "模型上游服务暂时不可用"
                            raise RetryableModelError(f"{hint}（HTTP {status}）。诊断编号：{request_id}")
                        hint = (
                            "；如接口不支持流式响应，请在模型设置中关闭流式接收"
                            if streaming and response.status_code in (400, 422)
                            else ""
                        )
                        raise ModelError(
                            f"模型接口返回 HTTP {response.status_code}；请检查模型 ID、接口路径及工具调用兼容性{hint}。",
                            http_status=status,
                        )
                    if (
                        "text/event-stream"
                        in response.headers.get("content-type", "").lower()
                    ):
                        readers = {
                            "anthropic": anthropic_protocol.read_stream,
                            "responses": responses_protocol.read_stream,
                            "gemini": gemini_protocol.read_stream,
                        }
                        if reader := readers.get(protocol):
                            message = await reader(response, stats)
                        else:
                            message = await _read_stream(response, stats, collect_usage=collect_chat_usage)
                    else:
                        # Some compatible gateways ignore stream=true and return JSON.
                        await response.aread()
                        data = response.json()
                        if protocol == "responses":
                            message = responses_protocol.response_message(data, stats)
                        elif protocol == "gemini":
                            message = gemini_protocol.response_message(data, stats)
                        elif protocol == "anthropic":
                            if data.get("type") == "error":
                                anthropic_protocol.raise_provider_error(data, stats)
                            anthropic_protocol.read_usage(data, stats)
                            stats["finish_reason"] = data.get("stop_reason")
                            check_finish_reason(stats["finish_reason"])
                            message = anthropic_protocol.response_message(data)
                        else:
                            _chat_usage(data, stats)
                            if isinstance(reasoning := data["choices"][0]["message"].get("reasoning_content"), str):
                                stats["reasoning_chars"] = len(reasoning)
                            stats["finish_reason"] = data["choices"][0].get("finish_reason")
                            stats["response"] = data["choices"][0].get("message")
                            check_finish_reason(stats["finish_reason"])
                            message = _message(data)
        check_finish_reason(stats.get("finish_reason"))
        if dm_cache:
            allowed = tool_names if profile.get("tools", True) else set()
            for call in message.get("tool_calls") or []:
                if call["function"]["name"] not in allowed:
                    raise ModelError("模型调用了本阶段不可用的工具，已保留此前结算，可以重试。")
        outcome = "success"
        stats["output_chars"] = len(message.get("content") or "")
        stats["tool_calls"] = len(message.get("tool_calls") or [])
        stats["response"] = message
        message["_request_id"] = request_id
        return message
    except ModelError as exc:
        failure = "empty_completed_reply" if isinstance(exc, EmptyCompletedReply) else "model_error"
        if isinstance(exc, OutputTruncated):
            failure = "output_truncated"
        if stats.get("provider_error"):
            raise type(exc)(f"{exc} 诊断编号：{request_id}", failover=exc.failover) from None
        raise
    except (httpx.TimeoutException, TimeoutError) as exc:
        failure = type(exc).__name__
        if isinstance(exc, httpx.ConnectTimeout):
            raise RetryableModelError(
                f"模型连接超时（连接上限 15 秒）；请检查网络或接口地址。诊断编号：{request_id}"
            ) from None
        raise RetryableModelError(
            f"模型请求超时（最长等待 {timeout:g} 秒）；已完成的操作已保存，可重试。诊断编号：{request_id}"
        ) from None
    except (httpx.NetworkError, httpx.ProxyError, httpx.RemoteProtocolError) as exc:
        failure = type(exc).__name__
        raise RetryableModelError(f"暂时无法连接模型服务。诊断编号：{request_id}") from None
    except (
        httpx.HTTPError,
        KeyError,
        ValueError,
        TypeError,
        IndexError,
        AttributeError,
    ) as exc:
        failure = type(exc).__name__
        raise ModelError(
            f"无法连接模型或响应格式不兼容，请检查连接设置。诊断编号：{request_id}"
        ) from None
    except asyncio.CancelledError:
        outcome = "cancelled"
        raise
    finally:
        if dm_cache or cache_strategy or "cached_tokens" in stats:
            stats["cache_usage_reported"] = "cached_tokens" in stats
        elapsed = round(time.monotonic() - stats.pop("started"), 3)
        detail = _response_detail(stats.pop("response", None))
        if provider_error := stats.pop("provider_error", None):
            detail = (detail or {}) | {"provider_error": provider_error}
        record(
            event="finish",
            detail=detail,
            profile=profile,
            outcome=outcome,
            failure=failure,
            elapsed_seconds=elapsed,
            **meta,
            **stats,
        )


def assistant_message(message):
    result = {
        k: message[k]
        for k in ("role", "content", "tool_calls", "_anthropic_content", "_responses_reasoning", "_gemini_parts", "_endpoint_profile_id")
        if k in message
    }
    result["role"] = "assistant"
    return result


def profile_public(p):
    return {k: v for k, v in p.items() if k != "api_key"} | {
        "has_key": bool(p.get("api_key"))
    }


def tool(name, description, properties, required):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required,
                "additionalProperties": False,
            },
        },
    }


TOOLS = [
    tool(
        "roll_dice",
        "用服务器真实掷骰，禁止编造结果。",
        {"notation": {"type": "string"}},
        ["notation"],
    ),
    tool(
        "update_character",
        "裁定后的 HP 与状态变化，必须依据已经发生的事件。",
        {
            "character_id": {"type": "string"},
            "hp": {"type": "integer"},
            "conditions": {"type": "array", "items": {"type": "string"}},
            "reason": {"type": "string"},
        },
        ["character_id", "hp", "conditions", "reason"],
    ),
]


DND_COMMAND_PROPERTIES = {
    "parameters": {
        "type": "object",
        "description": "按能力或法术提供的参数填写，不得提交结算结果",
        "additionalProperties": {"type": ["string", "integer"]},
    },
    "op": {
        "type": "string",
        "enum": [
            "check",
            "set_wind",
            "start_combat",
            "next_turn",
            "end_combat",
            "attack",
            "cast",
            "damage",
            "heal",
            "death_save",
            "condition",
            "rest",
            "wait",
            "equipment",
            "prepare",
            "exhaustion",
            "inspiration",
            "inspiration_reroll",
            "feature",
            "action",
            "unarmed",
            "inventory",
            "attune",
            "apply_ruling",
        ],
    },
    "actor_id": {
        "type": "string",
        "description": "角色或敌人的稳定id，不能用名字替代。check/attack/cast等必填。",
    },
    "kind": {
        "type": "string",
        "enum": ["check", "save", "short", "long"],
        "description": "check操作用check/save，rest操作用short/long。",
    },
    "ability": {"type": "string", "enum": ["str", "dex", "con", "int", "wis", "cha"]},
    "skill": {
        "type": "string",
        "description": "技能稳定ID，例如perception、investigation、stealth；豁免请省略此项。",
    },
    "dc": {"type": "integer", "description": "检定或豁免目标值。"},
    "wind": {"type": "string", "enum": ["calm", "strong"], "description": "主持者登记整个战场当前风力；强风驱散受影响的雾区。"},
    "advantage": {"type": "boolean"},
    "pass_without_trace": {"type": "boolean", "description": "剧情隐匿检定中，是否在已生效的行动无踪光环内"},
    "visible_to": {"type": "array", "items": {"type": "string"}, "description": "剧情中实际可看见检定者的在场队友 ID"},
    "disadvantage": {"type": "boolean"},
    "target_id": {"type": "string"},
    "weapon": {
        "type": "string",
        "description": "使用角色卡weapons中的ID，例如longsword。",
    },
    "distance": {"type": "integer", "description": "距离，单位英尺。"},
    "cover": {"type": "integer", "enum": [0, 2, 5]},
    "mastery": {"type": "boolean"},
    "versatile": {"type": "boolean"},
    "spell": {
        "type": "string",
        "description": "角色卡prepared中的法术ID，例如cure-wounds。",
    },
    "targets": {"type": "array", "items": {"type": "string"}},
    "slot_level": {"type": "integer", "minimum": 0, "maximum": 9},
    "amount": {"type": "integer"},
    "damage_type": {"type": "string"},
    "critical": {"type": "boolean"},
    "condition": {"type": "string"},
    "remove": {"type": "boolean"},
    "hit_dice": {"type": "integer"},
    "hours": {"type": "integer"},
    "action": {
        "type": "string",
        "description": "通用动作dash/dodge/disengage/help/hide/ready/search/study/influence/utilize/rouse/stand/move。",
    },
    "feet": {"type": "integer"},
    "choice": {"type": "string", "enum": ["damage", "grapple", "shove"]},
    "feature": {"type": "string"},
    "allocations": {
        "type": "array",
        "items": {
            "type": "object",
            "properties": {
                "target_id": {"type": "string"},
                "amount": {"type": "integer", "minimum": 1},
            },
            "required": ["target_id", "amount"],
            "additionalProperties": False,
        },
    },
    "restore_slots": {
        "type": "array",
        "items": {"type": "integer", "minimum": 1, "maximum": 5},
    },
    "sculpt_targets": {"type": "array", "items": {"type": "string"}},
    "item": {"type": "string"},
    "quantity": {"type": "integer"},
    "item_id": {"type": "string"},
    "source_page": {"type": "integer"},
    "reason": {"type": "string"},
    "armor": {"type": "string"},
    "shield": {"type": "boolean"},
    "weapons": {"type": "array", "items": {"type": "string"}},
    "masteries": {"type": "array", "items": {"type": "string"}},
    "spells": {"type": "array", "items": {"type": "string"}},
    "skills": {"type": "array", "items": {"type": "string"}},
    "expertise": {"type": "array", "items": {"type": "string"}},
    "resistances": {"type": "array", "items": {"type": "string"}},
    "immunities": {"type": "array", "items": {"type": "string"}},
    "vulnerabilities": {"type": "array", "items": {"type": "string"}},
    "abilities": {"type": "object", "additionalProperties": {"type": "integer"}},
    "resources": {"type": "object", "additionalProperties": {"type": "integer"}},
    "enemies": {
        "type": "array",
        "items": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "hp": {"type": "integer"},
                "creature_type": {"type": "string", "enum": [*CREATURE_TYPES, "unknown"]},
                "ac": {"type": "integer"},
                "dex": {"type": "integer"},
                "attack_bonus": {"type": "integer"},
                "damage": {"type": "string"},
                "damage_type": {"type": "string"},
            },
            "required": ["name", "hp", "ac"],
            "additionalProperties": False,
        },
    },
}
LIBRARY_TOOLS = [
    tool(
        "lookup_library",
        "查询本地剧本及三本核心规则书，仅供GM参考。query输入地点、人物或规则术语；可指定collection_id，或document_id读取已知原文块。模组为2014版，不能自动替换2024数值。",
        {
            "query": {"type": "string"},
            "collection_id": {"type": "string"},
            "document_id": {"type": "string"},
        },
        ["query"],
    ),
]
VISUAL_TOOL = tool(
    "lookup_adventure_image",
    "查询当前模组的主持专用原图。先按 query（地点、图名、章节、地图）或 PDF 物理页码 page 搜索，再用 image_id 打开一张图。支持视觉的模型会收到图片附件。以图片和原文核对标号、通道和地形，只在叙述中揭示角色能知道的内容。",
    {"query": {"type": "string"}, "page": {"type": "integer", "minimum": 1}, "image_id": {"type": "string"}}, [],
)
DND_TOOLS = [
    tool(
        "lookup_rules",
        "查询本地2024规则与官方SRD；query输入术语获取目录ID，entry_id读取具体条目，page读取SRD原文页。",
        {
            "query": {"type": "string"},
            "page": {"type": "integer"},
            "entry_id": {"type": "string"},
        },
        ["query"],
    ),
    tool(
        "dnd_resolve",
        '执行2024规则。command是对象，不是JSON字符串。检定示例：{"command":{"op":"check","actor_id":"角色id","kind":"check","skill":"perception","dc":12}}。不要使用character_id、ability_check或saving_throw等自造字段/操作。',
        {
            "command": {
                "type": "object",
                "properties": DND_COMMAND_PROPERTIES,
                "required": ["op"],
                "additionalProperties": False,
            }
        },
        ["command"],
    ),
]
