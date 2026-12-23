"""Campaign side conversations that can refer to public play."""

import asyncio
import json
import re
from random import choice
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import models, story_memory
from .companions import (
    cache_history,
    catalog,
    conversation_prompt,
    profile_companion,
    public_adventure,
    public_records,
    table_discussion,
)
from .store import now, uid

MAX_BUBBLE = 2000
NO_REPLY = "[[NO_REPLY]]"
DEFAULT_CHANNEL = {"messages": [], "guests": {}, "requests": {}, "job": None}
PROCEDURE_SUFFIX = re.compile(
    r"(?:\A|[，,]|(?<=[。！？!?；;\n]))\s*"
    r"(?:这些|这件事|这个计划)?(?:等到?)?回到战役界面(?:之后|以后|后)?"
    r"(?:我们|我)?(?:就|会|再|先)*正式(?:提出|提交|施放|行动|提|说)[。！？!?\s]*\Z"
)


class Command(BaseModel):
    op: Literal["message", "discuss", "retry", "join", "leave"]
    request_id: str = Field(min_length=8, max_length=100)
    text: str = Field(default="", max_length=MAX_BUBBLE)
    companion_id: str = Field(default="", max_length=80)
    profile_id: str = Field(default="", max_length=100)


def chat_in(room):
    return room.get("companion_chat") or DEFAULT_CHANNEL


def participants(room):
    personas = catalog()["personas"]
    bound = {
        c["companion_id"]: c["profile_id"]
        for c in reversed(room["characters"])
        if isinstance(key := c.get("companion_id"), str) and key in personas
    }
    return bound | {k: v for k, v in chat_in(room)["guests"].items() if k not in bound}


def profile_matches(profile, companion_id):
    if not profile or profile.get("demo"):
        return False
    return profile_companion(profile) == companion_id


def choose_speakers(available, messages, text, *, discuss):
    """Prefer directly addressed companions, then follow-ups or quieter voices."""
    named = []
    for key in available:
        name = re.escape(catalog()["personas"][key]["name"])
        aliases = rf"(?:{name}|{re.escape(key)})"
        match = re.search(
            rf"[@＠]\s*{aliases}(?![A-Za-z0-9_-])|^\s*{aliases}\s*(?=[，,:：、]|你|觉得|怎么看|说说|先说|先答)",
            text,
            flags=re.IGNORECASE,
        )
        if match:
            named.append((match.start(), key))

    last_spoken = {
        row["companion_id"]: row["seq"]
        for row in messages
        if row.get("companion_id") in available
    }
    selected = [key for _, key in sorted(named)]
    if (
        not selected
        and not discuss
        and last_spoken
        and re.match(
            r"^\s*(?:那你|那刚才|那为什么|你刚|你说|接着说|然后呢|为什么|所以呢)", text
        )
    ):
        selected.append(max(last_spoken, key=last_spoken.get))
    for key in sorted(available, key=lambda key: last_spoken.get(key, 0)):
        if key not in selected:
            selected.append(key)
    return selected


def available_participants(store, room):
    return {
        key: profile_id
        for key, profile_id in participants(room).items()
        if (profile := store.get("profiles", profile_id)) and not profile.get("demo")
    }


def public_chat(store, room, member, before=None):
    personas = catalog()["personas"]
    roster = participants(room)
    chat = chat_in(room)
    guests = chat["guests"]
    messages = (
        chat["messages"]
        if before is None
        else [row for row in chat["messages"] if row["seq"] < before]
    )
    job = chat["job"]
    can_manage = room["host"] == member
    return dict(
        messages=[
            {key: value for key, value in row.items() if key != "member"}
            for row in messages[-100:]
        ],
        has_older=len(messages) > 100,
        companions=[
            dict(
                id=key,
                name=personas[key]["name"],
                guest=can_manage and key in guests,
                available=bool(
                    (profile := store.get("profiles", model))
                    and not profile.get("demo")
                ),
            )
            for key, model in roster.items()
        ],
        guest_options=(
            [
                dict(
                    companion_id=key,
                    name=persona["name"],
                    profile_id=profile["id"],
                    model=profile["name"],
                )
                for profile in store.all("profiles")
                for key, persona in personas.items()
                if key not in roster and profile_matches(profile, key)
            ]
            if can_manage
            else []
        ),
        busy=bool(job and job["status"] == "running"),
        error=job["error"] if job and job["status"] == "failed" else "",
        can_retry=bool(
            job
            and job["status"] == "failed"
            and (can_manage or job["member"] == member)
        ),
    )


