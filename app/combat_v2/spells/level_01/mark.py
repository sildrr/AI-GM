"""Level 1 spell mark."""

from __future__ import annotations

from ...actions import actor_for, check_turn
from ...casting import Spell
from ...effects import buff
from ...ranger import level, subclass
from ...registry import Action, Buff
from ...state import CastFrame

MARK = "spell.hunter-s-mark"
MARKED = MARK + ".effect"
MOVE_MARK = MARK + ".transfer"


def mark_effect(owner, target):
    if owner.concentration:
        return next(
            (
                e
                for e in target.buff
                if e.definition_id == MARKED
                and e.concentration_id == owner.concentration
                and e.source_id == owner.id
            ),
            None,
        )


def concentrating_on_mark(state, unit):
    return bool(
        level(unit) >= 13
        and any(mark_effect(unit, target) for target in state.creatures.values())
    )


def report_mark(ctx, frame, owner, target):
    if subclass(owner, "hunter"):
        ctx.emit(
            "hunters_lore",
            frame,
            owner=owner.id,
            target=target.id,
            immunities=target.damage_immunities.copy(),
            resistances=target.damage_resistances.copy(),
            vulnerabilities=target.damage_vulnerabilities.copy(),
        )


def mark_target(ctx, frame):
    from ...casting import targets

    target = targets(ctx, frame, 90)[0]
    if not target.hp or target.dead:
        raise ValueError("猎人印记需要存活的目标")
    return target


def cast_mark(ctx, frame):
    owner, target = actor_for(ctx, frame), mark_target(ctx, frame)
    buff(ctx, frame, target, MARKED, concentration=True)
    report_mark(ctx, frame, owner, target)


def previous_mark(ctx, owner):
    return next(
        (
            (target, effect)
            for target in ctx.state.creatures.values()
            if not target.hp and (effect := mark_effect(owner, target))
        ),
        None,
    )


def check_transfer(ctx, owner, frame):
    check_turn(ctx, owner)
    if not owner.bonus_actions or not previous_mark(ctx, owner):
        raise ValueError("只有标记目标降到 0 HP 后才能转移猎人印记")
    if frame:
        mark_target(ctx, frame)


def transfer(ctx, frame):
    owner, target = actor_for(ctx, frame), mark_target(ctx, frame)
    previous, effect = previous_mark(ctx, owner)
    ctx.spend(frame, owner, action="bonus_actions")
    previous.buff.remove(effect)
    target.buff.append(
        effect.model_copy(update={"instance_id": f"{frame.id}:{target.id}:{MARKED}"})
    )
    ctx.emit("hunters_mark_transferred", frame, owner=owner.id, target=target.id)
    report_mark(ctx, frame, owner, target)
    ctx.finish()


ACTIONS = (
    Action(MOVE_MARK, "spell:hunter-s-mark", check_transfer, transfer, CastFrame),
    Spell(
        MARK,
        1,
        mark_target,
        cast_mark,
        bonus=True,
        concentration=True,
    ).action(),
)

BUFFS = (Buff(MARKED, "spell:hunter-s-mark"),)
