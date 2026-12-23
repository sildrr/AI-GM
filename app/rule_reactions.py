"""Server-authorized reaction spells reuse the normal casting transaction."""

import copy
from .rule_eval import boolean


def react(room, holder, definition, reaction, event, lib):
    from .rule_runtime import Execution, selection_values
    from .rule_decisions import offer
    from .rule_protocol import Selection
    from . import dnd2024 as dnd

    # Automated actors do not counter their own party's narrative spells.
    if (room.get("theater") and definition.id == "spell.counterspell"
            and (room.get("story_power") or {}).get("actor_id") == event.get("actor_id")
            and event.get("actor_id")
            and {holder["id"], event["actor_id"]} <= {c["id"] for c in room["characters"]}):
        return None

    check = Execution(room, holder, definition, {}, lib, event=copy.deepcopy(event))
    if not all(boolean(check.ev(condition)) for condition in reaction.conditions):
        return None
    choices = {}
    parameters = {p.id: p for p in definition.parameters}
    for name, reference in reaction.bindings.items():
        value = check.ev(reference)
        choices[name] = [value] if parameters[name].kind == "actor" else value
    slots = sorted(int(rank) for rank, pool in holder["dnd"]["slots"].items()
                   if pool.get("remaining", 0) > 0 and definition.level <= int(rank) <= 9)
    if definition.level:
        if not slots:
            return None
        choices["slot"] = slots[0]
    execution = Execution(room, holder, definition, choices, lib)
    execution.reaction_authorized = True
    execution.parent_reaction_event = event
    execution.event["triggering_event_id"] = event["id"]
    try:
        execution.preflight(reaction.activation_trigger)
    except ValueError:
        return None
    # Slot choice is optional: accepting with no override uses the lowest
    # available slot. Other input comes only from the triggering server event.
    offered = []
    if definition.level:
        offered.append(dict(id="slot", kind="integer", label=f"法术位环阶（默认{slots[0]}环）",
                            minimum=definition.level, maximum=9, required=False))
    answer = offer(room, holder, definition, key=event["id"]+":"+definition.id+":"+reaction.id,
                   information="after_result", event=event, parameters=offered)
    if not answer["accepted"]:
        return None
    selected = [Selection.model_validate(value) for value in answer["selections"]]
    if any(value.id != "slot" or value.value.kind != "integer" for value in selected):
        raise ValueError("反应法术只允许选择法术位；目标由触发事件确定")
    execution.choices.update(selection_values(selected))
    if definition.level and execution.choices["slot"] not in slots:
        raise ValueError("所选反应施法法术位不可用")
    return execution.run(reaction.activation_trigger)


def dispatch(room, event_name, event, lib):
    from . import dnd2024 as dnd
    from .rule_runtime import entitled

    results = []
    for definition in sorted(lib.definitions.values(), key=lambda value: value.id):
        if definition.kind != "spell" or not definition.reactions or not lib.status[definition.id]["execution_ready"]:
            continue
        for reaction in definition.reactions:
            if reaction.event != event_name:
                continue
            for holder in dnd.actors(room):
                if reaction.subject == "target" and holder["id"] != event.get("target_id"):
                    continue
                if entitled(holder, definition, lib):
                    result = react(room, holder, definition, reaction, event, lib)
                    if result:
                        results.append(result)
                    if event.get("interrupted"):
                        return results
    return results


def before_hit(room, attacker, target, result, *, natural_critical=False, melee=False):
    """Recheck the triggering hit before damage and other on-hit riders."""
    from . import dnd2024 as dnd
    from .rule_runtime import dispatch_event

    old_ac = target["ac"]
    reactions = dispatch_event(room, attacker, "attack_would_hit", dict(
        actor_id=attacker["id"], target_id=target["id"], result=copy.deepcopy(result)))
    dnd.refresh(target)
    result["dc"] += target["ac"] - old_ac
    hit = natural_critical or result["natural"] != 1 and result["total"] >= result["dc"]
    if hit:
        from .rule_decoys import intercept

        hit = not intercept(room, attacker, target, result)
    result["success"] = hit
    if not hit:
        result["critical"] = False
    if reactions["effects"]:
        result["reactions"] = reactions["effects"]
    if hit and melee:
        from .rule_ongoing import melee_hit

        retaliation = melee_hit(room, attacker, target)
        if retaliation:
            result["retaliations"] = retaliation
    return hit
