"""Spell-independent Eldritch Knight features, using shared inventory/cast engines."""

import copy, json
from contextvars import ContextVar
from functools import wraps
from .store import uid, emit

_cast_replacement = ContextVar("ek_attack_cast", default=None)
_spell_source = ContextVar("ek_spell_source", default=None)


def replacing_cast(c):
    return _cast_replacement.get() == c["id"]


def spell_scope(function):
    @wraps(function)
    def wrapped(room, c, *args, **kwargs):
        token = _spell_source.set(c["id"])
        try:
            return function(room, c, *args, **kwargs)
        finally:
            _spell_source.reset(token)

    return wrapped


def specs(room, c):
    from .rule_runtime import library, entitled, Execution

    lib = library()
    for d in lib.definitions.values():
        if (
            not entitled(c, d, lib)
            or not lib.status[d.id]["execution_ready"]
            or any(
                e.get("definition_id") == d.id
                and (e.get("suppressed") or e.get("suppressed_by"))
                for e in c["dnd"]["effects"]
            )
        ):
            continue
        for key in d.mechanic_ids:
            spec = lib.mechanics[key]
            if spec.kind == "eldritch_knight":
                yield spec, Execution(room, c, d, {}, lib)


def locate(room, item_id):
    from . import dnd2024 as dnd, inventory

    for actor in dnd.actors(room):
        for item in actor.get("dnd", {}).get("inventory", []):
            if item["id"] == item_id:
                return item, actor, None
    for ground in room.get("rule_runtime", {}).get("ground_items", []):
        for item in ground.get("items", []):
            if item["id"] == item_id:
                return item, None, ground
    for obj in room.get("rule_runtime", {}).get("psi_objects", []):
        item = obj.get("inventory_item")
        if item and item["id"] == item_id:
            return (
                item,
                None,
                dict(
                    psi_object=obj,
                    items=[item],
                    plane_id=obj.get("plane_id", "material"),
                ),
            )
    for merchant in room.get("merchants", {}).values():
        for item in merchant.get("items", []):
            if item["id"] == item_id:
                return item, None, merchant
    raise ValueError("找不到该武器的真实物品实例")


def disarmable(room, holder, item_id):
    from . import dnd2024 as dnd

    if not item_id or item_id.startswith("legacy:"):
        return True
    try:
        item, _, _ = locate(room, item_id)
    except ValueError:
        return True
    return not (
        item.get("war_bond") == holder["id"]
        and holder["hp"] > 0
        and not set(holder["conditions"]) & dnd.INCAP
    )


def weapon_hit(room, c, target):
    if not any(s.operation == "eldritch_strike" for s, _ in specs(room, c)):
        return
    effects = target["dnd"]["effects"]
    effects[:] = [
        e
        for e in effects
        if not (e.get("type") == "eldritch_strike" and e.get("source") == c["id"])
    ]
    effects.append(
        dict(
            type="eldritch_strike",
            source=c["id"],
            expires_at_end=c["id"],
            created_serial=(room.get("combat") or {}).get("serial", 0),
        )
    )


def save_disadvantage(target, source=None):
    source = source or _spell_source.get()
    if source is None:
        return False
    for row in list(target["dnd"]["effects"]):
        if row.get("type") == "eldritch_strike" and row.get("source") == source:
            target["dnd"]["effects"].remove(row)
            return True
    return False


