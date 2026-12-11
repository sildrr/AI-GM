"""Persistent zones, perception and same-map relocation, using physical hex geometry."""

import copy, math
from .rule_eval import number, boolean, integer
from .store import uid

KINDS = {"persistent_zones", "perception_knowledge", "topology_planes"}
STEPS = {"create_zone", "relocate_zone", "escape_zone", "apply_perception", "relocate"}


def emit_sound(execution, step):
    """Report a momentary audible event; never persist it as a world effect."""
    from . import dnd2024 as dnd
    from .psionic_powers import actor_xyz
    from .common_actions import break_hide

    room = execution.room
    radius = number(execution.ev(step.radius_ft))
    if not 0 <= radius <= 10000:
        raise ValueError("声响范围无效")
    center = actor_xyz(room, execution.actor)
    silent = any(e.get("type") == "silence" for e in execution.actor["dnd"].get("effects", []))
    listeners = []
    if not silent:
        break_hide(room, execution.actor, "制造了可听见的巨大声响")
        for actor in dnd.actors(room):
            if (actor["id"] not in room["combat"]["positions"] or actor["dnd"]["death"]["dead"]
                    or set(actor["conditions"]) & {"deafened", "unconscious"}):
                continue
            if any(e.get("type") == "silence" for e in actor["dnd"].get("effects", [])):
                continue
            if math.dist(center, actor_xyz(room, actor)) <= radius + 1e-8:
                listeners.append(actor["id"])
    return dict(source=execution.actor["id"], origin=center, radius_ft=radius,
                description=step.description, suppressed=silent, listener_ids=listeners)


def emit_message(execution, step, target_id, results):
    from . import dnd2024 as dnd

    text = execution.ev(step.text, results=results)
    if not isinstance(text, str) or not text.strip() or len(text) > 500:
        raise ValueError("传讯内容无效")
    target = dnd.actor(execution.room, target_id)
    return dict(source=execution.actor["id"], recipient=target["id"], text=text)


def status(spec):
    missing = []
    if spec.kind == "persistent_zones" and set(spec.affects) - {"creature"}:
        missing.append("zone_object_terrain_callbacks")
    if spec.kind == "perception_knowledge" and spec.illusion_check_program:
        missing.append("illusion_adjudication_callback")
    if spec.kind == "topology_planes" and (
        spec.travel != "teleport"
        or not spec.same_plane_only
        or spec.destination != "visible_point"
        or spec.occupied not in {"reject", "nearest_valid"}
        or spec.return_anchor != "none"
    ):
        missing.append("cross_plane_location_workflow")
    return missing


def xyz(room, point):
    from . import battlefield as grid

    value = grid.center(point)
    return (value["x"], value["y"], grid.elevation(room["combat"]["map"], point))


def origin(room, zone):
    from . import dnd2024 as dnd
    b = room["combat"]
    anchor = zone["spec"]["anchor"]
    actor = (
        zone["source"]
        if anchor == "owner"
        else zone["target"] if anchor == "target" else None
    )
    from .psionic_powers import actor_xyz

    return (
        actor_xyz(room, dnd.actor(room, actor))
        if actor in b.get("positions", {})
        else tuple(zone["origin"])
    )


def cube_frame(zone, point, center):
    """Local coordinates and bounds of an oriented face-origin cube."""
    g = zone.get("geometry", zone["spec"]["geometry"])
    if g.get("cube_origin", "center") == "center":
        return [a - b for a, b in zip(point, center)], [-g["length_ft"] / 2] * 3, [g["length_ft"] / 2] * 3
    forward = zone["direction"]
    horizontal = math.hypot(forward[0], forward[1])
    right = [-forward[1] / horizontal, forward[0] / horizontal, 0] if horizontal > 1e-8 else [1, 0, 0]
    up = [forward[1] * right[2] - forward[2] * right[1],
          forward[2] * right[0] - forward[0] * right[2],
          forward[0] * right[1] - forward[1] * right[0]]
    angle = math.radians(zone.get("face_rotation_degrees", 0))
    rotated_right = [a * math.cos(angle) + b * math.sin(angle) for a, b in zip(right, up)]
    rotated_up = [b * math.cos(angle) - a * math.sin(angle) for a, b in zip(right, up)]
    delta = [a - b for a, b in zip(point, center)]
    local = [sum(a * b for a, b in zip(delta, axis)) for axis in (forward, rotated_right, rotated_up)]
    local[1] += zone.get("face_horizontal_ft", g["length_ft"] / 2)
    local[2] += zone.get("face_vertical_ft", 0)
    return local, [0] * 3, [g["length_ft"]] * 3


def contains(zone, point, center=None):
    geometry = zone.get("geometry", zone["spec"]["geometry"])
    center = center or zone["origin"]
    v = [a - b for a, b in zip(point, center)]
    depth = zone["spec"].get("surface_depth_ft")
    if depth is not None and not -1e-8 <= v[2] <= depth + 1e-8:
        return False
    shape = geometry["shape"]
    if shape in {"sphere", "emanation"}:
        return sum(n * n for n in v) <= geometry["radius_ft"] ** 2 + 1e-8
    if shape == "cylinder":
        return (
            v[0] ** 2 + v[1] ** 2 <= geometry["radius_ft"] ** 2 + 1e-8
            and -1e-8 <= v[2] <= geometry["height_ft"] + 1e-8
        )
    if shape == "cube":
        local, lows, highs = cube_frame(zone, point, center)
        return all(lo - 1e-8 <= n <= hi + 1e-8 for n, lo, hi in zip(local, lows, highs))
    direction = zone["direction"]
    projection = sum(a * b for a, b in zip(v, direction))
    lateral = max(0, sum(n * n for n in v) - projection**2)
    if shape == "cone":
        return (
            -1e-8 <= projection <= geometry["length_ft"] + 1e-8
            and lateral <= projection**2 / 4 + 1e-8
        )
    return (
        -1e-8 <= projection <= geometry["length_ft"] + 1e-8
        and lateral <= geometry["width_ft"] ** 2 / 4 + 1e-8
    )


