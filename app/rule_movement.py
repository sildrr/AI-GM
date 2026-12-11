"""Template movement shares pathfinding, occupancy, zones and real reactions."""

import copy
import math
from .rule_eval import number


def push_distance(execution, step):
    value = number(execution.ev(step.distance_ft))
    if not 0 <= value <= 1000:
        raise ValueError("推离距离无效")
    return value


def ray(room, source, start, elevation_ft, maximum, fallback=(1, 0, 0)):
    """A straight hex ray, never a path around an obstacle."""
    from . import battlefield as grid

    center = grid.center(start)
    dx, dy, dz = center["x"] - source[0], center["y"] - source[1], elevation_ft - source[2]
    if math.sqrt(dx * dx + dy * dy + dz * dz) < 1e-8:
        dx, dy, dz = fallback
    horizontal = math.hypot(dx, dy)
    if horizontal < 1e-8:
        if abs(dz) > 1e-8 and maximum > 0:
            yield copy.deepcopy(start), elevation_ft + math.copysign(maximum, dz), maximum
        return
    first = max(grid.neighbors(start), key=lambda p:
                (grid.center(p)["x"] - center["x"]) * dx + (grid.center(p)["y"] - center["y"]) * dy)
    q, r = grid.axial(start)
    Q, R = grid.axial(first)
    rise = 5 * dz / horizontal
    segment = math.hypot(5, rise)
    for i in range(1, int((maximum + 1e-8) // segment) + 1):
        yield grid.offset(q + (Q - q) * i, r + (R - r) * i), elevation_ft + rise * i, segment * i


def blocked(room, previous, point, z0, z1, *, actor_id=None, object_id=None, obj=None):
    from . import battlefield as grid, dnd2024 as dnd
    from .psionic_powers import line, elevation, objects
    from .scene_objects import corners

    terrain = room["combat"]["map"]
    try:
        grid.point(point, terrain)
    except ValueError:
        return True
    if z1 < grid.elevation(terrain, point) - 1e-8 or not line(room, previous, point, z0, z1, "movement"):
        return True
    for other in dnd.actors(room):
        if other["id"] == actor_id or other["id"] not in room["combat"]["positions"]:
            continue
        if room["combat"]["positions"][other["id"]] == point and abs(elevation(room, other) - z1) < 5 - 1e-8:
            return True
    if any(other["id"] != object_id and not other.get("carried_by") and other.get("position") == point
           and abs(other.get("elevation_ft", 0) - z1) < 5 - 1e-8 for other in objects(room)):
        return True
    if obj:
        old_corners = corners(room, obj, previous, z0)
        new_corners = corners(room, obj, point, z1)
        extent = grid.extent(terrain)
        if any(p[0] < 0 or p[1] < 0 or p[0] > extent["width"] or p[1] > extent["height"] for p in new_corners):
            return True
        # Sweep every corner and the center, so a wide object cannot pass
        # through an adjacent wall merely because its anchor hex is clear.
        for A, B in zip(old_corners, new_corners):
            if grid.obstacle_blocks(terrain, dict(x=A[0], y=A[1]), dict(x=B[0], y=B[1]), A[2], B[2], "movement"):
                return True
    return False


def push_away(execution, step, recipient):
    from . import battlefield as grid
    from .psionic_powers import actor_xyz, elevation, fall
    from .rule_world import moved

    room = execution.room
    key = recipient["id"]
    start = copy.deepcopy(room["combat"]["positions"][key])
    old_z = elevation(room, recipient)
    was_air = bool(recipient["dnd"].get("psi_air"))
    path, distance, z = [], 0, old_z
    source = actor_xyz(room, execution.actor)
    fallback = (1, 0, 0)
    if step.direction_parameter:
        direction = execution.choices.get(step.direction_parameter)
        if not isinstance(direction, dict):
            raise ValueError("推离方向参数无效")
        fallback = (direction.get("x", 0), direction.get("y", 0), direction.get("z", 0))
        if not any(fallback):
            raise ValueError("推离方向不能为空")
        source = actor_xyz(room, recipient)
    for point, next_z, traveled in ray(room, source, start, old_z, push_distance(execution, step), fallback=fallback):
        previous = room["combat"]["positions"][key]
        if blocked(room, previous, point, z, next_z, actor_id=key):
            break
        room["combat"]["positions"][key] = point
        ground = grid.elevation(room["combat"]["map"], point)
        if next_z > ground + 1e-8:
            recipient["dnd"]["psi_air"] = dict(source=execution.actor["id"], elevation_ft=next_z, cast_id=execution.cast_id)
        else:
            recipient["dnd"].pop("psi_air", None)
        moved(room, key, previous, point, forced=True, from_elevation_ft=z, to_elevation_ft=next_z)
        path.append(copy.deepcopy(point))
        z, distance = next_z, traveled
    if not was_air and recipient["dnd"].get("psi_air"):
        point = room["combat"]["positions"][key]
        fall(room, recipient)
        moved(room, key, point, point, forced=True, from_elevation_ft=z,
              to_elevation_ft=grid.elevation(room["combat"]["map"], point))
    return dict(target=key, path=path, position=copy.deepcopy(room["combat"]["positions"][key]), distance_ft=distance)


def area_objects(execution, program):
    from . import battlefield as grid
    from .psionic_powers import objects
    from .rule_targeting import area_geometry
    from .rule_world import contains, line_of_effect
    from .scene_objects import corners

    room = execution.room
    shape, center = area_geometry(execution, program.target)
    selected = []
    for obj in objects(room):
        if obj.get("fixed", True) or obj.get("carried_by") or not obj.get("position"):
            continue
        point = obj["position"]
        C = grid.center(point)
        z = obj.get("elevation_ft", grid.elevation(room["combat"]["map"], point))
        if not contains(shape, [C["x"], C["y"], z]):
            continue
        if program.target.area.propagation != "explicit_override" and not line_of_effect(
            room, center, point, from_elevation_ft=shape["origin"][2], to_elevation_ft=z):
            continue
        if not obj.get("dimensions_ft"):
            raise ValueError("请先登记区域内未固定物件的实际长、宽、高：" + obj.get("name", obj["id"]))
        if all(contains(shape, corner) for corner in corners(room, obj)):
            selected.append(obj)
    return selected


def push_area_objects(execution, step, program):
    from .psionic_powers import actor_xyz
    from . import battlefield as grid
    from .rule_targeting import area_geometry

    room = execution.room
    selected = list(area_objects(execution, program))
    shape, _ = area_geometry(execution, program.target)
    results = []
    for obj in selected:
        start = copy.deepcopy(obj["position"])
        z = obj.get("elevation_ft", grid.elevation(room["combat"]["map"], start))
        distance, path = 0, []
        for point, next_z, traveled in ray(room, actor_xyz(room, execution.actor), start, z,
                                           push_distance(execution, step), shape["direction"]):
            previous = obj["position"]
            if blocked(room, previous, point, obj.get("elevation_ft", z), next_z, object_id=obj["id"], obj=obj):
                break
            obj.update(position=point, elevation_ft=next_z)
            path.append(copy.deepcopy(point))
            distance = traveled
        # A push supplies no suspension; unsecured objects settle on the floor.
        obj["elevation_ft"] = grid.elevation(room["combat"]["map"], obj["position"])
        results.append(dict(object_id=obj["id"], position=copy.deepcopy(obj["position"]), distance_ft=distance, path=path))
    return dict(objects=results)


def move(execution, step, recipient):
    from . import dnd2024 as dnd, tactical, battlefield as grid
    from .rule_entities import world_point
    from .rule_world import moved, movement_cost
    from .rule_decisions import offer

    room = execution.room
    b = room["combat"]
    key = recipient["id"]
    destination = world_point(room, execution.choices[step.destination_parameter])
    origin = copy.deepcopy(b["positions"][key])
    if any(p == destination for other, p in b["positions"].items() if other != key):
        raise ValueError("移动落点被占据")
    maximum = number(execution.ev(step.distance_ft, recipient))
    if maximum < 0:
        raise ValueError("移动距离不能为负")
    if step.mode == "teleport":
        if grid.distance(b["map"], origin, destination) > maximum or not grid.standable(
            b["map"], destination
        ):
            raise ValueError("传送落点非法或超过距离")
        if step.provokes_opportunity:
            raise ValueError("传送不能触发借机攻击")
        cells = [destination]
        cost = 0
    else:
        if step.mode == "walk" and (
            not tactical.mobile(recipient) or recipient["dnd"]["effective_speed"] == 0
        ):
            raise ValueError("目标无法主动移动")
        cells, cost = grid.path(
            b["map"],
            origin,
            destination,
            grid.occupied(room, key),
            room=room,
            actor_id=key,
        )
        if step.mode == "forced":
            cost = 5 * len(cells)
        elif "prone" in recipient["conditions"]:
            cost *= 2
        if cost > maximum:
            raise ValueError("路线超过能力允许的移动距离")
    budget = b["budgets"][key]
    if step.uses_movement_budget and cost > budget["movement"]:
        raise ValueError("剩余移动距离不足")
    path = []
    spent = 0
    offered = getattr(execution, "_movement_reactors", set())
    execution._movement_reactors = offered
    for point in cells:
        previous = b["positions"][key]
        if step.provokes_opportunity:
            for other in tactical.reaction_candidates(
                room, recipient, previous, point, offered
            ):
                reactor = dnd.actor(room, other)
                offered.add(other)
                answer = offer(
                    room,
                    reactor,
                    execution.definition,
                    key="move:" + step.id + ":" + other,
                    title=reactor["name"] + "：是否进行借机攻击？",
                )
                if answer["accepted"]:
                    from .rule_entities import natural_weapons

                    weapons = natural_weapons(reactor)
                    weapon = (
                        weapons[0]["id"] if weapons else reactor["dnd"]["weapons"][0]
                    )
                    dnd.attack(
                        room,
                        reactor,
                        recipient,
                        weapon_id=weapon,
                        distance=tactical.distance(room, other, key),
                        reaction=True,
                    )
                    if not tactical.mobile(recipient):
                        return dict(
                            path=path,
                            position=b["positions"][key],
                            spent_ft=spent,
                            interrupted=True,
                        )
        n = (
            0
            if step.mode == "teleport"
            else (
                5
                if step.mode == "forced"
                else grid.step_cost(b["map"], previous, point)
                * movement_cost(room, previous, point, key)
                * (2 if "prone" in recipient["conditions"] else 1)
            )
        )
        if step.uses_movement_budget:
            if n > budget["movement"]:
                break
            budget["movement"] -= n
        b["positions"][key] = point
        spent += n
        path.append(point)
        moved(
            room,
            key,
            previous,
            point,
            forced=step.mode == "forced",
            teleport=step.mode == "teleport",
        )
        if step.mode == "walk" and not tactical.mobile(recipient):
            break
    return dict(path=path, position=b["positions"][key], spent_ft=spent)
