"""Campaign member endpoints for the current combat service."""

import hashlib

from fastapi import APIRouter, Depends, HTTPException, Query

from . import party, session
from .interface import Command, preview_area, route_rows, view


def router(store, actor, room_for, engine):
    routes = APIRouter(prefix="/api/rooms/{rid}/combat-v2")

    @routes.get("")
    async def state(rid: str, member=Depends(actor)):
        room = room_for(rid, member)
        if (
            not room.get("combat_v2")
            or room.get("combat", {}).get("kernel") != session.VERSION
        ):
            raise HTTPException(404, "没有新版战斗")
        return view(room, session.load(room), f"player:{member}")

    @routes.get("/routes")
    async def routes_for_altitude(
        rid: str, altitude: int = Query(ge=0, le=300), member=Depends(actor)
    ):
        room = room_for(rid, member)
        if not party.active(room) or room["busy"] or room["paused"]:
            raise HTTPException(409, "战斗尚未就绪")
        state = session.load(room)
        if state.decision or session.reserve_controller(state, room) != f"player:{member}":
            raise HTTPException(403, "当前回合由其他角色控制")
        from .actions import can_fly, check_move

        try:
            check_move(session.engine().context(state), state.current, None)
            if altitude and not can_fly(state.current):
                raise ValueError("当前单位无法飞行")
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None
        return dict(
            revision=state.revision,
            reachable=route_rows(state, state.current, altitude),
        )

    @routes.post("/command")
    async def command(rid: str, data: Command, member=Depends(actor)):
        room_for(rid, member)
        try:
            data.validate_operation()
            fingerprint = hashlib.sha256(data.model_dump_json().encode()).hexdigest()
            key = f"combat-v2:{member}:{fingerprint}"
            with store.edit(rid) as room:
                if member not in room["members"]:
                    raise HTTPException(403, "没有此战役的操作权限")
                if key in room["requests"]:
                    return room["requests"][key]
                outcome = session.execute(room, f"player:{member}", data)
                result = dict(ok=True, revision=outcome.state.revision)
                room["requests"][key] = result
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from None
        except (KeyError, ValueError) as exc:
            raise HTTPException(409, str(exc)[:300]) from None
        engine.battles.kick(rid)
        return result

    @routes.post("/area-preview")
    async def area_preview(rid: str, data: Command, member=Depends(actor)):
        room = room_for(rid, member)
        if not party.active(room) or room["busy"] or room["paused"]:
            raise HTTPException(409, "战斗尚未就绪")
        state = session.load(room)
        if state.decision or session.reserve_controller(state, room) != f"player:{member}":
            raise HTTPException(403, "当前回合由其他角色控制")
        if data.encounter_id != state.id or data.revision != state.revision:
            raise HTTPException(409, "战场已更新，请重新选择落点")
        try:
            data.validate_operation()
            if data.op != "act":
                raise ValueError("请选择需要预览的法术")
            cells = preview_area(state, data.intent)
        except ValueError as exc:
            raise HTTPException(409, str(exc)[:300]) from None
        return dict(cells=cells)

    return routes