def crossings(zone, a, b, center):
    """Intersect segment with all analytic boundary surfaces, then classify intervals."""
    g = zone.get("geometry", zone["spec"]["geometry"])
    shape = g["shape"]
    v = [x - y for x, y in zip(a, center)]
    d = [x - y for x, y in zip(b, a)]
    cuts = {0.0, 1.0}

    def polynomial(A, B, C):
        if abs(A) < 1e-10:
            if abs(B) > 1e-10:
                x = -C / B
                if 0 < x < 1:
                    cuts.add(x)
            return
        disc = B * B - 4 * A * C
        if disc >= 0:
            for x in (
                (-B - math.sqrt(disc)) / (2 * A),
                (-B + math.sqrt(disc)) / (2 * A),
            ):
                if 0 < x < 1:
                    cuts.add(x)

    if shape in {"sphere", "emanation", "cylinder"}:
        dimensions = range(2) if shape == "cylinder" else range(3)
        polynomial(
            sum(d[i] ** 2 for i in dimensions),
            2 * sum(v[i] * d[i] for i in dimensions),
            sum(v[i] ** 2 for i in dimensions) - g["radius_ft"] ** 2,
        )
        if shape == "cylinder":
            for height in (0, g["height_ft"]):
                polynomial(0, d[2], v[2] - height)
    elif shape == "cube":
        if g.get("cube_origin", "center") == "face":
            local_a, lows, highs = cube_frame(zone, a, center)
            local_b, _, _ = cube_frame(zone, b, center)
            for A, B, lo, hi in zip(local_a, local_b, lows, highs):
                for boundary in (lo, hi):
                    polynomial(0, B - A, A - boundary)
        else:
            for i in range(3):
                for sign in (-1, 1):
                    polynomial(0, d[i], v[i] - sign * g["length_ft"] / 2)
        if zone["spec"].get("surface_depth_ft") is not None:
            for height in (0, zone["spec"]["surface_depth_ft"]):
                polynomial(0, d[2], v[2] - height)
    else:
        direction = zone["direction"]
        p = sum(x * y for x, y in zip(v, direction))
        q = sum(x * y for x, y in zip(d, direction))
        for end in (0, g["length_ft"]):
            polynomial(0, q, p - end)
        factor = 1.25 if shape == "cone" else 1
        radius = 0 if shape == "cone" else g["width_ft"] ** 2 / 4
        polynomial(
            sum(x * x for x in d) - factor * q * q,
            2 * (sum(x * y for x, y in zip(v, d)) - factor * p * q),
            sum(x * x for x in v) - factor * p * p - radius,
        )
    cuts = sorted(cuts)
    out = []
    was = contains(zone, a, center)
    for lo, hi in zip(cuts, cuts[1:]):
        middle = (lo + hi) / 2
        now = contains(zone, [x + y * middle for x, y in zip(a, d)], center)
        if now != was:
            out.append(("enter" if now else "leave", lo))
            was = now
    final = contains(zone, b, center)
    if final != was:
        out.append(("enter" if final else "leave", 1.0))
    return out


def active(zone, room):
    return (
        not zone.get("suppressed")
        and not zone.get("suppressed_by")
        and zone.get("expires_hours", float("inf")) > room.get("elapsed_hours", 0)
    )


def affect(room, zone, actor_id):
    from .rule_library import pinned
    from .rule_runtime import Execution
    from . import dnd2024 as dnd

    lib = pinned(zone["library_digest"])
    definition = lib.definitions[zone["definition_id"]]
    source = dnd.actor(room, zone["source"])
    target = dnd.actor(room, actor_id)
    if target["dnd"]["death"]["dead"]:
        return False
    ex = Execution(
        room,
        source,
        definition,
        zone.get("choices", {}),
        lib,
        event=dict(target_id=actor_id),
    )
    spec = lib.mechanics[zone["spec_id"]]
    if spec.geometry.propagation != "explicit_override":
        from .rule_entities import world_point

        center = origin(room, zone)
        point = world_point(room, dict(plane_id="material", map_id=room["combat"]["encounter_id"],
                            x_ft=center[0], y_ft=center[1], z_ft=center[2]))
        if not line_of_effect(room, point, room["combat"]["positions"][actor_id]):
            return False
    return all(boolean(ex.ev(p, target)) for p in spec.predicates)


