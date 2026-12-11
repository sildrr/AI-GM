"""Owned item instances, equipment and consumables. Mutations require Store.edit."""

import copy
import hashlib
from decimal import Decimal
from . import item_catalog as catalog
from .store import uid, emit

OPS = {
    "equip_item",
    "unequip_item",
    "split_item",
    "merge_items",
    "transfer_item",
    "use_item",
    "claim_reward",
}


def integer(value, low=1, high=10000):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"数量须为{low}—{high}整数")
    return value


def definitions(room):
    return catalog.DEFINITIONS | room.get("custom_items", {})


def definition(room, key):
    d = definitions(room).get(key)
    if not d:
        raise ValueError("未知物品定义，请先查询物品目录")
    return d


def character(room, key):
    c = next(
        (
            c
            for c in room["characters"]
            + room.get("rule_runtime", {}).get("entities", [])
            if c["id"] == key
        ),
        None,
    )
    if not c:
        raise ValueError("物品必须属于本队角色")
    return c


def items(c):
    return c["dnd"]["inventory"]


def find(c, key):
    item = next((i for i in items(c) if i["id"] == key), None)
    if not item:
        raise ValueError("未持有该物品，或物品状态已变化")
    return item


def equipped(c, key):
    return key in c["dnd"].get("equipment_slots", {}).values()


def merge_key(i):
    return (
        i["definition_id"],
        bool(i.get("attuned")),
        str(i.get("bound_to", "")),
        str(i.get("war_bond", "")),
        i["id"] if i.get("war_bond") else "",
        str(i.get("charges", "")),
        i.get("expires_at"),
        i.get("temp_hp_grant"),
        bool(i.get("identified", True)),
        str(i.get("custom_name", "")),
        str(i.get("conjured_by", "")),
        bool(i.get("trade_forbidden", False)),
    )


def add(room, destination, key, quantity, template=None):
    integer(quantity)
    d = definition(room, key)
    if d.get("abstract_variant"):
        raise ValueError(
            "该物品是通用变体，请先选择具体武器或护甲定义，不能直接发放模板"
        )
    template = template or {}
    sample = dict(
        id=uid(),
        definition_id=key,
        name=d["name"],
        quantity=quantity,
        attuned=False,
        identified=True,
    )
    sample.update(
        {
            k: copy.deepcopy(template[k])
            for k in (
                "attuned",
                "bound_to",
                "war_bond",
                "charges",
                "expires_at",
                "temp_hp_grant",
                "identified",
                "custom_name",
                "origin",
                "conjured_by",
                "trade_forbidden",
            )
            if k in template
        }
    )
    if sample.get("war_bond"):
        if quantity != 1 or not isinstance(template.get("id"), str):
            raise ValueError("联结武器必须保留单件实例")
        sample["id"] = template["id"]
    remaining = quantity
    created = []
    excluded = {
        key
        for c in room.get("characters", [])
        if c.get("dnd", {}).get("inventory") is destination
        for key in c["dnd"].get("equipment_slots", {}).values()
    }
    for item in destination:
        if (
            item["id"] not in excluded
            and merge_key(item) == merge_key(sample)
            and item["quantity"] < d["stack_max"]
        ):
            n = min(remaining, d["stack_max"] - item["quantity"])
            item["quantity"] += n
            remaining -= n
            created.append(item["id"])
            if not remaining:
                return created
    while remaining:
        n = min(remaining, d["stack_max"])
        i = copy.deepcopy(sample)
        i.update(id=sample["id"] if sample.get("war_bond") else uid(), quantity=n)
        destination.append(i)
        created.append(i["id"])
        remaining -= n
    if len(destination) > 1000:
        raise ValueError("物品堆叠超过1000组，请先整理背包")
    return created


