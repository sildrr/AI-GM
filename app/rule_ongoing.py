"""Cast-owned timed callbacks and actions, using pinned programs and recipients."""

import copy
from .store import uid


def states(room):
    from . import dnd2024 as dnd

    for holder in dnd.actors(room):
        for state in list(holder["dnd"].get("effects", [])):
            if state.get("type") == "rule_ongoing":
                yield holder, state


def live(room, state):
    from . import dnd2024 as dnd, tactical
    from .rule_library import pinned
    from .rule_lifetime import due
    from .rule_world import line_of_effect

    if state.get("suppressed") or state.get("suppressed_by"):
        return False
    if due(room, copy.deepcopy(state)):
        return False
    ids = {a["id"] for a in dnd.actors(room)}
    if state["source"] not in ids or state["target"] not in ids:
        return False
    if dnd.actor(room, state["target"])["dnd"]["death"]["dead"]:
        return False
    spec = pinned(state["library_digest"]).mechanics[state["spec_id"]]
    if spec.required_zone_id:
        if not any(z["spec_id"] == spec.required_zone_id and z["source"] == state["source"]
                   and z["cast_id"] == state["cast_id"] and not due(room, copy.deepcopy(z))
                   for z in room.get("rule_runtime", {}).get("zones", [])):
            return False
    if tactical.enabled(room):
        positions = room["combat"]["positions"]
        if spec.maximum_distance_ft is not None and tactical.distance(room, state["source"], state["target"]) > spec.maximum_distance_ft:
            return False
        if spec.requires_line_of_effect and not line_of_effect(room, positions[state["source"]], positions[state["target"]]):
            return False
    return True


def owned(c, spec):
    # Entitlement is source-scoped, including NPCs; resource and lifetime checks
    # happen against the authoritative room during preflight.
    return [e for e in c["dnd"].get("effects", []) if e.get("type") == "rule_ongoing"
            and e.get("source") == c["id"] and e.get("spec_id") == spec.id
            and not e.get("suppressed") and not e.get("suppressed_by")]


def consume_action(room, actor, action):
    from .rule_library import pinned

    rows = room["combat"]["budgets"][actor["id"]].get("restricted_actions", [])
    for row in rows:
        state = next((state for holder, state in states(room)
                      if state["id"] == row["effect_id"] and state["target"] == actor["id"]), None)
        if row["remaining"] <= 0 or state is None or not live(room, state):
            continue
        spec = pinned(row["library_digest"]).mechanics[row["spec_id"]]
        if action in spec.allowed_tags and action not in spec.forbidden_tags:
            row["remaining"] -= 1
            return True
    return False


def roll_effects(room, actor):
    """One active grant per spell specification; retain overlapping durations."""
    from .rule_library import pinned

    if room is None:
        return []
    groups = {}
    for index, state in enumerate(actor["dnd"].get("effects", [])):
        if state.get("type") != "rule_ongoing" or state.get("target") != actor["id"] or not live(room, state):
            continue
        spec = pinned(state["library_digest"]).mechanics[state["spec_id"]]
        if not spec.test_modifiers and not spec.damage_roll_penalty:
            continue
        key = (state["definition_id"], spec.test_stacking_group or state["spec_id"])
        stamp = state.get("created_index", index)
        if key not in groups or stamp > groups[key][0]:
            groups[key] = (stamp, state, spec)
    return [(state, spec) for _, state, spec in groups.values()]