def callback(room, state, event_name, target_id):
    from .rule_library import pinned
    from .rule_runtime import Execution, _limit_stamp
    from .rule_auxiliary import invoke
    from . import dnd2024 as dnd
    from .rule_decisions import journal

    lib = pinned(state["library_digest"])
    definition = lib.definitions[state["definition_id"]]
    spec = lib.mechanics[state["spec_id"]]
    source = dnd.actor(room, state["source"])
    target = dnd.actor(room, target_id)
    run = journal()
    event = dict(
        id=run.event_id() if run else uid(),
        target_id=target_id,
        actor_id=source["id"],
        effect=dict(id=state["id"]),
        zone=dict(id=state["id"]),
        task=dict(id=state["id"], phase=state.get("phase", "")),
        cast_id=state["cast_id"],
    )
    ex = Execution(
        room, source, definition, state.get("choices", {}).copy(), lib, event=event
    )
    ex.callback_targets = {target_id}
    for cb in spec.callbacks:
        if cb.event != event_name or not all(
            boolean(ex.ev(p, target)) for p in cb.conditions
        ):
            continue
        if cb.limit:
            key = (
                cb.program
                + ":"
                + _limit_stamp(room, cb.limit, source, event)
                + ":"
                + str([ex.ev(p, target) for p in cb.limit.key_by])
            )
            counts = state.setdefault("limits", {})
            if counts.get(key, 0) >= cb.limit.count:
                continue
            counts[key] = counts.get(key, 0) + 1
        program = next(p for p in definition.programs if p.id == cb.program)
        if program.target.entity == "creature":
            ex.choices[program.target.parameter] = [target_id]
        invoke(ex, cb.program, [target_id], target_id, {}, event)
    return dict(effects=ex.effects, trace=ex.trace)


def blink(execution, target_id):
    from . import battlefield as grid, dnd2024 as dnd, rules

    actor = dnd.actor(execution.room, target_id)
    result = rules.roll("d20")
    value = dict(target_id=target_id, roll=result)
    battle = execution.room.get("combat") or {}
    terrain = battle.get("map")
    origin = battle.get("positions", {}).get(target_id)
    if result["total"] < 11 or not terrain or not origin:
        value["teleported"] = False
        return value
    occupied = {
        (point["x"], point["y"])
        for key, point in battle.get("positions", {}).items()
        if key != target_id and dnd.actor(execution.room, key)["hp"] > 0
    }
    candidates = []
    for y in range(terrain["height"]):
        for x in range(terrain["width"]):
            point = {"x": x, "y": y}
            if (x, y) in occupied or (x, y) == (origin["x"], origin["y"]) or not grid.standable(terrain, point):
                continue
            if grid.distance(terrain, origin, point) <= 10 and grid.visible(terrain, origin, point):
                candidates.append(point)
    if not candidates:
        value["teleported"] = False
        return value
    candidates.sort(key=lambda point: (grid.distance(terrain, origin, point), point["y"], point["x"]))
    destination = candidates[0]
    battle["positions"][target_id] = destination
    moved(execution.room, target_id, origin, destination, teleport=True)
    value.update(teleported=True, position=destination)
    return value


def create_zone(execution, step, program, target_id):
    from . import dnd2024 as dnd
    from .rule_entities import expiration, world_point
    from .rule_library import pin
    from .psionic_powers import actor_xyz

    spec = execution.lib.mechanics[step.spec_id]
    room = execution.room
    b = room.get("combat") or {}
    if not b.get("map"):
        raise ValueError("持续区域需要地图")
    point = (
        world_point(room, execution.choices[step.point_parameter])
        if step.point_parameter
        else b["positions"][
            execution.actor["id"] if spec.geometry.origin == "actor" else target_id
        ]
    )
    if step.point_parameter:
        from . import battlefield as grid

        source_point = b["positions"][execution.actor["id"]]
        if program.target.range_ft is None or grid.distance(
            b["map"], source_point, point
        ) > number(execution.ev(program.target.range_ft)):
            raise ValueError("持续区域落点超出声明范围")
        if program.target.requires_sight and not grid.visible(
            b["map"], source_point, point
        ):
            raise ValueError("持续区域落点不可见")
    if spec.requires_unoccupied_ground:
        from . import battlefield as grid

        if not grid.standable(b["map"], point):
            raise ValueError("持续区域需要可站立的地面")
        center = xyz(room, point)
        if any(
            target["id"] in b["positions"]
            and not target["dnd"]["death"]["dead"]
            and math.dist(actor_xyz(room, target), center) < 5 - 1e-6
            for target in dnd.actors(room)
        ):
            raise ValueError("持续区域的初始地面空间已被占据")
    direction = dict(x=1, y=0, z=0)
    if spec.geometry.direction_parameter:
        direction = execution.choices[spec.geometry.direction_parameter]
    length = math.sqrt(sum(direction[k] ** 2 for k in ("x", "y", "z")))
    if length <= 0:
        raise ValueError("区域方向不能为空")
    state = dict(
        id=uid(),
        source=execution.actor["id"],
        target=target_id,
        spec=spec.model_dump(mode="json"),
        spec_id=spec.id,
        origin=xyz(room, point),
        direction=[direction[k] / length for k in ("x", "y", "z")],
        definition_id=execution.definition.id,
        library_digest=execution.lib.digest,
        cast_id=execution.cast_id,
        choices=copy.deepcopy(execution.choices),
    )
    from .rule_targeting import face_choices

    state.update(face_choices(execution, spec.geometry))
    if spec.geometry.radius_multiplier is not None:
        from .rule_targeting import resolved_geometry

        state["geometry"] = resolved_geometry(execution, spec.geometry)
    state.update(expiration(execution, spec.duration))
    if program.duration and program.duration.concentration:
        state["concentration_source"] = execution.actor["id"]
    pin(execution.lib)
    room.setdefault("rule_runtime", {}).setdefault("zones", []).append(state)
    if spec.dispersed_by_strong_wind and b["map"].get("wind", "calm") == "strong":
        from .rule_wind import disperse

        return dict(effect_id=state["id"], dispersed=disperse(room))
    for target in dnd.actors(room):
        if (
            target["id"] in b["positions"]
            and contains(
                state, actor_xyz(room, target), origin(room, state)
            )
            and affect(room, state, target["id"])
        ):
            callback(room, state, "created", target["id"])
    return dict(effect_id=state["id"])