def remove(c, key, quantity):
    integer(quantity)
    i = find(c, key)
    form = c["dnd"].get("rule_form")
    if (
        form
        and form["equipment"] == "merge"
        and key in form["original"].get("equipment_slots", {}).values()
    ):
        raise ValueError("装备已融入形态，不能转交或消耗")
    if quantity > i["quantity"]:
        raise ValueError("物品数量不足")
    if equipped(c, key):
        raise ValueError("请先卸下装备再转交、出售或拆分")
    if i.get("attuned") or i.get("bound_to"):
        raise ValueError("请先结束同调或解除绑定")
    i["quantity"] -= quantity
    if not i["quantity"]:
        items(c).remove(i)
    return i


def touch(c):
    c["dnd"]["inventory_revision"] = c["dnd"].get("inventory_revision", 0) + 1


def ensure_character(room, c):
    s = c.get("dnd")
    if not s or s.get("npc") or s.get("inventory_version") == 1:
        return False
    old = copy.deepcopy(s.get("inventory", []))
    oldgp = s.get("currency_gp", 0)
    s.update(
        inventory=[], inventory_version=1, inventory_revision=0, equipment_slots={}
    )
    aliases = {d["name"]: key for key, d in catalog.DEFINITIONS.items()}
    aliases.update(
        {"Potion of Healing": "potion-of-healing", "治疗药水": "potion-of-healing"}
    )
    for olditem in old:
        if not olditem.get("quantity"):
            continue
        key = olditem.get("definition_id") or aliases.get(olditem["name"].strip())
        if not key:
            candidate = olditem["name"].strip().lower().replace(" ", "-")
            if candidate in catalog.DEFINITIONS:
                key = candidate
        if not key:
            key = "legacy-" + hashlib.sha256(olditem["name"].encode()).hexdigest()[:16]
            room.setdefault("custom_items", {}).setdefault(
                key,
                dict(
                    id=key,
                    name=olditem["name"][:120],
                    kind="quest",
                    base_price_cp=None,
                    unit_weight_g=0,
                    unit_bulk=0,
                    stack_max=10000,
                    icon="package",
                    equipment_slots=[],
                    tradeable=False,
                    requires_attunement=False,
                    description="旧物品：价格、重量和容量待主持确认。",
                ),
            )
        add(room, s["inventory"], key, integer(olditem["quantity"]), olditem)
    if oldgp and any(
        definition(room, i["definition_id"])["kind"] == "currency"
        for i in s["inventory"]
    ):
        s["legacy_currency_gp"] = oldgp
        oldgp = 0
    if oldgp:
        cp = int(Decimal(str(oldgp)) * 100)
        if cp < 0:
            raise ValueError("旧货币余额无效")
        for key, n in [
            ("coin-gp", cp // 100),
            ("coin-sp", (cp % 100) // 10),
            ("coin-cp", cp % 10),
        ]:
            while n:
                add(room, s["inventory"], key, min(n, 10000))
                n -= min(n, 10000)

    # One-time ownership recovery: select matching existing assets before adding missing starting gear.
    def possess(key):
        existing = next(
            (
                i
                for i in s["inventory"]
                if i["definition_id"] == key and not equipped(c, i["id"])
            ),
            None,
        )
        if existing:
            return existing["id"]
        return add(room, s["inventory"], key, 1, dict(origin="starting"))[0]

    armor = s.get("armor", "none")
    weapons = list(s.get("weapons", []))
    shield = s.get("shield", False)
    if armor != "none":
        s["equipment_slots"]["body"] = possess(armor)
    for w in weapons:
        possess(w)
    for ammunition in ("arrow", "bolt"):
        if any(
            ("crossbow" in key if ammunition == "bolt" else "bow" in key and "crossbow" not in key)
            for key in weapons
        ) and not any(item["definition_id"] == ammunition for item in s["inventory"]):
            add(room, s["inventory"], ammunition, 20, dict(origin="starting"))
    if weapons:
        key = next(i["id"] for i in s["inventory"] if i["definition_id"] == weapons[0])
        # Equipped instances may not share a stack with carried spare copies.
        if find(c, key)["quantity"] > 1:
            key = split(c, key, 1)["id"]
        s["equipment_slots"]["main_hand"] = key
    if shield:
        main = (
            definition(
                room, find(c, s["equipment_slots"]["main_hand"])["definition_id"]
            )
            if weapons
            else {}
        )
        if "two-handed" not in catalog.cat.WEAPONS.get(main.get("weapon_id"), {}).get(
            "properties", []
        ):
            s["equipment_slots"]["off_hand"] = possess("shield")
        else:
            possess("shield")
    sync(room, c)
    return True


def ensure_room(room):
    changed = False
    if room.get("ruleset") != "dnd2024":
        return False
    for c in room["characters"]:
        changed = ensure_character(room, c) or changed
    return changed


def sync(room, c):
    from . import dnd2024 as dnd

    s = c["dnd"]
    slots = s.get("equipment_slots", {})
    held = {
        k: definition(room, find(c, key)["definition_id"])
        for k, key in slots.items()
        if key
    }
    s["equipment_bonuses"] = {"ac": 0, "saves": 0}
    for slot, key in slots.items():
        definition_ = held[slot]
        instance = find(c, key)
        if definition_.get("requires_attunement") and not instance.get("attuned"):
            continue
        for k, value in definition_.get("passive_bonuses", {}).items():
            s["equipment_bonuses"][k] = s["equipment_bonuses"].get(k, 0) + value
    s["armor"] = held.get("body", {}).get("armor_id", "none")
    s["shield"] = held.get("off_hand", {}).get("kind") == "shield"
    # Owned weapons remain selectable by the legacy rules; the tactical boundary
    # additionally enforces hand slots for the new inventory UI.
    s["weapons"] = list(
        dict.fromkeys(
            i["definition_id"]
            for i in items(c)
            if definition(room, i["definition_id"])["kind"] == "weapon"
        )
    )
    if not s["weapons"]:
        s["weapons"] = []
    learned = s.setdefault("learned_masteries", list(s["masteries"]))
    s["masteries"] = [
        key
        for key in s["weapons"]
        if catalog.cat.WEAPONS.get(key, {}).get("base_weapon_id", key) in learned
        or key in learned
    ]
    s["currency_gp"] = (
        balance(room, items(c)) / 100
    )  # compatibility view, never a writable wallet
    dnd.refresh(c)


def drop_held(room, c):
    """Drop registered hand-held instances, retaining armor and donned shields."""
    sheet = c["dnd"]
    if sheet.get("inventory_version") != 1:
        return []
    slots = sheet.get("equipment_slots", {})
    selected = {
        key for slot, key in slots.items()
        if slot in {"main_hand", "off_hand"}
        and definition(room, find(c, key)["definition_id"])["kind"] != "shield"
    }
    dropped = [item for item in items(c) if item["id"] in selected]
    if not dropped:
        return []
    from .rule_entities import drop_items

    drop_items(room, c, dropped)
    sheet["inventory"][:] = [item for item in items(c) if item["id"] not in selected]
    sheet["equipment_slots"] = {slot:key for slot,key in slots.items() if key not in selected}
    touch(c)
    sync(room, c)
    emit(room, "rules", c["name"] + " 昏迷，持握物掉落", actor=c["name"],
         operation="drop_held", character_id=c["id"], item_ids=sorted(selected))
    return sorted(selected)


def measure(room, c):
    weight = sum(
        definition(room, i["definition_id"])["unit_weight_g"] * i["quantity"]
        for i in items(c)
    )
    bulk = sum(
        definition(room, i["definition_id"])["unit_bulk"] * i["quantity"]
        for i in items(c)
        if not equipped(c, i["id"])
    )
    return dict(
        weight_g=weight,
        bulk=bulk,
        weight_limit_g=round(c["dnd"]["abilities"]["str"] * 15 * 453.59237),
        bulk_limit=80000,
    )


def capacity(room, c, before=None):
    m = measure(room, c)
    if m["weight_g"] > m["weight_limit_g"] and (
        before is None or m["weight_g"] > before["weight_g"]
    ):
        raise ValueError("超过角色负重上限")
    if m["bulk"] > m["bulk_limit"] and (before is None or m["bulk"] > before["bulk"]):
        raise ValueError("背包容量不足")


def balance(room, bag):
    return sum(
        definition(room, i["definition_id"]).get("coin_value_cp", 0) * i["quantity"]
        for i in bag
    )


def set_balance(room, bag, cp):
    integer(cp, 0, 100000000)
    bag[:] = [
        i for i in bag if definition(room, i["definition_id"])["kind"] != "currency"
    ]
    for key, n in [
        ("coin-gp", cp // 100),
        ("coin-sp", (cp % 100) // 10),
        ("coin-cp", cp % 10),
    ]:
        while n:
            add(room, bag, key, min(n, 10000))
            n -= min(n, 10000)


def split(c, key, n):
    i = find(c, key)
    integer(n)
    if equipped(c, key) or i.get("attuned") or i.get("bound_to"):
        raise ValueError("已装备、同调或绑定物品不能拆分")
    if n >= i["quantity"]:
        raise ValueError("拆分数量必须小于当前堆叠")
    if len(items(c)) >= 1000:
        raise ValueError("物品堆叠数量已达上限")
    i["quantity"] -= n
    other = copy.deepcopy(i)
    other.update(id=uid(), quantity=n)
    items(c).append(other)
    return other


def equip(room, c, key, slot):
    from . import dnd2024 as dnd
    from .character_rules import armor_training

    if dnd.active(room) and slot not in ("main_hand", "off_hand"):
        raise ValueError("战斗中不能穿脱护甲或更换饰品")
    i = find(c, key)
    form = c["dnd"].get("rule_form")
    if form and form["equipment"] == "merge":
        raise ValueError("当前形态不能装备物品")
    d = definition(room, i["definition_id"])
    slots = c["dnd"]["equipment_slots"]
    if slot not in d["equipment_slots"]:
        raise ValueError("物品不适合这个装备槽")
    if d.get("requires_attunement") and not i.get("attuned"):
        raise ValueError("请先完成同调")
    if d["kind"] == "armor":
        category = catalog.cat.ARMOR[d["armor_id"]]["category"]
        if category not in armor_training(c["dnd"]):
            raise ValueError("角色缺少相应护甲训练")
    if d["kind"] == "shield" and "shield" not in armor_training(c["dnd"]):
        raise ValueError("角色缺少盾牌训练")
    if equipped(c, key):
        for s in list(slots):
            if slots[s] == key:
                slots.pop(s)
    if i["quantity"] > 1:
        i = split(c, key, 1)
        key = i["id"]
    w = catalog.cat.WEAPONS.get(d.get("weapon_id"), {})
    if slot == "main_hand" and "two-handed" in w.get("properties", []):
        slots.pop("off_hand", None)
    if slot == "off_hand" and slots.get("main_hand"):
        main = definition(room, find(c, slots["main_hand"])["definition_id"])
        if "two-handed" in catalog.cat.WEAPONS.get(main.get("weapon_id"), {}).get(
            "properties", []
        ):
            raise ValueError("主手双手武器占用了副手")
    if slot == "off_hand" and "two-handed" in w.get("properties", []):
        raise ValueError("双手武器请放入主手")
    previous = slots.get(slot)
    slots[slot] = key
    if slot == "body":
        newcat = catalog.cat.ARMOR[d["armor_id"]]["category"]
        minutes = {"light": 1, "medium": 5, "heavy": 10}[newcat]
        if previous:
            old = definition(room, find(c, previous)["definition_id"])
            oldcat = catalog.cat.ARMOR[old["armor_id"]]["category"]
            minutes += 5 if oldcat == "heavy" else 1
        room["elapsed_hours"] = room.get("elapsed_hours", 0) + minutes / 60
    sync(room, c)
    return dict(item_id=key, slot=slot, ac=c["ac"])


def usable(room, c):
    from . import dnd2024 as dnd, tactical
    from .combat_v2.party import active as combat_v2_active

    v2 = combat_v2_active(room)
    out = []
    for i in items(c):
        d = definition(room, i["definition_id"])
        if not d.get("use_effect"):
            continue
        reason = ""
        if not tactical.mobile(c):
            reason = "角色失能，不能使用"
        if d["use_effect"] == "scroll":
            spell = next(s for s in catalog.cat.spells() if s["id"] == d["spell_id"])
            if c["dnd"]["class_id"] not in spell["classes"]:
                reason = "卷轴法术不在本职业法术列表"
            elif not dnd.active(room) and d["spell_id"] not in (
                "cure-wounds",
                "healing-word",
                "bless",
            ):
                reason = "攻击性卷轴请在战斗中使用"
        if v2:
            reason = "新版战斗期间背包仅供查看"
        elif d["use_effect"] == "throw-save":
            reason = "请在新版战场中投掷此物品"
        elif dnd.active(room):
            if tactical.current(room) != c["id"]:
                reason = "尚未轮到该角色"
            elif room["combat"].get("reaction"):
                reason = "请先处理反应窗口"
            elif room["combat"]["budgets"][c["id"]][d["use_cost"]] <= 0:
                reason = "本回合对应动作已用完"
        out.append(
            dict(
                item_id=i["id"],
                definition_id=d["id"],
                name=d["name"],
                quantity=i["quantity"],
                cost=d["use_cost"],
                cost_name="附赠动作" if d["use_cost"] == "bonus" else "动作",
                effect=d["use_effect"],
                spell_id=d.get("spell_id"),
                range_ft=d["range_ft"],
                available=not reason,
                unavailable_reason=reason,
            )
        )
    return out


def use(room, c, cmd):
    from . import dnd2024 as dnd, tactical, rules

    ensure_character(room, c)
    i = find(c, cmd.get("item_id"))
    d = definition(room, i["definition_id"])
    option = next((o for o in usable(room, c) if o["item_id"] == i["id"]), None)
    if not option or not option["available"]:
        raise ValueError(
            option["unavailable_reason"] if option else "物品没有已实现的使用效果"
        )
    active = dnd.active(room)
    if active:
        if not tactical.enabled(room):
            raise ValueError("请在地图战斗中使用消耗品")
        if cmd.get("turn_id") != tactical.turn_id(room):
            raise ValueError("回合已变化")
        if (
            cmd.get("preview_revision") is not None
            and cmd["preview_revision"] != room["revision"]
        ):
            raise ValueError("战场已变化，请重新预览物品目标")
    if d["use_effect"] == "heal":
        target = dnd.actor(room, cmd.get("target_id") or c["id"])
        if target["dnd"]["death"]["dead"]:
            raise ValueError("死亡角色不能通过药水复活")
        if active and (
            tactical.distance(room, c["id"], target["id"]) > 5
            or not tactical.can_see(room, c["id"], target["id"])
        ):
            raise ValueError("目标超出5英尺或被遮挡")
        if not active:
            character(room, target["id"])
        dnd.turn_budget(room, c, "bonus")
        result = dnd.heal(room, target, rules.roll(d["heal_dice"])["total"])
    else:
        spell = d["spell_id"]
        source = dict(
            kind="scroll",
            level=d["spell_level"],
            save_dc=13,
            attack_bonus=5,
            modifier=3,
        )
        command = cmd | dict(op="cast", spell=spell, slot_level=d["spell_level"])
        if active:
            command = tactical.cast_command(room, c, command)
        else:
            targets = cmd.get("targets") or [cmd.get("target_id") or c["id"]]
            for target in targets:
                character(room, target)
            command["targets"] = targets
        result = dnd.cast(
            room,
            c,
            spell,
            command["targets"],
            d["spell_level"],
            command.get("distance", 0),
            source=source,
        )
    # Valid casts consume the scroll even when the spell misses. Illegal intents
    # never reach this point, and Store.edit rolls back budgets on failure.
    i["quantity"] -= 1
    if i["quantity"] == 0:
        items(c).remove(i)
    touch(c)
    sync(room, c)
    result.update(item_id=i["id"], item_name=d["name"], remaining=i["quantity"])
    return result


def command(room, cmd):
    from . import dnd2024 as dnd, rules

    ensure_room(room)
    c = character(room, cmd.get("actor_id"))
    op = cmd["op"]
    if (
        cmd.get("inventory_revision") is not None
        and cmd["inventory_revision"] != c["dnd"]["inventory_revision"]
    ):
        raise ValueError("背包已变化，请刷新后重试")
    before = measure(room, c)
    with rules.capture_rolls() as rolls:
        if op == "equip_item":
            if dnd.active(room):
                if not tactical_current(room, c, cmd):
                    raise ValueError("请在自己的行动回合换装")
                if cmd.get("slot") not in ("main_hand", "off_hand"):
                    raise ValueError("战斗中不能穿脱护甲或更换饰品")
                dnd.turn_budget(room, c, "action")
            result = equip(room, c, cmd.get("item_id"), cmd.get("slot"))
        elif op == "unequip_item":
            if dnd.active(room):
                if not tactical_current(room, c, cmd) or cmd.get("slot") not in (
                    "main_hand",
                    "off_hand",
                ):
                    raise ValueError("战斗中仅可在自己的回合卸下手持装备")
                dnd.turn_budget(room, c, "action")
            slot = cmd.get("slot")
            key = c["dnd"]["equipment_slots"].pop(slot, None)
            if not key:
                raise ValueError("槽位已经为空")
            d = definition(room, find(c, key)["definition_id"])
            if slot == "body":
                room["elapsed_hours"] = (
                    room.get("elapsed_hours", 0)
                    + (
                        5
                        if catalog.cat.ARMOR[d["armor_id"]]["category"] == "heavy"
                        else 1
                    )
                    / 60
                )
            result = dict(slot=slot)
            sync(room, c)
        elif op == "split_item":
            result = split(c, cmd.get("item_id"), cmd.get("quantity"))
        elif op == "merge_items":
            bag = copy.deepcopy(items(c))
            items(c).clear()
            for i in bag:
                if equipped(c, i["id"]):
                    items(c).append(i)
                else:
                    add(room, items(c), i["definition_id"], i["quantity"], i)
            result = dict(merged=True)
        elif op == "collect_ground":
            from . import tactical, battlefield as grid

            ground = room.get("rule_runtime", {}).get("ground_items", [])
            pile = next((p for p in ground if p["id"] == cmd.get("pile_id")), None)
            if not pile:
                raise ValueError("落地物品已经被拾取")
            if dnd.active(room):
                if not tactical_current(room, c, cmd):
                    raise ValueError("请在自己的回合拾取")
                if (
                    not pile.get("position")
                    or grid.distance(
                        room["combat"]["map"],
                        room["combat"]["positions"][c["id"]],
                        pile["position"],
                    )
                    > 5
                    or not grid.visible(
                        room["combat"]["map"],
                        room["combat"]["positions"][c["id"]],
                        pile["position"],
                    )
                ):
                    raise ValueError("落地物品须在可见的5英尺内")
                dnd.turn_budget(room, c, "action")
            for item in pile["items"]:
                add(room, items(c), item["definition_id"], item["quantity"], item)
            ground.remove(pile)
            result = dict(collected=cmd.get("pile_id"))
        elif op == "transfer_item":
            target = character(room, cmd.get("target_id"))
            if target["id"] == c["id"]:
                raise ValueError("请选择另一位队友")
            if dnd.active(room):
                if not tactical_current(room, c, cmd) or c.get("mode") != "human":
                    raise ValueError("战斗中仅当前真人角色可主动递交物品")
                from . import tactical

                if tactical.distance(
                    room, c["id"], target["id"]
                ) > 5 or not tactical.can_see(room, c["id"], target["id"]):
                    raise ValueError("递交目标必须在可见的5英尺内")
                dnd.turn_budget(room, c, "action")
            original = copy.deepcopy(find(c, cmd.get("item_id")))
            original.pop("origin", None)
            n = integer(cmd.get("quantity"))
            remove(c, original["id"], n)
            old = measure(room, target)
            add(room, items(target), original["definition_id"], n, original)
            capacity(room, target, old)
            touch(target)
            sync(room, target)
            result = dict(
                target_id=target["id"], quantity=n, item_name=original["name"]
            )
        elif op == "use_item":
            result = use(room, c, cmd)
        else:
            raise ValueError("未知背包操作")
        capacity(room, c, before)
        if op != "use_item":
            touch(c)
        sync(room, c)
        result = copy.deepcopy(result) | dict(rolls=list(rolls))
    emit(
        room,
        "rules",
        c["name"]
        + " · "
        + {
            "equip_item": "装备物品",
            "unequip_item": "卸下装备",
            "split_item": "拆分堆叠",
            "merge_items": "整理背包",
            "transfer_item": "转交物品",
            "use_item": "使用物品",
        }[op]
        + ("：" + result.get("item_name", "") if result.get("item_name") else ""),
        c["name"],
        operation=op,
        character_id=c["id"],
        result=result,
    )
    return result


def tactical_current(room, c, cmd):
    from . import tactical

    return (
        tactical.enabled(room)
        and tactical.current(room) == c["id"]
        and tactical.turn_id(room) == cmd.get("turn_id")
        and not room["combat"].get("reaction")
    )


def view_character(room, c, member=None):
    ensure_character(room, c)
    return dict(
        id=c["id"],
        name=c["name"],
        mode=c["mode"],
        revision=c["dnd"]["inventory_revision"],
        items=copy.deepcopy(items(c)),
        equipment_slots=copy.deepcopy(c["dnd"]["equipment_slots"]),
        capacity=measure(room, c),
        balance_cp=balance(room, items(c)),
        usable_items=usable(room, c),
        can_manage=bool(
            member
            and (
                c["owner"] == member
                and c["mode"] == "human"
                or room["host"] == member
                and c["owner"] is None
            )
        ),
        can_transfer=bool(
            member
            and (c["owner"] == member and c["mode"] == "human" or c["mode"] == "ai")
        ),
    )


def validate(room):
    known = definitions(room)
    global_ids = set()
    for c in room["characters"]:
        s = c["dnd"]
        if s.get("inventory_version") != 1:
            continue
        ids = set()
        for i in items(c):
            d = known.get(i.get("definition_id"))
            if (
                not d
                or not isinstance(i.get("id"), str)
                or not 1 <= len(i["id"]) <= 100
                or i["id"] in global_ids
            ):
                raise ValueError("物品定义或实例引用无效")
            integer(i["quantity"], 1, d["stack_max"])
            if (
                type(i.get("attuned", False)) is not bool
                or type(i.get("identified", True)) is not bool
            ):
                raise ValueError("物品状态无效")
            if "charges" in i:
                integer(i["charges"], 0, 10000)
            ids.add(i["id"])
            global_ids.add(i["id"])
        if len(set(s["equipment_slots"].values())) != len(s["equipment_slots"]):
            raise ValueError("同一件装备不能重复占槽")
        if sum(bool(i.get("attuned")) for i in items(c)) > 3:
            raise ValueError("同调物品超过三件")
        for slot, key in s["equipment_slots"].items():
            i = find(c, key)
            if (
                slot not in known[i["definition_id"]]["equipment_slots"]
                or i["quantity"] != 1
                or known[i["definition_id"]].get("requires_attunement")
                and not i.get("attuned")
            ):
                raise ValueError("装备槽引用无效")
        sync(room, c)
