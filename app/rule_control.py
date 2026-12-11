"""Recipient-owned, staged conditions for declarative ongoing effects."""

import math

from .rule_eval import integer


def profile(state):
    from .rule_library import pinned

    return pinned(state["library_digest"]).mechanics[state["spec_id"]].control


def states(actor):
    return [
        s
        for s in actor["dnd"].get("effects", [])
        if s.get("type") == "rule_ongoing" and "control_stage" in s
    ]


def grants(actor, only=None):
    """Virtual grants let all condition sources share preservation and stacking."""
    out = []
    for state in ([only] if only else states(actor)):
        spec = profile(state)
        for name in spec.stages[state["control_stage"]].granted_conditions:
            out.append(
                dict(
                    type="rule_condition",
                    condition=name,
                    preserve_condition=state["control_preserved"][name],
                    definition_id=state["definition_id"],
                    library_digest=state["library_digest"],
                    source=state["source"],
                    cast_id=state["cast_id"],
                    stacking_policy="no_stack",
                    stacking_group=state["spec_id"],
                    created_index=state["control_index"],
                    stacking_potency=spec.stages[state["control_stage"]].potency,
                    suppressed=state.get("suppressed"),
                    suppressed_by=state.get("suppressed_by"),
                )
            )
    return out


def active(actor, state):
    eligible = [
        s
        for s in states(actor)
        if s["spec_id"] == state["spec_id"]
        and not s.get("suppressed")
        and not s.get("suppressed_by")
    ]
    return bool(
        eligible
        and max(
            eligible,
            key=lambda s: (
                profile(s).stages[s["control_stage"]].potency,
                s["control_index"],
            ),
        )["id"]
        == state["id"]
    )


def initial_save(execution, spec, recipient):
    from . import dnd2024 as dnd

    control = spec.control
    sheet = recipient["dnd"]
    from .rule_constraints import condition_immune_by_attacker
    if any(condition_immune_by_attacker(recipient, execution.actor, name)
           for stage in control.stages for name in stage.granted_conditions):
        dc = integer(execution.ev(control.save_dc, recipient))
        result = dict(success=True, automatic=True, immune=True, dc=dc)
        execution.trace.append(dict(type="test", step="control_initial_save", target=recipient["id"], result=result))
        return result, dc
    needs_sleep = sheet.get("needs_sleep", sheet.get("species") != "elf")
    automatic = ("does_not_sleep" in control.auto_success_if and not needs_sleep) or (
        "exhaustion_immunity" in control.auto_success_if
        and "exhaustion" in sheet.get("condition_immunities", [])
    )
    dc = integer(execution.ev(control.save_dc, recipient))
    if automatic:
        result = dict(success=True, automatic=True, dc=dc)
    else:
        advantage = False
        if control.initial_save_advantage_if_hostile:
            from . import tactical
            advantage = dnd.active(execution.room) and tactical.team(execution.room, execution.actor["id"]) != tactical.team(execution.room, recipient["id"])
        result = dnd.d20(
            recipient,
            control.save_ability,
            "save",
            dc=dc,
            spell=execution.definition.kind == "spell",
            spell_source=execution.actor["id"],
            advantage=advantage,
        )
    execution.trace.append(
        dict(
            type="test",
            step="control_initial_save",
            target=recipient["id"],
            result=result,
        )
    )
    return result, dc


def install(execution, spec, state, recipient, dc):
    from . import dnd2024 as dnd
    from .rule_conditions import sync

    names = {name for stage in spec.control.stages for name in stage.granted_conditions}
    existing = grants(recipient) + [
        e for e in recipient["dnd"]["effects"] if e.get("type") == "rule_condition"
    ]
    preserved = {}
    for name in names:
        same = [e for e in existing if e["condition"] == name]
        preserved[name] = (
            any(e["preserve_condition"] for e in same)
            if same
            else name in recipient["conditions"]
        )
        if recipient["hp"] == 0 and name == "unconscious":
            preserved[name] = False  # Zero-HP unconsciousness is maintained separately.
    rt = execution.room.setdefault("rule_runtime", {})
    rt["effect_serial"] = rt.get("effect_serial", 0) + 1
    state.update(
        control_stage=0,
        control_dc=dc,
        control_preserved=preserved,
        control_index=rt["effect_serial"],
        control_transition_hours=execution.room.get("elapsed_hours", 0) + 1 / 600,
    )
    sync(execution.room, recipient)
    if state not in recipient["dnd"]["effects"]:
        # Applying incapacity to the caster may have ended this very cast.
        removed(execution.room, recipient, state)
    dnd.refresh(recipient)


def removed(room, actor, state):
    from .rule_conditions import sync

    for grant in grants(actor, only=state):
        sync(room, actor, grant)


def end(room, actor, state):
    from . import dnd2024 as dnd
    from .rule_effects import end as end_effect

    if state not in actor["dnd"]["effects"]:
        return
    end_effect(room, state["id"])
    source = next((a for a in dnd.actors(room) if a["id"] == state["source"]), None)
    if (
        source
        and (source["dnd"].get("concentration") or {}).get("cast_id")
        == state["cast_id"]
    ):
        if not any(
            e.get("cast_id") == state["cast_id"]
            and e.get("concentration_source") == source["id"]
            for a in dnd.actors(room)
            for e in a["dnd"].get("effects", [])
        ):
            dnd.drop_concentration(room, source)


