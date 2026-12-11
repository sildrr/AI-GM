"""One geometric selector for instant and persistent combat effects."""

import math
from .rule_eval import number


def face_choices(execution, area):
    if area.cube_origin != "face":
        return {}
    values = {}
    for key, parameter, default, maximum in [
        ("face_horizontal_ft", area.face_horizontal_parameter, area.length_ft / 2, area.length_ft),
        ("face_vertical_ft", area.face_vertical_parameter, 0, area.length_ft),
        ("face_rotation_degrees", area.face_rotation_parameter, 0, 360),
    ]:
        value = execution.choices.get(parameter, default) if parameter else default
        if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= maximum:
            raise ValueError("立方体源点位置或旋转无效")
        values[key] = value
    return values


def resolved_geometry(execution, area):
    geometry = area.model_dump(mode="json")
    if area.radius_multiplier is not None:
        factor = number(execution.ev(area.radius_multiplier))
        radius = number(area.radius_ft * factor)
        if not 0 < radius <= 10000:
            raise ValueError("区域半径缩放无效")
        geometry["radius_ft"] = radius
        geometry["radius_multiplier"] = None
    return geometry


def area_geometry(execution, target):
    from . import dnd2024 as dnd
    from .rule_entities import world_point
    from .rule_world import xyz, line_of_effect
    from .psionic_powers import actor_xyz

    room = execution.room
    b = room.get("combat") or {}
    if not dnd.active(room) or not b.get("map"):
        raise ValueError("区域选择需要当前战场")
    area = target.area
    caster = b["positions"][execution.origin_actor_id()]
    if area.origin == "actor":
        center = caster
        center_xyz = actor_xyz(room, dnd.actor(room, execution.origin_actor_id()))
    elif area.origin == "point":
        center = world_point(room, execution.choices[area.point_parameter])
        center_xyz = xyz(room, center)
    else:
        selected = execution.choices.get(target.parameter, [])
        if len(selected) != 1 or selected[0] not in b["positions"]:
            raise ValueError("目标原点需要一个合法单位")
        center = b["positions"][selected[0]]
        center_xyz = actor_xyz(room, dnd.actor(room, selected[0]))
    limit = (
        number(execution.ev(target.range_ft)) if target.range_ft is not None else None
    )
    parent = getattr(execution, "parent_casting", None)
    if limit is not None and parent and parent.overrides.range_multiplier is not None:
        limit *= number(execution.ev(parent.overrides.range_multiplier))
    caster_xyz = actor_xyz(room, dnd.actor(room, execution.origin_actor_id()))
    if limit is not None and math.dist(caster_xyz, center_xyz) > limit + 1e-8:
        raise ValueError("区域原点超过射程")
    clear = line_of_effect(room, caster, center, from_elevation_ft=caster_xyz[2], to_elevation_ft=center_xyz[2])
    if target.requires_line_of_effect and not clear:
        raise ValueError("区域原点被地形阻挡")
    if target.requires_sight and not clear:
        raise ValueError("区域原点不可见")
    direction = execution.choices.get(area.direction_parameter, dict(x=1, y=0, z=0))
    norm = math.sqrt(sum(direction.get(k, 0) ** 2 for k in ("x", "y", "z")))
    if norm <= 0:
        raise ValueError("区域方向无效")
    shape = dict(
        spec=dict(geometry=resolved_geometry(execution, area)),
        origin=center_xyz,
        direction=[direction.get(k, 0) / norm for k in ("x", "y", "z")],
    )
    shape.update(face_choices(execution, area))
    return shape, center


def area_targets(execution, target):
    from . import dnd2024 as dnd, tactical
    from .rule_world import contains, line_of_effect, sees_point
    from .psionic_powers import actor_xyz

    room = execution.room
    b = room["combat"]
    area = target.area
    shape, center = area_geometry(execution, target)
    out = []
    for actor in dnd.actors(room):
        key = actor["id"]
        if key not in b["positions"]:
            continue
        if target.area_requires_vision and not sees_point(room, actor, center, shape["origin"][2]):
            continue
        point = b["positions"][key]
        location = actor_xyz(room, actor)
        if math.dist(location, shape["origin"]) <= 1e-8 and not area.include_origin:
            continue

        if not contains(shape, location):
            continue
        if area.propagation != "explicit_override" and not line_of_effect(
            room, center, point, from_elevation_ft=shape["origin"][2], to_elevation_ft=location[2]
        ):
            continue
        state = (
            "dead"
            if actor["dnd"]["death"]["dead"]
            else "zero_hp" if actor["hp"] == 0 else "alive"
        )
        same = tactical.team(room, key) == tactical.team(room, execution.actor["id"])
        if state not in target.life_states:
            continue
        if (
            target.relation == "enemy"
            and same
            or target.relation == "ally"
            and not same
            or target.relation == "other"
            and key == execution.actor["id"]
            or target.relation == "self"
            and key != execution.actor["id"]
        ):
            continue
        if not all(bool(execution.ev(p, actor)) for p in target.predicates):
            continue
        out.append(key)
    if target.selection_parameter and target.selection_parameter in execution.choices:
        chosen = execution.choices[target.selection_parameter]
        if not set(chosen) <= set(out):
            raise ValueError("选择了区域外或不合法的生物")
        return [key for key in out if key in chosen]
    return out