def available_spells(room, c, maximum=2):
    from . import dnd_catalog as cat, tactical
    from .rule_runtime import library, Execution
    from .rule_spell_bridge import allocation_counts

    lib = library()
    out = {}
    for entry in cat.spells():
        key = entry["id"]
        if key not in c["dnd"]["prepared"] or entry["level"] > maximum:
            continue
        identifier = lib.alias("cast", key)
        definition = lib.definitions.get(identifier)
        wizard = (
            bool(definition and "wizard" in definition.classes)
            or entry.get("classes_verified")
            and "wizard" in entry.get("classes", [])
        )
        if not wizard or not (
            definition
            and lib.status[identifier]["execution_ready"]
            or key in tactical.SUPPORTED_SPELLS
        ):
            continue
        action = (
            (
                any(
                    cost.kind == "action"
                    for p in definition.programs
                    for cost in p.costs
                )
                and definition.casting_seconds <= 6
            )
            if definition
            else entry.get("casting_time", "").lower().strip() in {"action", "1 action"}
        )
        if not action:
            continue
        out[key] = dict(
            name=entry.get("name_zh") or entry["name"],
            level=entry["level"],
            allocation_by_slot={str(rank): allocation_counts(Execution(room, c, definition, {"slot": rank}, lib))
                                for rank in range(entry["level"], max(entry["level"], maximum) + 1)} if definition else {},
            parameters=(
                [
                    p.model_dump(mode="json")
                    for p in definition.parameters
                    if p.kind not in {"actor", "point", "direction"} and p.id != "slot"
                ]
                if definition
                else []
            ),
        )
    return out


def replace_cast(ex, improved):
    from . import dnd2024 as dnd, tactical
    from .martial_training import attacks_per_action

    c = ex.actor
    room = ex.room
    q = ex.choices
    key = q["spell"]
    catalogue = available_spells(room, c, 2 if improved else 0)
    entry = catalogue.get(key)
    if (
        not entry
        or (improved and entry["level"] not in (1, 2))
        or (not improved and entry["level"] != 0)
    ):
        raise ValueError("只能替代为已准备、已支持、动作施法时间的对应法师法术")
    count = 2 if improved else 1
    b = room["combat"]["budgets"][c["id"]]
    if not b["attacks"] or b.get("attack_source_nonmagic"):
        if not b["action"]:
            raise ValueError("没有普通攻击动作可用；动作如潮的非魔法动作不能替代施法")
        b["action"] -= 1
        b["attacks"] = attacks_per_action(room, c)
        b["attack_source_nonmagic"] = False
        b["ek_replacements"] = []
    replacement = "improved_war_magic" if improved else "war_magic"
    if replacement in b.get("ek_replacements", []):
        raise ValueError("同一次攻击动作只能使用一次对应的战争魔法替代")
    if b["attacks"] < count:
        raise ValueError("剩余攻击次数不足，不能借用下一个攻击动作的次数")
    b["attacks"] -= count
    b.setdefault("ek_replacements", []).append(replacement)
    parameters = json.loads(q.get("spell_parameters") or "{}")
    if not isinstance(parameters, dict):
        raise ValueError("法术选项须为对象")
    rank = q.get("slot", entry["level"]) if improved else 0
    if improved and rank not in (1, 2):
        raise ValueError("精通战争魔法只允许使用1或2环法术位")
    command = dict(
        op="cast",
        actor_id=c["id"],
        turn_id=tactical.turn_id(room),
        spell=key,
        slot_level=rank,
        targets=q.get("recipients", []),
        parameters=parameters,
    )
    if "x" in q and "y" in q:
        command["target_point"] = dict(x=q["x"], y=q["y"])
    original = c["dnd"]["spellcasting"]
    c["dnd"]["spellcasting"] = "int"
    dnd.refresh(c)
    token = _cast_replacement.set(c["id"])
    try:
        result = dnd.execute(room, command)
    finally:
        _cast_replacement.reset(token)
        c["dnd"]["spellcasting"] = original
        dnd.refresh(c)
    return dict(
        operation="improved_war_magic" if improved else "war_magic",
        spell=key,
        attacks_remaining=b["attacks"],
        result=result,
    )


