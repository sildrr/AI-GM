"""Authenticated main-table operations for rest and narrative powers."""

from collections.abc import Callable
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field

from . import character_loadout, party_resources, party_rest, story_powers
from .rule_contract import Contract
from .store import uid

Identifier = Annotated[str, Field(min_length=1, max_length=100)]
HitDice = Annotated[
    dict[Identifier, Annotated[int, Field(ge=0, le=20)]], Field(max_length=8)
]


class Request(Contract):
    request_id: Identifier


class Proposal(Request):
    kind: Literal["short", "long"]
    hit_dice: HitDice = Field(default_factory=dict)
    feat_targets: dict[Identifier, dict[Literal["musician", "inspiring-leader", "chef"], list[Identifier]]] = Field(default_factory=dict, max_length=8)


class Vote(Request):
    rest_id: Identifier
    accept: bool
    hit_dice: HitDice = Field(default_factory=dict)
    feat_targets: dict[Identifier, dict[Literal["musician", "inspiring-leader", "chef"], list[Identifier]]] = Field(default_factory=dict, max_length=8)


class Prepared(Request):
    actor_id: Identifier
    rest_id: Identifier
    spells: list[Identifier] = Field(max_length=50)


class Recovery(Request):
    actor_id: Identifier
    rest_id: Identifier
    ranks: list[Annotated[int, Field(ge=1, le=5)]] = Field(min_length=1, max_length=10)


class Power(Request):
    actor_id: Identifier
    version: int = Field(ge=0)
    kind: Literal["spell", "feature"]
    power_id: Identifier
    slot: int = Field(default=0, ge=0, le=9)
    ritual: bool = False
    payment: Identifier | None = None
    option: Identifier | None = None
    target_ids: list[Identifier] = Field(default_factory=list, max_length=8)
    description: str = Field(min_length=1, max_length=4000)


class Review(Request):
    seq: int


class Resume(Request):
    job_id: Identifier


def router(store, actor, room_for, engine):
    r = APIRouter(prefix="/api/rooms/{rid}/table")

    def mutate(rid, member, operation, data, handler: Callable):
        room_for(rid, member)
        try:
            with store.edit(rid) as room:
                if member not in room["members"]:
                    raise PermissionError("没有此战役的操作权限")
                key = f"{member}:table:{operation}:{data.request_id}"
                fields = data.model_dump(exclude={"request_id"})
                prior = room["requests"].get(key)
                if prior:
                    if prior["fields"] != fields:
                        raise ValueError("同一请求编号不能提交不同内容")
                    return prior["result"], None
                run = handler(room)
                result = {"ok": True}
                room["requests"][key] = dict(fields=fields, result=result)
            return result, run
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from None
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None
        except KeyError:
            raise HTTPException(404, "找不到战役") from None

    def story_idle(room):
        if reason := party_rest.blocked(room):
            raise ValueError(reason)
        if room.get("rest_vote"):
            raise ValueError("请先完成队伍休息确认")

    @r.post("/rest")
    async def propose(rid: str, data: Proposal, member=Depends(actor)):
        return mutate(
            rid,
            member,
            "rest",
            data,
            lambda room: party_rest.propose(room, member, data.kind, data.hit_dice, data.feat_targets),
        )[0]

    @r.post("/rest/vote")
    async def vote(rid: str, data: Vote, member=Depends(actor)):
        return mutate(
            rid,
            member,
            "vote",
            data,
            lambda room: party_rest.vote(
                room, member, data.rest_id, data.accept, data.hit_dice, data.feat_targets
            ),
        )[0]

    @r.post("/prepare")
    async def prepare(rid: str, data: Prepared, member=Depends(actor)):
        def apply(room):
            story_idle(room)
            c = story_powers.find_actor(room, data.actor_id)
            if c["owner"] != member and not (not c["owner"] and member == room["host"]):
                raise PermissionError("只能调整本人角色或由你管理的 AI 同行者")
            character_loadout.prepare(room, c, data.rest_id, data.spells)

        return mutate(rid, member, "prepare", data, apply)[0]

    @r.post("/recover-slots")
    async def recover_slots(rid: str, data: Recovery, member=Depends(actor)):
        def apply(room):
            story_idle(room)
            c = story_powers.find_actor(room, data.actor_id)
            if c["owner"] != member and not (not c["owner"] and member == room["host"]):
                raise PermissionError("只能为本人角色或你管理的 AI 同行者恢复法术位")
            party_resources.recover_slots(room, c, data.rest_id, data.ranks)

        return mutate(rid, member, "recover-slots", data, apply)[0]

    def launch(room, activity):
        run = uid()
        room.update(run_id=run, busy=True, error="", activity=activity)
        return run

    @r.post("/review-check")
    async def review_check(rid: str, data: Review, member=Depends(actor)):
        from . import story_check_recovery as recovery

        def apply(room):
            nonlocal event
            event = recovery.source(room)
            if not event or data.seq != event["seq"]:
                raise ValueError("本次检定已处理或剧情已经改变")
            return recovery.reserve(room)

        event = None
        result, run = mutate(rid, member, "review-check", data, apply)
        if run:
            engine.launch_check_review(rid, run, event)
        return result

    @r.post("/story-power")
    async def use_power(rid: str, data: Power, member=Depends(actor)):
        def apply(room):
            profile = store.get("profiles", room["dm_profile"])
            if not profile or profile.get("demo"):
                raise ValueError("请先配置并选择真实 DM 模型")
            story_powers.stage(room, member, data.model_dump(exclude={"request_id"}))
            return launch(room, "DM 正在裁定剧情能力")

        result, run = mutate(rid, member, "story-power", data, apply)
        if run:
            engine.launch_story_power(rid, run)
        return result

    @r.post("/story-power/retry")
    async def retry(rid: str, data: Resume, member=Depends(actor)):
        def apply(room):
            job = get_job(room, member, data.job_id)
            if job["status"] == "checking":
                raise ValueError("请先完成剧情检定")
            if job["status"] == "ruling" and not job.get("ai_turn"):
                story_powers.controller(room, job, job["member"])
            return launch(room, "DM 正在继续剧情能力结算")

        result, run = mutate(rid, member, "story-power-retry", data, apply)
        if run:
            engine.launch_story_power(rid, run)
        return result

    @r.post("/story-power/cancel")
    async def cancel(rid: str, data: Resume, member=Depends(actor)):
        def apply(room):
            job = get_job(room, member, data.job_id)
            if job["status"] != "ruling":
                raise ValueError("资源和骰点已结算，请继续叙述")
            room.pop("story_power")
            room["error"] = ""
            from .store import emit

            emit(room, "system", f"已取消 {job['name']} 的剧情裁定。")

        return mutate(rid, member, "story-power-cancel", data, apply)[0]

    return r


def get_job(room, member, job_id):
    job = room.get("story_power")
    if not job or job["id"] != job_id:
        raise ValueError("该裁定已完成或被替换")
    if member not in {job["member"], room["host"]}:
        raise PermissionError("只有发起玩家或主持者可以重试")
    if room.get("busy") or room.get("paused"):
        raise ValueError("请等待当前任务结束并恢复游戏")
    return job
