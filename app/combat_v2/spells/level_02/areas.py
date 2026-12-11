"""Level 2 spell areas."""

from __future__ import annotations

from math import dist

from ...actions import check_turn
from ...area_spells import Area, Burst, make_area
from ...casting import Spell, point_target
from ...effects import CLOUD, effect_expiry, trigger_zones
from ...geometry import at_distance, separated, visible, world_position
from ...registry import Action, Buff
from ...state import CastFrame, Effect, Zone

MOVE_CLOUD = "spell.cloud-of-daggers.move"


def apply_cloud(ctx, frame, zone):
    area = Area("cube", 5, frame.point, world_position(ctx.state, frame.point))
    zone.center = frame.point
    zone.cells = [
        cell.location
        for cell in ctx.state.cells
        if area.contains(
            (*world_position(ctx.state, cell.location)[:2], area.position[2])
        )
    ]
    if frame.id == zone.effect.instance_id:
        from ...rogue_paths import protect_zone

        protect_zone(ctx, frame, zone)
    ctx.emit(
        "zone",
        frame,
        instance_id=zone.effect.instance_id,
        definition_id=CLOUD,
        cells=[cell.model_dump() for cell in zone.cells],
    )
    for key in ctx.state.order:
        trigger_zones(ctx, frame, ctx.state.creatures[key], only=zone)


def cloud(ctx, frame):
    zone = Zone(
        cells=[],
        effect=Effect(
            instance_id=frame.id,
            definition_id=CLOUD,
            spell_id=frame.spell_id,
            spell_rank=frame.slot,
            source_id=frame.actor_id,
            expires_round=effect_expiry(ctx.state, 60),
            concentration_id=frame.id,
        ),
        maximized=frame.overchannel,
        created_round=ctx.state.round,
        damage_dice=2 * frame.slot,
    )
    ctx.state.zones.append(zone)
    apply_cloud(ctx, frame, zone)


def active_cloud(ctx, actor):
    return next(
        (
            zone
            for zone in ctx.state.zones
            if zone.effect.definition_id == CLOUD
            and zone.effect.source_id == actor.id
            and zone.effect.concentration_id == actor.concentration
        ),
        None,
    )


def check_move_cloud(ctx, actor, frame):
    check_turn(ctx, actor)
    zone = active_cloud(ctx, actor)
    if zone is None or not actor.actions or actor.form:
        raise ValueError("Moving the cloud requires an active spell and a Magic action")
    if zone.created_round >= ctx.state.round:
        raise ValueError("Move the cloud on a subsequent turn")
    if frame:
        if frame.slot or frame.protected or frame.targets or frame.point is None:
            raise ValueError("Only a destination is required to move the cloud")
        world_position(ctx.state, frame.point)
        if (
            at_distance(ctx.state, zone.center, frame.point) > 30
            or zone.center == frame.point
        ):
            raise ValueError(
                "Cloud relocation must be within 30 feet of its current center"
            )


def move_cloud(ctx, frame):
    actor = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, actor, action="actions")
    apply_cloud(ctx, frame, active_cloud(ctx, actor))
    ctx.finish()


SILENCE = "spell.silence"
SILENCE_ZONE = SILENCE + ".zone"


def silenced(state, unit):
    return any(
        zone.effect.definition_id == SILENCE_ZONE
        and zone.center is not None
        and at_distance(state, zone.center, unit.location, 0, unit.altitude) <= 20
        and not separated(state, zone.center, unit.location)
        for zone in state.zones
    )


def blocks_verbal(state, unit):
    from ..level_05.zones import storm_affects

    return silenced(state, unit) or storm_affects(state, unit)