def charge_points(ex):
    from . import battlefield as grid, tactical
    from .eldritch_knight import _point

    room = ex.room
    b = room["combat"]
    origin = b["positions"][ex.actor["id"]]
    result = []
    for y in range(b["map"]["height"]):
        for x in range(b["map"]["width"]):
            p = dict(x=x, y=y)
            if (
                p in b["positions"].values()
                or not grid.standable(b["map"], p)
                or grid.distance(b["map"], origin, p) > 30
                or not grid.visible(b["map"], origin, p)
            ):
                continue
            result.append(dict(label=f"格{x}, {y}", position=_point(room, p)))
    return result


def _point(room, p):
    from . import battlefield as grid

    center = grid.center(p)
    return dict(
        plane_id="material",
        map_id=room["combat"]["encounter_id"],
        x_ft=center["x"],
        y_ft=center["y"],
        z_ft=grid.elevation(room["combat"]["map"], p),
    )


def teleport(ex, position):
    from .rule_entities import world_point
    from .rule_world import moved

    p = world_point(ex.room, position)
    if not any(v["position"] == position for v in charge_points(ex)):
        raise ValueError("传送落点必须为30尺内可见且未占据的空间")
    b = ex.room["combat"]
    old = copy.deepcopy(b["positions"][ex.actor["id"]])
    b["positions"][ex.actor["id"]] = p
    ex.actor["dnd"].pop("arcane_charge", None)
    moved(ex.room, ex.actor["id"], old, p, teleport=True)
    return dict(position=p)


