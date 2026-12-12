"""DM-issued checks and explicit party preparation."""

from . import dnd2024 as dnd, dnd_catalog as catalog
from . import rule_decisions, story_checks
from .store import emit, uid


def request_check(room, command, *, scene_round=None, automatic=False):
    character = dnd.actor(room, command.get("actor_id"))
    skill = command.get("skill")
    kind = command.get("kind", "check")
    ability = catalog.SKILLS[skill][0] if skill in catalog.SKILLS else command.get("ability", "wis")
    difficulty = command.get("dc", 10)
    if kind not in ("check", "save") or ability not in catalog.ABILITIES or type(difficulty) is not int or not 0 <= difficulty <= 40:
        raise ValueError("检定类型、属性或DC无效")
    if skill and skill not in catalog.SKILLS:
        raise ValueError("未知技能")
    pending = room.setdefault("pending_checks", [])
    if any(item["actor_id"] == character["id"] for item in pending):
        raise ValueError("该角色已有待完成的检定")
    if len(pending) >= 12:
        raise ValueError("待完成检定过多")
    stored = dict(op="check", actor_id=character["id"], kind=kind, ability=ability, dc=difficulty,
                  advantage=bool(command.get("advantage")), disadvantage=bool(command.get("disadvantage")))
    if skill and kind == "check":
        stored["skill"] = skill
    if not dnd.active(room) and not room.get("battle_lab"):
        if command.get("pass_without_trace") is True:
            stored["pass_without_trace"] = True
        if "visible_to" in command:
            observers = command["visible_to"]
            if not isinstance(observers, list) or len(observers) > 8 or any(
                not isinstance(identifier, str) or identifier not in {c["id"] for c in room["characters"]}
                for identifier in observers
            ):
                raise ValueError("可见队友列表无效")
            stored["visible_to"] = observers
    label = (catalog.SKILLS[skill][1] if skill and kind == "check" else catalog.ABILITIES[ability]) + ("豁免" if kind == "save" else "检定")
    request = dict(id=uid(), actor_id=character["id"], label=label, command=stored)
    if scene_round is not None:
        request["scene_round"] = scene_round
    if automatic:
        request["automatic"] = True
    pending.append(request)
    emit(room, "check_request", f"DM 请求 {character['name']} 进行{label}，等待掷骰。", "DM", check_id=request["id"])
    return dict(waiting_for_player=True, check_id=request["id"], actor_id=character["id"], label=label)


def resolve_check(room, identifier):
    request = find_check(room, identifier)
    if not request:
        raise ValueError("检定已完成或不存在")
    if not dnd.active(room) and not room.get("battle_lab"):
        rule_decisions.require_clear(room)
        return rule_decisions.run_command(
            room, {"op": "resolve_story_check", "check_id": identifier}, execute_requested,
        )
    return execute_requested(room, {"check_id": identifier})


def execute_requested(room, command):
    identifier = command["check_id"]
    request = find_check(room, identifier)
    if not request:
        raise ValueError("检定已完成或不存在")
    first_event = len(room["events"])
    token = story_checks.current.set(request["command"] if command.get("op") == "resolve_story_check" else None)
    try:
        result = dnd.execute(room, request["command"])
    finally:
        story_checks.current.reset(token)
    room["pending_checks"] = [
        item for item in room["pending_checks"] if item["id"] != identifier
    ]
    if "scene_round" in request or "power_id" in request:
        for event in room["events"][first_event:]:
            if (
                event.get("operation") == "check"
                and event.get("character_id") == request["actor_id"]
            ):
                event.update(
                    check_id=identifier, label=request["label"],
                    **{key: request[key] for key in ("scene_round", "power_id", "power_name") if key in request}
                )
                break
    if "power_id" in request:
        from .story_powers import accept_check

        accept_check(room, request, result)
    return result


def find_check(room, identifier):
    return next(
        (item for item in room.get("pending_checks", []) if item["id"] == identifier),
        None,
    )


def cancel_check(room, identifier):
    request = find_check(room, identifier)
    room["pending_checks"] = [
        item for item in room.get("pending_checks", []) if item["id"] != identifier
    ]
    fields = {}
    if request and "scene_round" in request:
        fields = dict(
            check_id=identifier, scene_round=request["scene_round"],
            character_id=request["actor_id"], label=request["label"],
            operation="cancel_check", result={"cancelled": True},
        )
    emit(room, "system", "DM 取消了检定请求。", **fields)
    return dict(cancelled=True)


def scene_check_results(room):
    scene_round = room["round"]
    results = []
    for event in reversed(room["events"]):
        if (
            event.get("scene_round") == scene_round
            and event.get("operation") in {"check", "cancel_check"}
        ):
            results.append(dict(
                check_id=event["check_id"], actor_id=event["character_id"],
                label=event["label"], result=event["result"],
            ))
        if event["kind"] == "narration" and event.get("round", 0) < scene_round:
            break
    return results[::-1]


def model_command(room, command):
    if command.get("op") == "check":
        character = dnd.actor(room, command.get("actor_id"))
        if character.get("mode") == "human":
            scene_round = (
                room["round"] if not room.get("battle_lab") and not dnd.active(room) else None
            )
            return request_check(room, command, scene_round=scene_round)
        if not room.get("battle_lab") and not dnd.active(room):
            if story_checks.has_choice(room, character, command):
                return request_check(room, command, scene_round=room["round"], automatic=True)
            token = story_checks.current.set(command)
            try:
                return dnd.execute(room, command)
            finally:
                story_checks.current.reset(token)
    return dnd.execute(room, command)
