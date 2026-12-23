"""Persistent merchants, server quotes and source-deduplicated rewards."""

import copy
import time
import re
from . import inventory as inv, item_catalog as catalog
from .store import uid, emit


def register_item(room, args):
    ref = args.get("ref", "")
    if not isinstance(ref, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,60}", ref):
        raise ValueError("自定义物品需要稳定ref")
    key = "custom-" + ref
    allowed = {
        "ref",
        "name",
        "description",
        "base_price_cp",
        "unit_weight_g",
        "unit_bulk",
        "stack_max",
        "equipment_slots",
        "requires_attunement",
    }
    if set(args) - allowed:
        raise ValueError("自定义物品不支持任意效果或属性脚本")
    name = args.get("name", "")
    if not isinstance(name, str) or not name.strip() or len(name) > 120:
        raise ValueError("物品名称无效")
    price = args.get("base_price_cp")
    if price is not None:
        inv.integer(price, 0, 100000000)
    weight = inv.integer(args.get("unit_weight_g", 0), 0, 1000000)
    bulk = inv.integer(args.get("unit_bulk", 1000), 0, 80000)
    stack = inv.integer(args.get("stack_max", 1), 1, 10000)
    slots = args.get("equipment_slots", [])
    if not isinstance(slots, list) or any(
        x not in catalog.SLOTS or x in ("body", "main_hand", "off_hand") for x in slots
    ):
        raise ValueError("自定义装备只支持饰品类槽位，武器和护甲须使用规则目录")
    attune = args.get("requires_attunement", False)
    if type(attune) is not bool or (slots or attune) and stack != 1:
        raise ValueError("装备或需同调物品不能堆叠")
    definition = dict(
        id=key,
        name=name,
        description=str(args.get("description", ""))[:2000],
        kind="accessory" if slots else "quest",
        base_price_cp=price,
        tradeable=price is not None,
        unit_weight_g=weight,
        unit_bulk=bulk,
        stack_max=stack,
        icon="gem" if slots else "package",
        equipment_slots=slots,
        requires_attunement=attune,
    )
    existing = room.setdefault("custom_items", {}).get(key)
    if existing and existing != definition:
        raise ValueError("已有物品定义不能被静默改价或改变重量，请使用新的ref")
    room["custom_items"][key] = definition
    return dict(definition_id=key, definition=definition)


def record_quest(room, args):
    ref = args.get("quest_ref")
    name = args.get("name")
    if (
        not isinstance(ref, str)
        or not re.fullmatch("[a-zA-Z0-9_-]{1,80}", ref)
        or not isinstance(name, str)
        or not 1 <= len(name) <= 120
    ):
        raise ValueError("任务需要稳定ref和名称")
    terms = quest_reward_terms(room, args["reward"]) if "reward" in args else None
    quests = room.setdefault("quests", {})
    quest = quests.get(ref)
    if quest is None:
        quest = quests[ref] = dict(id=uid(), ref=ref, name=name, status="active")
    if terms is not None:
        if "reward" in quest and quest["reward"] != terms:
            raise ValueError("同一任务已登记约定奖励，不能覆盖")
        quest["reward"] = terms
    return copy.deepcopy(quest)


def quest_reward_terms(room, raw):
    if not isinstance(raw, dict) or set(raw) - {"trigger", "items_each", "allocations", "xp_each"}:
        raise ValueError("约定奖励格式无效")
    trigger = raw.get("trigger")
    if trigger not in ("completion", "delivery"):
        raise ValueError("约定奖励需要指定发放时机 completion 或 delivery")

    def lines(items):
        if not isinstance(items, list) or not 1 <= len(items) <= 50:
            raise ValueError("约定奖励需要 1—50 项物品")
        amounts = {}
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get("definition_id"), str):
                raise ValueError("约定奖励物品格式无效")
            key = item["definition_id"]
            inv.definition(room, key)
            amounts[key] = inv.integer(amounts.get(key, 0) + inv.integer(item.get("quantity")))
        return [dict(definition_id=key, quantity=amount) for key, amount in sorted(amounts.items())]

    terms = dict(trigger=trigger)
    if "items_each" in raw and "allocations" in raw:
        raise ValueError("约定奖励的逐人同额和指定分配二选一")
    if "items_each" in raw:
        terms["items_each"] = lines(raw["items_each"])
    if "allocations" in raw:
        allocations = raw["allocations"]
        party = {c["id"] for c in room["characters"] if not c.get("dnd", {}).get("npc")}
        if not isinstance(allocations, list) or not 1 <= len(allocations) <= len(party):
            raise ValueError("约定奖励需要有效的队员分配清单")
        recipients = {}
        for entry in allocations:
            recipient = entry.get("recipient_id") if isinstance(entry, dict) else None
            if not isinstance(recipient, str) or recipient not in party or recipient in recipients:
                raise ValueError("约定奖励的接收者必须为不同的本队角色")
            recipients[recipient] = lines(entry.get("items"))
        terms["allocations"] = [dict(recipient_id=cid, items=items) for cid, items in sorted(recipients.items())]
    if "xp_each" in raw:
        terms["xp_each"] = inv.integer(raw["xp_each"], 1, 1000000)
    if len(terms) == 1:
        raise ValueError("约定奖励至少需要物品、货币或经验之一")
    return terms