def movement_cost(room, a, b, actor_id):
    if not room:
        return 1
    A, B = xyz(room, a), xyz(room, b)
    multiplier = 1
    for zone in room.get("rule_runtime", {}).get("zones", []):
        if not active(zone, room) or not affect(room, zone, actor_id):
            continue
        center = origin(room, zone)
        touches = (
            contains(zone, A, center)
            or contains(zone, B, center)
            or bool(crossings(zone, A, B, center))
        )
        if not touches:
            continue
        if zone["spec"]["movement"] == "blocked":
            return math.inf
        if zone["spec"]["movement"] == "difficult":
            multiplier = 2
    return multiplier


def movable_zone(execution, spec):
    """An action can move only the zone of its original cast and fixed policy."""
    from .rule_lifetime import due

    candidates = [z for z in execution.room.get("rule_runtime", {}).get("zones", [])
                  if z["source"] == execution.actor["id"] and z["spec_id"] == spec.id
                  and z["cast_id"] == execution.cast_id and z["library_digest"] == execution.lib.digest
                  and active(z, execution.room) and not due(execution.room, copy.deepcopy(z))]
    if len(candidates) != 1 or spec.anchor != "fixed" or spec.relocation_range_ft is None:
        raise ValueError("没有唯一可传送的原施法区域")
    return candidates[0]


def bound_conditions(actor, spec):
    return [e for e in actor["dnd"].get("effects", []) if e.get("type") == "rule_condition"
            and e.get("bound_zone_spec_id") == spec.id and e.get("condition") == spec.escape.condition
            and not e.get("suppressed") and not e.get("suppressed_by")]


def escape_state(execution, spec):
    from .rule_lifetime import due
    from .psionic_powers import actor_xyz

    zones = {z["id"]: z for z in execution.room.get("rule_runtime", {}).get("zones", [])}
    for effect in bound_conditions(execution.actor, spec):
        zone = zones.get(effect["bound_zone_id"])
        if (zone and active(zone, execution.room) and not due(execution.room, copy.deepcopy(zone))
                and (not zone["spec"].get("release_bound_conditions_on_leave", True)
                     or contains(zone, actor_xyz(execution.room, execution.actor), origin(execution.room, zone)))):
            return effect, zone
    raise ValueError("角色未受此区域的有效束缚")


def preflight(execution):
    for key in execution.definition.mechanic_ids:
        spec = execution.lib.mechanics[key]
        if spec.kind == "persistent_zones" and spec.escape and spec.escape.action_id == execution.definition.id:
            escape_state(execution, spec)


def escape_zone(execution, spec):
    from . import dnd2024 as dnd
    from .rule_runtime import Execution
    from .rule_library import pinned
    from .rule_effects import end

    effect, zone = escape_state(execution, spec)
    original = pinned(zone["library_digest"])
    policy = original.mechanics[zone["spec_id"]].escape
    caster = dnd.actor(execution.room, zone["source"])
    source = Execution(execution.room, caster, original.definitions[zone["definition_id"]], zone["choices"], original)
    result = dnd.d20(execution.actor, policy.ability, "check", skill=policy.skill, dc=integer(source.ev(policy.dc)))
    if result["success"]:
        end(execution.room, effect["id"])
    return dict(effect_id=effect["id"], success=result["success"], check=result)


def relocate_zone(execution, step):
    from . import dnd2024 as dnd
    from .rule_entities import world_point
    from .psionic_powers import actor_xyz

    room = execution.room
    spec = execution.lib.mechanics[step.spec_id]
    zone = movable_zone(execution, spec)
    point = world_point(room, execution.choices[step.point_parameter])
    destination = xyz(room, point)
    if math.dist(zone["origin"], destination) > spec.relocation_range_ft + 1e-6:
        raise ValueError("区域传送超过允许距离")
    if math.dist(zone["origin"], destination) < 1e-6:
        raise ValueError("区域传送需要不同的落点")
    previous = tuple(zone["origin"])
    zone["origin"] = destination
    for target in dnd.actors(room):
        if target["id"] not in room["combat"]["positions"]:
            continue
        position = actor_xyz(room, target)
        if (contains(zone, position, destination) and not contains(zone, position, previous)
                and affect(room, zone, target["id"])):
            callback(room, zone, "enter", target["id"])
    return dict(effect_id=zone["id"], position=point)


def decorate_option(room, actor, definition, lib, row):
    """Supply legal zone destinations to the existing ability form."""
    from .rule_ongoing import continuation
    from .rule_runtime import Execution
    from .rule_library import pinned
    from .rule_contract import walk_steps

    for key in definition.mechanic_ids:
        link = lib.mechanics[key]
        if link.kind != "ongoing_effects" or link.continuation_action != definition.id or not link.continuation_parameters:
            continue
        try:
            state = continuation(Execution(room, actor, definition, {}, lib), link)
            original = pinned(state["library_digest"])
            source = original.definitions[state["definition_id"]]
            program = next(p for p in source.programs if p.id == link.continuation_program)
            ex = Execution(room, actor, source, state["choices"].copy(), original, event=dict(cast_id=state["cast_id"]))
            for step in walk_steps(program.steps):
                if step.type != "relocate_zone":
                    continue
                zone = movable_zone(ex, original.mechanics[step.spec_id])
                terrain = room["combat"]["map"]
                points = [dict(position=dict(x=x, y=y), label=f"({x}, {y})")
                          for y in range(terrain["height"]) for x in range(terrain["width"])
                          if 1e-6 < math.dist(zone["origin"], xyz(room, dict(x=x, y=y)))
                          <= original.mechanics[step.spec_id].relocation_range_ft + 1e-6]
                for parameter in row["parameters"]:
                    if parameter["id"] == step.point_parameter:
                        parameter["points"] = points
        except ValueError as error:
            row.update(available=False, unavailable_reason=str(error))
    return row


