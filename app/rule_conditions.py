"""Source-owned condition effects; expiry removes only the last matching grant."""

from .store import uid


def sync(room, actor, removed_effect=None):
    """Equal-potency no-stack conditions use the newest cast, retaining durations."""
    from . import dnd2024 as dnd
    from .rule_contract import walk_steps
    from .rule_library import pinned

    from .rule_control import grants as control_grants

    grants = [e for e in actor["dnd"]["effects"] if e.get("type") == "rule_condition"] + control_grants(actor)
    groups = {}
    for effect in grants:
        if "stacking_policy" not in effect:
            definition = pinned(effect["library_digest"]).definitions[effect["definition_id"]]
            programs = [p for p in definition.programs if p.stacking and p.stacking.policy == "no_stack"
                        and p.duration.model_dump() == effect["duration"]
                        and any(s.type == "condition" and s.operation == "add" and s.condition == effect["condition"]
                                for s in walk_steps(p.steps))]
            if len(programs) == 1:
                program = programs[0]
                state = room.setdefault("rule_runtime", {})
                state["effect_serial"] = state.get("effect_serial", 0) + 1
                effect.update(program_id=program.id, stacking_group=program.stacking.group,
                              stacking_policy="no_stack", created_index=state["effect_serial"])
        effect.pop("stack_suppressed", None)
        if effect.get("stacking_policy") == "no_stack":
            groups.setdefault((effect["definition_id"], effect["stacking_group"]), []).append(effect)
    for effects in groups.values():
        eligible = [e for e in effects if not e.get("suppressed") and not e.get("suppressed_by")]
        if not eligible:
            continue
        newest = max(eligible, key=lambda e: (e.get("stacking_potency", 0), e["created_index"]))["cast_id"]
        for effect in effects:
            if effect["cast_id"] != newest:
                effect["stack_suppressed"] = True
    names = {e["condition"] for e in grants}
    if removed_effect:
        names.add(removed_effect["condition"])
    for name in names:
        same = [e for e in grants if e["condition"] == name]
        preserve = any(e["preserve_condition"] for e in same) or bool(
            removed_effect and removed_effect["condition"] == name and removed_effect.get("preserve_condition"))
        preserve = preserve or (actor["hp"] == 0 and name in {"unconscious", "prone"})
        if name == "invisible":
            preserve = preserve or any(e.get("type") == "hiding" for e in actor["dnd"]["effects"])
        active = any(not e.get("suppressed") and not e.get("suppressed_by")
                     and not e.get("stack_suppressed") for e in same)
        if (active or preserve) != (name in actor["conditions"]):
            dnd.add_condition(room, actor, name, remove=not (active or preserve), _from_grant=True)


def apply_condition(execution, step, program, recipient):
    from . import dnd2024 as dnd
    from .rule_entities import expiration
    from .rule_library import pin

    room = execution.room
    sync(room, recipient)
    parent = None
    if getattr(step, "bound_zone", None) is not None:
        if step.operation != "add" or program.duration.kind == "instant":
            raise ValueError("区域绑定状态必须具有持续时间")
        key = execution.ev(step.bound_zone, recipient)
        parent = next((z for z in room.get("rule_runtime", {}).get("zones", []) if z["id"] == key), None)
        if (not parent or parent["source"] != execution.actor["id"] or parent["cast_id"] != execution.cast_id
                or parent["definition_id"] != execution.definition.id or not parent["spec"].get("escape")
                or parent["spec"]["escape"]["condition"] != step.condition):
            raise ValueError("状态只能绑定到当前施法的区域")
    ledger = recipient["dnd"]["effects"]
    from .rule_control import grants as control_grants

    same = [
        e
        for e in ledger + control_grants(recipient)
        if e.get("type") == "rule_condition" and e["condition"] == step.condition
    ]
    if step.operation == "remove":
        ledger[:] = [e for e in ledger if e not in same]
        dnd.add_condition(room, recipient, step.condition, True)
        sync(room, recipient)
        return dict(condition=step.condition, operation="remove")
    preserve = (
        any(e["preserve_condition"] for e in same)
        if same
        else step.condition in recipient["conditions"]
    )
    if step.condition == "invisible" and not same:
        hiding = [e for e in ledger if e.get("type") == "hiding"]
        if hiding:
            preserve = any(e.get("preserve_invisible") for e in hiding)
    if not dnd.add_condition(room, recipient, step.condition):
        return dict(immune=True)
    ledger = recipient["dnd"]["effects"]
    if program.duration.kind != "instant":
        no_stack = program.stacking.policy == "no_stack"
        if not no_stack:
            ledger[:] = [e for e in ledger if not (
                e.get("type") == "rule_condition" and e["condition"] == step.condition
                and e["source"] == execution.actor["id"] and e["definition_id"] == execution.definition.id)]
        effect = dict(
            id=uid(),
            type="rule_condition",
            condition=step.condition,
            preserve_condition=preserve,
            source=execution.actor["id"],
            target=recipient["id"],
            definition_id=execution.definition.id,
            library_digest=execution.lib.digest,
            cast_id=execution.cast_id,
            choices=execution.choices.copy(),
        )
        if getattr(step, "ends_on", []):
            effect.update(ends_on=list(step.ends_on), condition_step_id=step.id, program_id=program.id)
        effect.update(expiration(execution, program.duration))
        if no_stack:
            state = room.setdefault("rule_runtime", {})
            state["effect_serial"] = state.get("effect_serial", 0) + 1
            effect.update(program_id=program.id, stacking_group=program.stacking.group,
                          stacking_policy="no_stack", created_index=state["effect_serial"])
        if parent:
            effect.update(bound_zone_id=parent["id"], bound_zone_spec_id=parent["spec_id"],
                          concentration_source=parent.get("concentration_source"))
        ledger.append(effect)
        pin(execution.lib)
        sync(room, recipient)
        return dict(effect_id=effect["id"], condition=step.condition, operation="add")
    return dict(condition=step.condition, operation="add")


