"""Authenticated inventory commands, strict ownership, optimistic revisions and idempotency."""

import copy
from fastapi import APIRouter, Depends, HTTPException
from . import inventory as inv, commerce, dnd2024 as dnd
from .combat_v2.party import active as combat_v2_active
from .dnd_api import Command


def router(store, actor, room_for, engine):
    routes = APIRouter()

    @routes.get("/api/rooms/{rid}/inventory")
    async def view(rid: str, member=Depends(actor)):
        room = room_for(rid, member)
        if room.get("ruleset") != dnd.RULESET:
            raise HTTPException(409, "请先启用D&D 2024规则")
        if any(
            c.get("dnd", {}).get("inventory_version") != 1 for c in room["characters"]
        ):
            with store.edit(rid) as live:
                inv.ensure_room(live)
            room = room_for(rid, member)
        return dict(
            definitions=inv.definitions(room),
            slots=inv.catalog.SLOTS,
            characters=[
                inv.view_character(room, c, member) for c in room["characters"]
            ],
            pending_rewards=copy.deepcopy(room.get("pending_rewards", {})),
            trade=commerce.trade_state(room),
            quests=copy.deepcopy(room.get("quests", {})),
        )

    @routes.post("/api/rooms/{rid}/inventory/command")
    async def command(rid: str, data: Command, member=Depends(actor)):
        room_for(rid, member)
        try:
            with store.edit(rid) as room:
                key = member + ":goods:" + data.request_id
                if key in room["requests"]:
                    return room["requests"][key]
                if room.get("ruleset") != dnd.RULESET:
                    raise HTTPException(409, "请先启用D&D 2024规则")
                if combat_v2_active(room):
                    raise HTTPException(409, "新版战斗期间背包仅供查看，战斗结束后可继续操作")
                if room["busy"] or room["paused"]:
                    raise HTTPException(409, "请等待当前结算完成并恢复游戏后操作背包")
                inv.ensure_room(room)
                cmd = copy.deepcopy(data.command)
                op = cmd.get("op")
                c = inv.character(room, cmd.get("actor_id"))
                own = c["owner"] == member and c["mode"] == "human"
                manager = room["host"] == member and c["owner"] is None
                if op == "review_legacy_item":
                    allowed = room["host"] == member
                elif op == "transfer_item":
                    allowed = own or c["mode"] == "ai"
                elif op == "claim_reward":
                    allowed = own or manager
                elif op == "close_trade":
                    allowed = c["owner"] == member or room["host"] == member
                elif op in ("quote_trade", "commit_trade"):
                    allowed = own
                else:
                    allowed = own or manager
                if not allowed:
                    raise HTTPException(
                        403, "只能操作自己的角色；队内真人可转交AI托管角色的物品"
                    )
                if c["mode"] == "ai" and dnd.active(room):
                    raise HTTPException(
                        409,
                        "战斗中由AI自己的回合操作其物品；直接分配AI背包请在非战斗阶段进行",
                    )
                if op == "review_legacy_item":
                    if dnd.active(room):
                        raise ValueError("请在非战斗阶段核对旧物品属性")
                    item = inv.find(c, cmd.get("item_id"))
                    definition = inv.definition(room, item["definition_id"])
                    if not definition["id"].startswith("legacy-"):
                        raise ValueError("规则目录物品不允许改价，请只核对迁移的旧物品")
                    price = cmd.get("base_price_cp")
                    if price is not None:
                        inv.integer(price, 0, 100000000)
                    definition.update(
                        base_price_cp=price,
                        tradeable=price is not None,
                        unit_weight_g=inv.integer(cmd.get("unit_weight_g"), 0, 1000000),
                        unit_bulk=inv.integer(cmd.get("unit_bulk"), 0, 80000),
                        description="旧物品属性已由主持者核对。",
                    )
                    for player in room["characters"]:
                        inv.touch(player)
                        inv.sync(room, player)
                    for merchant in room.get("merchants", {}).values():
                        merchant["revision"] += 1
                    room.pop("trade_quotes", None)
                    from .store import emit

                    emit(
                        room,
                        "inventory",
                        "主持者核对了旧物品：" + definition["name"],
                        "系统",
                    )
                    result = dict(reviewed=True)
                elif op in ("quote_trade", "commit_trade", "close_trade"):
                    trade = room.get("pending_trade") or {}
                    if trade.get("actor_id") != c["id"]:
                        raise ValueError("该交易不属于此角色")
                    result = {
                        "quote_trade": commerce.quote,
                        "commit_trade": commerce.commit,
                        "close_trade": commerce.close,
                    }[op](room, cmd)
                elif op == "claim_reward":
                    if dnd.active(room):
                        raise ValueError("请在战斗结束后领取战利品")
                    result = commerce.claim_reward(room, cmd)
                elif op in inv.OPS:
                    result = inv.command(room, cmd)
                elif op == "attune_item":
                    if dnd.active(room):
                        raise ValueError("同调需要非战斗阶段的短休时间")
                    i = inv.find(c, cmd.get("item_id"))
                    d = inv.definition(room, i["definition_id"])
                    requirement = d.get("attunement_requirement", "")
                    if (
                        requirement
                        and requirement not in ("需同调", "需要同调")
                        and not cmd.get("remove")
                    ):
                        reason = cmd.get("attunement_reason", "")
                        if (
                            room["host"] != member
                            or not isinstance(reason, str)
                            or len(reason.strip()) < 5
                        ):
                            raise ValueError(
                                "此物品有附加同调前提，需主持者核验并填写至少5字理由："
                                + requirement
                            )
                    remove = cmd.get("remove", False)
                    if type(remove) is not bool:
                        raise ValueError("remove需要布尔值")
                    if not d.get("requires_attunement") and not remove:
                        raise ValueError("此物品不需要同调")
                    if inv.equipped(c, i["id"]) and remove:
                        raise ValueError("请先卸下这件装备")
                    if (
                        not remove
                        and sum(bool(x.get("attuned")) for x in inv.items(c)) >= 3
                    ):
                        raise ValueError("最多同调三件物品")
                    if bool(i.get("attuned")) == (not remove):
                        raise ValueError("同调状态未变化")
                    i["attuned"] = not remove
                    room["elapsed_hours"] = room.get("elapsed_hours", 0) + 1
                    inv.touch(c)
                    result = dict(attuned=i["attuned"])
                else:
                    raise ValueError("未知物品操作")
                room["requests"][key] = result
            engine.battles.kick(rid)
            return result
        except (ValueError, KeyError, TypeError, IndexError) as exc:
            raise HTTPException(400, str(exc)[:300] or "物品指令无效") from None

    return routes