def moved(room, actor_id, a, b, forced=False, teleport=False, *, from_elevation_ft=None, to_elevation_ft=None):
    from . import dnd2024 as dnd

    from .combat_styles import expire_protection

    expire_protection(room)
    from .battle_maneuvers import moved as maneuver_moved

    maneuver_moved(room, actor_id, a, b, forced=forced, teleport=teleport)
    from .rule_ongoing import tick as ongoing_tick

    ongoing_tick(room)
    A, B = xyz(room, a), xyz(room, b)
    from .psionic_powers import actor_xyz

    mover = dnd.actor(room, actor_id)
    airborne = mover["dnd"].get("psi_air", {}).get("elevation_ft")
    A = (*A[:2], from_elevation_ft if from_elevation_ft is not None else airborne if airborne is not None else A[2])
    B = (*B[:2], to_elevation_ft if to_elevation_ft is not None else airborne if airborne is not None else B[2])
    for zone in list(room.get("rule_runtime", {}).get("zones", [])):
        if not active(zone, room) or forced and not zone["spec"]["forced_entry_counts"]:
            continue
        anchored = (
            zone["spec"]["anchor"] in {"owner", "target"}
            and (
                zone["source"] if zone["spec"]["anchor"] == "owner" else zone["target"]
            )
            == actor_id
        )
        targets = dnd.actors(room) if anchored else [dnd.actor(room, actor_id)]
        for target in targets:
            if target["id"] not in room["combat"]["positions"]:
                continue
            if not affect(room, zone, target["id"]):
                continue
            if anchored:
                P = actor_xyz(room, target)
                start = [p - x for p, x in zip(P, A)]
                finish = [p - x for p, x in zip(P, B)]
                center = (0, 0, 0)
            else:
                start, finish, center = A, B, origin(room, zone)
            events = (
                crossings(zone, start, finish, center)
                if not teleport
                else (
                    [("leave", 0)]
                    if contains(zone, start, center)
                    and not contains(zone, finish, center)
                    else (
                        [("enter", 1)]
                        if not contains(zone, start, center)
                        and contains(zone, finish, center)
                        else []
                    )
                )
            )
            for event, _ in events:
                callback(room, zone, event, target["id"])
    from .rule_conditions import tick_bound

    tick_bound(room)


def line_of_effect(room, a, b, *, from_elevation_ft=None, to_elevation_ft=None):
    from . import battlefield as grid

    A, B = xyz(room, a), xyz(room, b)
    if from_elevation_ft is None and to_elevation_ft is None:
        if not grid.visible(room["combat"]["map"], a, b):
            return False
    else:
        from .psionic_powers import line

        A = (A[0], A[1], A[2] if from_elevation_ft is None else from_elevation_ft)
        B = (B[0], B[1], B[2] if to_elevation_ft is None else to_elevation_ft)
        if not line(room, a, b, A[2], B[2]):
            return False
    return not any(
        active(z, room)
        and z["spec"]["sight"] == "blocked"
        and (
            contains(z, A, origin(room, z))
            or contains(z, B, origin(room, z))
            or crossings(z, A, B, origin(room, z))
        )
        for z in room.get("rule_runtime", {}).get("zones", [])
    )


def perceives_with(room, source_id, target_id, kinds):
    """Require an active, in-range sense that can actually perceive this target."""
    if not room.get("combat", {}).get("map") or not {
        source_id, target_id
    } <= room["combat"].get("positions", {}).keys():
        return False
    return visible(room, source_id, target_id, sense_kinds=kinds)


def obscures(room, zone, a, b):
    """Intersect the sight ray with fog that can actually reach it from its origin."""
    center = origin(room, zone)
    intervals = crossings(zone, a, b, center)
    if not (contains(zone, a, center) or contains(zone, b, center) or intervals):
        return False
    # Older fixtures and explicitly unblocked effects retain their geometry.
    geometry = zone.get("geometry", zone["spec"]["geometry"])
    if not zone["spec"].get("source_definition_id") or geometry.get("propagation") == "explicit_override":
        return True
    from . import battlefield as grid
    from .psionic_powers import line

    terrain = room["combat"]["map"]
    def cell(point):
        y = round((point[1] - grid.RADIUS) / grid.ROW_STEP)
        x = round((point[0] - grid.CELL / 2) / grid.CELL - (y % 2) * 0.5)
        return dict(x=max(0, min(terrain["width"]-1, x)), y=max(0, min(terrain["height"]-1, y)))
    cuts = sorted({0.0, 1.0, *(t for _, t in intervals)})
    samples = [a, b] + [[x + (y-x)*(lo+hi)/2 for x,y in zip(a,b)] for lo,hi in zip(cuts,cuts[1:])]
    for point in samples:
        if not contains(zone, point, center):
            continue
        if grid.obstacle_blocks(terrain, dict(x=center[0],y=center[1]), dict(x=point[0],y=point[1]),
                                center[2]+5, point[2]+5, "vision"):
            continue
        if line(room, cell(center), cell(point), center[2], point[2]):
            return True
    return False