def removed(room, actor, effect):
    sync(room, actor, effect)


def activity(room, actor, kind, *, cast_id=None):
    """End the acting recipient's grants, including dormant same-spell grants."""
    from . import dnd2024 as dnd
    from .rule_effects import end

    ended = []
    for state in list(actor["dnd"].get("effects", [])):
        if (state.get("type") != "rule_condition" or kind not in state.get("ends_on", [])
                or cast_id is not None and state.get("cast_id") == cast_id):
            continue
        end(room, state["id"])
        ended.append(state)
    for state in ended:
        source = next((a for a in dnd.actors(room) if a["id"] == state["source"]), None)
        if (source and (source["dnd"].get("concentration") or {}).get("cast_id") == state["cast_id"]
                and not any(e.get("cast_id") == state["cast_id"]
                            for a in dnd.actors(room) for e in a["dnd"].get("effects", []))):
            dnd.drop_concentration(room, source)
    return [dict(type="condition_ended", effect_id=s["id"], reason=kind) for s in ended]


def validate_bound(room, actor, effect):
    from .rule_state_validation import trusted
    from .rule_contract import walk_steps

    lib = trusted(effect["library_digest"])
    definition = lib.definitions.get(effect["definition_id"])
    if not definition:
        raise ValueError("持续效果所需的规则定义不可用")
    activity_steps = [(p, s) for p in definition.programs for s in walk_steps(p.steps)
                      if s.type == "condition" and s.operation == "add"
                      and s.condition == effect.get("condition") and s.ends_on]
    if activity_steps or "ends_on" in effect or "condition_step_id" in effect:
        matching = [(p, s) for p, s in activity_steps
                    if p.id == effect.get("program_id") and s.id == effect.get("condition_step_id")]
        if len(matching) != 1 or effect.get("ends_on") != matching[0][1].ends_on:
            raise ValueError("状态终止活动与固定来源程序不符")
    if "stacking_policy" in effect:
        program = next((p for p in definition.programs if p.id == effect.get("program_id")), None)
        if (not program or not program.stacking or effect["stacking_policy"] != "no_stack" or program.stacking.policy != "no_stack"
                or effect.get("stacking_group") != program.stacking.group
                or type(effect.get("created_index")) is not int or effect["created_index"] <= 0
                or effect["created_index"] > room.get("rule_runtime", {}).get("effect_serial", 0)):
            raise ValueError("持续状态叠加记录与来源程序不一致")
    steps = [s for p in definition.programs for s in walk_steps(p.steps)
             if s.type == "condition" and s.condition == effect.get("condition") and s.operation == "add"]
    if not effect.get("bound_zone_id"):
        if steps and all(getattr(s, "bound_zone", None) for s in steps):
            raise ValueError("区域绑定状态缺少原施法区域")
        return
    zone = next((z for z in room.get("rule_runtime", {}).get("zones", []) if z["id"] == effect["bound_zone_id"]), None)
    spec = lib.mechanics.get(effect.get("bound_zone_spec_id"))
    if (not zone or not spec or spec.kind != "persistent_zones" or not spec.escape
            or spec.escape.condition != effect["condition"] or zone["spec_id"] != spec.id
            or any(zone.get(key) != effect.get(key) for key in ["source", "cast_id", "definition_id", "library_digest"])
            or not any(getattr(s, "bound_zone", None) for s in steps)):
        raise ValueError("区域绑定状态与原施法不符")


def tick_bound(room):
    """Release only a departed zone's grants; suppression preserves the instance."""
    import copy
    from . import dnd2024 as dnd
    from .rule_world import contains, origin
    from .rule_lifetime import due
    from .rule_effects import end
    from .psionic_powers import actor_xyz

    zones = {z["id"]: z for z in room.get("rule_runtime", {}).get("zones", [])}
    for actor in dnd.actors(room):
        for effect in list(actor["dnd"].get("effects", [])):
            if not effect.get("bound_zone_id"):
                continue
            zone = zones.get(effect["bound_zone_id"])
            positioned = actor["id"] in (room.get("combat") or {}).get("positions", {})
            if (not zone or due(room, copy.deepcopy(zone)) or not positioned
                    or (zone and zone["spec"].get("release_bound_conditions_on_leave", True)
                        and not contains(zone, actor_xyz(room, actor), origin(room, zone)))
                    ):
                end(room, effect["id"])
                continue
            token = "zone:" + zone["id"]
            suppressed = effect.setdefault("suppressed_by", [])
            if zone.get("suppressed") or zone.get("suppressed_by"):
                if token not in suppressed:
                    suppressed.append(token)
                    removed(room, actor, effect)
            elif token in suppressed:
                suppressed.remove(token)
                if not suppressed and not effect.get("suppressed"):
                    dnd.add_condition(room, actor, effect["condition"])
        sync(room, actor)