def handle(ex, step, program, targets):
    from . import dnd2024 as dnd, inventory, tactical
    from .rule_library import pin
    from .rule_decisions import offer, Cancelled

    s = ex.lib.mechanics[step.spec_id]
    c = ex.actor
    room = ex.room
    q = ex.choices
    if s.operation in {"training", "eldritch_strike", "spellcasting"}:
        if s.operation == "spellcasting":
            from .eldritch_spellcasting import sync

            sync(c, s.spellcasting)
        c["dnd"]["effects"][:] = [
            e
            for e in c["dnd"]["effects"]
            if not (
                e.get("type") == "ek_training"
                and e.get("definition_id") == ex.definition.id
            )
        ]
        row = dict(
            id=uid(),
            type="ek_training",
            source=c["id"],
            target=c["id"],
            definition_id=ex.definition.id,
            library_digest=ex.lib.digest,
            spec=s.model_dump(mode="json"),
            duration=dict(kind="permanent"),
        )
        c["dnd"]["effects"].append(row)
        pin(ex.lib)
        return dict(operation=s.operation, effect_id=row["id"])
    if s.operation == "bond_weapon":
        if dnd.active(room):
            raise ValueError("战争联结仪式需要一小时，不能在战斗中完成")
        item, owner, ground = locate(room, q["item"])
        definition = inventory.definition(room, item["definition_id"])
        if definition["kind"] != "weapon" or item["quantity"] != 1:
            raise ValueError("请选择单件武器；堆叠武器请先拆分")
        if (
            item.get("war_bond") not in (None, c["id"])
            or item.get("attuned")
            and (not owner or owner["id"] != c["id"])
        ):
            raise ValueError("武器已与其他战士联结或已被他人同调")
        if owner and owner["id"] != c["id"]:
            if (
                not tactical.enabled(room)
                or tactical.distance(room, c["id"], owner["id"]) > 5
            ):
                raise ValueError("仪式全程武器必须在触及范围内")
            response = offer(
                room,
                owner,
                ex.definition,
                key="bond-consent",
                choices=["willing", "unwilling"],
                decline="unwilling",
                title="是否允许对你的武器完成联结仪式？",
            )
            if not response["accepted"]:
                raise Cancelled("物主不同意仪式")
        if ground:
            from . import battlefield as grid

            if (
                not tactical.enabled(room)
                or not ground.get("position")
                or grid.distance(
                    room["combat"]["map"],
                    room["combat"]["positions"][c["id"]],
                    ground["position"],
                )
                > 5
            ):
                raise ValueError("武器不在触及范围内")
        bonds = c["dnd"].setdefault("eldritch_bonds", [])
        if item["id"] in bonds:
            raise ValueError("已与该武器联结")
        if len(bonds) >= 2:
            old = q.get("replace")
            if old not in bonds:
                raise ValueError("至多联结两把武器；请指定解除的一把")
            olditem, _, _ = locate(room, old)
            olditem.pop("war_bond", None)
            bonds.remove(old)
        if q.get("rest") == "short":
            dnd.rest(room, c, "short", 0)
        else:
            room["elapsed_hours"] = room.get("elapsed_hours", 0) + 1
        item["war_bond"] = c["id"]
        bonds.append(item["id"])
        return dict(operation=s.operation, item_id=item["id"], hours=1)
    if s.operation == "summon_weapon":
        if q["item"] not in c["dnd"].get("eldritch_bonds", []):
            raise ValueError("尚未联结该武器")
        item, owner, ground = locate(room, q["item"])
        if item.get("war_bond") != c["id"]:
            raise ValueError("武器联结记录不一致")
        plane = c["dnd"].get("plane_id", "material")
        other_plane = (
            owner["dnd"].get("plane_id", "material")
            if owner
            else ground.get("plane_id", "material")
        )
        if plane != other_plane:
            raise ValueError("不能召回其他位面的武器")
        slot = q.get("hand", "main_hand")
        slots = c["dnd"]["equipment_slots"]
        if slots.get(slot) and slots[slot] != item["id"]:
            raise ValueError("请先空出召回武器的手")
        if owner and owner["id"] != c["id"]:
            for pos, key in list(owner["dnd"]["equipment_slots"].items()):
                if key == item["id"]:
                    owner["dnd"]["equipment_slots"].pop(pos)
            inventory.items(owner).remove(item)
            inventory.sync(room, owner)
            inventory.items(c).append(item)
        elif ground:
            ground["items"].remove(item)
            if "psi_object" in ground:
                room["rule_runtime"]["psi_objects"].remove(ground["psi_object"])
            if "revision" in ground:
                ground["revision"] += 1
            inventory.items(c).append(item)
        inventory.equip(room, c, item["id"], slot)
        return dict(operation=s.operation, item_id=item["id"], slot=slot)
    if s.operation in {"war_magic", "improved_war_magic"}:
        return replace_cast(ex, s.operation == "improved_war_magic")
    if s.operation == "grant_charge":
        c["dnd"]["arcane_charge"] = dict(
            encounter_id=room["combat"]["encounter_id"], serial=room["combat"]["serial"]
        )
        points = charge_points(ex)
        if not points:
            return dict(operation=s.operation, available=True)
        response = offer(
            room,
            c,
            ex.definition,
            key="arcane-charge-timing",
            choices=["now", "later", "decline"],
            title="奥能冲锋：现在传送或保留到本回合稍后？",
            parameters=[
                dict(
                    id="destination",
                    kind="point",
                    label="传送落点",
                    required=False,
                    points=points,
                )
            ],
        )
        if response["choice"] == "decline":
            c["dnd"].pop("arcane_charge", None)
        if response["choice"] == "now":
            point = next(
                (
                    v["value"].get("position")
                    for v in response["selections"]
                    if v["id"] == "destination"
                ),
                None,
            )
            if point is None:
                raise ValueError("请选择传送落点")
            return teleport(ex, point)
        return dict(operation=s.operation, timing=response["choice"])
    if s.operation == "arcane_charge":
        token = c["dnd"].get("arcane_charge") or {}
        b = room["combat"]
        if (
            token.get("encounter_id") != b["encounter_id"]
            or token.get("serial") != b["serial"]
        ):
            raise ValueError("本回合没有可用的奥能冲锋")
        return teleport(ex, _point(room, dict(x=q["x"], y=q["y"])))
    raise ValueError("未知奥法骑士操作")