def test_modifiers(room, actor, ability, kind, attack_target=None):
    from .rule_library import pinned

    result = dict(advantage=False, disadvantage=False, sources=[])
    for state, spec in roll_effects(room, actor):
        for index, modifier in enumerate(spec.test_modifiers):
            if (kind not in modifier.kinds or modifier.abilities and ability not in modifier.abilities
                    or modifier.against_source and (attack_target is None or attack_target.get("id") != state.get("source"))
                    or modifier.uses is not None and state["test_uses_remaining"][str(index)] == 0):
                continue
            result[modifier.mode] = True
            result["sources"].append(state["id"])
            if modifier.uses is not None:
                for other in list(actor["dnd"].get("effects", [])):
                    if (other.get("type") != "rule_ongoing" or other.get("definition_id") != state["definition_id"]
                            or not live(room, other)):
                        continue
                    original = pinned(other["library_digest"]).mechanics[other["spec_id"]]
                    for i, rule in enumerate(original.test_modifiers):
                        if (rule.uses is not None and kind in rule.kinds and (not rule.abilities or ability in rule.abilities)
                                and other["test_uses_remaining"][str(i)] > 0):
                            other["test_uses_remaining"][str(i)] -= 1
    return result


def damage_roll(room, actor, value):
    """Modify a completed damage roll, before save fractions or damage defenses.

    Keep signed totals until the damage expression has added its flat terms.
    Fixed damage and environmental damage never call this creature-owned hook.
    """
    from . import rules

    penalties = []
    for state, spec in roll_effects(room, actor):
        if spec.damage_roll_penalty:
            dice = spec.damage_roll_penalty
            rolled = rules.roll(f"{dice.count}d{dice.sides}")
            value -= rolled["total"]
            penalties.append(dict(effect_id=state["id"], **rolled))
    return value, penalties


def removed(room, state):
    """Ending the final roll grant of a casting also ends its concentration."""
    from . import dnd2024 as dnd
    from .rule_library import pinned
    from .rule_effects import all_effects

    spec = pinned(state["library_digest"]).mechanics[state["spec_id"]]
    if spec.end_callback_on_removal:
        from .rule_projection import remove as remove_derived
        from .rule_world import callback

        for holder in dnd.actors(room):
            for derived in list(holder["dnd"].get("rule_derived", [])):
                if (derived.get("cast_id") == state["cast_id"]
                        and derived.get("target") == state["target"]
                        and derived.get("concentration_source") == state.get("concentration_source")):
                    remove_derived(holder, derived["id"])
        ids = {actor["id"] for actor in dnd.actors(room)}
        if state["source"] in ids and state["target"] in ids:
            callback(room, state, "ended", state["target"])
    if spec.flight_speed_ft:
        target = next((actor for actor in dnd.actors(room) if actor["id"] == state["target"]), None)
        if target and target["dnd"].get("psi_air"):
            from .psionic_powers import fall, flight_speed
            if not flight_speed(room, target) and not any(
                    effect.get("type") == "psi_held" for effect in target["dnd"]["effects"]):
                fall(room, target)
    if not state.get("concentration_source") or not (spec.test_modifiers or spec.damage_roll_penalty):
        return
    source = next((c for c in dnd.actors(room) if c["id"] == state["source"]), None)
    if (source and (source["dnd"].get("concentration") or {}).get("cast_id") == state["cast_id"]
            and not any(e.get("cast_id") == state["cast_id"] and e.get("concentration_source") == state["source"]
                        for _, e, _ in all_effects(room))):
        dnd.drop_concentration(room, source)


def melee_hit(room, attacker, target):
    """Receive one successful melee hit after all hit prevention and redirection."""
    from . import tactical
    from .rule_library import pinned
    from .rule_world import callback

    groups = {}
    for state in target["dnd"].get("effects", []):
        if state.get("type") != "rule_ongoing" or not live(room, state):
            continue
        spec = pinned(state["library_digest"]).mechanics[state["spec_id"]]
        distance = tactical.distance(room, attacker["id"], target["id"]) if tactical.enabled(room) else 5
        if spec.melee_hit_range_ft is not None and distance <= spec.melee_hit_range_ft:
            groups[state["definition_id"]] = state
    return [dict(effect_id=s["id"], **callback(room, s, "melee_hit_received", attacker["id"]))
            for s in list(groups.values())]


