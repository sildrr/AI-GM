"""Durable optional decisions around an atomic command, with recorded-roll replay.

While waiting, no partial game mutation is committed. The command owns a reservation
and blocks competing game commands. Resumption revalidates the command against live
state, reuses server rolls, and never accepts a client state patch.
"""

import copy
import hashlib
import json
from contextvars import ContextVar
from functools import wraps
from .store import uid

_current = ContextVar("rule_command_journal", default=None)


class Cancelled(Exception):
    pass


class Waiting(Exception):
    def __init__(self, window):
        self.window = window


class Journal:
    def __init__(self, rolls=None, answers=None, seed=None):
        self.rolls = copy.deepcopy(rolls or [])
        self.answers = answers or {}
        self.roll_index = 0
        self.event_index = 0
        self.window_index = 0
        self.seed = seed or uid()
        self.base = None
        self.instructions = 0
        self.maximum = 128
        self.cancel_commits = []

    def event_id(self):
        self.event_index += 1
        if self.event_index > self.maximum:
            raise ValueError("单次规则事件数量超限")
        return f"{self.seed}:event:{self.event_index}"


def journal():
    return _current.get()


def recorded_roll(notation, producer):
    run = journal()
    if run is None:
        return producer()
    index = run.roll_index
    run.roll_index += 1
    if index < len(run.rolls):
        entry = run.rolls[index]
        if entry["notation"] != notation:
            raise ValueError("待决操作已失效：掷骰顺序改变，不能重新掷已记录的骰子")
        return copy.deepcopy(entry)
    result = producer()
    run.rolls.append(copy.deepcopy(result))
    return result


def offer(
    room,
    actor,
    definition,
    *,
    key,
    choices=None,
    choice_labels=None,
    decline="decline",
    information="public_event",
    parameters=None,
    authority="owner",
    title=None,
    event=None,
):
    run = journal()
    if run is None:
        raise ValueError("可选反应必须从事务规则入口调用")
    run.window_index += 1
    suffix = hashlib.sha256(key.encode()).hexdigest()[:16]
    identifier = f"{run.seed}:window:{run.window_index}:{suffix}"
    if identifier in run.answers:
        return copy.deepcopy(run.answers[identifier])
    controller = (
        room["host"] if authority == "gm" else actor.get("owner") or room["host"]
    )
    visible = {}
    if information != "before_roll" and event:
        visible["result"] = {
            k: v
            for k, v in event.get("result", {}).items()
            if k
            in (
                {
                    "natural",
                    "total",
                    "rolls",
                    "advantage",
                    "disadvantage",
                    "dc",
                    "success",
                }
                if information == "after_result"
                else {"natural", "total", "rolls", "advantage", "disadvantage"}
            )
        }
        if run.rolls:
            visible["roll"] = copy.deepcopy(run.rolls[-1])
    raise Waiting(
        dict(
            id=identifier,
            actor_id=actor["id"],
            controller_id=controller,
            control_version=actor.get("control_version", 0),
            definition_id=definition.id,
            name=title or definition.name,
            public_name=definition.name,
            choices=choices or ["accept", "decline"],
            choice_labels=choice_labels or {},
            decline=decline,
            information=information,
            parameters=parameters or [],
            authority=authority,
            ai=actor.get("mode") == "ai",
            reservation="pending_command",
            visible=visible,
        )
    )


def pending(room):
    return room.get("rule_runtime", {}).get("pending")


def require_clear(room):
    if pending(room) and journal() is None:
        raise ValueError("请先完成待决规则选择，再执行其他游戏操作")


def with_decisions(function):
    @wraps(function)
    def wrapped(room, command, *args, **kwargs):
        if journal() is not None:
            return function(room, command, *args, **kwargs)
        require_clear(room)
        return run_command(
            room, command, lambda draft, cmd: function(draft, cmd, *args, **kwargs)
        )

    return wrapped


