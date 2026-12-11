"""Level 2 spell step."""

from __future__ import annotations

from ...casting import Spell
from ...effects import buff, save
from ...geometry import at_distance, open_cell, visible
from ...warlock_patrons import DISAPPEAR, TAUNT, patron

MISTY = "spell.misty-step"


def within(state, unit, point, altitude, limit):
    return at_distance(state, unit.location, point, unit.altitude, altitude) <= limit


def misty_points(ctx, caster):
    state = ctx.state
    return [
        tile.location
        for tile in state.cells
        if tile.location != caster.location
        and within(state, caster, tile.location, 0, 30)
        and visible(state, caster, tile.location)
        and open_cell(state, tile.location, caster)
    ]


def check_misty(ctx, frame):
    from ...ranger import misty_passenger

    unit = ctx.state.creatures[frame.actor_id]
    misty_passenger(ctx, frame, unit)
    allowed = {"refresh", "taunt"} if patron(unit, "archfey", 3) else set()
    if patron(unit, "archfey", 6):
        allowed |= {"disappear", "dread-from", "dread-to"}
    if (
        frame.through_gaze
        or frame.point not in misty_points(ctx, unit)
        or frame.option not in {None, *allowed}
    ):
        raise ValueError("Select an open visible space and an eligible step")
    if frame.option == "refresh" and frame.targets:
        target = ctx.state.creatures.get(frame.targets[0])
        if (
            len(frame.targets) != 1
            or target is None
            or not target.hp
            or target.banished
            or at_distance(ctx.state, frame.point, target.location, 0, target.altitude)
            > 10
            or not visible(
                ctx.state,
                unit.model_copy(update={"location": frame.point, "altitude": 0}),
                target.location,
                target.altitude,
            )
        ):
            raise ValueError(
                "Select a visible target within 10 feet of the destination"
            )
    elif frame.targets:
        raise ValueError("This step does not take a creature target")


def teleport(ctx, frame, caster, point, *, altitude=0):
    from ...effects import trigger_zones

    from ..level_08.protection import inside

    if inside(ctx.state,caster.location,caster.altitude) or inside(ctx.state,point,altitude):
        ctx.emit("teleport_blocked",frame,target=caster.id)
        return caster.location, caster.altitude
    origin, old_altitude = caster.location, caster.altitude
    caster.location, caster.altitude = point, altitude
    ctx.emit("teleport", frame, target=caster.id, point=point.model_dump())
    trigger_zones(ctx, frame, caster, previous=(origin, old_altitude))
    return origin, old_altitude


def misty(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    from ...ranger import misty_passenger

    passenger = misty_passenger(ctx, frame, unit, validate=False)
    origin, altitude = teleport(ctx, frame, unit, frame.point)
    if passenger:
        teleport(ctx, frame, passenger, frame.companion_point)
    option = frame.option
    if option == "refresh":
        target = ctx.state.creatures[frame.targets[0]] if frame.targets else unit
        ctx.grant_temp_hp(frame, target, ctx.roll(frame, 10, "fey-step"))
    elif option == "disappear":
        ctx.refresh_self_buff(frame, unit, DISAPPEAR)
    elif option:
        center, z = (unit.location, 0) if option == "dread-to" else (origin, altitude)
        for target in list(ctx.state.creatures.values()):
            if (
                target is unit
                or not target.hp
                or target.banished
                or not within(ctx.state, target, center, z, 5)
            ):
                continue
            if not save(ctx, frame, target, "wis", unit.spell_dc, spell=True):
                if option == "taunt":
                    buff(ctx, frame, target, TAUNT, option=unit.id)
                    target.buff[-1].expires_round = ctx.state.round + 1
                else:
                    ctx.damage(
                        frame,
                        target,
                        sum(ctx.roll(frame, 10, "dreadful-step") for _ in range(2)),
                        damage_type="psychic",
                    )


ACTIONS = (Spell(MISTY, 2, check_misty, misty, bonus=True).action(),)
