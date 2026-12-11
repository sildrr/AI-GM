"""Bounded, preflighted repetition; clients allocate counts, never roll results."""

from .rule_eval import integer


def plan(execution, step, targets):
    count = integer(execution.ev(step.count), 1, 100)
    allocation = execution.choices.get(step.allocation_parameter) if step.allocation_parameter else None
    if allocation is None:
        if len(targets) != 1:
            raise ValueError("多目标重复施法必须分配每个目标的次数")
        return [(targets[0], count)]
    ids = [row["actor_id"] for row in allocation]
    if len(ids) != len(set(ids)) or set(ids) != set(targets):
        raise ValueError("重复施法分配必须匹配本次合法目标")
    values = [(row["actor_id"], integer(row["amount"], 1, 100)) for row in allocation]
    if sum(amount for _, amount in values) != count:
        raise ValueError("分配次数必须等于本次可用总次数")
    return values