def continuation(execution, spec):
    from .rule_library import pinned

    candidates = [e for e in owned(execution.actor, spec) if live(execution.room, e)]
    if len(candidates) != 1:
        raise ValueError("没有唯一的有效持续法术，不能执行后续操作")
    state = candidates[0]
    original = pinned(state["library_digest"]).mechanics[state["spec_id"]]
    if original != spec or original.continuation_action != execution.definition.id:
        raise ValueError("持续法术与后续操作的规则版本不一致")
    battle = execution.room.get("combat") or {}
    if (spec.subsequent_turns_only and state.get("created_encounter") == battle.get("encounter_id")
            and battle.get("serial", 0) <= state.get("created_serial", 0)):
        raise ValueError("只能在施法后的回合执行此后续操作")
    return state


def preflight(execution):
    for key in execution.definition.mechanic_ids:
        spec = execution.lib.mechanics[key]
        if spec.kind == "ongoing_effects" and spec.continuation_action == execution.definition.id:
            continuation(execution, spec)


def handle(execution, step, spec, program, target_id):
    from . import dnd2024 as dnd
    from .rule_entities import expiration
    from .rule_library import pin, pinned
    from .rule_auxiliary import invoke
    from .rule_runtime import Execution

    room = execution.room
    if step.operation == "install":
        dc = None
        if spec.control:
            from . import rule_control

            recipient = execution.actor if step.subject == "actor" else dnd.actor(room, target_id)
            saved, dc = rule_control.initial_save(execution, spec, recipient)
            if saved["success"]:
                return dict(save=saved, applied=False)
            if spec.control.required_condition in recipient["dnd"].get("condition_immunities", []):
                return dict(save=saved, immune=True, applied=False)
        if (spec.duration.concentration and program.duration.concentration
                and (execution.actor["dnd"].get("concentration") or {}).get("cast_id") != execution.cast_id):
            return dict(interrupted=True)  # Initial damage may already have broken concentration.
        recipient = execution.actor if step.subject == "actor" else dnd.actor(room, target_id)
        # Store a link on the caster for continuations; a delayed effect resides
        # on its recipient. Its server-owned target remains separate from holder.
        holder = execution.actor if spec.continuation_action else recipient
        effects = holder["dnd"]["effects"]
        effects[:] = [e for e in effects if not (not spec.control and e.get("type") == "rule_ongoing"
                    and e.get("spec_id") == spec.id and e.get("source") == execution.actor["id"]
                    and (spec.continuation_action or e.get("target") == recipient["id"]))]
        state = dict(id=uid(), type="rule_ongoing", source=execution.actor["id"], target=recipient["id"],
                     definition_id=execution.definition.id, spec_id=spec.id,
                     library_digest=execution.lib.digest, cast_id=execution.cast_id,
                     choices=copy.deepcopy(execution.choices), created_encounter=(room.get("combat") or {}).get("encounter_id"))
        # Area spells have no actor choice at declaration. Bind their delayed
        # callback's recipient from this server-resolved target, never from an
        # optional client-supplied callback parameter.
        for callback in spec.callbacks:
            callback_program = next(p for p in execution.definition.programs if p.id == callback.program)
            if callback_program.target.entity != "creature":
                continue
            parameter = next(p for p in execution.definition.parameters if p.id == callback_program.target.parameter)
            if parameter.supply_at == "window":
                state["choices"][parameter.id] = [recipient["id"]]
        state.update(expiration(execution, spec.duration))
        rt = room.setdefault("rule_runtime", {})
        rt["effect_serial"] = rt.get("effect_serial", 0) + 1
        state["created_index"] = rt["effect_serial"]
        limited = {str(i): modifier.uses for i, modifier in enumerate(spec.test_modifiers) if modifier.uses is not None}
        if limited:
            state["test_uses_remaining"] = limited
        if spec.decoys:
            state["decoys_remaining"] = spec.decoys.initial_count
        from .psionic_powers import flight_speed
        previous_speed = max(recipient["dnd"]["effective_speed"], flight_speed(room, recipient)) if spec.flight_speed_ft else 0
        effects.append(state)
        pin(execution.lib)
        if spec.flight_speed_ft and (room.get("combat") or {}).get("budgets", {}).get(recipient["id"]):
            budget = room["combat"]["budgets"][recipient["id"]]
            budget["movement"] += max(0, flight_speed(room, recipient) - previous_speed)
        if spec.control:
            rule_control.install(execution, spec, state, recipient, dc)
        if any(cb.event == "created" for cb in spec.callbacks):
            from .rule_world import callback

            result = callback(room, state, "created", recipient["id"])
            execution.trace.extend(result["trace"])
            execution.effects.extend(result["effects"])
        return dict(effect_id=state["id"], **(
            {"behavior": spec.control.behavior} if spec.control and spec.control.behavior != "none" else {}
        ))
    state = continuation(execution, spec)
    if any(key not in execution.choices for key in spec.continuation_parameters):
        raise ValueError("后续操作缺少必要的落点选择")
    lib = pinned(state["library_digest"])
    source = Execution(room, execution.actor, lib.definitions[state["definition_id"]],
                       dict(copy.deepcopy(state["choices"]), **{
                           key: copy.deepcopy(execution.choices[key]) for key in spec.continuation_parameters}), lib,
                       event=dict(cast_id=state["cast_id"], target_id=state["target"],
                                  slot_level=state["choices"].get("slot", 0)))
    result = invoke(source, spec.continuation_program, [state["target"]], state["target"], {})
    execution.trace.extend(source.trace)
    execution.effects.extend(source.effects)
    return dict(effect_id=state["id"], result=result)


