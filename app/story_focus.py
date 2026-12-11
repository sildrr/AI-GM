"""Scope the next D&D narrative exchange to the characters asked to respond."""

from . import dnd2024


def supported(room):
    return room.get("ruleset") == dnd2024.RULESET and not room.get("battle_lab")


def active_ids(room):
    return {c["id"] for c in room["characters"] if c["hp"] > 0 and not dnd2024.INCAP.intersection(c["conditions"])}


def current(room):
    focus = room.get("story_focus") or {}
    if supported(room) and focus.get("round") == room["round"]:
        eligible = active_ids(room)
        return [identifier for identifier in focus["actor_ids"] if identifier in eligible]
    return []


def validate(room, identifiers):
    eligible = active_ids(room) if identifiers else set()
    if len(set(identifiers)) != len(identifiers) or set(identifiers) - eligible:
        raise ValueError("focus_actor_ids 必须是不重复、当前可行动的队伍角色 ID。")


def set_current(room, identifiers):
    if identifiers and supported(room):
        room["story_focus"] = dict(round=room["round"], actor_ids=list(identifiers))
    else:
        room.pop("story_focus", None)


def pending_humans(room):
    focused = set(current(room))
    if not focused:
        return []
    submitted = {
        event.get("character_id") for event in room["events"]
        if event.get("round") == room["round"] and (
            event["kind"] == "action"
            or (event["kind"] == "narration" and event.get("operation") == "story_power")
        )
    }
    return [c["name"] for c in room["characters"]
            if c["id"] in focused - submitted and c["mode"] == "human"]
