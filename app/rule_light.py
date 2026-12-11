"""Ordinary ambient light and source-owned emission use actual map positions."""

import math


def illumination(room, point, elevation_ft=None):
    from . import dnd2024 as dnd, tactical
    from .rule_library import pinned
    from .rule_ongoing import states, live
    from .rule_world import xyz, line_of_effect, active, obscures, origin, contains
    from .psionic_powers import actor_xyz

    if not tactical.enabled(room):
        return "bright"
    ambient = room["combat"]["map"].get("illumination", "bright")
    B = xyz(room, point)
    if elevation_ft is not None:
        B = (*B[:2], elevation_ft)
    if any(active(zone, room) and zone["spec"]["sight"] == "magical_darkness"
           and contains(zone, B, origin(room, zone))
           and obscures(room, zone, origin(room, zone), B)
           for zone in room.get("rule_runtime", {}).get("zones", [])):
        return "darkness"
    if ambient == "bright":
        return ambient
    result = ambient
    for holder, state in states(room):
        spec = pinned(state["library_digest"]).mechanics[state["spec_id"]]
        if not spec.light or not live(room, state):
            continue
        owner = dnd.actor(room, state["target"])
        if owner["id"] not in room["combat"]["positions"]:
            continue
        A = actor_xyz(room, owner)
        distance = math.dist(A, B)
        if distance > spec.light.bright_ft + spec.light.dim_ft:
            continue
        if not line_of_effect(room, room["combat"]["positions"][owner["id"]], point,
                              from_elevation_ft=A[2], to_elevation_ft=B[2]):
            continue
        if distance <= spec.light.bright_ft:
            return "bright"
        result = "dim"
    from .rule_world import active as world_active, origin as zone_origin, contains as zone_contains
    for zone in room.get("rule_runtime", {}).get("zones", []):
        if not world_active(zone, room) or not zone.get("spec", {}).get("light"):
            continue
        light = zone["spec"]["light"]
        center = zone_origin(room, zone)
        distance = math.dist(center, B)
        if distance > light["bright_ft"] + light["dim_ft"]:
            continue
        if not zone_contains(zone, B, center) and zone["spec"].get("geometry", {}).get("shape") != "sphere":
            continue
        if light["bright_ft"] > 0 and distance <= light["bright_ft"]:
            return "bright"
        result = "dim"
    return result
