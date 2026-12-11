"""Authoritative battlefield wind and source-declared dispersal of fog effects."""


def disperse(room):
    from . import dnd2024 as dnd
    from .rule_library import pinned
    from .rule_effects import end

    removed = []
    casts = set()
    for state in list(room.get("rule_runtime", {}).get("zones", [])):
        spec = pinned(state["library_digest"]).mechanics[state["spec_id"]]
        if not spec.dispersed_by_strong_wind:
            continue
        removed.append(state["id"])
        casts.add((state["source"], state["cast_id"]))
        end(room, state["id"])
    for source, cast_id in casts:
        caster = dnd.actor(room, source)
        if (caster["dnd"].get("concentration") or {}).get("cast_id") == cast_id:
            dnd.drop_concentration(room, caster)
    return removed


def set_wind(room, strength):
    terrain = (room.get("combat") or {}).get("map")
    if terrain is None:
        raise ValueError("登记战场风力需要地图")
    if strength not in ("calm", "strong"):
        raise ValueError("风力须为calm或strong")
    terrain["wind"] = strength
    return dict(wind=strength, dispersed=disperse(room) if strength == "strong" else [])
