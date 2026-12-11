"""Persisted multi-phase work with held resource reservations and explicit release."""

import copy
from .store import uid
from .rule_eval import integer, boolean, number

KINDS = {"long_workflows"}
STEPS = {"start_workflow"}


def status(lib, spec, definition):
    missing = []
    costs = {(p.id, c.id): c for p in definition.programs for c in p.costs}
    for phase in spec.phases:
        for ref in phase.commit_costs:
            cost = costs[(ref.program, ref.cost)]
            if phase.id != spec.start and cost.kind in {"action", "bonus", "reaction"}:
                missing.append("future_turn_action_reservation")
    return missing


def skipped_programs(lib, definition):
    out = set()
    for spec in lib.pack.mechanics:
        if spec.kind != "long_workflows" or definition.id not in spec.applies_to:
            continue
        out.update(p.enter_program for p in spec.phases if p.enter_program)
        out.update(t.program for t in spec.transitions if t.program)
        out.update(c.program for c in spec.callbacks)
    return out


def deferred(lib, definition):
    return {
        (r.program, r.cost)
        for spec in lib.pack.mechanics
        if spec.kind == "long_workflows" and definition.id in spec.applies_to
        for phase in spec.phases
        for r in phase.commit_costs
    }


def start(execution, step, program, target_id):
    from .rule_library import pin

    spec = execution.lib.mechanics[step.spec_id]
    room = execution.room
    c = execution.actor
    task = dict(
        id=uid(),
        source=c["id"],
        target=target_id,
        spec_id=spec.id,
        spec=spec.model_dump(mode="json"),
        definition_id=execution.definition.id,
        library_digest=execution.lib.digest,
        cast_id=execution.cast_id,
        phase=spec.start,
        status="running",
        choices=copy.deepcopy(execution.choices),
        costs=[],
        started_serial=(room.get("combat") or {}).get("serial", 0),
    )
    if any(
        t["source"] == c["id"]
        and t["spec_id"] == spec.id
        and t["status"] in {"running", "waiting"}
        for t in room.get("rule_runtime", {}).get("tasks", [])
    ):
        raise ValueError("同一持续任务已经进行中")
    refs = deferred(execution.lib, execution.definition)
    for parent in execution.definition.programs:
        for cost in parent.costs:
            if (parent.id, cost.id) not in refs:
                continue
            amount = integer(execution.ev(cost.amount))
            rank = (
                integer(execution.ev(cost.rank), 1, 9)
                if cost.rank is not None
                else None
            )
            row = dict(
                program=parent.id,
                cost=cost.model_dump(mode="json"),
                amount=amount,
                rank=rank,
                state="reserved",
                serial=task["started_serial"],
            )
            from .rule_auxiliary import pool

            before_budget = copy.deepcopy(
                (room.get("combat") or {}).get("budgets", {}).get(c["id"], {})
            )
            before_resource = None
            if cost.resource_id:
                try:
                    before_resource = pool(execution, cost.resource_id, rank)[0]
                except ValueError:
                    pass
            execution.pay_workflow_costs = True
            try:
                execution._costs(parent.model_copy(update={"costs": [cost]}), room, c)
            finally:
                execution.pay_workflow_costs = False
            if cost.kind in {"action", "bonus", "reaction"}:
                after = (room.get("combat") or {}).get("budgets", {}).get(c["id"], {})
                row["refund_budget"] = {
                    key: before_budget[key] - after.get(key, before_budget[key])
                    for key in ("action", "bonus", "reaction", "nonmagic_actions")
                    if key in before_budget
                    and before_budget[key] > after.get(key, before_budget[key])
                }
                row["amount"] = sum(row["refund_budget"].values())
            elif before_resource is not None:
                row["amount"] = max(
                    0, before_resource - pool(execution, cost.resource_id, rank)[0]
                )
            else:
                row["amount"] = 0
            if row["amount"]:
                task["costs"].append(row)
    room.setdefault("rule_runtime", {}).setdefault("tasks", []).append(task)
    pin(execution.lib)
    from .rule_world import callback

    callback(room, task, "created", task["target"])
    enter(execution, task, spec.start)
    return dict(task_id=task["id"])