def complete_quest(room, args):
    q = room.get("quests", {}).get(args.get("quest_ref"))
    if not q:
        raise ValueError("未知任务，请先record_quest记录")
    q["status"] = "completed"
    result = copy.deepcopy(q)
    if q.get("reward", {}).get("trigger") == "completion":
        if payout := pay_quest_reward(room, q):
            result["payout"] = payout
    return result


def pay_quest_reward(room, quest):
    """Pay saved terms once, after the agreed completion or separate delivery."""
    from . import progression

    terms = quest.get("reward")
    if quest["status"] != "completed" or not terms:
        raise ValueError("发放约定奖励需要已完成且登记了奖励的任务")
    source = dict(type="quest", id=quest["id"])
    key = reward_source(room, source)
    reason = f"任务报酬：{quest['name']}"
    receipt = {}
    if ("allocations" in terms or "items_each" in terms) and key not in room.get("reward_ledger", {}):
        allocations = terms.get("allocations")
        if allocations is None:
            allocations = [dict(recipient_id=c["id"], items=terms["items_each"])
                           for c in room["characters"] if not c.get("dnd", {}).get("npc")]
        receipt["items"] = grant_rewards(room, dict(source=source, allocations=allocations, reason=reason),
                                         from_quest_terms=True)
    if "xp_each" in terms and key not in room.get("experience_ledger", {}):
        receipt["experience"] = progression.grant_experience(
            room, dict(source=source, xp_each=terms["xp_each"], reason=reason), from_quest_terms=True,
        )
    return dict(source=source, **receipt) if receipt else None


def promised_reward(room, source):
    if source.get("type") == "quest":
        return next((q.get("reward", {}) for q in room.get("quests", {}).values()
                     if q["id"] == source["id"]), {})
    return {}


def reward_source(room, source):
    if not isinstance(source, dict):
        raise ValueError("奖励需要可验证的来源")
    kind, ref = source.get("type"), source.get("id")
    if not isinstance(ref, str) or not 1 <= len(ref) <= 100:
        raise ValueError("奖励来源ID无效")
    if kind == "battle":
        battle = room.get("combat") or {}
        if (
            battle.get("encounter_id") != ref
            or battle.get("active")
            or battle.get("outcome") != "victory"
        ):
            raise ValueError("战斗奖励必须引用当前已胜利结束的遭遇")
    elif kind == "quest":
        if not any(
            q["id"] == ref and q["status"] == "completed"
            for q in room.get("quests", {}).values()
        ):
            raise ValueError("任务奖励需要已完成的任务ID")
    else:
        raise ValueError("奖励来源仅支持battle或quest")
    return kind + ":" + ref


