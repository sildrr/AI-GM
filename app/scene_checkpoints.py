"""Capture settled narrative state and fork it without inheriting later play."""

import hashlib
import json
import zlib


SESSION_FIELDS = {
    "host", "members", "invites", "requests", "read", "recaps", "branch_origin",
    "busy", "paused", "run_id", "activity", "error", "model_retries",
    "dm_checkpoint", "coc_checkpoint", "coc_result", "tool_results", "chat_scene_end_round",
}


def journal_digest(events):
    encoded = json.dumps(events, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def closed_scene(room, previous_round):
    if room.get("round") != previous_round + 1 or room.get("busy") or room.get("battle_lab"):
        return None
    if any(room.get(key) for key in ("pending_checks", "coc_pending", "coc_conflict", "story_power", "rest_vote")):
        return None
    if any((room.get(key) or {}).get("active") for key in ("combat", "combat_v2")):
        return None
    if not room["events"]:
        return None
    event = room["events"][-1]
    if event["kind"] == "narration" and event["audience"] == "public" and event.get("round") == previous_round:
        return event
    return None


def snapshot(room):
    state = {key: val for key, val in room.items() if key not in SESSION_FIELDS and key != "events"}
    if chat := room.get("companion_chat"):
        state["companion_chat"] = dict(
            messages=chat["messages"], guests=chat["guests"], milestones=chat.get("milestones", []),
            job=None, requests={},
        )
    return zlib.compress(json.dumps(state, ensure_ascii=False, separators=(",", ":")).encode())


def branch(checkpoint, events, source, room_id, created_at, scene_round):
    state = json.loads(zlib.decompress(checkpoint))
    state.update(
        id=room_id, revision=0, created_at=created_at, events=events,
        name=f"{state['name'][:84]} · 第{scene_round}幕分支",
        branch_origin=dict(room_id=source["id"], scene_round=scene_round),
        host=source["host"], members=[source["host"]], invites={}, requests={}, read={}, recaps={},
        busy=False, paused=False, run_id=None, activity="", error="",
    )
    # Only current access is carried forward. Keep roleplaying instructions at the checkpoint.
    current_characters = {c["id"]: c for c in source["characters"]}
    for c in state["characters"]:
        current = current_characters.get(c["id"], {})
        owner = current.get("owner")
        if owner not in source["members"]:
            owner = None
        if owner != c.get("owner"):
            c["handoff"] = ""
        c.update(owner=owner, mode=current["mode"] if owner else "ai", control_version=0)
        if owner and owner not in state["members"]:
            state["members"].append(owner)
    return state
