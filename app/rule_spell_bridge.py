"""Expose compiled combat spells to the existing map UI without a name whitelist."""

import copy


def allocation_counts(execution):
    from .rule_contract import walk_steps

    return {
        step.allocation_parameter: int(execution.ev(step.count))
        for program in execution.definition.programs
        for step in walk_steps(program.steps)
        if step.type == "repeat" and step.allocation_parameter
    }


def entry(room, c, spell):
    from .rule_runtime import library, entitled

    lib = library()
    key = lib.alias("cast", spell)
    if not key:
        return None
    definition = lib.require(key)
    if not entitled(c, definition, lib):
        raise ValueError("角色尚未获得或准备此法术")
    return lib, definition


def specifications(room, c):
    from .rule_runtime import library, entitled, Execution

    lib = library()
    out = {}
    for definition in lib.definitions.values():
        binding = lib.bindings[definition.id]
        if (
            binding.get("op") != "cast"
            or definition.reactions
            or not lib.status[definition.id]["execution_ready"]
            or not entitled(c, definition, lib)
        ):
            continue
        program = next((p for p in definition.programs if p.trigger == "use"), None)
        if program is None:
            continue
        target = program.target
        out[binding["key"]] = dict(
            name=definition.name,
            level=definition.level,
            area_selectable=bool(target.selection_parameter),
            requires_point=any(
                p.kind in {"point", "direction"} for p in definition.parameters
            ),
            shape=target.area.shape if target.area else "target",
            geometry=target.area.model_dump() if target.area else None,
            multiple_targets=any(
                p.kind == "actor" and (p.maximum or 1) > 1
                for p in definition.parameters
            ),
            parameters=[
                p.model_dump(mode="json")
                for p in definition.parameters
                if p.kind not in {"actor", "point", "direction"} and p.id != "slot"
            ],
        )
    for definition in lib.definitions.values():
        binding = lib.bindings[definition.id]
        if binding.get("key") in out:
            for alias in binding.get("aliases", []):
                out[alias] = copy.deepcopy(out[binding["key"]])
    return out