def save(room, actor, state, *, damage=False):
    from . import dnd2024 as dnd
    from .rule_conditions import sync

    control = profile(state)
    old_grants = grants(actor, only=state)
    result = dnd.d20(
        actor,
        control.save_ability,
        "save",
        dc=state["control_dc"],
        spell=True,
        spell_source=state["source"],
        advantage=damage and control.damage_save_advantage,
    )
    if result["success"]:
        end(room, actor, state)
    elif not damage:
        following = control.stages[state["control_stage"]].next_stage_on_failure
        if following is not None:
            state["control_stage"] = following
            for grant in old_grants:
                sync(room, actor, grant)
            sync(room, actor)
    return result


def tick(room, actor, state, event_name=None, actor_id=None):
    from . import dnd2024 as dnd

    control = profile(state)
    if (
        control.required_condition
        and control.required_condition not in actor["conditions"]
    ):
        end(room, actor, state)
        return
    stage = control.stages[state["control_stage"]]
    if not stage.end_turn_save:
        return
    if stage.end_turn_save_requires_no_sight_to_source:
        from . import tactical

        source_id = state.get("source")
        if not source_id or tactical.can_see(room, actor["id"], source_id):
            return
    battle = room.get("combat") or {}
    stamp = [battle.get("encounter_id"), battle.get("serial", 0)]
    scheduled = (
        event_name == "turn_end"
        and actor_id == actor["id"]
        and (
            state.get("created_encounter") != battle.get("encounter_id")
            or battle.get("serial", 0) > state.get("created_serial", 0)
        )
    )
    if not dnd.active(room) and stage.next_stage_on_failure is not None:
        scheduled = room.get("elapsed_hours", 0) >= state["control_transition_hours"]
    if scheduled and state.get("control_last_save") != stamp:
        state["control_last_save"] = stamp
        save(room, actor, state)


def damaged(room, actor, event):
    if event.get("damage", {}).get("amount", 0) <= 0:
        return []
    results = []
    for state in list(states(actor)):
        if state.get("suppressed") or state.get("suppressed_by"):
            continue
        control = profile(state)
        if control.damage_source == "caster_or_allies" and not actor["dnd"]["death"]["dead"]:
            from . import tactical

            source_id = event.get("damage_source_id")
            if source_id is None or tactical.team(room, source_id) != tactical.team(room, state["source"]):
                continue
        if actor["dnd"]["death"]["dead"] or control.damage_response == "end":
            end(room, actor, state)
            results.append(
                dict(type="control_ended", effect_id=state["id"], reason="damage")
            )
        elif control.damage_response == "save":
            result = save(room, actor, state, damage=True)
            results.append(
                dict(type="control_save", effect_id=state["id"], result=result)
            )
    return results


def rousable(room, actor, target):
    from . import tactical
    from .rule_ongoing import live
    from .rule_world import line_of_effect

    if actor["id"] == target["id"]:
        return []
    out = []
    for state in states(target):
        control = profile(state)
        if control.rouse_range_ft is None or not live(room, state):
            continue
        if tactical.enabled(room):
            from .psionic_powers import actor_xyz

            positions = room["combat"]["positions"]
            if tactical.distance(
                room, actor["id"], target["id"]
            ) > control.rouse_range_ft or not line_of_effect(
                room,
                positions[actor["id"]],
                positions[target["id"]],
                from_elevation_ft=actor_xyz(room, actor)[2],
                to_elevation_ft=actor_xyz(room, target)[2],
            ):
                continue
        out.append(state)
    return out


def rouse(room, actor, target):
    effects = rousable(room, actor, target)
    if not effects:
        raise ValueError("附近没有可用此动作唤醒的法术目标")
    for state in effects:
        end(room, target, state)
    return dict(target=target["id"], effect_ids=[s["id"] for s in effects])


def restricted(actor, field):
    controlled = any(
        active(actor, s)
        and getattr(profile(s).stages[s["control_stage"]], field)
        and (
            not profile(s).required_condition
            or profile(s).required_condition in actor["conditions"]
        )
        for s in states(actor)
    )
    if controlled:
        return True
    if field == "speed_zero":
        from .rule_constraints import active as active_constraints
        return bool(active_constraints(actor, field))
    return False


def validate(room, state, spec):
    if not spec.control:
        if "control_stage" in state:
            raise ValueError("持续实例没有控制阶段定义")
        return
    names = {c for stage in spec.control.stages for c in stage.granted_conditions}
    if (
        type(state.get("control_stage")) is not int
        or not 0 <= state["control_stage"] < len(spec.control.stages)
        or type(state.get("control_dc")) is not int
        or not 0 <= state["control_dc"] <= 100
        or type(state.get("control_index")) is not int
        or not 0
        < state["control_index"]
        <= room.get("rule_runtime", {}).get("effect_serial", 0)
        or not isinstance(state.get("control_preserved"), dict)
        or set(state["control_preserved"]) != names
        or any(type(v) is not bool for v in state["control_preserved"].values())
        or type(state.get("control_transition_hours")) not in (int, float)
        or not math.isfinite(state["control_transition_hours"])
    ):
        raise ValueError("持续控制阶段或状态记录无效")