def executor(room, task):
    from .rule_library import pinned
    from .rule_runtime import Execution
    from . import dnd2024 as dnd

    lib = pinned(task["library_digest"])
    return Execution(
        room,
        dnd.actor(room, task["source"]),
        lib.definitions[task["definition_id"]],
        copy.deepcopy(task["choices"]),
        lib,
        event=dict(
            cast_id=task["cast_id"],
            target_id=task["target"],
            task=dict(id=task["id"], phase=task["phase"]),
        ),
    )


def enter(execution, task, phase_id):
    from .rule_auxiliary import invoke
    from .rule_entities import expiration

    spec = execution.lib.mechanics[task["spec_id"]]
    phase = next(p for p in spec.phases if p.id == phase_id)
    task.update(
        phase=phase_id, phase_started_hours=execution.room.get("elapsed_hours", 0)
    )
    if phase.duration_seconds is not None:
        task["phase_ends_hours"] = (
            task["phase_started_hours"]
            + number(execution.ev(phase.duration_seconds)) / 3600
        )
    else:
        task.pop("phase_ends_hours", None)
    if phase.concentration:
        from .rule_contract import Duration

        task.update(
            expiration(execution, Duration(kind="until_dispelled", concentration=True))
        )
    for ref in phase.commit_costs:
        for cost in task["costs"]:
            if cost["program"] == ref.program and cost["cost"]["id"] == ref.cost:
                cost["state"] = "committed"
    from .rule_world import callback

    callback(execution.room, task, "phase_start", task["target"])
    if phase.enter_program:
        invoke(
            execution,
            phase.enter_program,
            [task["target"]],
            task["target"],
            {},
            dict(task=dict(id=task["id"], phase=phase_id)),
        )
    task["status"] = "completed" if phase_id in spec.terminals else "waiting"


def release_reserved(execution, task, policy):
    from . import dnd2024 as dnd
    from .rule_auxiliary import pool

    for row in task["costs"]:
        if row["state"] != "reserved":
            continue
        if policy == "commit_reserved":
            row["state"] = "committed"
            continue
        cost = row["cost"]
        amount = row["amount"]
        if cost["kind"] in {"action", "bonus", "reaction"}:
            battle = execution.room.get("combat") or {}
            if battle.get("serial") == row["serial"]:
                budget = battle["budgets"][execution.actor["id"]]
                for key, n in row.get("refund_budget", {cost["kind"]: amount}).items():
                    budget[key] = budget.get(key, 0) + n
        else:
            left, top, setter = pool(execution, cost["resource_id"], row["rank"])
            setter(min(top, left + amount))
            if (
                cost["kind"] == "spell_slot"
                and execution.actor["dnd"].get("slot_serial") == row["serial"]
            ):
                execution.actor["dnd"].pop("slot_serial", None)
        row["state"] = "released"


def transition(room, task, event):
    from .rule_auxiliary import invoke
    from .rule_mechanics import Workflow

    if task["status"] not in {"running", "waiting"}:
        raise ValueError("持续任务已经结束")
    ex = executor(room, task)
    spec = Workflow.model_validate(task["spec"])
    choice = next(
        (
            t
            for t in spec.transitions
            if t.source == task["phase"]
            and t.event == event
            and all(boolean(ex.ev(p)) for p in t.conditions)
        ),
        None,
    )
    if choice is None:
        raise ValueError("当前任务阶段不允许此转换")
    if event == "controller_release" and spec.release_cost == "reaction":
        from . import dnd2024 as dnd

        dnd.turn_budget(room, ex.actor, "reaction")
    if choice.program:
        invoke(
            ex,
            choice.program,
            [task["target"]],
            task["target"],
            {},
            dict(task=dict(id=task["id"], phase=task["phase"], transition=event)),
        )
    from .rule_world import callback

    callback(room, task, "phase_end", task["target"])
    release_reserved(ex, task, choice.cost_policy)
    enter(ex, task, choice.destination)
    if task["status"] == "completed":
        callback(room, task, "ended", task["target"])
        release_reserved(ex, task, "keep_committed_release_reserved")
        if task.get("concentration_source"):
            from . import dnd2024 as dnd

            other = [
                e
                for a in dnd.actors(room)
                for e in a["dnd"].get("effects", [])
                if e.get("cast_id") == task["cast_id"]
            ]
            other += [
                e
                for e in room.get("rule_runtime", {}).get("zones", [])
                if e.get("cast_id") == task["cast_id"]
            ]
            if (
                not other
                and (ex.actor["dnd"].get("concentration") or {}).get("cast_id")
                == task["cast_id"]
            ):
                dnd.drop_concentration(room, ex.actor)
    return dict(task_id=task["id"], phase=task["phase"], status=task["status"])


