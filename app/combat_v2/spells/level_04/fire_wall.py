"""Wall of Fire geometry, visibility, and damage."""

from ..level_05.control import save_damage
from math import ceil, dist, hypot

from ...area_spells import validate_sculpt
from ...casting import Spell, point_target, spell_damage
from ...effects import effect_expiry, save
from ...geometry import world_position
from ...metamagic import SpellTraits, continuing_effect, duration_for
from ...rogue_paths import theft
from ...state import Effect, Zone

SPELL = "spell.wall-of-fire"
WALL = SPELL + ".zone"


def placement(ctx, frame):
    point_target(ctx, frame, 120, requires_sight=False)
    if frame.targets:
        raise ValueError("火墙按地图位置确定目标")
    if frame.option in {"inside", "outside"} and frame.companion_point is None:
        return Zone(cells=[], center=frame.point, radius=10, effect=wall_effect(ctx, frame))
    if frame.option not in {"left", "right"} or not frame.companion_point:
        raise ValueError("请选择环形火墙的内外侧，或直线火墙终点和左右侧")
    point_target(ctx, frame.model_copy(update={"point": frame.companion_point}),
                 120, requires_sight=False)
    origin = world_position(ctx.state, frame.point)
    end = world_position(ctx.state, frame.companion_point)
    if end[2] != origin[2] or not 0 < hypot(end[0] - origin[0], end[1] - origin[1]) <= 60:
        raise ValueError("直线火墙须使用等高端点，长度不超过 60 尺")
    return Zone(cells=[], center=frame.point, endpoint=frame.companion_point,
                effect=wall_effect(ctx, frame))


def wall_effect(ctx, frame):
    return Effect(
        instance_id=frame.id, definition_id=WALL, source_id=frame.actor_id,
        concentration_id=frame.id, spell_id=SPELL, spell_rank=frame.slot,
        option=frame.option, dc=ctx.state.creatures[frame.actor_id].spell_dc,
        expires_round=effect_expiry(ctx.state, duration_for(frame, 60)),
        metamagic=frame.metamagic,
    )


def occupies(state, zone, xyz, *, damage_side=False):
    ox, oy, floor = world_position(state, zone.center)
    x, y, height = xyz
    if not floor <= height <= floor + 20:
        return False
    dx, dy = x - ox, y - oy
    if zone.radius:
        offset = hypot(dx, dy) - zone.radius
    else:
        ex, ey, _ = world_position(state, zone.endpoint)
        length = hypot(ex - ox, ey - oy)
        ux, uy = (ex - ox) / length, (ey - oy) / length
        if not -0.5 <= dx * ux + dy * uy <= length + 0.5:
            return False
        offset = ux * dy - uy * dx
    if abs(offset) <= 0.5:
        return True
    if zone.effect.option in {"inside", "right"}:
        offset = -offset
    return damage_side and 0 <= offset <= 10.5


def in_wall(state, zone, unit):
    return occupies(state, zone, world_position(state, unit.location, unit.altitude))


def crosses_wall(state, zone, start, end):
    steps = max(1, ceil(dist(start, end) * 4))
    for step in range(steps + 1):
        point = tuple(
            origin + (destination - origin) * step / steps
            for origin, destination in zip(start, end)
        )
        if occupies(state, zone, point):
            return True
    return False


def validate(ctx, frame):
    zone = placement(ctx, frame)
    if frame.protected:
        validate_sculpt(
            ctx, frame, [unit for unit in ctx.state.creatures.values() if in_wall(ctx.state, zone, unit)]
        )


def wall_cells(state, zone, *, damage_side=False):
    return [
        cell.location for cell in state.cells
        if occupies(state, zone, world_position(state, cell.location), damage_side=damage_side)
    ]


def preview_area(ctx, frame):
    if not frame.option or frame.option in {"left", "right"} and not frame.companion_point:
        return []
    return wall_cells(ctx.state, placement(ctx, frame), damage_side=True)


def place(ctx, frame):
    zone = placement(ctx, frame)
    zone.cells = wall_cells(ctx.state, zone)
    zone.damage_dice = frame.slot + 1
    zone.protected = list(frame.protected)
    victims = [
        unit for unit in ctx.state.creatures.values()
        if unit.hp and not unit.banished and in_wall(ctx.state, zone, unit)
    ]
    theft(ctx, frame, victims)
    ctx.state.zones.append(zone)
    ctx.emit("zone", frame, definition_id=WALL, cells=[point.model_dump() for point in zone.cells])
    victims = [
        unit for unit in victims
        if unit.id not in zone.protected and unit.id not in frame.rogue_spell_protected
    ]
    if not victims:
        return
    amount = spell_damage(ctx, frame, [8] * zone.damage_dice, "wall_fire_damage")
    for unit in victims:
        if zone not in ctx.state.zones:
            break
        passed = save(ctx, frame, unit, "dex", zone.effect.dc, spell=True)
        ctx.damage(frame, unit, save_damage(ctx, unit, passed, amount, dex=True, frame=frame), damage_type="fire", spell=True)


def trigger(ctx, frame, unit, previous=None, *, traversed=False):
    for zone in list(ctx.state.zones):
        if not unit.hp or unit.banished:
            break
        if zone.effect.definition_id != WALL or zone not in ctx.state.zones:
            continue
        here = world_position(ctx.state, unit.location, unit.altitude)
        if previous is None:
            if not occupies(ctx.state, zone, here, damage_side=True):
                continue
        else:
            before = world_position(ctx.state, *previous)
            if occupies(ctx.state, zone, before):
                continue
            if not occupies(ctx.state, zone, here) and not (
                traversed and crosses_wall(ctx.state, zone, before, here)
            ):
                continue
            key = f"fire-wall-entry:{zone.effect.instance_id}:{unit.id}"
            if key in ctx.state.used_this_turn:
                continue
            ctx.state.used_this_turn.append(key)
        cast = continuing_effect(frame, zone.effect)
        cast.id = zone.effect.instance_id
        theft(ctx, cast, (unit,))
        if unit.id not in cast.rogue_spell_protected:
            amount = spell_damage(ctx, cast, [8] * zone.damage_dice, "wall_fire_damage", empower=False)
            ctx.damage(cast, unit, amount, damage_type="fire", spell=True)


def obscures(state, observer, position, altitude):
    walls = [zone for zone in state.zones if zone.effect.definition_id == WALL]
    if not walls:
        return False
    start = world_position(state, observer.location, observer.altitude)
    end = world_position(state, position, altitude)
    return any(crosses_wall(state, zone, start, end) for zone in walls)


ACTIONS = (
    Spell(
        SPELL, 4, validate, place, concentration=True, sculptable=True,
        traits=SpellTraits(save=True, damage=frozenset({"fire"}), duration=60),
        preview_area=preview_area,
    ).action(),
)
