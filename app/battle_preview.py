"""Read-only, authoritative geometry used by hover/tap previews and execution."""

import copy
import math
from . import battlefield as grid, tactical, dnd2024 as dnd
from .battle_text import SPELLS


def area_contains(room, spell_id, origin, center, p):
    terrain = room["combat"]["map"]
    if spell_id == "fireball":
        return grid.distance(terrain, center, p) <= 20 and grid.visible(
            terrain, center, p
        )
    if spell_id != "burning-hands":
        return False
    o, c, dest = grid.center(origin), grid.center(center), grid.center(p)
    v = [
        c["x"] - o["x"],
        c["y"] - o["y"],
        grid.elevation(terrain, center) - grid.elevation(terrain, origin),
    ]
    length = math.sqrt(sum(x * x for x in v))
    if not length:
        return False
    delta = [
        dest["x"] - o["x"],
        dest["y"] - o["y"],
        grid.elevation(terrain, p) - grid.elevation(terrain, origin),
    ]
    dot = sum(a * b for a, b in zip(v, delta)) / length
    lateral = math.sqrt(max(0, sum(x * x for x in delta) - dot * dot))
    return (
        dot > 0
        and lateral <= dot / 2
        and grid.distance(terrain, origin, p) <= 15
        and grid.visible(terrain, origin, p)
    )


def threat_cells(room, c):
    terrain = room["combat"]["map"]
    out = {}
    for other in dnd.actors(room):
        if (
            tactical.team(room, other["id"]) == tactical.team(room, c["id"])
            or not tactical.mobile(other)
            or "blinded" in other["conditions"]
        ):
            continue
        if room["combat"]["budgets"][other["id"]]["reaction"] <= 0:
            continue
        w = tactical.melee_weapon(room, other)
        if not w:
            continue
        reach = 10 if "reach" in w["properties"] else 5
        p = room["combat"]["positions"][other["id"]]
        for y in range(max(0, p["y"] - 3), min(terrain["height"], p["y"] + 4)):
            for x in range(max(0, p["x"] - 3), min(terrain["width"], p["x"] + 4)):
                q = dict(x=x, y=y)
                if grid.distance(terrain, p, q) <= reach and grid.visible(
                    terrain, p, q
                ):
                    out.setdefault((x, y), []).append(other["id"])
    return [dict(x=x, y=y, reactors=ids) for (x, y), ids in out.items()]


