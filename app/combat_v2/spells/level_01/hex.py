"""Level 1 spell hex."""

from __future__ import annotations

from ...actions import check_turn
from ...casting import Spell, targets
from ...effects import buff
from ...registry import Action, Buff
from ...state import CastFrame
from ...warlock_patrons import patron, thrall_hex_dice

HEX = "spell.hex"


HEXED = HEX + ".curse"
HEX_TRANSFER = HEX + ".transfer"


def check_hex(ctx, frame):
    if frame.option not in {"str", "dex", "con", "int", "wis", "cha"}:
        raise ValueError("Select an ability to curse")
    if not targets(ctx, frame, 90)[0].hp:
        raise ValueError("Hex needs a living target")


def hex_mark(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    target = ctx.state.creatures[frame.targets[0]]
    seconds = 3600 if frame.slot < 3 else 28800 if frame.slot < 5 else 86400
    ability = (
        f"save:{frame.option}" if patron(unit, "great-old-one", 10) else frame.option
    )
    buff(ctx, frame, target, HEXED, seconds=seconds, concentration=True, option=ability)
    ctx.state.used_this_turn.append(target.buff[-1].instance_id)


def curse_to_move(ctx, unit):
    return next(
        (
            (u, e)
            for u in ctx.state.creatures.values()
            if not u.hp and u is not unit
            for e in u.buff
            if e.definition_id == HEXED
            and e.concentration_id == unit.concentration
            and e.source_id == unit.id
            and e.instance_id not in ctx.state.used_this_turn
        ),
        (None, None),
    )


def check_transfer(ctx, unit, frame):
    check_turn(ctx, unit)
    old, effect = curse_to_move(ctx, unit)
    if not unit.bonus_actions or not effect:
        raise ValueError("No Hex to transfer")
    if frame and not targets(ctx, frame, 90)[0].hp:
        raise ValueError("Hex needs a living target")


def transfer(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    old, effect = curse_to_move(ctx, unit)
    target = ctx.state.creatures[frame.targets[0]]
    ctx.spend(frame, unit, action="bonus_actions")
    old.buff.remove(effect)
    target.buff.append(effect)
    ctx.emit("buff", frame, owner=target.id, definition_id=HEXED)
    ctx.finish()


def hex_disadvantage(unit, ability, *, saving=False):
    return any(
        e.definition_id == HEXED
        and e.option
        in ({f"save:{ability}"} if saving else {ability, f"save:{ability}"},)
        for e in unit.buff
    )


def hex_dice(ctx, frame, attacker, target):
    for e in target.buff:
        if e.definition_id == HEXED and e.source_id == attacker.id:
            return ("necrotic", 6)
    return thrall_hex_dice(ctx, frame, attacker, target)


ACTIONS = (
    Spell(HEX, 1, check_hex, hex_mark, bonus=True, concentration=True).action(),
    Action(HEX_TRANSFER, "spell:hex", check_transfer, transfer, CastFrame),
)


BUFFS = (Buff(HEXED, "spell:hex"),)