def grant_rewards(room, args, *, from_quest_terms=False):
    inv.ensure_room(room)
    source = args.get("source", {})
    key = reward_source(room, source)
    ledger = room.get("reward_ledger", {})
    if key in ledger:
        return copy.deepcopy(ledger[key]) | dict(duplicate=True)
    if not from_quest_terms and {"allocations", "items_each"} & promised_reward(room, source).keys():
        raise ValueError("任务物品及货币奖励已登记，由服务器按约定发放")
    batch = "allocations" in args
    allocations = args["allocations"] if batch else [args]
    if batch and (
        {"recipient_id", "items"} & args.keys()
        or not isinstance(allocations, list)
        or not 1 <= len(allocations) <= len(room["characters"])
    ):
        raise ValueError("请提交一份完整的队伍奖励分配清单")
    party = {member["id"] for member in room["characters"]}
    recipients = set()
    prepared = []
    for allocation in allocations:
        if not isinstance(allocation, dict):
            raise ValueError("奖励分配格式无效")
        recipient = allocation.get("recipient_id")
        if not isinstance(recipient, str) or recipient in recipients or (
            batch and recipient not in party
        ):
            raise ValueError("奖励接收者必须是本队角色，且每人只能出现一次")
        character = inv.character(room, recipient)
        prepared.append((character, _reward_items(room, allocation.get("items"))))
        recipients.add(recipient)

    reason = str(args.get("reason", ""))[:500]
    results = [
        _deliver_reward(room, character, bag, source, reason)
        for character, bag in prepared
    ]
    result = (
        dict(source=source, reason=reason, allocations=results) if batch else results[0]
    )
    room.setdefault("reward_ledger", {})[key] = result
    return result


def _reward_items(room, lines):
    if not isinstance(lines, list) or not 1 <= len(lines) <= 50:
        raise ValueError("奖励需要1—50种物品")
    bag = []
    for line in lines:
        if not isinstance(line, dict) or not isinstance(line.get("definition_id"), str):
            raise ValueError("奖励物品格式无效")
        inv.add(room, bag, line["definition_id"], inv.integer(line.get("quantity")))
    return bag


def _deliver_reward(room, c, bag, source, reason):
    before = inv.measure(room, c)
    pending = []
    for i in bag:
        trial = copy.deepcopy(inv.items(c))
        try:
            inv.add(room, inv.items(c), i["definition_id"], i["quantity"], i)
            inv.capacity(room, c, before)
        except ValueError:
            c["dnd"]["inventory"] = trial
            pending.append(i)
    pending_id = None
    if pending:
        pending_id = uid()
        room.setdefault("pending_rewards", {})[pending_id] = dict(
            id=pending_id, source=source, recipient_id=c["id"], items=pending
        )
    inv.touch(c)
    inv.sync(room, c)
    result = dict(
        source=source,
        recipient_id=c["id"],
        items=copy.deepcopy(bag),
        pending_reward_id=pending_id,
        reason=reason,
    )
    emit(
        room,
        "reward",
        c["name"]
        + " 获得奖励："
        + "、".join(i["name"] + "×" + str(i["quantity"]) for i in bag)
        + ("，部分物品待领取" if pending else ""),
        "DM",
        result=copy.deepcopy(result),
    )
    return result


def claim_reward(room, args):
    entry = room.get("pending_rewards", {}).get(args.get("reward_id"))
    if not entry:
        raise ValueError("待领取奖励不存在或已领完")
    c = inv.character(room, args.get("actor_id"))
    item = next((i for i in entry["items"] if i["id"] == args.get("item_id")), None)
    if not item:
        raise ValueError("待领取物品已变化")
    n = inv.integer(args.get("quantity"))
    before = inv.measure(room, c)
    if n > item["quantity"]:
        raise ValueError("待领取数量不足")
    inv.add(room, inv.items(c), item["definition_id"], n, item)
    inv.capacity(room, c, before)
    item["quantity"] -= n
    entry["items"] = [i for i in entry["items"] if i["quantity"]]
    if not entry["items"]:
        room["pending_rewards"].pop(entry["id"])
    inv.touch(c)
    inv.sync(room, c)
    emit(
        room,
        "inventory",
        c["name"] + " 领取战利品",
        "系统",
        item_name=item["name"],
        quantity=n,
    )
    return dict(claimed=n)


