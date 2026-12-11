"""Bounded, read-only AST evaluation. No Python evaluation or attribute traversal."""

import math
from . import rule_contract as spec


def evaluate(node, context, *, depth=0):
    if depth > 32:
        raise ValueError("规则表达式嵌套过深")

    def ev(value):
        return evaluate(value, context, depth=depth + 1)

    if isinstance(node, spec.Constant):
        return node.value
    if isinstance(node, spec.Reference):
        value = context
        for key in node.path.split("."):
            if not isinstance(value, dict) or key not in value:
                raise ValueError("缺少规则上下文：" + node.path)
            value = value[key]
        return value
    if isinstance(node, spec.Scale):
        value = ev(node.input)
        answer = node.default.value
        for row in node.thresholds:
            if value >= row.at_least:
                answer = row.value.value
        return answer
    if node.op == "all":
        return all(boolean(ev(arg)) for arg in node.args)
    if node.op == "any":
        return any(boolean(ev(arg)) for arg in node.args)
    if node.op == "not":
        return not boolean(ev(node.args[0]))
    args = [ev(arg) for arg in node.args]
    if node.op in {"eq", "ne"}:
        return args[0] == args[1] if node.op == "eq" else args[0] != args[1]
    if node.op == "contains":
        return args[1] in args[0]
    if node.op == "count":
        return len(args[0])
    if node.op == "lookup":
        if not isinstance(args[0], dict) or args[1] not in args[0]:
            raise ValueError("规则查找键不存在")
        return args[0][args[1]]
    numbers = [number(a) for a in args]
    op = node.op
    if op == "add":
        answer = sum(numbers)
    elif op == "subtract":
        answer = numbers[0] - numbers[1]
    elif op == "multiply":
        answer = math.prod(numbers)
    elif op == "divide":
        if numbers[1] == 0:
            raise ValueError("规则表达式除零")
        answer = numbers[0] / numbers[1]
    elif op == "floor":
        answer = math.floor(numbers[0])
    elif op == "ceil":
        answer = math.ceil(numbers[0])
    elif op == "min":
        answer = min(numbers)
    elif op == "max":
        answer = max(numbers)
    elif op == "lt":
        return numbers[0] < numbers[1]
    elif op == "le":
        return numbers[0] <= numbers[1]
    elif op == "gt":
        return numbers[0] > numbers[1]
    elif op == "ge":
        return numbers[0] >= numbers[1]
    else:
        raise ValueError("未知表达式操作")
    return number(answer)


def number(value):
    if (
        type(value) not in (int, float)
        or not math.isfinite(value)
        or abs(value) > 10000000
    ):
        raise ValueError("规则数值无效或超出边界")
    return value


def integer(value, minimum=0, maximum=1000000):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError("规则值必须是范围内整数")
    return value


def boolean(value):
    if type(value) is not bool:
        raise ValueError("规则条件必须返回布尔值")
    return value