def cuts_sound(state, source, listener):
    from ..level_05.zones import deafened

    if deafened(state, listener):
        return True
    from ...effects import has
    from .conditions import DEAFENED

    if has(listener, DEAFENED):
        return True
    start = world_position(state, source.location, source.altitude)
    end = world_position(state, listener.location, listener.altitude)
    direction = tuple(b - a for a, b in zip(start, end))
    length_squared = sum(value * value for value in direction)
    for zone in state.zones:
        if zone.effect.definition_id != SILENCE_ZONE or zone.center is None:
            continue
        center = world_position(state, zone.center)
        along = sum((c - a) * d for c, a, d in zip(center, start, direction))
        fraction = max(0, min(1, along / length_squared)) if length_squared else 0
        nearest = tuple(a + fraction * d for a, d in zip(start, direction))
        if dist(center, nearest) <= 20:
            return True
    return False


def silence_target(ctx, frame):
    return make_area(ctx, frame, "sphere", 20, 120)


def silence(ctx, frame):
    area = silence_target(ctx, frame)
    cells = [
        cell.location
        for cell in ctx.state.cells
        if area.reaches(ctx.state, cell.location)
    ]
    ctx.state.zones.append(
        Zone(
            center=frame.point,
            cells=cells,
            effect=Effect(
                instance_id=frame.id,
                definition_id=SILENCE_ZONE,
                source_id=frame.actor_id,
                concentration_id=frame.id,
                spell_id=SILENCE,
                spell_rank=frame.slot,
            ),
        )
    )
    ctx.emit(
        "zone",
        frame,
        definition_id=SILENCE_ZONE,
        cells=[point.model_dump() for point in cells],
    )


MAGICAL_DARKNESS = "spell.darkness.zone"


def darkness_target(ctx, frame):
    from ...warlock import spell_origin

    if not frame.targets:
        point_target(ctx, frame, 60)
        return None
    owner = spell_origin(ctx, frame, ctx.state.creatures[frame.actor_id])
    obj = ctx.state.objects.get(frame.targets[0])
    if (
        len(frame.targets) != 1
        or frame.point
        or obj is None
        or obj.carried_by
        or obj.hp == 0
        or at_distance(ctx.state, owner.location, obj.location, owner.altitude) > 60
        or not visible(ctx.state, owner, obj.location)
    ):
        raise ValueError("Choose an unattended object or a visible point")
    return obj


def darkness(ctx, frame):
    from ...state import Effect, Zone

    obj = darkness_target(ctx, frame)
    center = obj.location if obj else frame.point
    ctx.state.zones.append(
        Zone(
            effect=Effect(
                instance_id=frame.id,
                definition_id=MAGICAL_DARKNESS,
                source_id=frame.actor_id,
                option=obj.id if obj else None,
                concentration_id=frame.id,
                spell_id=frame.spell_id,
                spell_rank=frame.slot,
            ),
            center=center,
            cells=[],
        )
    )
    for item in ctx.state.objects.values():
        if at_distance(ctx.state, center, item.location) <= 55:
            item.light[:] = [
                e for e in item.light if not e.spell_rank or e.spell_rank > 2
            ]
    ctx.emit("zone", frame, definition_id=MAGICAL_DARKNESS, point=center.model_dump())


ACTIONS = (
    Burst(
        "spell.shatter",
        2,
        "sphere",
        10,
        "con",
        3,
        8,
        "thunder",
        sculptable=True,
        damages_objects=True,
        disadvantaged_creature_type="construct",
    ).action(),
    Spell(
        "spell.cloud-of-daggers",
        2,
        lambda ctx, f: make_area(ctx, f, "cube", 5),
        cloud,
        concentration=True,
    ).action(),
    Action(
        MOVE_CLOUD, "spell:cloud-of-daggers", check_move_cloud, move_cloud, CastFrame
    ),
    Spell(SILENCE, 2, silence_target, silence, concentration=True, preview_area=silence_target).action(),
    Spell("spell.darkness", 2, darkness_target, darkness, concentration=True).action(),
)

BUFFS = (
    Buff(CLOUD, "spell:cloud-of-daggers"),
    Buff(SILENCE_ZONE, "spell:silence"),
    Buff(MAGICAL_DARKNESS, "spell:darkness"),
)