def tick(room, event_name=None, actor_id=None):
    from . import dnd2024 as dnd
    from .rule_lifetime import due
    from .rule_library import pinned
    from .rule_world import callback
    from .rule_effects import end as end_effect

    def end(room, identifier):
        end_effect(room, identifier)
        if spec.continuation_action and state.get("concentration_source") and state["source"] in {a["id"] for a in dnd.actors(room)}:
            caster = dnd.actor(room, state["source"])
            if (caster["dnd"].get("concentration") or {}).get("cast_id") == state["cast_id"]:
                dnd.drop_concentration(room, caster)

    # Reconcile suppression/resumption before inspecting condition-dependent
    # controls; a resumed charm must be restored before its gate is checked.
    from .rule_conditions import sync
    from .rule_control import states as controls

    for holder in dnd.actors(room):
        if controls(holder):
            sync(room, holder)
    battle = room.get("combat") or {}
    serial = battle.get("serial", 0)
    for holder, state in list(states(room)):
        spec = pinned(state["library_digest"]).mechanics[state["spec_id"]]
        if state.get("suppressed") or state.get("suppressed_by"):
            # Suppression disables callbacks while ordinary duration still runs.
            if due(room, state, event_name, actor_id):
                end(room, state["id"])
            continue
        ids = {a["id"] for a in dnd.actors(room)}
        if state["source"] not in ids or state["target"] not in ids or dnd.actor(room, state["target"])["dnd"]["death"]["dead"]:
            end(room, state["id"])
            continue
        if (not dnd.active(room) and spec.outside_combat_timeout == "resolve_ended_callback"
                and state.get("round_expires_hours", float("inf")) <= room.get("elapsed_hours", 0)):
            # A single delayed hit remains due when combat ends. It is neither
            # a new cast nor a replay of every unobserved turn.
            callback(room, state, "ended", state["target"])
            end(room, state["id"])
            continue
        if not live(room, state):
            end(room, state["id"])
            continue
        if spec.control:
            from . import rule_control

            rule_control.tick(room, holder, state, event_name, actor_id)
            if state not in holder["dnd"]["effects"]:
                continue
        subject = state["source"] if spec.turn_subject == "owner" else state["target"]
        stamp = [battle.get("encounter_id"), serial, actor_id]
        if (event_name in {"turn_start", "turn_end"} and actor_id == subject
                and (state.get("created_encounter") != battle.get("encounter_id") or serial > state.get("created_serial", 0))
                and state.get("last_callbacks", {}).get(event_name) != stamp):
            state.setdefault("last_callbacks", {})[event_name] = stamp
            callback(room, state, event_name, state["target"])
            if state not in holder["dnd"]["effects"]:
                continue
        if due(room, state, event_name, actor_id):
            end(room, state["id"])