def sees_point(room, observer, point, elevation_ft):
    """Visual-only area stimuli cannot be seen through fog or with blindsight."""
    from .psionic_powers import actor_xyz

    if {"blinded", "unconscious"} & set(observer["conditions"]):
        return False
    from .rule_light import illumination

    source = room["combat"]["positions"][observer["id"]]
    A = actor_xyz(room, observer)
    B = (*xyz(room, point)[:2], elevation_ft)
    from .rule_eval import evaluate
    from .rule_mechanics import Perception, Sense
    from .rule_runtime import context

    senses = [Sense(kind=kind, range_ft=dict(type="constant", value=radius))
              for kind, radius in observer["dnd"].get("senses", {}).items()
              if kind in {"darkvision", "truesight"} and type(radius) is int and radius > 0]
    for effect in room.get("rule_runtime", {}).get("perceptions", []):
        if effect.get("target", effect["source"]) == observer["id"] and active(effect, room):
            senses.extend(Perception.model_validate(effect["spec"]).senses)
    visual_senses = {
        sense.kind for sense in senses
        if sense.kind in {"darkvision", "truesight"}
        and not ("deafness" in sense.blocked_by and "deafened" in observer["conditions"])
        and math.dist(A, B) <= number(evaluate(sense.range_ft, context(room, observer)))
    }
    if illumination(room, point, elevation_ft) == "darkness" and not visual_senses:
        return False
    if not line_of_effect(room, source, point, from_elevation_ft=A[2], to_elevation_ft=B[2]):
        return False
    return not any(
        active(zone, room)
        and (zone["spec"]["sight"] in {"blocked", "heavily_obscured"}
             or zone["spec"]["sight"] == "magical_darkness" and "truesight" not in visual_senses)
        and obscures(room, zone, A, B)
        for zone in room.get("rule_runtime", {}).get("zones", [])
    )


def visible(room, source_id, target_id, *, sense_kinds=None):
    from . import dnd2024 as dnd, battlefield as grid

    from . import tactical

    source = dnd.actor(room, source_id)
    target = dnd.actor(room, target_id)
    obscured = False
    magical_darkness = False
    if tactical.enabled(room):
        b = room["combat"]
        a = b["positions"][source_id]
        p = b["positions"][target_id]
        airborne = source["dnd"].get("psi_air") or target["dnd"].get("psi_air")
        if airborne:
            from .psionic_powers import line as air_line, elevation, actor_xyz

            if not air_line(room, a, p, elevation(room, source), elevation(room, target)):
                return False
            A, B = actor_xyz(room, source), actor_xyz(room, target)
        else:
            if not line_of_effect(room, a, p):
                return False
            A, B = xyz(room, a), xyz(room, p)
        obscured = any(
            active(z, room)
            and z["spec"]["sight"] in {"blocked", "heavily_obscured"}
            and obscures(room, z, A, B)
            for z in room.get("rule_runtime", {}).get("zones", [])
        )
        magical_darkness = any(
            active(zone, room)
            and zone["spec"]["sight"] == "magical_darkness"
            and obscures(room, zone, A, B)
            for zone in room.get("rule_runtime", {}).get("zones", [])
        )
    normal = (
        not obscured
        and not magical_darkness
        and "blinded" not in source["conditions"]
        and "invisible" not in target["conditions"]
    )
    from .rule_light import illumination

    lit = not tactical.enabled(room) or illumination(room, p, B[2]) != "darkness"
    visual = normal
    normal = normal and lit
    from .rule_mechanics import Perception, Sense
    from .rule_runtime import context
    from .rule_eval import evaluate

    distance = tactical.distance(room, source_id, target_id) if tactical.enabled(room) else 5
    # Trusted creature/form cards retain natural senses on the sheet. Use the
    # same range and occlusion checks as source-owned perception effects.
    senses = [Sense(kind=kind, range_ft=dict(type="constant", value=radius))
              for kind, radius in source["dnd"].get("senses", {}).items()
              if kind in {"normal", "darkvision", "blindsight", "truesight"}
              and type(radius) is int and radius > 0]
    for effect in room.get("rule_runtime", {}).get("perceptions", []):
        if effect.get("target", effect["source"]) != source_id or not active(
            effect, room
        ):
            continue
        senses.extend(Perception.model_validate(effect["spec"]).senses)
    sees_invisible = any(
        sense.kind == "see_invisible"
        and distance <= number(evaluate(sense.range_ft, context(room, source, target=target)))
        and not ("deafness" in sense.blocked_by and "deafened" in source["conditions"])
        for sense in senses
    )
    if sees_invisible and not obscured and not magical_darkness and "blinded" not in source["conditions"]:
        visual = True
        normal = lit
    for sense in senses:
        if sense_kinds is not None and sense.kind not in sense_kinds:
            continue
        if distance > number(
            evaluate(sense.range_ft, context(room, source, target=target))
        ):
            continue
        if (
            "blindness" in sense.blocked_by
            and "blinded" in source["conditions"]
            or "deafness" in sense.blocked_by
            and "deafened" in source["conditions"]
        ):
            continue
        if sense.kind == "blindsight":
            return True
        # Truesight pierces visual illusions and invisibility, not fog or
        # other heavy obscuration, and still requires functioning eyes.
        if sense.kind == "truesight" and not obscured and "blinded" not in source["conditions"]:
            return True
        if sense.kind == "see_invisible" and not obscured and not magical_darkness and "blinded" not in source["conditions"] and lit:
            return True
        if sense.kind == "darkvision" and visual:
            return True
        if sense.kind == "normal" and normal:
            return True
    return normal if sense_kinds is None else False