def open_trade(room, args):
    from . import dnd2024 as dnd

    inv.ensure_room(room)
    if dnd.active(room):
        raise ValueError("战斗中不能与商人交易")
    actor = inv.character(room, args.get("actor_id"))
    autonomous = room.get("theater") and room.get("host") == "theater" and actor["mode"] == "ai"
    if not autonomous and (actor["mode"] != "human" or actor.get("owner") is None):
        raise ValueError("请为提出交易的真人角色打开交易")
    ref = args.get("merchant_ref")
    name = args.get("merchant_name", "商人")
    if not isinstance(ref, str) or not re.fullmatch("[a-zA-Z0-9_-]{1,80}", ref):
        raise ValueError("商人需要稳定merchant_ref")
    if not isinstance(name, str) or not 1 <= len(name) <= 120:
        raise ValueError("商人名称无效")
    merchants = room.setdefault("merchants", {})
    if ref not in merchants:
        stock = args.get("initial_stock", [])
        if not isinstance(stock, list) or len(stock) > 100:
            raise ValueError("商人初始库存过多")
        bag = []
        for line in stock:
            inv.add(
                room, bag, line.get("definition_id"), inv.integer(line.get("quantity"))
            )
        merchants[ref] = dict(ref=ref, name=name, items=bag, revision=0)
    current = room.get("pending_trade")
    if current and current["status"] == "open":
        if current["merchant_ref"] == ref and current["actor_id"] == actor["id"]:
            return dict(waiting_for_trade=True, trade_id=current["id"])
        raise ValueError("请先完成或关闭当前交易")
    offer = dict(
        id=uid(),
        merchant_ref=ref,
        actor_id=actor["id"],
        status="open",
        created_at=time.time(),
    )
    room["pending_trade"] = offer
    emit(
        room,
        "trade",
        merchants[ref]["name"] + " 同意交易，等待选择商品。",
        "DM",
        trade_id=offer["id"],
    )
    return dict(waiting_for_trade=True, trade_id=offer["id"])


def trade_state(room):
    trade = room.get("pending_trade")
    if not trade or trade["status"] != "open":
        return None
    m = room["merchants"][trade["merchant_ref"]]
    return copy.deepcopy(trade) | dict(
        merchant=copy.deepcopy(m), merchant_balance_cp=inv.balance(room, m["items"])
    )


def require_trade(room, key):
    from . import dnd2024 as dnd

    trade = room.get("pending_trade")
    if not trade or trade["id"] != key or trade["status"] != "open" or dnd.active(room):
        raise ValueError("交易已关闭或场景已变化")
    return trade, room["merchants"][trade["merchant_ref"]]


def selection(room, bag, lines, character=None):
    if not isinstance(lines, list) or len(lines) > 100:
        raise ValueError("交易选择无效")
    chosen = []
    total = 0
    seen = set()
    for line in lines:
        key = line.get("item_id")
        n = inv.integer(line.get("quantity"))
        i = next((i for i in bag if i["id"] == key), None)
        if key in seen or not i or n > i["quantity"]:
            raise ValueError("交易库存已变化或物品重复")
        seen.add(key)
        d = inv.definition(room, i["definition_id"])
        if (
            d["kind"] == "currency"
            or not d["tradeable"]
            or i.get("trade_forbidden")
            or d["base_price_cp"] is None
            or i.get("attuned")
            or i.get("bound_to")
            or i.get("identified") is False
        ):
            raise ValueError("该物品不能交易")
        if character and inv.equipped(character, key):
            raise ValueError("请先卸下装备再出售")
        total += d["base_price_cp"] * n
        chosen.append(dict(item_id=key, quantity=n, definition_id=i["definition_id"]))
    return chosen, total


def quote(room, args):
    trade, m = require_trade(room, args.get("trade_id"))
    c = inv.character(room, trade["actor_id"])
    buys, buy = selection(room, m["items"], args.get("buy", []))
    sells, sell = selection(room, inv.items(c), args.get("sell", []), c)
    if not buys and not sells:
        raise ValueError("请先选择要购买或出售的物品")
    delta = buy - sell
    player_balance = inv.balance(room, inv.items(c))
    merchant_balance = inv.balance(room, m["items"])
    if delta > player_balance:
        raise ValueError("角色货币不足，无法补齐差价")
    if -delta > merchant_balance:
        raise ValueError("商人现金不足，请调整出售数量")
    q = dict(
        id=uid(),
        trade_id=trade["id"],
        actor_id=c["id"],
        inventory_revision=c["dnd"]["inventory_revision"],
        merchant_revision=m["revision"],
        buy=buys,
        sell=sells,
        buy_cp=buy,
        sell_cp=sell,
        player_pays_cp=delta,
        expires_at=time.time() + 300,
    )
    # Check receiving capacity against the exact settlement, then discard trial state.
    probe = copy.deepcopy(room)
    apply_quote(probe, q, check_revision=False)
    room["trade_quotes"] = {q["id"]: q}
    return copy.deepcopy(q)


