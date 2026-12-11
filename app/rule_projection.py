"""Source-scoped derived statistics, reversible and never healing on recompute."""

import copy
from .rule_eval import integer, number, evaluate, boolean
from .store import uid

KIND = "derived_statistics"


def status(spec):
    missing = []
    nodes = {n.id: n for n in spec.nodes}
    for n in spec.nodes:
        if n.statistic in {"ability", "proficiency"} and any(
            nodes[d].statistic not in {"ability", "proficiency"} for d in n.depends_on
        ):
            missing.append("cross_phase_derived_dependency")
        if n.operation in {"proficiency", "expertise"} and n.statistic not in {
            "skill",
            "save",
        }:
            missing.append("derived_proficiency_statistic")
    return missing


def ordered(nodes):
    done = set()
    remaining = list(nodes)
    while remaining:
        node = next((n for n in remaining if set(n.depends_on) <= done), None)
        if node is None:
            raise ValueError("派生属性依赖成环")
        yield node
        done.add(node.id)
        remaining.remove(node)


def apply(execution, step, program, recipient=None):
    recipient = recipient or execution.actor
    from .rule_decisions import offer
    from .rule_library import pin

    spec = execution.lib.mechanics[step.spec_id]
    state = dict(
        id=uid(),
        spec=spec.model_dump(mode="json"),
        definition_id=execution.definition.id,
        library_digest=execution.lib.digest,
        snapshots={},
        chosen={},
        source=execution.actor["id"],
        target=recipient["id"],
        choices=copy.deepcopy(execution.choices),
        stacking=program.stacking.model_dump(mode="json") if program.stacking else None,
    )
    from .rule_entities import expiration

    state.update(expiration(execution, program.duration))
    for node in spec.nodes:
        if node.evaluation == "snapshot_on_grant":
            state["snapshots"][node.id] = number(execution.ev(node.value))
    if spec.base_formula_conflict == "controller_choice":
        for statistic in {
            n.statistic for n in spec.nodes if n.operation == "base_formula"
        }:
            choices = ["native"] + [
                n.id
                for n in spec.nodes
                if n.operation == "base_formula" and n.statistic == statistic
            ]
            answer = offer(
                execution.room,
                execution.actor,
                execution.definition,
                key=spec.id + ":" + statistic,
                choices=choices,
                decline="native",
                title=execution.definition.name + "：选择" + statistic + "计算方式",
            )
            state["chosen"][statistic] = answer["choice"]
    from .rule_runtime import actor_view

    state["source_snapshot"] = actor_view(execution.actor)
    ledger = recipient["dnd"].setdefault("rule_derived", [])
    ledger[:] = [
        e
        for e in ledger
        if not (e["spec"]["id"] == spec.id and e["source"] == execution.actor["id"])
    ]
    ledger.append(state)
    pin(execution.lib)
    from . import dnd2024 as dnd

    dnd.refresh(recipient)
    return dict(effect_id=state["id"])


def context(c):
    from .rule_runtime import actor_view

    view = actor_view(c)
    from .rule_context import current_room

    clock = (current_room.get() or {}).get("elapsed_hours", 0) * 3600
    return dict(
        actor=view,
        target=view,
        world=dict(clock=dict(seconds=clock)),
        event={},
        choice={},
        instance=dict(bindings={}),
        roll={},
    )


def restore_base(c):
    s = c["dnd"]
    if not s.get("rule_derived"):
        return
    bases = s.setdefault("rule_projection_base", {})
    last = s.setdefault("rule_projection_last", {})
    for key in ("abilities", "skills", "saves", "expertise"):
        if key == "abilities":
            current = s[key]
            base = bases.setdefault(key, copy.deepcopy(current))
            previous = last.get(key, current)
            for ability, value in current.items():
                base[ability] += value - previous[ability]
            s[key] = copy.deepcopy(base)
        else:
            current = s[key]
            bases.setdefault(key, copy.deepcopy(current))
            # Outside grants may add/remove proficiencies; preserve that difference.
            if key in last:
                bases[key] = sorted(
                    (set(bases[key]) | (set(current) - set(last[key])))
                    - (set(last[key]) - set(current))
                )
            s[key] = copy.deepcopy(bases[key])
    current = c["max_hp"]
    bases["max_hp"] = (
        bases.get("max_hp", current) + current - last.get("max_hp", current)
    )
    c["max_hp"] = bases["max_hp"]
    calculate(c, early=True)