def attack_test(execution, step, program, target):
    from . import dnd2024 as dnd, tactical
    from .rule_runtime import dispatch_event

    c = execution.actor
    room = execution.room
    ability = step.ability or c["dnd"]["spellcasting"]
    if ability is None:
        raise ValueError("攻击检定缺少属性")
    dispatch_event(
        room,
        c,
        "attack_declared",
        dict(actor_id=c["id"], target_id=target["id"], cast_id=execution.cast_id),
    )
    dnd.refresh(target)
    from .psionic_powers import cover_bonus

    ac = target["ac"] + cover_bonus(target)
    distance = (
        tactical.distance(room, c["id"], target["id"]) if tactical.enabled(room) else 5
    )
    ranged = "ranged" in step.tags
    tc = set(target["conditions"])
    advantage = bool(
        tc
        & {"blinded", "restrained", "paralyzed", "petrified", "stunned", "unconscious"}
    )
    disadvantage = False
    advantage = advantage or not tactical.can_see(room, target["id"], c["id"])
    disadvantage = not tactical.can_see(room, c["id"], target["id"])
    if "prone" in tc:
        advantage = advantage or distance <= 5
        disadvantage = disadvantage or distance > 5
    if (
        any(e.get("type") == "dodge" for e in target["dnd"]["effects"])
        and target["dnd"]["effective_speed"] > 0
        and not tc & dnd.INCAP
        and tactical.can_see(room, target["id"], c["id"])
    ):
        disadvantage = True
    if ranged and tactical.enabled(room):
        disadvantage = disadvantage or any(
            tactical.team(room, a["id"]) != tactical.team(room, c["id"])
            and a["hp"] > 0
            and not set(a["conditions"]) & dnd.INCAP
            and tactical.distance(room, c["id"], a["id"]) <= 5
            and tactical.can_see(room, a["id"], c["id"])
            for a in dnd.actors(room)
        )
    from .common_actions import assist, break_hide

    advantage = assist(room, c, "attack", target=target) or advantage
    from .combat_styles import protection

    from . import martial_training as training

    advantage = training.attack_advantage(room, c, target) or advantage
    disadvantage = protection(room, c, target) or disadvantage
    if any(e.get("type") in {"sap", "vicious-mockery"} for e in c["dnd"]["effects"]):
        disadvantage = True
        c["dnd"]["effects"][:] = [
            e
            for e in c["dnd"]["effects"]
            if e.get("type") not in {"sap", "vicious-mockery"}
        ]
    proficiency = c["dnd"]["proficiency"]
    from . import battle_maneuvers as bm

    maneuver_frame = bm.new_attack(room, c, target, weapon=False, melee=not ranged)
    bm_adv, bm_dis = bm.before_attack(room, c, target, maneuver_frame)
    advantage = advantage or bm_adv
    disadvantage = disadvantage or bm_dis
    result = dnd.d20(
        c,
        ability,
        "attack",
        dc=ac - proficiency,
        attack_target=target,
        advantage=advantage,
        disadvantage=disadvantage,
        spell=execution.definition.kind == "spell",
    )
    break_hide(room, c, "进行了攻击检定")
    result["total"] += proficiency
    result["bonus"] += proficiency
    result["dc"] = ac
    result["critical"] = (
        result["natural"] == 20
        or distance <= 5
        and bool(tc & {"paralyzed", "unconscious"})
        and result["total"] >= ac
    )
    result["success"] = (
        result["natural"] == 20 or result["natural"] != 1 and result["total"] >= ac
    )
    result["success"] = bm.after_roll(
        room, c, target, maneuver_frame, result, result["success"]
    )
    if result["success"]:
        from .rule_reactions import before_hit
        result["success"] = before_hit(room, c, target, result, natural_critical=result["natural"] == 20, melee=not ranged)
    result["critical"] = result["success"] and (
        result["natural"] == 20
        or distance <= 5
        and bool(tc & {"paralyzed", "unconscious"})
    )
    maneuver_frame["natural_critical"] = result["natural"] == 20
    execution.event["maneuver_frame"] = maneuver_frame
    execution.event["maneuver_extra"] = (
        bm.on_hit(room, c, target, maneuver_frame, result["critical"])
        if result["success"]
        else 0
    )
    if not result["success"]:
        bm.finish_miss(room, c, target, maneuver_frame)
    execution.event["attack_critical"] = result["critical"] and result["success"]
    execution.event["attack_target_id"] = target["id"]
    execution.event["attack_success"] = result["success"]
    execution.event["attack_id"] = (
        step.id + ":" + target["id"] + ":" + str(len(execution.trace))
    )
    training.attack_result(room, c, target, result["success"])
    if result["success"]:
        dispatch_event(
            room,
            c,
            "attack_hit",
            dict(
                actor_id=c["id"],
                target_id=target["id"],
                cast_id=execution.cast_id,
                result=result,
            ),
        )
    if result["success"] and result["critical"]:
        training.critical_hit(room, c, target, result, cast_id=execution.cast_id)
    return result