def apply_quote(room, q, check_revision=True):
    trade, m = require_trade(room, q["trade_id"])
    c = inv.character(room, q["actor_id"])
    if check_revision and (
        q["expires_at"] < time.time()
        or q["inventory_revision"] != c["dnd"]["inventory_revision"]
        or q["merchant_revision"] != m["revision"]
    ):
        raise ValueError("报价已过期或库存变化，请重新报价")
    # Recompute prices/ownership even for a persisted quote.
    buys, buy = selection(room, m["items"], q["buy"])
    sells, sell = selection(room, inv.items(c), q["sell"], c)
    delta = buy - sell
    old = inv.measure(room, c)
    pb = inv.balance(room, inv.items(c))
    mb = inv.balance(room, m["items"])
    if pb - delta < 0 or mb + delta < 0:
        raise ValueError("成交资金不足")
    for line in sells:
        i = copy.deepcopy(inv.find(c, line["item_id"]))
        i.pop("origin", None)
        inv.remove(c, i["id"], line["quantity"])
        inv.add(room, m["items"], i["definition_id"], line["quantity"], i)
    for line in buys:
        i = next(i for i in m["items"] if i["id"] == line["item_id"])
        copy_item = copy.deepcopy(i)
        copy_item.pop("origin", None)
        i["quantity"] -= line["quantity"]
        inv.add(room, inv.items(c), i["definition_id"], line["quantity"], copy_item)
    m["items"][:] = [i for i in m["items"] if i["quantity"]]
    inv.set_balance(room, inv.items(c), pb - delta)
    inv.set_balance(room, m["items"], mb + delta)
    inv.capacity(room, c, old)
    inv.touch(c)
    inv.sync(room, c)
    m["revision"] += 1
    trade["status"] = "completed"
    room.pop("trade_quotes", None)
    return dict(trade_id=trade["id"], buy_cp=buy, sell_cp=sell, player_pays_cp=delta)


def commit(room, args):
    q = room.get("trade_quotes", {}).get(args.get("quote_id"))
    if not q:
        raise ValueError("报价不存在，请重新报价")
    result = apply_quote(room, q)
    emit(room, "trade", "交易完成，双方物品与货币已结算。", "系统", result=result)
    return result


def close(room, args):
    trade, _ = require_trade(room, args.get("trade_id"))
    trade["status"] = "closed"
    room.pop("trade_quotes", None)
    emit(room, "trade", "交易已关闭，未确认的选择没有成交。", "系统")
    return dict(closed=True)