def validate(room, holder):
    from .rule_state_validation import trusted
    from .rule_entities import validate_instance
    from .rule_contract_v2 import validate_selections
    from .rule_protocol import Selection
    from . import dnd2024 as dnd

    ids = {a["id"] for a in dnd.actors(room)}
    for state in holder["dnd"].get("effects", []):
        if state.get("type") != "rule_ongoing":
            continue
        validate_instance(state)
        lib = trusted(state["library_digest"])
        spec = lib.mechanics.get(state["spec_id"])
        if (not spec or spec.kind != "ongoing_effects" or state["definition_id"] != spec.source_definition_id
                or state["source"] not in ids or state["target"] not in ids
                or holder["id"] != (state["source"] if spec.continuation_action else state["target"])
                or state["duration"] != spec.duration.model_dump(mode="json")):
            raise ValueError("持续法术与固定规则版本或接收者不符")
        definition = lib.definitions[state["definition_id"]]
        if "created_index" in state and (type(state["created_index"]) is not int or not 0 <= state["created_index"] <= 100000000):
            raise ValueError("持续实例顺序无效")
        limited = {str(i): modifier.uses for i, modifier in enumerate(spec.test_modifiers) if modifier.uses is not None}
        remaining = state.get("test_uses_remaining", {})
        if (not isinstance(remaining, dict) or set(remaining) != set(limited)
                or any(type(remaining[k]) is not int or not 0 <= remaining[k] <= uses for k, uses in limited.items())):
            raise ValueError("持续检定修改次数与固定规则不符")
        from .rule_control import validate as validate_control

        validate_control(room, state, spec)
        if spec.decoys:
            if type(state.get("decoys_remaining")) is not int or not 1 <= state["decoys_remaining"] <= spec.decoys.initial_count:
                raise ValueError("分身数量与固定规则版本不符")
        elif "decoys_remaining" in state:
            raise ValueError("持续实例没有分身防护定义")
        # Reconstruct declared shapes without accepting programs, dice or targets
        # from an action request. Area callbacks also retain the original point
        # and a server-bound actor choice for their delayed recipient.
        parameters = {p.id: p for p in definition.parameters}
        choices = state["choices"]
        if not isinstance(choices, dict) or set(choices) - set(parameters):
            raise ValueError("持续法术选择记录无效")
        selections = []
        for key, value in choices.items():
            kind = parameters[key].kind
            typed = dict(kind=kind, **({"actor_ids": value} if kind == "actor" else
                         {"position": value} if kind in {"point", "location"} else
                         {"entries": [dict(actor_id=k, option=v) for k, v in value.items()]} if kind == "actor_options" else
                         value if kind == "direction" else {"value": value}))
            selections.append(Selection.model_validate(dict(id=key, value=typed)))
        validate_selections(definition, "use", selections)
        from .rule_contract import walk_steps
        actor_install = any(s.type == "ongoing_effect" and s.spec_id == spec.id
                            and s.operation == "install" and s.subject == "actor"
                            for p in definition.programs for s in walk_steps(p.steps))
        if actor_install and state["target"] != state["source"]:
            raise ValueError("自身持续法术的接收者必须是施法者")
        recipient_parameters = [p.id for p in definition.parameters if p.kind == "actor" and p.id != "sculpt"
                                and (p.supply_at == "declaration" or p.id in choices)]
        if not actor_install and recipient_parameters and state["target"] not in choices.get(recipient_parameters[0], []):
            raise ValueError("持续法术接收者与原选择不符")