def detect_magic(room, observer):
    """Return active magical world effects within the observer's magic-sense range."""
    from . import dnd2024 as dnd
    from .rule_eval import evaluate
    from .rule_mechanics import Perception
    from .rule_runtime import context
    from .psionic_powers import actor_xyz

    if not room.get("combat", {}).get("map") or observer["id"] not in room["combat"].get("positions", {}):
        return []
    senses = []
    for state in room.get("rule_runtime", {}).get("perceptions", []):
        if state.get("target", state.get("source")) != observer["id"] or not active(state, room):
            continue
        senses.extend(Perception.model_validate(state["spec"]).senses)
    magic = next((s for s in senses if s.kind == "magic"), None)
    if magic is None:
        return []
    origin = actor_xyz(room, observer)
    radius = number(evaluate(magic.range_ft, context(room, observer)))
    found = []
    from .rule_ongoing import states as ongoing_states, live as ongoing_live
    for holder, state in ongoing_states(room):
        if not ongoing_live(room, state):
            continue
        source_id = state.get("target", state.get("source"))
        if source_id not in room["combat"].get("positions", {}):
            continue
        point = actor_xyz(room, dnd.actor(room, source_id))
        if math.dist(origin, point) <= radius + 1e-8 and line_of_effect(
            room,
            room["combat"]["positions"][observer["id"]],
            room["combat"]["positions"][source_id],
        ):
            found.append(dict(id=state["id"], kind="effects", definition_id=state.get("definition_id"), source=state.get("source")))
    for field in ("zones", "perceptions"):
        for state in room.get("rule_runtime", {}).get(field, []):
            if not active(state, room) or state.get("id") == observer.get("id"):
                continue
            source_id = state.get("target", state.get("source"))
            point = None
            if source_id in room["combat"].get("positions", {}):
                point = actor_xyz(room, dnd.actor(room, source_id))
            elif field == "zones" and state.get("origin"):
                point = tuple(state["origin"])
            if point is None or math.dist(origin, point) > radius + 1e-8:
                continue
            if not line_of_effect(room, room["combat"]["positions"][observer["id"]], room["combat"]["positions"].get(source_id, room["combat"]["positions"][observer["id"]])):
                continue
            found.append(dict(id=state["id"], kind=field, definition_id=state.get("definition_id"), source=state.get("source")))
    return found


def handle(execution, step, program, targets, target_id, results):
    from . import dnd2024 as dnd, battlefield as grid
    from .rule_entities import world_point, expiration
    from .rule_library import pin

    spec = execution.lib.mechanics[step.spec_id]
    room = execution.room
    c = (
        dnd.actor(room, target_id)
        if getattr(step, "subject", "actor") == "target"
        else execution.actor
    )
    if step.type == "create_zone":
        return create_zone(execution, step, program, target_id)
    if step.type == "relocate_zone":
        return relocate_zone(execution, step)
    if step.type == "escape_zone":
        return escape_zone(execution, spec)
    if step.type == "apply_perception":
        state = dict(
            id=uid(),
            source=execution.actor["id"],
            target=c["id"],
            spec=spec.model_dump(mode="json"),
            spec_id=spec.id,
            definition_id=execution.definition.id,
            library_digest=execution.lib.digest,
            cast_id=execution.cast_id,
        )
        state.update(expiration(execution, program.duration))
        pin(execution.lib)
        room.setdefault("rule_runtime", {}).setdefault("perceptions", []).append(state)
        return dict(effect_id=state["id"])
    if step.type == "relocate":
        point = world_point(room, execution.choices[step.destination_parameter])
        b = room["combat"]
        old = b["positions"][c["id"]]
        if spec.range_ft is not None and grid.distance(b["map"], old, point) > number(
            execution.ev(spec.range_ft)
        ):
            raise ValueError("传送落点超出范围")
        if not grid.visible(b["map"], old, point):
            raise ValueError("无法看见传送落点")
        occupied = {
            (p["x"], p["y"])
            for key, p in b["positions"].items()
            if key != c["id"] and dnd.actor(room, key)["hp"] > 0
        }
        legal = (
            lambda p: grid.standable(b["map"], p) and (p["x"], p["y"]) not in occupied
        )
        if not legal(point):
            if spec.occupied != "nearest_valid":
                raise ValueError("传送落点被占据")
            choices = [
                dict(x=x, y=y)
                for y in range(b["map"]["height"])
                for x in range(b["map"]["width"])
                if legal(dict(x=x, y=y))
            ]
            if not choices:
                raise ValueError("没有可用的传送落点")
            choices.sort(key=lambda p: grid.distance(b["map"], point, p))
            point = choices[0]
        if spec.range_ft is not None and grid.distance(b["map"], old, point) > number(
            execution.ev(spec.range_ft)
        ):
            raise ValueError("最近的合法传送落点仍超过范围")
        if not line_of_effect(room, old, point):
            raise ValueError("传送落点被地形或持续屏障阻挡")
        b["positions"][c["id"]] = point
        moved(room, c["id"], old, point, teleport=True)
        return dict(position=point)
    raise ValueError("未知世界规则操作")