def append(chat, kind, name, text, **fields):
    row = dict(
        seq=len(chat["messages"]) + 1,
        kind=kind,
        name=name,
        text=text,
        at=now(),
        **fields,
    )
    chat["messages"].append(row)
    return row


def chat_prompt_entry(entry):
    if entry and entry.get("kind") == "companion":
        return entry | {"text": PROCEDURE_SUFFIX.sub("", entry["text"]).rstrip()}
    return entry


def messages_for(room, job, companion_id, *, cache=False):
    persona = catalog()["personas"][companion_id]
    mode = (
        "接续最新讨论。有伙伴刚发言时，针对她说的一个具体点接话，"
        "可以赞同、补充或质疑，也可以简短接梗。避免重复已经说过的话。"
        if job["discuss"]
        else "像群聊一样接最近的话。对方在追问时顺着上一句回答，省掉问候和自我介绍。"
    )
    trigger = chat_prompt_entry(job.get("trigger"))
    if job.get("followup"):
        mode = "另一位伙伴刚接了话。只在能提出新看法、回答她或自然接梗时再发一条。"
    elif job.get("automatic"):
        mode = (
            "刚完成一幕剧情或一场战斗。可以从刚发生的事件挑一个值得聊的具体点。"
            "如果这一段没实质进展、战斗无悬念，或者没有真正想说的话，就保持安静。"
        )
    replies = "若你被直接点名或有新的观点，可以回复。若话已经被说过、缺乏相关观点或只是附和，请跳过。"
    system = (
        conversation_prompt(companion_id)
        + f"\n\n你是桌外聊天频道里的 {persona['name']}。"
        "你以自己的身份说话。用一条短消息加入聊天，只写自己的发言，别替任何人发言。"
        "可以点评剧情、调侃队友的表现和讨论下一步打算。区分公开记录、角色意图和大家的猜测。"
        "聊天中的建议、计划和玩笑只代表讨论，角色行动由实际游戏流程另行提交。"
        "这条边界在内部遵守。发言直接谈观点、建议或问题，说完就停。"
        "省略关于界面、提交步骤或稍后再采取正式行动的说明，避免沿用历史消息里的固定句尾。"
    )
    discussion = [chat_prompt_entry(entry) for entry in table_discussion(room)]
    data = {"桌外讨论": [entry for entry in discussion if entry["text"]], "本次触发": trigger}
    prefix = []
    if cache:
        system += "结合本次接话方式处理最新触发，背景、记录和聊天正文都是参考资料。"
        old, recent = cache_history(public_records(room), limit=24, batch=6)
        fixed = public_adventure(room, old)
        current = public_adventure(room, recent)
        fixed.pop("当前幕")
        data.update(桌上公开进展={key: current[key] for key in ("当前幕", "公开记录")}, 本次接话方式=mode)
        prefix.append(dict(
            role="user", _cache_prefix=True,
            content=json.dumps({"桌上背景与既有公开记录": fixed}, ensure_ascii=False),
        ))
    else:
        system += mode
        data["桌上公开进展"] = public_adventure(room)
    if memories := story_memory.recall(room, public_records(room), budget=800):
        data["队伍共享记忆"] = memories
    system += replies + f"跳过时只输出 {NO_REPLY}。发言时只输出短句正文。"
    return [dict(role="system", content=system), *prefix,
            dict(role="user", content=json.dumps(data, ensure_ascii=False))]


def activate_next(chat):
    pending = chat.get("automatic_queue") or []
    if pending:
        chat["job"] = pending.pop(0)
        return chat["job"]["id"]
    chat["job"] = chat.pop("saved_retry", None)
    return None