def run_command(room, command, executor, state=None):
    from . import rule_runtime as runtime
    from .rule_context import room_scope
    from .rule_library import library, pin, pinned

    state = state or {}
    lib = (
        pinned(state["library_digest"])
        if state.get("library_digest")
        else runtime.library()
    )
    run = Journal(state.get("rolls"), state.get("answers"), state.get("seed"))
    run.base = room
    run.maximum = lib.pack.execution.max_events_per_intent
    draft = copy.deepcopy(room)
    draft.setdefault("rule_runtime", {}).pop("pending", None)
    cmd = copy.deepcopy(command)
    if state and cmd.get("op") == "rule":
        cmd["intent"]["expected_revision"] = room.get("revision", 0)
        from . import dnd2024 as dnd

        cmd["intent"]["expected_control_version"] = dnd.actor(
            room, cmd["actor_id"]
        ).get("control_version", 0)
    token = _current.set(run)
    libtoken = runtime.active_library.set(lib)
    try:
        with room_scope(draft):
            result = executor(draft, cmd)
    except Cancelled as cancel:
        committed = copy.deepcopy(room)
        from . import inventory as inv, dnd2024 as dnd

        for row in run.cancel_commits:
            actor = dnd.actor(committed, row["actor_id"])
            if row["kind"] == "material":
                item = inv.find(actor, row["item_id"])
                if item["quantity"] < row["amount"]:
                    raise ValueError("已承诺消耗的材料不再可用")
                item["quantity"] -= row["amount"]
                if not item["quantity"]:
                    inv.items(actor).remove(item)
                    actor["dnd"]["equipment_slots"] = {
                        k: v
                        for k, v in actor["dnd"].get("equipment_slots", {}).items()
                        if v != item["id"]
                    }
                inv.touch(actor)
                inv.sync(committed, actor)
        committed.setdefault("rule_runtime", {}).pop("pending", None)
        result = dict(cancelled=True, reason=str(cancel), effects=[], trace=[])
        if command.get("_request_cache_key"):
            committed["requests"][command["_request_cache_key"]] = copy.deepcopy(result)
        runtime._merge(room, committed)
        return result
    except Waiting as wait:
        pin(lib)
        value = dict(
            command=copy.deepcopy(command),
            library_digest=lib.digest,
            seed=run.seed,
            rolls=run.rolls,
            answers=copy.deepcopy(run.answers),
            window=wait.window,
            base_revision=room.get("revision", 0),
        )
        room.setdefault("rule_runtime", {})["pending"] = value
        return dict(
            waiting_for_rule_decision=True,
            window_id=wait.window["id"],
            engine="rule-contract/0.2",
        )
    finally:
        runtime.active_library.reset(libtoken)
        _current.reset(token)
    runtime._merge(room, draft)
    cache_key = command.get("_request_cache_key")
    if cache_key:
        room["requests"][cache_key] = copy.deepcopy(result)
    return result


def answer(room, member, data):
    from . import dnd2024 as dnd
    from .rule_library import pinned

    state = pending(room)
    if not state or state["window"]["id"] != data["window_id"]:
        raise ValueError("规则窗口已结束或已变化")
    window = state["window"]
    actor = dnd.actor(room, window["actor_id"])
    controller = (
        room["host"]
        if window["authority"] == "gm"
        else actor.get("owner") or room["host"]
    )
    if member != controller:
        raise PermissionError("只有该窗口对应的控制者可以选择")
    if data["expected_revision"] != room.get("revision", 0) or data[
        "control_version"
    ] != actor.get("control_version", 0):
        raise ValueError("战役或控制权已变化，请刷新窗口")
    choice = data["choice"]
    if choice not in window["choices"]:
        raise ValueError("未提供此选项")
    selections = data.get("selections", [])
    if choice == window["decline"] and selections:
        raise ValueError("放弃时不能提交额外选择")
    if state["command"]["op"] == "resolve_story_check":
        from .session_flow import execute_requested

        if selections:
            raise ValueError("剧情检定只接受窗口中的选项")
        updated = copy.deepcopy(state)
        updated["answers"][window["id"]] = dict(
            choice=choice, accepted=choice != window["decline"], selections=[],
        )
        return run_command(room, state["command"], execute_requested, updated)
    lib = pinned(state["library_digest"])
    definition = lib.definitions[window["definition_id"]]
    from .rule_protocol import Selection
    from .rule_contract_v2 import validate_selections

    checked = []
    for raw in selections:
        value = Selection.model_validate(raw)
        param = next(
            (
                p
                for p in definition.parameters
                if p.id == value.id and p.supply_at == "window"
            ),
            None,
        )
        if param is None:
            raise ValueError("窗口不接受此参数")
        single = definition.model_copy(
            update={
                "parameters": [
                    param.model_copy(update={"required": False, "for_triggers": []})
                ]
            }
        )
        validate_selections(single, "", [value], require="declaration")
        checked.append(value.model_dump(mode="json"))
    if len({p["id"] for p in checked}) != len(checked):
        raise ValueError("窗口参数重复")
    if choice != window["decline"]:
        needed = {p["id"] for p in window["parameters"] if p.get("required", True)}
        if needed - {p["id"] for p in checked}:
            raise ValueError("请填写窗口所需选择")
    updated = copy.deepcopy(state)
    updated["answers"][window["id"]] = dict(
        choice=choice, accepted=choice != window["decline"], selections=checked
    )
    return run_command(room, state["command"], dnd.execute, updated)


def public(room, member):
    state = pending(room)
    if not state:
        return []
    from . import dnd2024 as dnd

    w = copy.deepcopy(state["window"])
    check_context = (
        {"check_id": state["command"]["check_id"]}
        if state["command"]["op"] == "resolve_story_check" else {}
    )
    actor = dnd.actor(room, w["actor_id"])
    controller = (
        room["host"] if w["authority"] == "gm" else actor.get("owner") or room["host"]
    )
    if member != controller:
        return [
            dict(
                id=w["id"],
                name=w.get("public_name", w["name"]),
                can_answer=False,
                actor_id=w["actor_id"],
                **check_context,
            )
        ]
    w.update(
        can_answer=True,
        expected_revision=room.get("revision", 0),
        control_version=actor.get("control_version", 0),
        **check_context,
    )
    w.pop("controller_id", None)
    return [w]
