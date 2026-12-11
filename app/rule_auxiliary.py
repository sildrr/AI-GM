"""Reusable stateful rules: resources, stored dice, tables, and world clock.

Handlers receive only compiled specifications and the current server transaction.
"""

import copy
from . import rule_contract as core
from .rule_eval import integer, boolean, number, evaluate
from .store import uid

KINDS = {
    "resource_conversion",
    "stored_rolls",
    "random_tables",
    "exploration_environment",
}
STEPS = {"convert_resource", "token_operation", "draw_table", "advance_clock"}


def programs_to_skip(lib, definition):
    result = set()
    for spec in lib.pack.mechanics:
        if definition.id not in spec.applies_to:
            continue
        if spec.kind == "random_tables":
            result.update(r.program for r in spec.rows)
        elif spec.kind == "exploration_environment":
            result.update(r.program for r in spec.rules)
    return result


def status(lib, spec):
    missing = []
    if spec.kind == "resource_conversion":
        for recipe in spec.recipes:
            if recipe.output_expiry != "normal_pool":
                missing.append("temporary_conversion_pool")
            for key in (recipe.input_pool, recipe.output_pool):
                if key not in lib.resource_bindings:
                    missing.append("unbound_resource:" + key)
    if spec.kind == "stored_rolls":
        if spec.consume_at != "accepted_use":
            missing.append("token_consumption_timing")
        if spec.conflict == "controller_choice":
            missing.append("token_conflict_choice")
        if spec.quota and (
            spec.quota.scope not in {"turn", "owner_turn", "round", "cast"}
            or spec.quota.key_by
        ):
            missing.append("token_quota_scope")
    if spec.kind == "exploration_environment":
        if spec.callbacks:
            missing.append("clock_callbacks")
    return missing


def invoke(execution, program_id, targets, target_id, results, event=None):
    program = next(p for p in execution.definition.programs if p.id == program_id)
    if program.costs:
        execution._costs(program, execution.room, execution.actor)
    previous = execution.event
    if event is not None:
        execution.event = dict(execution.event, **event)
    try:
        selected = execution.target_ids(program)
        return execution.steps(
            program.steps,
            program,
            selected,
            selected[0] if selected else target_id,
            results,
        )
    finally:
        execution.event = previous


def pool(execution, resource_id, rank=None):
    from .rule_runtime import counter_info

    binding = execution.lib.resource_bindings.get(resource_id)
    if not binding:
        raise ValueError("资源池未绑定")
    if binding["kind"] == "counter":
        key, left, top = counter_info(
            execution.room, execution.actor, resource_id, execution.lib
        )
        return (
            left,
            top,
            lambda n: execution.actor["dnd"]["resources"].__setitem__(key, n),
        )
    value = execution.actor["dnd"]["slots"].get(str(integer(rank, 1, 9)))
    if not value:
        raise ValueError("不存在此环阶的法术位池")
    return value["remaining"], value["max"], lambda n: value.__setitem__("remaining", n)


