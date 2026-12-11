"""Shared duration ticks and repeated saves for persisted rule instances."""

from .rule_eval import boolean, integer


def due(room, state, event_name=None, actor_id=None):
    from . import dnd2024 as dnd
    from .rule_contract import Duration
    from .rule_runtime import Execution
    from .rule_library import pinned

    if state.get("suppressed") and state.get("suppressed_clock") == "pauses":
        return False
    duration = Duration.model_validate(state.get("duration", dict(kind="instant")))
    if state.get("concentration_source"):
        caster = next(
            (c for c in dnd.actors(room) if c["id"] == state["concentration_source"]),
            None,
        )
        if not caster or (caster["dnd"].get("concentration") or {}).get(
            "cast_id"
        ) != state.get("cast_id"):
            return True
    if state.get("expires_hours", float("inf")) <= room.get("elapsed_hours", 0):
        return True
    if duration.kind == "rounds" and not dnd.active(room):
        # Old saves lacked an outside-combat clock. Start their remaining
        # duration on first observation rather than leaving them permanent.
        state.setdefault("round_expires_hours", room.get("elapsed_hours", 0)
                         + state.get("ticks", state.get("remaining_ticks", 1)) / 600)
        if state["round_expires_hours"] <= room.get("elapsed_hours", 0):
            return True
    if (
        duration.kind == "rounds"
        and "ticks" not in state
        and state.get("remaining_ticks") is not None
    ):
        state["ticks"] = state["remaining_ticks"]
    serial = (room.get("combat") or {}).get("serial", 0)
    owner = state.get("source", state.get("actor_id"))
    target = state.get("target", owner)
    tick = duration.tick
    expected = (
        ("turn_start", owner)
        if tick == "owner_turn_start"
        else (
            ("turn_end", owner)
            if tick == "owner_turn_end"
            else (
                ("turn_start", target)
                if tick == "target_turn_start"
                else ("turn_end", target)
            )
        )
    )
    if state.get("ticks") is not None and (serial > state.get("created_serial", 0)
            or duration.include_current_turn and serial == state.get("created_serial", 0)):
        matched = (event_name, actor_id) == expected
        if tick == "round_end":
            round_no = (room.get("combat") or {}).get("round", 0)
            matched = round_no > state.get("last_round", round_no)
            state["last_round"] = round_no
        stamp = [serial, event_name, actor_id]
        if matched and state.get("last_duration_tick") != stamp:
            state["last_duration_tick"] = stamp
            state["ticks"] -= 1
            state["created_serial"] = serial
        if state["ticks"] <= 0:
            return True
    if (
        duration.kind == "until_event"
        and event_name in duration.end_events
        and actor_id == owner
    ):
        return True
    if duration.end_conditions or duration.repeat_save:
        source = next((c for c in dnd.actors(room) if c["id"] == owner), None)
        receiver = next((c for c in dnd.actors(room) if c["id"] == target), source)
        if not source:
            return True
        lib = pinned(state["library_digest"])
        ex = Execution(
            room,
            source,
            lib.definitions[state["definition_id"]],
            state.get("choices", {}),
            lib,
            event=dict(target_id=receiver["id"]),
        )
        if any(boolean(ex.ev(p, receiver)) for p in duration.end_conditions):
            return True
        save = duration.repeat_save
        if save and not receiver["dnd"]["death"]["dead"]:
            when = {
                "owner_turn_start": ("turn_start", owner),
                "owner_turn_end": ("turn_end", owner),
                "target_turn_start": ("turn_start", target),
                "target_turn_end": ("turn_end", target),
            }[save.at]
            stamp = [(room.get("combat") or {}).get("encounter_id"), serial, event_name, actor_id]
            if when == (event_name, actor_id) and state.get("last_repeat_save") != stamp:
                state["last_repeat_save"] = stamp
                result = dnd.d20(
                    receiver, save.ability, "save", dc=integer(ex.ev(save.dc, receiver)),
                    spell=ex.definition.kind == "spell",
                    spell_source=source["id"],
                )
                if result["success"] and save.end_on_success:
                    return True
    return False
