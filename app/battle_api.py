"""Experimental UI endpoints; mounted only on the isolated laboratory server."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal
from . import battle_preview, progression
from . import tactical, battlefield as grid, dnd2024 as dnd
from .store import public_room, uid
from .dnd_api import Command


class PreviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    actor_id: str = Field(max_length=100)
    turn_id: str = Field(max_length=200)
    mode: Literal["move", "attack", "cast", "rescue", "use_item"]
    to: dict | None = None
    weapon: str | None = Field(default=None, max_length=100)
    spell: str | None = Field(default=None, max_length=100)
    item_id: str | None = Field(default=None, max_length=100)
    slot_level: int = Field(default=0, ge=0, le=9)
    attack_mode: Literal["auto", "melee", "ranged"] = "auto"
    parameters: dict = Field(default_factory=dict)


def router(store, actor, room_for, engine, laboratory=True):
    routes = APIRouter()

    @routes.get("/api/rooms/{rid}/battle/view")
    async def view(rid: str, member=Depends(actor)):
        room = room_for(rid, member)
        data = public_room(room, member)
        if (room.get("combat") or {}).get("kernel"):
            return data
        if tactical.enabled(room):
            battle = data["combat"]
            battle["turn_id"] = tactical.turn_id(room)
            pending = battle.get("reaction")
            key = pending["reactor"] if pending else tactical.current(room)
            c = dnd.actor(room, key)
            data["battle_controller"] = dict(
                actor_id=key,
                can_act=(
                    c.get("owner") == member
                    and c["mode"] == "human"
                    and tactical.mobile(c)
                ),
                is_reaction=bool(pending),
            )
            from .rule_spell_bridge import specifications

            data["spell_specs"] = specifications(room, c)
            data["feature_options"] = tactical.feature_options(room, key)
            from .common_actions import options

            data["common_actions"] = options(room, c)
            data["available_weapons"] = [
                dict(id=w, name=tactical.weapon(room, c, w)["name"])
                for w in tactical.held_weapons(room, c)
            ]
            from . import inventory

            data["usable_items"] = (
                inventory.usable(room, c)
                if not c["dnd"].get("npc") and c["dnd"].get("inventory_version") == 1
                else []
            )
            data["reachable"] = (
                grid.reachable(room, key)
                if dnd.active(room) and not pending and tactical.mobile(c)
                else []
            )
            # Preview is for presentation only; commands re-check geometry server-side.
            data["target_geometry"] = {
                a["id"]: dict(
                    distance=tactical.distance(room, key, a["id"]),
                    visible=tactical.can_see(room, key, a["id"]),
                )
                for a in dnd.actors(room)
            }
        return data

    @routes.post("/api/rooms/{rid}/battle/preview")
    async def preview(rid: str, data: PreviewInput, member=Depends(actor)):
        room = room_for(rid, member)
        if (room.get("combat") or {}).get("kernel"):
            raise HTTPException(409, "新版战场由新版战斗接口提供路线")
        try:
            return battle_preview.preview(room, **data.model_dump())
        except (ValueError, KeyError, TypeError) as exc:
            raise HTTPException(400, str(exc)[:300]) from None

    @routes.get("/api/rooms/{rid}/battle/template")
    async def template(rid: str, member=Depends(actor)):
        return tactical.example(room_for(rid, member, host=True))

    @routes.get("/api/rooms/{rid}/battle/legacy-template")
    async def legacy_template(rid: str, member=Depends(actor)):
        room = room_for(rid, member, host=True)
        try:
            return tactical.legacy_example(room)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @routes.post("/api/rooms/{rid}/battle/rehearse")
    async def rehearse(rid: str, data: Command, member=Depends(actor)):
        room_for(rid, member, host=True)
        try:
            with store.edit(rid) as room:
                key = member + ":rehearse:" + data.request_id
                if key in room["requests"]:
                    return room["requests"][key]
                if (
                    room["busy"]
                    or room["paused"]
                    or (dnd.active(room) and tactical.enabled(room))
                ):
                    raise HTTPException(
                        409, "请先结束当前地图战斗，恢复游戏并等待生成结束"
                    )
                if data.command.get("op") != "start_combat" or not (
                    room.get("combat") or {}
                ).get("enemies"):
                    raise HTTPException(400, "需要旧敌人配置和完整start_combat地图指令")
                room["combat"]["active"] = False
                result = dnd.execute(room, data.command)
                room["requests"][key] = result
            engine.battles.kick(rid)
            return result
        except (ValueError, TypeError, KeyError) as exc:
            raise HTTPException(400, str(exc)[:300]) from None

    @routes.post("/api/rooms/{rid}/battle/generate")
    async def generate(rid: str, member=Depends(actor)):
        room_for(rid, member, host=True)
        with store.edit(rid) as room:
            if (
                not room.get("battle_lab")
                or room["busy"]
                or room["paused"]
                or (dnd.active(room) and tactical.enabled(room))
            ):
                raise HTTPException(409, "请在空闲且无进行中地图战斗时生成战场")
            if room.get("character_creation_ids") or (
                room.get("party_setup") and not room.get("party_confirmed")
            ):
                raise HTTPException(409, "请先完成角色创建并确认队伍")
            if progression.pending(room):
                raise HTTPException(409, "请先确认升级内容")
            if room.get("pending_checks"):
                raise HTTPException(409, "请先完成DM请求的检定")
            profile = store.get("profiles", room["dm_profile"])
            if not profile or profile.get("demo") or not profile.get("tools", True):
                raise HTTPException(400, "请选择启用工具调用的真实DM模型")
            run = uid()
            room.update(
                busy=True, activity="AI DM 正在生成六边形战场", run_id=run, error=""
            )
        engine.launch_battle_setup(rid, run)
        return dict(ok=True)

    @routes.post("/api/rooms/{rid}/battle/example")
    async def example(rid: str, member=Depends(actor)):
        room_for(rid, member, host=True)
        with store.edit(rid) as room:
            if (
                not room.get("battle_lab")
                or room["busy"]
                or room["paused"]
                or dnd.active(room)
            ):
                raise HTTPException(409, "请在空闲的实验室战役开始示例战斗")
            try:
                result = dnd.execute(room, tactical.example(room))
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from None
        engine.battles.kick(rid)
        return result

    @routes.post("/api/rooms/{rid}/battle/abort")
    async def abort(rid: str, member=Depends(actor)):
        room_for(rid, member, host=True)
        engine.battles.interrupt(rid)
        with store.edit(rid) as room:
            if not dnd.active(room):
                raise HTTPException(409, "当前没有进行中的战斗")
            room.update(busy=False, activity="", run_id=None, paused=False, error="")
            from .combat_v2 import session
            from .combat_v2.party import active as v2_active

            if v2_active(room):
                session.finish(room, session.load(room), "aborted")
            else:
                room["combat"].pop("reaction", None)
                dnd._execute(room, {"op": "end_combat"})
                room["combat"]["outcome"] = "aborted"
        engine.battles.kick(rid)
        return {"ok": True}

    @routes.post("/api/rooms/{rid}/battle/care")
    async def care(rid: str, member=Depends(actor)):
        room_for(rid, member, host=True)
        with store.edit(rid) as room:
            if progression.pending(room):
                raise HTTPException(409, "请先确认升级内容")
            if (
                not tactical.enabled(room)
                or dnd.active(room)
                or room["busy"]
                or room["paused"]
            ):
                raise HTTPException(409, "请先结束当前战斗并恢复游戏")
            if any(tactical.alive(c) for c in room["combat"]["enemies"]):
                raise HTTPException(409, "仍有敌人，不能进入战后救援")
            if not any(
                c["hp"] == 0 and not c["dnd"]["death"]["dead"]
                for c in room["characters"]
            ):
                raise HTTPException(409, "没有需要救援的存活队友")
            living = [c for c in room["characters"] if tactical.mobile(c)]
            if not living:
                raise HTTPException(409, "没有清醒队友可执行救援")
            battle = room["combat"]
            battle.pop("end_reason", None)
            battle.update(
                active=True, care_mode=True, phase="rescue", serial=battle["serial"] + 1
            )
            battle.pop("outcome", None)
            battle["index"] = battle["order"].index(living[0]["id"])
            battle["budgets"][living[0]["id"]] = dnd.budget(living[0])
            from .store import emit

            emit(
                room,
                "narration",
                "继续战后救援：保留HP、法术位和位置，使用正常移动与治疗；稳定者不再掷濒死豁免。",
                "服务器",
            )
        engine.battles.kick(rid)
        return {"ok": True}

    @routes.post("/api/rooms/{rid}/battle/care/finish")
    async def finish_care(rid: str, member=Depends(actor)):
        room = room_for(rid, member, host=True)
        if not tactical.enabled(room) or not (room.get("combat") or {}).get("care_mode") or tactical.dying(room):
            raise HTTPException(409, "请先让所有濒死队友稳定或恢复HP")
        engine.battles.interrupt(rid)
        with store.edit(rid) as room:
            if tactical.dying(room):
                raise HTTPException(409, "仍有濒死队友")
            room.update(busy=False, activity="", run_id=None, error="")
            dnd._execute(room, {"op": "end_combat"})
            room["combat"].update(outcome="victory", care_mode=False)
        engine.battles.kick(rid)
        return {"ok": True}

    @routes.post("/api/rooms/{rid}/battle/retry")
    async def retry(rid: str, member=Depends(actor)):
        room_for(rid, member, host=True)
        with store.edit(rid) as room:
            if room["busy"]:
                raise HTTPException(409, "当前请求仍在进行")
            room["error"] = ""
            room["paused"] = False
        engine.battles.kick(rid)
        return dict(ok=True)

    # Main app exposes play/recovery endpoints, never laboratory fixture controls.
    if not laboratory:
        fixture_paths = {
            "/api/rooms/{rid}/battle/template",
            "/api/rooms/{rid}/battle/legacy-template",
            "/api/rooms/{rid}/battle/rehearse",
            "/api/rooms/{rid}/battle/generate",
            "/api/rooms/{rid}/battle/example",
        }
        routes.routes[:] = [
            route for route in routes.routes if route.path not in fixture_paths
        ]
    return routes