def decorate_option(room, c, definition, lib, row):
    from . import dnd2024 as dnd, inventory, tactical

    own = [
        lib.mechanics[k]
        for k in definition.mechanic_ids
        if lib.mechanics[k].kind == "eldritch_knight"
    ]
    if not own:
        return row
    op = own[0].operation
    for p in row["parameters"]:
        if p["id"] in {"item", "replace"}:
            keys = (
                c["dnd"].get("eldritch_bonds", [])
                if p["id"] == "replace" or op == "summon_weapon"
                else [
                    i["id"]
                    for i in inventory.items(c)
                    if inventory.definition(room, i["definition_id"])["kind"]
                    == "weapon"
                ]
            )
            p["options"] = keys
            p["option_labels"] = {
                k: inventory.definition(room, locate(room, k)[0]["definition_id"])[
                    "name"
                ]
                for k in keys
            }
    if op in {"war_magic", "improved_war_magic"}:
        spells = {
            k: v
            for k, v in available_spells(
                room, c, 2 if op == "improved_war_magic" else 0
            ).items()
            if (v["level"] in (1, 2)) == (op == "improved_war_magic")
        }
        row["spell_specs"] = spells
        for p in row["parameters"]:
            if p["id"] == "spell":
                p.update(
                    options=list(spells),
                    option_labels={k: v["name"] for k, v in spells.items()},
                )
        row["targets"] = [
            dict(id=t["id"], name=t["name"], hp=t["hp"], max_hp=t["max_hp"])
            for t in dnd.actors(room)
            if not t["dnd"]["death"]["dead"]
        ]
        if not spells:
            row.update(
                available=False,
                unavailable_reason="尚未准备可用于此特性的法师法术",
            )
        row["cost_name"] = (
            "替换两次攻击" if op == "improved_war_magic" else "替换一次攻击"
        )
    if op in {"war_magic", "improved_war_magic"} and dnd.active(room):
        b = room["combat"]["budgets"][c["id"]]
        needed = 2 if op == "improved_war_magic" else 1
        if not b["action"] and (
            b.get("attack_source_nonmagic")
            or b["attacks"] < needed
            or op in b.get("ek_replacements", [])
        ):
            row.update(
                available=False,
                unavailable_reason="没有可替换的普通攻击动作次数，或本动作已使用此替代",
            )
    if op == "arcane_charge" and c["dnd"].get("arcane_charge") != {
        "encounter_id": (room.get("combat") or {}).get("encounter_id"),
        "serial": (room.get("combat") or {}).get("serial"),
    }:
        row.update(
            available=False, unavailable_reason="本回合尚未使用动作如潮或传送已用完"
        )
    return row


def validate_state(room, c):
    from .rule_state_validation import trusted
    from .rule_mechanics import EldritchKnight

    bonds = c["dnd"].get("eldritch_bonds", [])
    if not isinstance(bonds, list) or len(bonds) > 2 or len(set(bonds)) != len(bonds):
        raise ValueError("战争联结数量无效")
    for key in bonds:
        item, _, _ = locate(room, key)
        if item.get("war_bond") != c["id"]:
            raise ValueError("战争联结与物品记录不符")
    for e in c["dnd"]["effects"]:
        if e.get("type") == "ek_training":
            lib = trusted(e["library_digest"])
            s = EldritchKnight.model_validate(e["spec"])
            if (
                s != lib.mechanics.get(s.id)
                or e.get("definition_id") not in s.applies_to
            ):
                raise ValueError("奥法骑士策略与受信规则不符")


def spell_execution_scope(function):
    @wraps(function)
    def wrapped(self, *args, **kwargs):
        if self.definition.kind != "spell":
            return function(self, *args, **kwargs)
        token = _spell_source.set(self.actor["id"])
        try:
            return function(self, *args, **kwargs)
        finally:
            _spell_source.reset(token)

    return wrapped