def preview(room, c, spell, slot, to, result, *, parameters=None):
    from . import battlefield as grid, dnd2024 as dnd, tactical
    from .rule_runtime import Execution, legacy_intent, selection_values
    from .rule_protocol import RuleIntent, Selection
    from .rule_contract_v2 import validate_selections
    from .rule_world import contains, xyz, line_of_effect

    resolved = entry(room, c, spell)
    if not resolved:
        return None
    lib, definition = resolved
    allowed = {p.id: p for p in definition.parameters if p.kind not in {"actor", "point", "direction", "allocation"} and p.id != "slot"}
    if not isinstance(parameters or {}, dict) or set(parameters or {}) - set(allowed):
        raise ValueError("预览参数无效")
    selected = [Selection.model_validate(dict(id=key, value=dict(kind=allowed[key].kind, value=value)))
                for key, value in (parameters or {}).items()]
    validate_selections(definition, "use", selected, require="provided")
    program = next(p for p in definition.programs if p.trigger == "use")
    target = program.target
    b = room["combat"]
    terrain = b["map"]
    origin = b["positions"][c["id"]]
    initial_choices = {
        p.id: (slot or definition.level)
        for p in definition.parameters
        if p.kind == "integer"
    }
    initial_choices.update(selection_values(selected))
    for p in definition.parameters:
        if p.options and p.id not in initial_choices:
            initial_choices[p.id] = p.options[0]
    maximum = (
        Execution(room, c, definition, initial_choices, lib).ev(target.range_ft)
        if target.range_ft is not None
        else 0
    )
    area = target.area
    from .rule_targeting import resolved_geometry

    geometry = resolved_geometry(Execution(room, c, definition, initial_choices, lib), area) if area else None
    if area and area.origin == "actor":
        maximum = max(geometry.get("radius_ft") or 0, area.length_ft or 0)
    result = copy.deepcopy(result)
    result.update(
        name=definition.name,
        spell=spell,
        shape=area.shape if area else "target",
        normal_range_ft=maximum,
        max_range_ft=maximum,
        definition_id=definition.id,
    )
    if target.area:
        result.update({key: value for key, value in geometry.items()
                       if key.endswith("_ft") and value is not None})
    rank = slot or definition.level
    pool = c["dnd"]["slots"].get(str(rank), {})
    result["slots"] = dict(
        level=rank, remaining=pool.get("remaining", 0), max=pool.get("max", 0)
    )
    result["maximum_targets"] = int(
        Execution(room, c, definition, initial_choices, lib).ev(target.maximum)
    )
    result["allocation_counts"] = allocation_counts(Execution(room, c, definition, initial_choices, lib))
    result["has_slot"] = (
        rank == 0 or rank >= definition.level and pool.get("remaining", 0) > 0
    )
    for y in range(terrain["height"]):
        for x in range(terrain["width"]):
            p = dict(x=x, y=y)
            if grid.distance(terrain, origin, p) <= maximum and line_of_effect(
                room, origin, p
            ):
                result["range_cells"].append(dict(**p, band="normal"))
    if area and (to is not None or area.origin == "actor" and not area.direction_parameter):
        intent = RuleIntent.model_validate(
            legacy_intent(
                room, c, definition.id, dict(target_point=to, slot_level=rank, parameters=parameters or {}), lib
            )
        )
        execution = Execution(
            room, c, definition, selection_values(intent.selections), lib
        )
        from .rule_targeting import area_geometry

        shape, center = area_geometry(execution, target)
        result["area_cells"] = [
            dict(x=x, y=y)
            for y in range(terrain["height"])
            for x in range(terrain["width"])
            if contains(shape, xyz(room, dict(x=x, y=y)))
            and (
                area.propagation == "explicit_override"
                or line_of_effect(room, center, dict(x=x, y=y))
            )
        ]
        result["targets"] = execution.target_ids(program)
    elif not area:
        # Reuse the exact target validator, including life state, allegiance and sight.
        for actor in dnd.actors(room):
            choices = {target.parameter: [actor["id"]]} if target.parameter else {}
            for p in definition.parameters:
                if p.kind == "integer":
                    choices[p.id] = rank
            choices.update(selection_values(selected))
            execution = Execution(room, c, definition, choices, lib)
            try:
                if actor["id"] in execution.target_ids(program):
                    result["targets"].append(actor["id"])
            except (ValueError, KeyError):
                pass
        if to is not None:
            from .rule_contract import walk_steps
            from .rule_targeting import area_geometry

            secondary = next((step for step in walk_steps(program.steps)
                              if step.type == "for_each_area" and step.target.area.origin == "target"
                              and step.target.parameter == target.parameter), None)
            victim = next((actor for actor in dnd.actors(room)
                           if actor["id"] in result["targets"] and b["positions"].get(actor["id"]) == to), None)
            if secondary and victim:
                choices = dict(initial_choices)
                choices[target.parameter] = [victim["id"]]
                execution = Execution(room, c, definition, choices, lib)
                shape, center = area_geometry(execution, secondary.target)
                secondary_program = program.model_copy(update=dict(target=secondary.target))
                result["secondary_targets"] = execution.target_ids(secondary_program)
                result["area_cells"] = [dict(x=x, y=y)
                    for y in range(terrain["height"]) for x in range(terrain["width"])
                    if contains(shape, xyz(room, dict(x=x, y=y))) and (
                        secondary.target.area.propagation == "explicit_override" or line_of_effect(
                            room, center, dict(x=x, y=y), from_elevation_ft=shape["origin"][2]))]
    result["friendly_targets"] = [
        key
        for key in dict.fromkeys(result["targets"] + result.get("secondary_targets", []))
        if tactical.team(room, key) == tactical.team(room, c["id"])
    ]
    return result