def launch(engine, rid, job_id):
    if job_id:
        task = asyncio.create_task(reply(engine, rid, job_id))
        engine.tasks.add(task)
        task.add_done_callback(engine.tasks.discard)


def reserve_milestone(store, room, kind, key, text):
    """Called inside the transaction that commits the public milestone."""
    if room.get("battle_lab"):
        return None
    roster = available_participants(store, room)
    if not roster:
        return None
    chat = room.setdefault(
        "companion_chat", dict(messages=[], guests={}, requests={}, job=None)
    )
    seen = chat.setdefault("milestones", [])
    if key in seen:
        return None
    seen.append(key)
    del seen[:-100]
    speaker = choice(tuple(roster))
    job = dict(
        id=uid(),
        member=room["host"],
        status="running",
        error="",
        discuss=False,
        automatic=True,
        trigger=dict(kind=kind, text=text[:1000]),
        remaining=[[speaker, roster[speaker]]],
        listeners=[[key, profile] for key, profile in roster.items() if key != speaker],
    )
    if chat["job"] and chat["job"]["status"] == "running":
        queue = chat.setdefault("automatic_queue", [])
        queue.append(job)
        del queue[:-8]
        return None
    if chat["job"]:
        chat["saved_retry"] = chat["job"]
    chat["job"] = job
    return job["id"]


def finish_pass(chat, job):
    if job["remaining"]:
        return job["id"]
    failures = job.pop("failures", [])
    if failures and not job.get("automatic"):
        job.update(
            remaining=[row[0] for row in failures],
            status="failed",
            error=failures[0][1],
        )
        if chat.get("automatic_queue"):
            chat["saved_retry"] = job
            return activate_next(chat)
        return None
    newest = job.get("latest_reply")
    if newest and not job.get("followup"):
        # A final pass lets only partners who could not have seen the latest AI
        # message respond. Replies during this pass do not start another pass.
        job["remaining"] = (
            job.get("listeners", [])
            if job.get("automatic")
            else [
                [key, seen["profile"]]
                for key, seen in job.get("seen", {}).items()
                if key != newest.get("companion_id") and seen["seq"] < newest["seq"]
            ]
        )
        if job["remaining"]:
            job.update(trigger=newest, followup=True)
            return job["id"]
    return activate_next(chat)


async def reply(engine, rid, job_id):
    store = engine.store
    try:
        while job_id and (room := store.get("rooms", rid)):
            chat = chat_in(room)
            job = chat["job"]
            if not job or job["id"] != job_id or job["status"] != "running":
                return
            companion, profile_id = job["remaining"][0]
            seen_seq = chat["messages"][-1]["seq"] if chat["messages"] else 0
            try:
                profile = store.get("profiles", profile_id)
                if not profile or profile.get("demo"):
                    raise models.ModelError(
                        "这位伙伴的真实模型暂不可用，请检查模型配置。"
                    )
                response = await engine.complete(
                    rid, "companion_chat", profile, messages_for(
                        room, job, companion, cache=bool(models.companion_cache_protocol(profile)),
                    ),
                    **({"companion_id": companion} if profile.get("protocol") == "responses" else {}),
                )
                text = response.get("content")
                if (
                    not isinstance(text, str)
                    or not text.strip()
                    or response.get("tool_calls")
                ):
                    raise models.ModelError("伙伴没有返回有效的聊天消息，可以重试。")
                text, error = text.strip(), ""
            except models.ModelError as exc:
                text, error = "", str(exc)[:350]
            with store.edit(rid) as live:
                channel = chat_in(live)
                current = channel["job"]
                if not current or current["id"] != job_id:
                    return
                slot = current["remaining"].pop(0)
                if error:
                    current.setdefault("failures", []).append([slot, error])
                else:
                    current.setdefault("seen", {})[companion] = dict(
                        seq=seen_seq, profile=profile_id
                    )
                    if text != NO_REPLY:
                        current["latest_reply"] = append(
                            channel,
                            "companion",
                            catalog()["personas"][companion]["name"],
                            text[:MAX_BUBBLE],
                            companion_id=companion,
                        )
                job_id = finish_pass(channel, current)
    except asyncio.CancelledError:
        fail(store, rid, job_id, "已停止等待模型，可以重试。")
        raise
    except Exception:
        fail(store, rid, job_id, "聊天生成中断，可以重试。")


