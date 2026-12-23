"""Actor-owned economy choices go through the same transactional operations as the UI."""

import json
from app import commerce, inventory
from app.store import emit
from .recording import encode, fields


def listing(room, items):
    return [
        dict(
            **fields(i, "id name quantity definition_id"),
            price_cp=inventory.definition(room, i["definition_id"]).get(
                "base_price_cp"
            ),
        )
        for i in items
    ]


async def choose(engine, room, actor, prompt, options):
    profile = engine.store.get("profiles", actor["profile_id"])
    if profile.get("demo"):
        return {}
    tool = dict(
        type="function",
        function=dict(
            name="choose_items",
            description="只提交一次，空对象表示保留或不交易",
            parameters=dict(
                type="object",
                properties={
                    key: dict(
                        type="array",
                        items=dict(
                            type="object",
                            properties=dict(
                                item_id=dict(type="string"),
                                quantity=dict(type="integer", minimum=1),
                                **(
                                    {"target_id": dict(type="string")}
                                    if key == "give"
                                    else {}
                                ),
                            ),
                            required=["item_id", "quantity"]
                            + (["target_id"] if key == "give" else []),
                        ),
                    )
                    for key in options
                },
            ),
        ),
    )
    messages = [
        dict(
            role="system",
            content="你负责自己的物品。按队伍需要合理决策。只调用 choose_items。",
        ),
        dict(
            role="user",
            content=encode(
                dict(
                    actor=actor["name"],
                    party=[
                        fields(c, "id role name hp max_hp") for c in room["characters"]
                    ],
                    **prompt,
                )
            ),
        ),
    ]
    result = await engine.complete(
        room["id"], "theater_items", profile, messages, [tool]
    )
    try:
        (call,) = result["tool_calls"]
        answer = json.loads(call["function"]["arguments"])
        if (
            call["function"]["name"] == "choose_items"
            and isinstance(answer, dict)
            and not answer.keys() - set(options)
        ):
            for action, lines in answer.items():
                if not isinstance(lines, list) or len(lines) > 100:
                    raise ValueError()
                for line in lines:
                    if (
                        not isinstance(line, dict)
                        or not isinstance(line.get("item_id"), str)
                        or type(line.get("quantity")) is not int
                        or line["quantity"] < 1
                        or (
                            action == "give"
                            and not isinstance(line.get("target_id"), str)
                        )
                    ):
                        raise ValueError()
            return answer
    except (KeyError, TypeError, ValueError):
        pass
    raise ValueError("物品选择格式无效，未扣除物品")


async def economics(engine, room):
    store, rid = engine.store, room["id"]
    trade = room.get("pending_trade") or {}
    if trade.get("status") == "open":
        c = inventory.character(room, trade["actor_id"])
        _, merchant = commerce.require_trade(room, trade["id"])
        answer = await choose(
            engine,
            room,
            c,
            dict(
                shop=listing(room, merchant["items"]),
                inventory=listing(room, inventory.items(c)),
                money_cp=inventory.balance(room, inventory.items(c)),
                task="按标价交易，buy 从商店购买，sell 出售自己拥有的物品。",
            ),
            ["buy", "sell"],
        )
        with store.edit(rid) as live:
            if answer.get("buy") or answer.get("sell"):
                quote = commerce.quote(live, dict(trade_id=trade["id"], **answer))
                commerce.commit(live, dict(quote_id=quote["id"]))
            else:
                commerce.close(live, dict(trade_id=trade["id"]))
        return True
    if room.get("pending_rewards"):
        pending = next(iter(room["pending_rewards"].values()))
        item = pending["items"][0]
        for c in sorted(
            room["characters"], key=lambda c: c["id"] != pending["recipient_id"]
        ):
            try:
                with store.edit(rid) as live:
                    commerce.claim_reward(
                        live,
                        dict(
                            reward_id=pending["id"],
                            actor_id=c["id"],
                            item_id=item["id"],
                            quantity=item["quantity"],
                        ),
                    )
                return True
            except ValueError:
                continue
        raise ValueError("队伍容量不足，奖励保留在待领取区")
    reward = next(
        (
            e
            for e in room["events"][room.get("loot_cursor", 0) :]
            if e["kind"] == "reward"
        ),
        None,
    )
    if not reward:
        return False
    result = reward["result"]
    c = inventory.character(room, result["recipient_id"])
    budget = {}
    for item in result["items"]:
        key = item["definition_id"]
        budget[key] = budget.get(key, 0) + item["quantity"]
    candidates = [i for i in inventory.items(c) if i["definition_id"] in budget]
    answer = (
        await choose(
            engine,
            room,
            c,
            dict(
                rewards=budget,
                available=listing(room, candidates),
                task="保留或将刚获得的物品分给队友。give 使用 available 中的堆叠 id 和队友 target_id，不超过奖励数量。",
            ),
            ["give"],
        )
        if candidates
        else {}
    )
    with store.edit(rid) as live:
        for line in answer.get("give", []):
            item = inventory.find(inventory.character(live, c["id"]), line["item_id"])
            key = item["definition_id"]
            if key not in budget or line["quantity"] > budget[key]:
                raise ValueError("分配超过本次奖励")
            budget[key] -= line["quantity"]
            inventory.command(
                live,
                dict(
                    op="transfer_item",
                    actor_id=c["id"],
                    item_id=item["id"],
                    target_id=line["target_id"],
                    quantity=line["quantity"],
                ),
            )
        live["loot_cursor"] = reward["seq"]
    return True


def intervene(room, data):
    """Accept one validated table choice, never arbitrary room state."""
    from app import rule_decisions
    from app.combat_v2 import party, session
    from app.combat_v2.interface import Command

    if not isinstance(data, dict) or data.get("revision") != room["revision"]:
        raise ValueError("请使用 summary.json 的最新 revision")
    if party.active(room):
        state = session.load(room)
        command = Command.model_validate(data.get("command"))
        command.validate_operation()
        session.execute(room, session.reserve_controller(state, room), command)
        room["combat_v2"].pop("turn_plan", None)
    elif pending := rule_decisions.pending(room):
        window = pending["window"]
        actor = inventory.character(room, window["actor_id"])
        rule_decisions.answer(
            room,
            room["host"],
            dict(
                window_id=data.get("window_id"),
                expected_revision=room["revision"],
                control_version=actor["control_version"],
                choice=data.get("choice"),
                selections=data.get("selections", []),
            ),
        )
    elif data.get("close_trade") and data["close_trade"] == (
        room.get("pending_trade") or {}
    ).get("id"):
        commerce.close(room, dict(trade_id=data["close_trade"]))
    else:
        raise ValueError("当前没有匹配的战斗、规则或交易窗口")
    emit(room, "rule", "主持已介入本步。", operation="director_choice")