def command(room, c, cmd):
    task = next(
        (
            t
            for t in room.get("rule_runtime", {}).get("tasks", [])
            if t["id"] == cmd.get("task_id")
        ),
        None,
    )
    if not task or task["source"] != c["id"]:
        raise ValueError("只能操作自己的持续任务")
    if cmd["op"] == "task_maintain":
        ex = executor(room, task)
        spec = ex.lib.mechanics[task["spec_id"]]
        phase = next(p for p in spec.phases if p.id == task["phase"])
        if (
            task["status"] not in {"running", "waiting"}
            or phase.maintain_action == "none"
        ):
            raise ValueError("此任务不需要持续投入动作")
        from . import dnd2024 as dnd

        serial = room["combat"]["serial"]
        if task.get("maintained_serial") == serial:
            raise ValueError("本回合已经维持任务")
        dnd.turn_budget(room, c, phase.maintain_action)
        task["maintained_serial"] = serial
        return dict(maintained=True, task_id=task["id"])
    event = {
        "task_release": "controller_release",
        "task_cancel": "cancelled",
        "task_observe": "trigger_observed",
    }[cmd["op"]]
    if (
        event == "trigger_observed"
        and task["spec"]["trigger_authority"] != "gm_observed"
    ):
        raise ValueError("此触发只能由服务器事件确认")
    return transition(room, task, event)


def tick(room, event_name=None, actor_id=None):
    from . import dnd2024 as dnd
    from .rule_mechanics import Workflow

    for task in list(room.get("rule_runtime", {}).get("tasks", [])):
        if (
            task["status"] not in {"running", "waiting"}
            or task.get("suppressed")
            or task.get("suppressed_by")
        ):
            continue
        spec = Workflow.model_validate(task["spec"])
        c = dnd.actor(room, task["source"])
        event = None
        if (
            task.get("concentration_source")
            and (c["dnd"].get("concentration") or {}).get("cast_id") != task["cast_id"]
        ):
            event = "concentration_lost"
        elif task.get("phase_ends_hours", float("inf")) <= room.get("elapsed_hours", 0):
            event = "duration_elapsed"
        elif (
            spec.deadline == "owner_next_turn_start"
            and event_name == "turn_start"
            and actor_id == c["id"]
            and room["combat"]["serial"] > task["started_serial"]
        ):
            event = "turn_deadline"
        elif event_name == "turn_end" and actor_id == c["id"]:
            phase = next(p for p in spec.phases if p.id == task["phase"])
            if (
                phase.maintain_action != "none"
                and task.get("maintained_serial") != room["combat"]["serial"]
            ):
                event = "interrupted"
        if (
            event is None
            and spec.trigger_authority == "server_event"
            and spec.observed_condition is not None
        ):
            if boolean(executor(room, task).ev(spec.observed_condition)):
                event = "trigger_observed"
        if event:
            try:
                transition(room, task, event)
            except ValueError as exc:
                if str(exc) == "当前任务阶段不允许此转换":
                    release_reserved(
                        executor(room, task), task, "keep_committed_release_reserved"
                    )
                    task["status"] = "interrupted"
                else:
                    raise
