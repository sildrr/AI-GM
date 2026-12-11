"""Automatic, source-scoped grants and one-time choices for authored passive rules."""

import copy, hashlib, json
from .rule_context import room_scope


def definitions(c):
    from .rule_runtime import library, entitled

    lib = library()
    return lib, [
        d
        for d in lib.definitions.values()
        if lib.bindings[d.id].get("op") == "passive"
        and lib.status[d.id]["execution_ready"]
        and entitled(c, d, lib)
    ]


def selections(c, definition):
    stored = c["dnd"].get("rule_passive_choices", {}).get(definition.id)
    if stored:
        return copy.deepcopy(stored)
    values = []
    for p in definition.parameters:
        if p.kind == "ability":
            for row in c["dnd"].get("rule_selections", {}).values():
                if (
                    row.get("entry_id") in definition.provenance.content_ids
                    and len(row.get("ability_boosts", {})) == 1
                ):
                    ability = next(iter(row["ability_boosts"]))
                    values.append(
                        dict(id=p.id, value=dict(kind="ability", value=ability))
                    )
    return values


def available_options(c, definition, parameter, lib):
    options = list(parameter.options)
    from .rule_contract import Reference

    for identifier in definition.mechanic_ids:
        spec = lib.mechanics[identifier]
        if spec.kind != "derived_statistics":
            continue
        for node in spec.nodes:
            if (
                isinstance(node.selector, Reference)
                and node.selector.path == "choice." + parameter.id
                and node.statistic == "skill"
            ):
                if node.operation == "expertise":
                    options = [
                        key
                        for key in options
                        if key in c["dnd"]["skills"]
                        and key not in c["dnd"]["expertise"]
                    ]
                elif node.operation == "proficiency":
                    options = [key for key in options if key not in c["dnd"]["skills"]]
    return options


def requirements(c):
    lib, entries = definitions(c)
    out = []
    for d in entries:
        rows = selections(c, d)
        present = {row["id"] for row in rows}
        missing = [p for p in d.parameters if p.required and p.id not in present]
        if missing:
            from . import dnd_catalog as cat

            out.append(
                dict(
                    id="executor:" + d.id,
                    kind="executor_choice",
                    definition_id=d.id,
                    label=d.name,
                    level=c["dnd"]["level"],
                    parameters=[
                        dict(
                            **p.model_dump(mode="json"),
                            available_options=[
                                dict(
                                    value=k,
                                    label=(
                                        cat.SKILLS[k][1]
                                        if k in cat.SKILLS
                                        else cat.ABILITIES.get(k, k)
                                    ),
                                )
                                for k in available_options(c, d, p, lib)
                            ]
                        )
                        for p in missing
                    ],
                )
            )
    return out


def sync(room, c):
    from .rule_runtime import Execution, selection_values
    from .rule_contract_v2 import validate_selections
    from .rule_protocol import Selection
    from .rule_effects import all_effects, end
    from .rule_library import pin

    lib, entries = definitions(c)
    markers = c["dnd"].setdefault("rule_passives", {})
    eligible = {d.id for d in entries}
    for identifier in list(markers):
        if identifier not in eligible:
            for _, state, holder in list(all_effects(room)):
                if (
                    state.get("definition_id") == identifier
                    and state.get("source") == c["id"]
                ):
                    end(room, state["id"])
            markers.pop(identifier, None)
    for d in entries:
        rows = selections(c, d)
        if {p.id for p in d.parameters if p.required} - {row["id"] for row in rows}:
            continue
        typed = [Selection.model_validate(row) for row in rows]
        trigger = next(t for t in d.triggers if t.event == "passive_sync")
        validate_selections(d, trigger.id, typed)
        choices = selection_values(typed)
        signature = hashlib.sha256(
            json.dumps(
                dict(
                    definition=d.model_dump(mode="json"),
                    mechanics=[
                        lib.mechanics[key].model_dump(mode="json")
                        for key in d.mechanic_ids
                    ],
                    choices=choices,
                ),
                sort_keys=True,
            ).encode()
        ).hexdigest()
        if markers.get(d.id) == signature and any(
            state.get("definition_id") == d.id and state.get("source") == c["id"]
            for _, state, _ in all_effects(room)
        ):
            continue
        for _, state, holder in list(all_effects(room)):
            if state.get("definition_id") == d.id and state.get("source") == c["id"]:
                end(room, state["id"])
        markers[d.id] = signature
        pin(lib)
        with room_scope(room):
            ex = Execution(room, c, d, choices, lib)
            for p in ex.entry_programs(trigger.id):
                ex.steps(p.steps, p, [c["id"]], c["id"], {})


def select(room, c, cmd):
    from . import dnd2024 as dnd
    from .rule_protocol import Selection
    from .rule_contract_v2 import validate_selections
    from .store import emit

    if dnd.active(room):
        raise ValueError("战斗中不能修改永久能力选择")
    lib, entries = definitions(c)
    d = next((d for d in entries if d.id == cmd.get("definition_id")), None)
    if not d or not any(r["definition_id"] == d.id for r in requirements(c)):
        raise ValueError("该能力没有待完成的选择")
    rows = [Selection.model_validate(row) for row in cmd.get("selections", [])]
    trigger = next(t for t in d.triggers if t.event == "passive_sync")
    validate_selections(d, trigger.id, rows)
    for row in rows:
        p = next(p for p in d.parameters if p.id == row.id)
        if p.options and row.value.value not in available_options(c, d, p, lib):
            raise ValueError("未满足技能熟练或专精选择前提")
    c["dnd"].setdefault("rule_passive_choices", {})[d.id] = [
        row.model_dump(mode="json") for row in rows
    ]
    sync(room, c)
    emit(
        room,
        "rule_choice",
        c["name"] + " 完成" + d.name + "的能力选择",
        character_id=c["id"],
        definition_id=d.id,
    )
    return dict(confirmed=True, definition_id=d.id)