def tick(room, event_name=None, actor_id=None):
    from . import dnd2024 as dnd
    from .psionic_powers import actor_xyz

    if (room.get("combat") or {}).get("map", {}).get("wind", "calm") == "strong":
        from .rule_wind import disperse

        disperse(room)
    for field in ("zones", "perceptions"):
        for state in list(room.get("rule_runtime", {}).get(field, [])):
            if state["source"] not in {a["id"] for a in dnd.actors(room)}:
                room["rule_runtime"][field].remove(state)
                continue
            concentration = state.get("concentration_source")
            end = state.get("expires_hours", float("inf")) <= room.get(
                "elapsed_hours", 0
            ) and not (
                state.get("suppressed") and state.get("suppressed_clock") == "pauses"
            )
            from .rule_lifetime import due

            end = end or due(room, state, event_name, actor_id)
            if (
                concentration
                and (
                    dnd.actor(room, concentration)["dnd"].get("concentration") or {}
                ).get("cast_id")
                != state["cast_id"]
            ):
                end = True
            if end:
                if field == "zones":
                    for target in dnd.actors(room):
                        point = (
                            (room.get("combat") or {})
                            .get("positions", {})
                            .get(target["id"])
                        )
                        if (
                            point and (room.get("combat") or {}).get("map")
                            and contains(state, actor_xyz(room, target), origin(room, state))
                            and affect(room, state, target["id"])
                        ):
                            callback(room, state, "ended", target["id"])
                if state in room["rule_runtime"][field]:
                    room["rule_runtime"][field].remove(state)
                continue
            if (
                field == "zones"
                and active(state, room)
                and event_name in {"turn_start", "turn_end"}
                and actor_id in room["combat"]["positions"]
            ):
                if contains(
                    state,
                    actor_xyz(room, dnd.actor(room, actor_id)),
                    origin(room, state),
                ) and affect(room, state, actor_id):
                    battle = room["combat"]
                    stamp = [battle.get("encounter_id"), battle.get("serial", 0), actor_id]
                    if state.get("last_turn_callbacks", {}).get(event_name) != stamp:
                        state.setdefault("last_turn_callbacks", {})[event_name] = stamp
                        callback(room, state, event_name, actor_id)


    from .rule_conditions import tick_bound

    tick_bound(room)


def restore_state(fresh, original):
    from .rule_library import pinned, library, pin
    from .rule_mechanics import MECHANISM_MODELS
    from .rule_entities import validate_instance
    from . import dnd2024 as dnd

    raw = original.get("rule_runtime", {})
    actors = {a["id"] for a in dnd.actors(fresh)}
    kinds = {
        "zones": "persistent_zones",
        "perceptions": "perception_knowledge",
        "tasks": "long_workflows",
        "objects": "objects_inventory",
        "dependencies": "effect_dependencies",
    }
    for field, kind in kinds.items():
        values = copy.deepcopy(raw.get(field, []))
        if not isinstance(values, list) or len(values) > 1000:
            raise ValueError("世界效果记录过多或格式无效")
        ids = set()
        for state in values:
            if (
                not isinstance(state.get("id"), str)
                or state["id"] in ids
                or state["source"] not in actors
                or state.get("target", state["source"]) not in actors
            ):
                raise ValueError("世界效果引用无效")
            ids.add(state["id"])
            try:
                lib = pinned(state["library_digest"])
            except ValueError:
                live = library()
                if live.digest != state["library_digest"]:
                    raise ValueError("存档所需的已信任规则版本尚未安装")
                pin(live)
                lib = live
            expected = lib.mechanics.get(
                state["spec_id"] if field != "dependencies" else state["spec"]["id"]
            )
            actual = MECHANISM_MODELS[kind].model_validate(state["spec"])
            if (expected != actual or state["definition_id"] not in lib.definitions
                    or state["definition_id"] not in actual.applies_to):
                raise ValueError("存档效果与固定规则版本不匹配")
            if field == "zones" and actual.source_definition_id and state["definition_id"] != actual.source_definition_id:
                raise ValueError("存档区域与原施法来源不符")
            if "duration" in state:
                validate_instance(state)
            if state.get("expires_hours") is not None and not math.isfinite(
                state["expires_hours"]
            ):
                raise ValueError("世界效果时间无效")
            if field == "zones":
                if actual.geometry.radius_multiplier is not None:
                    from .rule_runtime import Execution
                    from .rule_targeting import resolved_geometry
                    from .rule_contract_v2 import validate_selections
                    from .rule_protocol import Selection

                    definition = lib.definitions[state["definition_id"]]
                    parameters = {p.id: p for p in definition.parameters}
                    selections = []
                    for key, value in state.get("choices", {}).items():
                        if key not in parameters:
                            raise ValueError("区域选择包含未声明参数")
                        kind = parameters[key].kind
                        typed = dict(kind=kind, **({"actor_ids": value} if kind == "actor" else
                            {"position": value} if kind in {"point", "location"} else
                            value if kind == "direction" else {"value": value}))
                        selections.append(Selection.model_validate(dict(id=key, value=typed)))
                    validate_selections(definition, "use", selections)
                    execution = Execution(fresh, dnd.actor(fresh, state["source"]), definition, state["choices"], lib)
                    if state.get("geometry") != resolved_geometry(execution, actual.geometry):
                        raise ValueError("区域半径与原施法选择或固定版本不符")
                elif "geometry" in state:
                    raise ValueError("该区域没有声明动态几何")
                if (
                    len(state["origin"]) != 3
                    or len(state["direction"]) != 3
                    or any(
                        not math.isfinite(n)
                        for n in state["origin"] + list(state["direction"])
                    )
                ):
                    raise ValueError("区域坐标无效")
            if field == "tasks":
                if state["phase"] not in {p.id for p in actual.phases} or state[
                    "status"
                ] not in {"running", "waiting", "completed", "interrupted"}:
                    raise ValueError("任务阶段无效")
                for row in state["costs"]:
                    from .rule_contract_v2 import Cost

                    Cost.model_validate(row["cost"])
                    integer(row["amount"], 0, 1000000)
                    if row["state"] not in {"reserved", "committed", "released"}:
                        raise ValueError("任务成本账本无效")
        if values:
            fresh.setdefault("rule_runtime", {})[field] = values