def handle(execution, step, program, targets, target_id, results):
    spec = execution.lib.mechanics[step.spec_id]
    ev = lambda node: execution.ev(node, results=results)
    if step.type == "convert_resource":
        identifier = (
            ev(step.recipe) if isinstance(step.recipe, core.Reference) else step.recipe
        )
        recipe = next((r for r in spec.recipes if r.id == identifier), None)
        if (
            not recipe
            or execution.choices.get(spec.selected_recipe_parameter) != identifier
        ):
            raise ValueError("资源转换配方不合法")
        if not all(boolean(ev(p)) for p in recipe.conditions):
            raise ValueError("资源转换前置条件不满足")
        a = integer(ev(recipe.input_amount), 1)
        b = integer(ev(recipe.output_amount), 1)
        left, _, pay = pool(
            execution,
            recipe.input_pool,
            ev(recipe.input_rank) if recipe.input_rank is not None else None,
        )
        remaining, maximum, receive = pool(
            execution,
            recipe.output_pool,
            ev(recipe.output_rank) if recipe.output_rank is not None else None,
        )
        if a > left or remaining + b > maximum:
            raise ValueError("资源不足或转换产物溢出")
        if recipe.input_pool == recipe.output_pool and (
            recipe.input_rank is None or ev(recipe.input_rank) == ev(recipe.output_rank)
        ):
            raise ValueError("不能向同一个池进行自交换")
        pay(left - a)
        receive(remaining + b)
        return dict(input=a, output=b, recipe=identifier)
    if step.type == "token_operation":
        return token_operation(execution, step, results)
    if step.type == "draw_table":
        seen = execution.__dict__.setdefault("_table_seen", {}).setdefault(spec.id, [])
        depth = execution.__dict__.get("_table_depth", 0)
        if depth >= spec.maximum_nesting:
            raise ValueError("随机表嵌套次数超限")
        from . import rules

        row = None
        for _ in range(spec.max_redraws + 1):
            roll = rules.roll(f"{spec.dice_count}d{spec.dice_sides}")
            candidate = next(r for r in spec.rows if r.low <= roll["total"] <= r.high)
            if candidate.id not in seen or not candidate.exclude_on_reroll:
                row = candidate
                break
        if row is None:
            raise ValueError("随机表已无可用结果或重抽次数超限")
        seen.append(row.id)
        execution._table_depth = depth + 1
        try:
            invoke(
                execution,
                row.program,
                targets,
                target_id,
                results,
                dict(table=dict(row_id=row.id, result=roll["total"])),
            )
        finally:
            execution._table_depth = depth
        return dict(row_id=row.id)
    if step.type == "advance_clock":
        seconds = number(ev(step.seconds))
        if seconds < 0:
            raise ValueError("世界时间不能倒流")
        room = execution.room
        before = room.get("elapsed_hours", 0) * 3600
        after = before + seconds
        room["elapsed_hours"] = after / 3600
        for rule in spec.rules:
            if not all(boolean(ev(p)) for p in rule.conditions):
                continue
            if rule.threshold_seconds is not None:
                threshold = number(ev(rule.threshold_seconds))
                if threshold <= 0:
                    raise ValueError("环境时间阈值必须大于零")
                crossed = int(after // threshold) - int(before // threshold)
            else:
                crossed = 1
            if crossed > execution.lib.pack.execution.max_events_per_intent:
                raise ValueError("跨越的环境触发过多，请分段推进时间")
            for _ in range(crossed):
                invoke(
                    execution,
                    rule.program,
                    targets,
                    target_id,
                    results,
                    dict(environment=dict(kind=rule.kind, elapsed_seconds=seconds)),
                )
        expire(room)
        return dict(seconds=seconds, world_seconds=after)
    raise ValueError("未注册的辅助规则步骤")


def token_operation(execution, step, results):
    from . import dnd2024 as dnd, rules
    from .rule_entities import expiration

    spec = execution.lib.mechanics[step.spec_id]
    room = execution.room
    c = execution.actor
    ev = lambda node: execution.ev(node, results=results)
    tokens = room.setdefault("rule_runtime", {}).setdefault("tokens", [])
    expire(room)
    if step.operation == "create":
        capacity = integer(ev(spec.capacity), 1, 100)
        own = [
            t
            for t in tokens
            if t["source"] == c["id"]
            and t["spec_id"] == spec.id
            and t["status"] == "available"
        ]
        if len(own) >= capacity:
            if spec.conflict != "replace":
                raise ValueError("预存令牌容量已满")
            own[0]["status"] = "expired"
        held = [
            t
            for t in tokens
            if t["holder"] == c["id"]
            and t["spec_id"] == spec.id
            and t["status"] == "available"
        ]
        if len(held) >= spec.per_holder_maximum:
            raise ValueError("持有者令牌数量已达上限")
        value = (
            integer(ev(step.result_reference))
            if step.result_reference is not None
            else 0
        )
        sides = integer(ev(spec.dice_sides), 2, 100) if spec.dice_sides else None
        count = integer(ev(spec.dice_count), 1, 100) if spec.dice_count else None
        if spec.value_kind == "rolled_result" and step.result_reference is None:
            raise ValueError("预存结果必须来自服务器骰记录")
        token = dict(
            id=uid(),
            source=c["id"],
            holder=c["id"],
            spec_id=spec.id,
            status="available",
            value=value,
            kind=spec.value_kind,
            sides=sides,
            count=count,
            visibility=spec.visibility,
            spec=spec.model_dump(mode="json"),
            library_digest=execution.lib.digest,
            definition_id=execution.definition.id,
        )
        token.update(expiration(execution, spec.duration))
        tokens.append(token)
        return dict(token_id=token["id"], value=value)
    identifier = ev(step.token_reference)
    token = next(
        (t for t in tokens if t["id"] == identifier and t["spec_id"] == spec.id), None
    )
    if not token or token["status"] != "available" or token["holder"] != c["id"]:
        raise ValueError("令牌不存在、已失效或不属于该角色")
    if step.operation == "transfer":
        if not spec.transferable:
            raise ValueError("此令牌不能转交")
        receiver = dnd.actor(room, ev(step.receiver))
        if (
            len(
                [
                    t
                    for t in tokens
                    if t["holder"] == receiver["id"]
                    and t["spec_id"] == spec.id
                    and t["status"] == "available"
                ]
            )
            >= spec.per_holder_maximum
        ):
            raise ValueError("目标令牌数量已达上限")
        token["holder"] = receiver["id"]
    else:
        if spec.quota:
            from .rule_runtime import _limit_stamp

            stamp = _limit_stamp(room, spec.quota, c, execution.event)
            key = "token:" + spec.id + ":" + stamp
            counts = c["dnd"].setdefault("rule_limits", {})
            if counts.get(key, 0) >= spec.quota.count:
                raise ValueError("本作用域内令牌使用次数已达上限")
            counts[key] = counts.get(key, 0) + 1
        token["status"] = "consumed"
        if token["kind"] == "die_to_roll":
            token["value"] = rules.roll(f"{token['count']}d{token['sides']}")["total"]
    return dict(token_id=token["id"], value=token["value"])


def expire(room, event_name=None, actor_id=None):
    state = room.get("rule_runtime", {})
    for token in state.get("tokens", []):
        if token["status"] != "available":
            continue
        from .rule_lifetime import due

        if due(room, token, event_name, actor_id):
            token["status"] = "expired"
            continue
        duration = token["duration"]
        if (
            token.get("expires_hours", float("inf")) <= room.get("elapsed_hours", 0)
            or duration["kind"] == "until_event"
            and event_name in duration["end_events"]
            and token["source"] == actor_id
        ):
            token["status"] = "expired"


def public_tokens(room, member):
    from . import dnd2024 as dnd

    output = []
    for token in room.get("rule_runtime", {}).get("tokens", []):
        if token["status"] != "available":
            continue
        holder = dnd.actor(room, token["holder"])
        source = dnd.actor(room, token["source"])
        allowed = (
            token["visibility"] == "public"
            or token["visibility"] == "gm"
            and member == room["host"]
            or token["visibility"] in {"holder", "grantor_and_holder"}
            and (holder.get("owner") or room["host"]) == member
            or token["visibility"] == "grantor_and_holder"
            and (source.get("owner") or room["host"]) == member
        )
        if allowed:
            output.append(
                {
                    k: token[k]
                    for k in (
                        "id",
                        "holder",
                        "source",
                        "value",
                        "kind",
                        "sides",
                        "count",
                        "definition_id",
                        "spec_id",
                    )
                }
            )
    return output


def restore_state(fresh, original):
    from .rule_mechanics import Token
    from .rule_entities import validate_instance
    from . import dnd2024 as dnd

    raw = original.get("rule_runtime", {})
    tokens = copy.deepcopy(raw.get("tokens", []))
    if not isinstance(tokens, list) or len(tokens) > 10000:
        raise ValueError("令牌记录无效")
    ids = set()
    actors = {a["id"] for a in dnd.actors(fresh)}
    for token in tokens:
        validate_instance(token)
        Token.model_validate(token["spec"])
        if (
            token["id"] in ids
            or token["source"] not in actors
            or token["holder"] not in actors
            or token["status"] not in {"available", "consumed", "expired"}
        ):
            raise ValueError("令牌引用无效")
        integer(token["value"])
        ids.add(token["id"])
    if tokens:
        fresh.setdefault("rule_runtime", {})["tokens"] = tokens
