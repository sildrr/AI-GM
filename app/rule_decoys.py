"""Pinned, recipient-owned decoy defenses resolve after hit prevention."""

from .rule_eval import number, evaluate


def bypassed(room, attacker, target, kinds):
    from . import tactical
    from .rule_world import perceives_with, active
    from .rule_mechanics import Perception
    from .rule_runtime import context

    if "blinded" in attacker["conditions"]:
        return True
    if tactical.enabled(room):
        return (perceives_with(room, attacker["id"], target["id"], set(kinds))
                or not tactical.can_see(room, attacker["id"], target["id"]))
    # Existing mapless combat uses an abstract adjacent (5-foot) target.
    if any(kind in kinds and radius >= 5 for kind, radius in attacker["dnd"].get("senses", {}).items()):
        return True
    for state in room.get("rule_runtime", {}).get("perceptions", []):
        if state.get("target", state["source"]) != attacker["id"] or not active(state, room):
            continue
        for sense in Perception.model_validate(state["spec"]).senses:
            if sense.kind in kinds and number(evaluate(sense.range_ft, context(room, attacker, target=target))) >= 5:
                if "deafness" not in sense.blocked_by or "deafened" not in attacker["conditions"]:
                    return True
    return "invisible" in target["conditions"]


def intercept(room, attacker, target, result):
    from . import rules
    from .rule_library import pinned
    from .rule_ongoing import live
    from .rule_effects import end

    states = [state for state in target["dnd"].get("effects", [])
              if state.get("type") == "rule_ongoing" and "decoys_remaining" in state and live(room, state)]
    if not states:
        return False
    state = states[-1]
    spec = pinned(state["library_digest"]).mechanics[state["spec_id"]].decoys
    if bypassed(room, attacker, target, spec.bypass_senses):
        return False
    rolled = rules.roll(str(state["decoys_remaining"]) + "d" + str(spec.die_sides))
    intercepted = any(face >= spec.intercept_at_least for group in rolled["rolls"] for face in group)
    if intercepted:
        state["decoys_remaining"] -= 1
    result["decoy_defense"] = dict(effect_id=state["id"], rolls=rolled["rolls"], intercepted=intercepted,
                                    remaining=state["decoys_remaining"])
    if state["decoys_remaining"] == 0:
        end(room, state["id"])
    return intercepted
