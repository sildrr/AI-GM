"""Validated adapters around unmodified OTGM dice and combat modules."""

from vendor.otgm.scripts import dice, combat
from contextvars import ContextVar
from contextlib import contextmanager

_rolls = ContextVar("battle_rolls", default=None)


@contextmanager
def capture_rolls(*, propagate=False):
    values = []
    parent = _rolls.get()
    token = _rolls.set(values)
    try:
        yield values
    finally:
        _rolls.reset(token)
        if propagate and parent is not None:
            parent.extend(values)


def roll(notation, *, minimum_face=0):
    n, sides, modifier, keep, count, adv, dis = dice.parse_notation(notation)
    if not (1 <= n <= 100 and 2 <= sides <= 10000 and abs(modifier) <= 10000):
        raise ValueError("骰子限制：1–100 枚，2–10000 面。")
    if (
        (count is not None and not 1 <= count <= n)
        or (adv and dis)
        or ((adv or dis) and keep)
    ):
        raise ValueError("无效的保留数量或优势/劣势组合。")
    if type(minimum_face) is not int or not 0 <= minimum_face <= sides:
        raise ValueError("伤害骰最低点数无效")
    from .rule_decisions import recorded_roll

    def produce():
        groups = [dice.roll_dice(n, sides) for _ in range(2 if adv or dis else 1)]
        raw_groups = [list(g) for g in groups]
        if minimum_face:
            groups = [[max(v, minimum_face) for v in g] for g in groups]
        totals = [
            sum(sorted(g, reverse=keep == "kh")[:count] if keep else g) + modifier
            for g in groups
        ]
        total = (max(totals) if adv else min(totals)) if adv or dis else totals[0]
        result = dict(notation=notation, rolls=groups, total=total, modifier=modifier)
        if minimum_face:
            result.update(raw_rolls=raw_groups, minimum_face=minimum_face)
        return result

    result = recorded_roll(notation, produce)
    if result.get("minimum_face", 0) != minimum_face:
        raise ValueError("待决操作的骰子修正规则已变化")
    if _rolls.get() is not None:
        _rolls.get().append(result)
    return result


def initiative(characters):
    return combat.initiative_order(
        [
            dict(
                id=c["id"],
                name=c["name"],
                hp=c["hp"],
                ac=c["ac"],
                dex_mod=c.get("dex_mod", 0),
            )
            for c in characters
        ]
    )