def restore_state(fresh, source):
    """Restore game assets only; quotations and open UI sessions are never trusted."""
    custom = source.get("custom_items", {})
    if not isinstance(custom, dict) or len(custom) > 300:
        raise ValueError("自定义物品目录无效")
    fresh["custom_items"] = {}
    for key, d in custom.items():
        if (
            not isinstance(key, str)
            or not key.startswith(("custom-", "legacy-"))
            or not isinstance(d, dict)
            or d.get("id") != key
        ):
            raise ValueError("自定义物品ID无效")
        if (
            d.get("kind") not in ("quest", "accessory")
            or d.get("use_effect")
            or d.get("weapon_id")
            or d.get("armor_id")
        ):
            raise ValueError("自定义物品不能注入自动规则效果")
        if not isinstance(d.get("name"), str) or not 1 <= len(d["name"]) <= 120:
            raise ValueError("物品名称无效")
        if d.get("base_price_cp") is not None:
            inv.integer(d["base_price_cp"], 0, 100000000)
        inv.integer(d.get("unit_weight_g"), 0, 1000000)
        inv.integer(d.get("unit_bulk"), 0, 80000)
        inv.integer(d.get("stack_max"), 1, 10000)
        slots = d.get("equipment_slots")
        if (
            not isinstance(slots, list)
            or len(set(slots)) != len(slots)
            or any(
                s not in catalog.SLOTS or s in ("body", "main_hand", "off_hand")
                for s in slots
            )
        ):
            raise ValueError("自定义槽位无效")
        if (
            type(d.get("tradeable")) is not bool
            or type(d.get("requires_attunement")) is not bool
            or (slots or d["requires_attunement"])
            and d["stack_max"] != 1
        ):
            raise ValueError("物品属性无效")
        if d["tradeable"] and d["base_price_cp"] is None:
            raise ValueError("缺少物品价格")
        fresh["custom_items"][key] = {
            k: copy.deepcopy(d[k])
            for k in (
                "id",
                "name",
                "kind",
                "base_price_cp",
                "unit_weight_g",
                "unit_bulk",
                "stack_max",
                "equipment_slots",
                "tradeable",
                "requires_attunement",
            )
        }
        fresh["custom_items"][key].update(
            icon="gem" if slots else "package",
            description=str(d.get("description", ""))[:2000],
        )
    inv.ensure_room(fresh)
    inv.validate(fresh)
    party = {c["id"] for c in fresh["characters"]}
    ids = {i["id"] for c in fresh["characters"] for i in inv.items(c)}

    def bag(raw):
        if not isinstance(raw, list) or len(raw) > 1000:
            raise ValueError("库存记录过多")
        result = []
        for item in raw:
            if (
                not isinstance(item, dict)
                or not isinstance(item.get("id"), str)
                or not 1 <= len(item["id"]) <= 100
                or item["id"] in ids
            ):
                raise ValueError("物品实例ID重复或无效")
            definition = inv.definition(fresh, item.get("definition_id"))
            inv.integer(item.get("quantity"), 1, definition["stack_max"])
            ids.add(item["id"])
            if (
                type(item.get("attuned", False)) is not bool
                or type(item.get("identified", True)) is not bool
            ):
                raise ValueError("物品状态无效")
            copy_item = copy.deepcopy(item)
            copy_item["name"] = definition["name"]
            result.append(copy_item)
        return result

    fresh["quests"] = {}
    quests = source.get("quests", {})
    if not isinstance(quests, dict) or len(quests) > 1000:
        raise ValueError("任务记录无效")
    for ref, q in quests.items():
        if (
            not re.fullmatch("[a-zA-Z0-9_-]{1,80}", ref)
            or not isinstance(q.get("id"), str)
            or not isinstance(q.get("name"), str)
            or q.get("status") not in ("active", "completed")
        ):
            raise ValueError("任务记录无效")
        fresh["quests"][ref] = dict(
            id=q["id"], ref=ref, name=q["name"][:120], status=q["status"]
        )
        if "reward" in q:
            fresh["quests"][ref]["reward"] = quest_reward_terms(fresh, q["reward"])
    fresh["merchants"] = {}
    merchants = source.get("merchants", {})
    if not isinstance(merchants, dict) or len(merchants) > 100:
        raise ValueError("商人记录过多")
    for ref, m in merchants.items():
        if not re.fullmatch("[a-zA-Z0-9_-]{1,80}", ref) or not isinstance(
            m.get("name"), str
        ):
            raise ValueError("商人记录无效")
        fresh["merchants"][ref] = dict(
            ref=ref, name=m["name"][:120], items=bag(m["items"]), revision=0
        )
    fresh["pending_rewards"] = {}
    pending = source.get("pending_rewards", {})
    if not isinstance(pending, dict) or len(pending) > 1000:
        raise ValueError("待领奖励记录过多")
    for key, r in pending.items():
        if not isinstance(key, str) or r.get("recipient_id") not in party:
            raise ValueError("奖励接收者无效")
        fresh["pending_rewards"][key] = dict(
            id=key,
            source=copy.deepcopy(r.get("source", {})),
            recipient_id=r["recipient_id"],
            items=bag(r["items"]),
        )
    ledger = source.get("reward_ledger", {})
    if not isinstance(ledger, dict) or len(ledger) > 2000:
        raise ValueError("奖励台账过多")
    for key, r in ledger.items():
        src = r.get("source", {})
        allocations = r.get("allocations", [r])
        if (
            src.get("type") not in ("battle", "quest")
            or not isinstance(src.get("id"), str)
            or key != src["type"] + ":" + src["id"]
            or not isinstance(allocations, list)
            or not 1 <= len(allocations) <= len(party)
            or any(
                not isinstance(allocation, dict)
                or not isinstance(allocation.get("recipient_id"), str)
                or allocation["recipient_id"] not in party
                for allocation in allocations
            )
            or len({allocation["recipient_id"] for allocation in allocations})
            != len(allocations)
        ):
            raise ValueError("奖励台账来源无效")
    fresh["reward_ledger"] = copy.deepcopy(ledger)
    # On import, any old shop window/quote closes. Stock and money remain intact.
    fresh.pop("pending_trade", None)
    fresh.pop("trade_quotes", None)