def preview(
    room,
    actor_id,
    turn_id,
    mode,
    to=None,
    weapon=None,
    spell=None,
    slot_level=0,
    item_id=None,
    attack_mode="auto",
    parameters=None,
):
    if not tactical.enabled(room) or not dnd.active(room):
        raise ValueError("需要进行中的地图战斗")
    if tactical.turn_id(room) != turn_id:
        raise ValueError("回合已变化，请重新预览")
    if actor_id != tactical.current(room):
        raise ValueError("请预览当前行动者")
    c = dnd.actor(room, actor_id)
    battle = room["combat"]
    terrain = battle["map"]
    origin = battle["positions"][actor_id]
    result = dict(
        actor_id=actor_id,
        turn_id=turn_id,
        revision=room.get("revision", 0),
        mode=mode,
        origin=copy.deepcopy(origin),
        range_cells=[],
        area_cells=[],
        targets=[],
        threat_cells=threat_cells(room, c),
        risks=[],
        path=[],
        valid=True,
    )
    source_item = None
    if mode == "cast":
        from .rule_spell_bridge import preview as template_preview

        rendered = template_preview(room, c, spell, slot_level, to, result, parameters=parameters)
        if rendered is not None:
            return rendered
    if mode == "use_item":
        from . import inventory

        source_item = inventory.definition(
            room, inventory.find(c, item_id)["definition_id"]
        )
        option = next(
            (o for o in inventory.usable(room, c) if o["item_id"] == item_id), None
        )
        if not option:
            raise ValueError("未持有可用消耗品")
        result.update(
            item_id=item_id,
            item_name=source_item["name"],
            quantity=option["quantity"],
            available=option["available"],
            unavailable_reason=option["unavailable_reason"],
            cost_name=option["cost_name"],
        )
        if source_item["use_effect"] == "heal":
            result.update(name=source_item["name"], max_range_ft=5, normal_range_ft=5)
            for y in range(terrain["height"]):
                for x in range(terrain["width"]):
                    p = dict(x=x, y=y)
                    if grid.distance(terrain, origin, p) <= 5 and grid.visible(
                        terrain, origin, p
                    ):
                        result["range_cells"].append(p | dict(band="normal"))
            result["targets"] = [
                a["id"]
                for a in dnd.actors(room)
                if not a["dnd"]["death"]["dead"]
                and tactical.distance(room, actor_id, a["id"]) <= 5
                and tactical.can_see(room, actor_id, a["id"])
            ]
            return result
        spell = source_item["spell_id"]
        slot_level = source_item["spell_level"]
        mode = "cast"
    if mode == "move":
        if to is None:
            return result
        point = grid.point(to, terrain)
        if any(p == point for key, p in battle["positions"].items() if key != actor_id):
            raise ValueError("可经过倒地单位，但不能停留在其格子")
        cells, cost = grid.path(
            terrain,
            origin,
            point,
            grid.occupied(room, actor_id),
            room=room,
            actor_id=actor_id,
        )
        if not cells:
            raise ValueError("角色已经在该坐标")
        cost *= 2 if "prone" in c["conditions"] else 1
        if not tactical.mobile(c) or cost > battle["budgets"][actor_id]["movement"]:
            raise ValueError("剩余移动距离不足或角色无法移动")
        offered = []
        source = origin
        for destination in cells:
            reactors = tactical.reaction_candidates(
                room, c, source, destination, offered
            )
            for rid in reactors:
                result["risks"].append(
                    dict(reactor_id=rid, at=source, leaving_to=destination)
                )
            offered.extend(reactors)
            source = destination
        return result | dict(
            path=[origin, *cells],
            cost_ft=cost,
            to=point,
            movement_remaining=battle["budgets"][actor_id]["movement"] - cost,
        )
    if mode == "attack":
        w = tactical.weapon(room, c, weapon)
        maximum = (
            w["range"][1]
            if "ranged" in w["properties"] or "thrown" in w["properties"]
            else 10 if "reach" in w["properties"] else 5
        )
        if attack_mode == "melee" and "thrown" in w["properties"]:
            maximum = 5
        normal = w["range"][0] if maximum > 10 else maximum
        result.update(name=w["name"], normal_range_ft=normal, max_range_ft=maximum)
    elif mode == "cast":
        spec = SPELLS.get(spell)
        if not spec:
            raise ValueError("请选择本版支持的法术")
        result.update(
            spec,
            spell=spell,
            normal_range_ft=spec["range_ft"],
            max_range_ft=spec["range_ft"],
        )
        rank = slot_level or spec["level"]
        slots = c["dnd"]["slots"].get(str(rank), {})
        result["slots"] = dict(
            level=rank, remaining=slots.get("remaining", 0), max=slots.get("max", 0)
        )
        result["has_slot"] = bool(source_item) or (
            rank == 0 or rank >= spec["level"] and slots.get("remaining", 0) > 0
        )
        if source_item is None and spell not in c["dnd"]["prepared"]:
            raise ValueError("角色未准备此法术")
        normal = maximum = 15 if spec["shape"] == "cone" else spec["range_ft"]
    elif mode == "rescue":
        normal = maximum = 5
        result.update(name="急救稳定", normal_range_ft=5, max_range_ft=5)
    else:
        raise ValueError("未知预览类型")
    for y in range(terrain["height"]):
        for x in range(terrain["width"]):
            p = dict(x=x, y=y)
            dist = grid.distance(terrain, origin, p)
            if dist <= maximum and grid.visible(terrain, origin, p):
                result["range_cells"].append(
                    p | dict(band="normal" if dist <= normal else "long")
                )
    center = grid.point(to, terrain) if to is not None else None
    if (
        mode == "cast"
        and result.get("shape") in ("sphere", "cone")
        and center is not None
    ):
        if spell == "fireball" and (
            grid.distance(terrain, origin, center) > 150
            or not grid.visible(terrain, origin, center)
        ):
            raise ValueError("法术中心超出射程或被遮挡")
        if spell == "burning-hands" and center == origin:
            raise ValueError("请指定锥形方向")
        if not grid.visible(terrain, origin, center):
            raise ValueError("方向点被遮挡")
        result["area_cells"] = [
            dict(x=x, y=y)
            for y in range(terrain["height"])
            for x in range(terrain["width"])
            if area_contains(room, spell, origin, center, dict(x=x, y=y))
        ]
        result["targets"] = [
            a["id"]
            for a in dnd.actors(room)
            if not a["dnd"]["death"]["dead"]
            and (spell != "burning-hands" or a["id"] != actor_id)
            and area_contains(room, spell, origin, center, battle["positions"][a["id"]])
        ]
        result["friendly_targets"] = [
            key
            for key in result["targets"]
            if tactical.team(room, key) == tactical.team(room, actor_id)
        ]
    elif mode == "rescue":
        result["targets"] = [
            a["id"]
            for a in tactical.dying(room)
            if a["id"] != actor_id
            and tactical.distance(room, actor_id, a["id"]) <= 5
            and tactical.can_see(room, actor_id, a["id"])
        ]
    else:
        result["targets"] = [
            a["id"]
            for a in dnd.actors(room)
            if not a["dnd"]["death"]["dead"]
            and (a["hp"] > 0 if mode == "attack" else True)
            and (a["id"] != actor_id if mode == "attack" else True)
            and tactical.distance(room, actor_id, a["id"]) <= maximum
            and tactical.can_see(room, actor_id, a["id"])
        ]
    return result