def calculate(c, early=False):
    from .rule_mechanics import DerivedStatistics
    from .rule_contract import Reference
    from . import dnd_catalog as cat

    s = c["dnd"]
    if not s.get("rule_derived"):
        return
    grouped = {}
    rolls = {}
    for entry in list(s["rule_derived"]):
        if entry.get("suppressed") or entry.get("suppressed_by"):
            continue
        stack = entry.get("stacking")
        if stack and stack["policy"] != "independent":
            same = [
                row
                for row in s["rule_derived"]
                if (row.get("stacking") or {}).get("group") == stack["group"]
                and not row.get("suppressed")
                and not row.get("suppressed_by")
            ]
            if same and same[-1]["id"] != entry["id"]:
                continue
        spec = DerivedStatistics.model_validate(entry["spec"])
        ctx = context(c)
        from .rule_context import current_room
        from .rule_runtime import actor_view
        from . import dnd2024 as dnd

        source = (
            next(
                (
                    a
                    for a in dnd.actors(current_room.get())
                    if a["id"] == entry.get("source")
                ),
                None,
            )
            if current_room.get()
            else None
        )
        ctx["actor"] = (
            actor_view(source)
            if source
            else (
                ctx["actor"]
                if entry.get("source") == c["id"]
                else entry.get("source_snapshot", ctx["actor"])
            )
        )
        ctx["choice"] = entry.get("choices", {})
        from .rule_contract import Duration

        if any(boolean(evaluate(condition, ctx))
               for condition in Duration.model_validate(entry.get("duration", {})).end_conditions):
            s["rule_derived"].remove(entry)
            continue
        bindings = copy.deepcopy(entry.get("early_bindings", {})) if not early else {}
        ctx["instance"]["bindings"] = bindings
        for node in ordered(spec.nodes):
            if (node.statistic in {"ability", "proficiency"}) != early:
                continue
            if not all(
                boolean(evaluate(condition, ctx)) for condition in node.conditions
            ):
                continue
            value = entry["snapshots"].get(node.id)
            if value is None:
                value = number(evaluate(node.value, ctx))
            selector = (
                evaluate(node.selector, ctx)
                if isinstance(node.selector, Reference)
                else node.selector
            )
            bindings[node.id] = dict(value=value)
            if node.statistic == "skill" and selector not in cat.SKILLS:
                raise ValueError("派生技能选择无效")
            if node.statistic in {"save", "ability"} and selector not in cat.ABILITIES:
                raise ValueError("派生属性／豁免选择无效")
            if node.statistic in {"skill", "save", "attack"}:
                if node.operation in {"proficiency", "expertise"}:
                    field = "skills" if node.statistic == "skill" else "saves"
                    if selector not in s[field]:
                        s[field].append(selector)
                    if node.operation == "expertise" and selector not in s["expertise"]:
                        s["expertise"].append(selector)
                elif node.operation == "add":
                    rolls[(node.statistic, selector or "")] = (
                        rolls.get((node.statistic, selector or ""), 0) + value
                    )
                else:
                    raise ValueError("尚未支持此检定派生运算")
            else:
                grouped.setdefault((node.statistic, selector), []).append(
                    (
                        node,
                        value,
                        spec.base_formula_conflict,
                        entry["chosen"].get(node.statistic),
                    )
                )
        if early:
            entry["early_bindings"] = bindings
    for (stat, selector), rows in grouped.items():
        old = (
            s["abilities"][selector]
            if stat == "ability"
            else (
                c["ac"]
                if stat == "ac"
                else (
                    c["max_hp"]
                    if stat == "hp_max"
                    else (
                        s["effective_speed"]
                        if stat == "speed"
                        else (
                            s["proficiency"] if stat == "proficiency" else s["spell_dc"]
                        )
                    )
                )
            )
        )
        if old is None:
            raise ValueError("当前角色没有该派生数值")
        candidates = [
            value
            for node, value, mode, chosen in rows
            if node.operation == "base_formula" and mode == "highest_eligible"
        ]
        forced = [
            value
            for node, value, mode, chosen in rows
            if node.operation == "base_formula"
            and mode == "controller_choice"
            and chosen == node.id
        ]
        new = forced[-1] if forced else max([old] + candidates)
        for operation in ("multiply", "add", "minimum", "maximum"):
            for node, value, _, _ in rows:
                if node.operation != operation:
                    continue
                new = (
                    new * value
                    if operation == "multiply"
                    else (
                        new + value
                        if operation == "add"
                        else (
                            max(new, value)
                            if operation == "minimum"
                            else min(new, value)
                        )
                    )
                )
        new = integer(new, 0, 100000)
        if stat == "ability":
            s["abilities"][selector] = min(30, max(1, new))
        elif stat == "ac":
            c["ac"] = max(1, new)
        elif stat == "hp_max":
            c["max_hp"] = max(1, new)
        elif stat == "speed":
            s["effective_speed"] = new
        elif stat == "proficiency":
            s["proficiency"] = new
        elif stat == "spell_dc":
            s["spell_dc"] = new
            s["spell_attack"] = new - 8
    if not early:
        c["hp"] = min(c["hp"], c["max_hp"])
        s["rule_derived_rolls"] = [
            dict(statistic=k[0], selector=k[1], value=v) for k, v in rolls.items()
        ]
        s["rule_projection_last"] = {
            k: copy.deepcopy(s[k])
            for k in ("abilities", "skills", "saves", "expertise")
        }
        s["rule_projection_last"]["max_hp"] = c["max_hp"]


def roll_bonus(c, ability, kind, skill):
    return sum(
        row["value"]
        for row in c["dnd"].get("rule_derived_rolls", [])
        if row["statistic"] == ("skill" if kind == "check" else kind)
        and (not row["selector"] or row["selector"] in {ability, skill})
    )


def remove(c, identifier):
    from . import dnd2024 as dnd

    s = c["dnd"]
    base = s.get("rule_projection_base", {})
    for key in ("abilities", "skills", "saves", "expertise"):
        if key in base:
            s[key] = copy.deepcopy(base[key])
    if "max_hp" in base:
        c["max_hp"] = base["max_hp"]
    s["rule_derived"][:] = [e for e in s["rule_derived"] if e["id"] != identifier]
    s.pop("rule_projection_last", None)
    s.pop("rule_derived_rolls", None)
    dnd.refresh(c)


def tick(room, event_name=None, actor_id=None):
    from . import dnd2024 as dnd
    from .rule_lifetime import due

    for actor in dnd.actors(room):
        for state in list(actor["dnd"].get("rule_derived", [])):
            if due(room, state, event_name, actor_id):
                remove(actor, state["id"])
