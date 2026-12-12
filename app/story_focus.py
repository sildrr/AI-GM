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


def ai_only_focus(room):
    """An empty human roster alone must never start an unattended campaign."""
    focused = set(current(room))
    return bool(focused) and focused <= {
        c["id"] for c in room["characters"] if c["mode"] == "ai"
    }


def response_state(room):
    """Return the human participants and their outstanding responses this exchange."""
    if room.get("ruleset") == "coc7":
        from . import coc7

        current_actor = coc7.current(room)
        eligible = {
            c["id"] for c in room["characters"]
            if (current_actor is None or c["id"] == current_actor) and coc7.usable(c)
        }
    else:
        eligible = active_ids(room)
    focused = set(current(room))
    if focused:
        eligible &= focused
    expected = [
        c["id"] for c in room["characters"]
        if c["id"] in eligible and c["mode"] == "human" and c.get("owner")
    ]
    submitted = {
        event.get("character_id") for event in room["events"]
        if event.get("round") == room["round"]
        and (
            event["kind"] == "action" and event.get("controller") in (None, "human")
            or focused and event["kind"] == "narration" and event.get("operation") == "story_power"
        )
    }
    return expected, [identifier for identifier in expected if identifier not in submitted]
