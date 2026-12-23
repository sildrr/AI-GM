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


def theater_solo_limit(room):
    """Current focus was assigned last scene. Check the assignment before that."""
    if not room.get("theater"):
        return None
    focus = current(room)
    if len(focus) != 1 or len(active_ids(room)) < 2:
        return None
    previous = room["round"] - 2
    for event in reversed(room["events"]):
        if event["kind"] == "scene_settlement" and event.get("round") == previous:
            if event["receipt"].get("focus_actor_ids") == focus:
                return focus[0]
            break
    return None


def waiting_players(room):
    """Eligible players left out of both the current and preceding turn."""
    if not (room.get("theater") and room.get("player_table")):
        return set()
    now = current(room)
    if not now:
        return set()
    previous = next((e["receipt"].get("focus_actor_ids", []) for e in reversed(room["events"])
                     if e["kind"] == "scene_settlement" and e.get("round") == room["round"] - 2), [])
    return active_ids(room).difference(now, previous) if previous else set()


def theater_handoff(room):
    waiting = waiting_players(room)
    if waiting:
        names = "、".join(c["name"] for c in room["characters"] if c["id"] in waiting)
        return (f"\n{names} 已连续两幕没有行动机会。下一幕向全队开放或将这些队员一并列入焦点。"
                "结合各自位置给出可回应的局势。分队时平行切镜，不挪动角色、不共享异地情报、不重复计时。")

    actor = theater_solo_limit(room)
    if not actor:
        return ""
    name = next(c["name"] for c in room["characters"] if c["id"] == actor)
    return (f"\n{name}已经连续两幕单独行动。把连续的追逐或操作合并到下一个真正需要决定的节点。"
            "下一幕至少让另一名可行动队友回应。分队时优先切到另一组同一时间的处境，"
            "同场时可让多人共同决策。不要挪动角色、共享异地情报或重复计算并行耗时。")
