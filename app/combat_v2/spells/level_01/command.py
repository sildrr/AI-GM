"""Level 1 spell command."""

from __future__ import annotations

from ...actions import MOVE, movement_routes
from ...casting import Spell, targets
from ...effects import buff, clear_matching, has, save, speed
from ...geometry import at_distance
from ...registry import Buff
from ...state import MoveFrame, PendingAction

COMMAND = "spell.command"
COMMANDED = COMMAND + ".commanded"
DROPPED = COMMAND + ".dropped"
ORDERS = {"approach", "drop", "flee", "grovel", "halt"}


def check_command(ctx, frame):
    if frame.option not in ORDERS:
        raise ValueError("命令术需选定一个指令")
    return targets(ctx, frame, 60, maximum=frame.slot)


def command(ctx, frame):
    from ...bard_colleges import MAJESTY, MAJESTIC, charmed_by

    caster = ctx.state.creatures[frame.actor_id]
    if frame.payment == MAJESTY and not has(caster, MAJESTIC):
        caster.concentration = frame.id
        buff(ctx, frame, caster, MAJESTIC, seconds=60, concentration=True)
    for target in check_command(ctx, frame):
        if frame.payment == MAJESTY and charmed_by(ctx.state, target, caster.id):
            ctx.emit(
                "save",
                frame,
                target=target.id,
                ability="wis",
                dc=caster.spell_dc,
                success=False,
                automatic=True,
            )
        elif save(ctx, frame, target, "wis", caster.spell_dc, spell=True):
            continue
        buff(ctx, frame, target, COMMANDED, option=frame.option)


def commanded_turn(ctx, frame, unit):
    effect = next(
        (row for row in reversed(unit.buff) if row.definition_id == COMMANDED), None
    )
    if not effect or not unit.hp or unit.banished:
        return False
    clear_matching(ctx, frame, unit, lambda row: row.definition_id == COMMANDED)
    order = effect.option
    ctx.emit("command", frame, target=unit.id, option=order)
    if order == "grovel":
        unit.prone = True
        ctx.emit("prone", frame, target=unit.id)
    if order == "drop":
        buff(ctx, frame, unit, DROPPED)
        unit.buff[-1].expires_on_owner_turn_start = True
        ctx.emit("command_drop", frame, target=unit.id)
    source = ctx.state.creatures.get(effect.source_id)
    budget = speed(unit) * (2 if order == "flee" else 1)
    unit.actions = unit.bonus_actions = unit.haste_action = 0
    unit.movement = 0
    if order not in {"approach", "flee"} or not source or source.banished or not budget:
        return False

    def nearest(point):
        return at_distance(
            ctx.state, point, source.location, unit.altitude, source.altitude
        )

    sign = 1 if order == "approach" else -1
    if sign == 1 and nearest(unit.location) <= 5:
        return False
    routes = movement_routes(
        ctx.state,
        unit,
        budget,
        can_step=lambda a, b: sign * nearest(b) < sign * nearest(a),
    )
    if not routes:
        return False
    _, path = min(routes.values(), key=lambda row: (sign * nearest(row[1][-1]), row[0]))
    if sign == 1:
        reached = next((i for i, point in enumerate(path) if nearest(point) <= 5), None)
        if reached is not None:
            path = path[: reached + 1]
    ctx.state.pending = PendingAction(
        action_id=MOVE,
        frame=MoveFrame(
            id=f"{frame.id}:command", actor_id=unit.id, path=path, free_movement=budget
        ),
    )
    return True


ACTIONS = (Spell(COMMAND, 1, check_command, command).action(),)

BUFFS = (
    Buff(COMMANDED, "spell:command"),
    Buff(DROPPED, "spell:command"),
)