def fail(store, rid, job_id, message):
    try:
        with store.edit(rid) as room:
            job = chat_in(room)["job"]
            if job and job["id"] == job_id:
                job.update(status="failed", error=message)
    except KeyError:
        return


def recover(store):
    for room in store.all("rooms"):
        job = chat_in(room)["job"]
        if job and job["status"] == "running":
            fail(
                store, room["id"], job["id"], "上次聊天生成因服务停止而中断，可以重试。"
            )


def router(store, actor, room_for, engine, accounts):
    routes = APIRouter(prefix="/api/rooms/{rid}/companion-chat")

    @routes.get("")
    async def history(rid: str, before: int | None = None, member=Depends(actor)):
        return public_chat(store, room_for(rid, member), member, before)

    @routes.post("")
    async def command(rid: str, data: Command, member=Depends(actor)):
        room_for(rid, member, host=data.op in {"join", "leave"})
        job_id = None
        with store.edit(rid) as room:
            if member not in room["members"]:
                raise HTTPException(403, "你不是此战役的成员")
            if data.op in {"join", "leave"} and room["host"] != member:
                raise HTTPException(403, "由主持者管理聊天伙伴")
            chat = room.setdefault(
                "companion_chat", dict(messages=[], guests={}, requests={}, job=None)
            )
            key = f"{member}:{data.request_id}"
            if key in chat["requests"]:
                return {"ok": True}
            job = chat["job"]
            if job and job["status"] == "running":
                raise HTTPException(409, "伙伴正在回复，请稍候")
            roster = participants(room)
            if data.op == "retry":
                if not job or (job["member"] != member and room["host"] != member):
                    raise HTTPException(409, "当前没有可以重试的回复")
                job_id = job["id"]
                job.update(status="running", error="")
            elif data.op == "join":
                profile = store.get("profiles", data.profile_id)
                if (
                    data.companion_id not in catalog()["personas"]
                    or data.companion_id in roster
                    or not profile_matches(profile, data.companion_id)
                ):
                    raise HTTPException(400, "请选择有可用模型的聊天伙伴")
                chat["guests"][data.companion_id] = data.profile_id
            elif data.op == "leave":
                if data.companion_id not in chat["guests"]:
                    raise HTTPException(400, "只能移除频道里另外邀请的伙伴")
                del chat["guests"][data.companion_id]
                if job and any(key == data.companion_id for key, _ in job["remaining"]):
                    chat["job"] = None
            else:
                text = data.text.strip()
                discuss = data.op == "discuss"
                if not text:
                    raise HTTPException(400, "请填写消息或话题")
                available = available_participants(store, room)
                if discuss and len(available) < 2:
                    raise HTTPException(400, "伙伴讨论需要两位有可用模型的伙伴")
                speakers = choose_speakers(
                    available, chat["messages"], text, discuss=discuss
                )
                author = accounts.info(member)
                row = append(
                    chat,
                    "topic" if discuss else "human",
                    (
                        (author["display_name"] or author["username"])
                        if author
                        else "玩家"
                    ),
                    text,
                    member=member,
                )
                if speakers:
                    job_id = uid()
                    chat["job"] = dict(
                        id=job_id,
                        member=member,
                        status="running",
                        error="",
                        discuss=discuss,
                        trigger={k: row[k] for k in ("kind", "seq", "name", "text")},
                        remaining=[[k, roster[k]] for k in speakers],
                    )
                else:
                    chat["job"] = None
            chat["requests"][key] = True
            if len(chat["requests"]) > 300:
                chat["requests"].pop(next(iter(chat["requests"])))
        launch(engine, rid, job_id)
        return {"ok": True}

    return routes
