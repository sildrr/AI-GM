"""Third-level clouds, darkness, and ice hazards."""

from functools import partial
from math import hypot

from app.battlefield import center

from ...actions import actor_for
from ...area_spells import make_area
from ...casting import Spell, point_target, spell_damage
from ...effects import buff, clear_matching, drop_concentration, effect_expiry, save
from ...geometry import object_position, separated, world_position
from ...metamagic import SpellTraits, continuing_effect, duration_for
from ...paladin import immune
from ...registry import Buff
from ...state import Effect, Zone

STINK = "spell.stinking-cloud"
HADAR = "spell.hunger-of-hadar"
SLEET = "spell.sleet-storm"
CLOUD = STINK + ".zone"
DARK = HADAR + ".zone"
ICE = SLEET + ".zone"
SICK = STINK + ".poisoned"
KINDS = {STINK: (CLOUD, 90), HADAR: (DARK, 150), SLEET: (ICE, 150)}


def check_area(ctx, frame, *, spell):
    key, reach = KINDS[spell]
    if key == DARK and frame.option not in {None, "cold", "acid"}:
        raise ValueError("哈达之欲升环可选择强化寒冷或强酸")
    if key == ICE:
        if frame.targets:
            raise ValueError("请选择雪雨暴区域中心")
        point_target(ctx, frame, reach, requires_sight=False)
        return None
    return make_area(ctx, frame, "sphere", 20, reach)


def ground_cells(state, point, radius=20):
    origin = center(point.model_dump())
    footprint = []
    for cell in state.cells:
        destination = center(cell.location.model_dump())
        if (
            hypot(destination["x"] - origin["x"], destination["y"] - origin["y"]) <= radius + 1e-6
            and not separated(state, point, cell.location)
        ):
            footprint.append(cell.location)
    return footprint


def preview(ctx, frame, *, spell):
    check_area(ctx, frame, spell=spell)
    return ground_cells(ctx.state, frame.point)


def place(ctx, frame, *, spell):
    caster = actor_for(ctx, frame)
    check_area(ctx, frame, spell=spell)
    key, _ = KINDS[spell]
    zone = Zone(
        center=frame.point, radius=20, cells=ground_cells(ctx.state, frame.point),
        effect=Effect(
            instance_id=frame.id, definition_id=key, spell_id=spell, spell_rank=frame.slot,
            source_id=caster.id, concentration_id=frame.id, dc=caster.spell_dc,
            expires_round=effect_expiry(ctx.state, duration_for(frame, 60)), option=frame.option,
            metamagic=frame.metamagic,
        ),
    )
    ctx.state.zones.append(zone)
    ctx.emit("zone", frame, definition_id=key, cells=[p.model_dump() for p in zone.cells])
    if key == ICE:
        for obj in ctx.state.objects.values():
            point, height = object_position(ctx.state, obj)
            if obj.burning and not obj.covered and contains(ctx.state, zone, point, height):
                obj.burning = False
                ctx.emit("fire_extinguished", frame, target=obj.id)
    if key == DARK:
        ctx.emit("sound", frame, radius=30, point=zone.center.model_dump())


def height_contains(key, center, x, y, z):
    difference = z - center[2]
    if key == ICE:
        return 0 <= difference < 40
    return (x - center[0]) ** 2 + (y - center[1]) ** 2 + difference**2 <= 400 + 1e-6


def contains(state, zone, point, altitude):
    return point in zone.cells and height_contains(
        zone.effect.definition_id, world_position(state, zone.center),
        *world_position(state, point, altitude),
    )


def in_dark(state, point, altitude):
    return any(z.effect.definition_id == DARK and contains(state, z, point, altitude) for z in state.zones)


def difficult(state, point, altitude):
    return any(
        (zone.effect.definition_id == DARK or zone.effect.definition_id == ICE and altitude == 0)
        and contains(state, zone, point, altitude)
        for zone in state.zones
    )


def obscures(state, observer, point, altitude):
    from app.battlefield import segment_distance

    start = world_position(state, observer.location, observer.altitude)
    end = world_position(state, point, altitude)
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = dx * dx + dy * dy
    for zone in state.zones:
        key = zone.effect.definition_id
        if key not in {ICE, CLOUD, DARK}:
            continue
        center = world_position(state, zone.center)
        for cell in zone.cells:
            x, y, _ = world_position(state, cell)
            fraction = max(0, min(1, ((x - start[0]) * dx + (y - start[1]) * dy) / length)) if length else 1
            z = start[2] + (end[2] - start[2]) * fraction
            if height_contains(key, center, x, y, z) and segment_distance(
                {"x": x, "y": y}, {"x": start[0], "y": start[1]}, {"x": end[0], "y": end[1]}
            ) < 2.5:
                return True
    return False


def icy_save(ctx, frame, zone, unit):
    key = f"ice-save:{zone.effect.instance_id}:{unit.id}"
    if key in ctx.state.used_this_turn:
        return
    ctx.state.used_this_turn.append(key)
    cast = continuing_effect(frame, zone.effect)
    if not save(ctx, cast, unit, "dex", zone.effect.dc, spell=True):
        unit.prone = True
        ctx.emit("prone", frame, target=unit.id)
        drop_concentration(ctx, frame, unit)


def hadar_damage(ctx, frame, zone, unit, kind):
    cast = continuing_effect(frame, zone.effect)
    if kind == "acid" and save(ctx, cast, unit, "dex", zone.effect.dc, spell=True):
        return
    favored = zone.effect.option or "cold"
    count = 2 + (cast.slot - 3 if kind == favored else 0)
    ctx.damage(cast, unit, spell_damage(ctx, cast, [6] * count, f"hadar_{kind}"), damage_type=kind, spell=True)


def moved(ctx, frame, unit, previous):
    for zone in list(ctx.state.zones):
        if unit.hp and zone.effect.definition_id == ICE and contains(
            ctx.state, zone, unit.location, unit.altitude
        ) and not contains(ctx.state, zone, *previous):
            icy_save(ctx, frame, zone, unit)


def start_turn(ctx, frame, unit):
    for zone in list(ctx.state.zones):
        key = zone.effect.definition_id
        if key not in {ICE, DARK, CLOUD} or not unit.hp or unit.banished:
            continue
        if zone not in ctx.state.zones or not contains(ctx.state, zone, unit.location, unit.altitude):
            continue
        if key == ICE:
            icy_save(ctx, frame, zone, unit)
        elif key == DARK:
            hadar_damage(ctx, frame, zone, unit, "cold")
        elif key == CLOUD and not immune(ctx.state, unit, "poisoned"):
            cast = continuing_effect(frame, zone.effect)
            if not save(ctx, cast, unit, "con", zone.effect.dc, spell=True, condition="poisoned"):
                buff(ctx, cast, unit, SICK)


def end_turn(ctx, frame, unit):
    clear_matching(ctx, frame, unit, lambda e: e.definition_id == SICK)
    for zone in list(ctx.state.zones):
        if unit.hp and zone in ctx.state.zones and zone.effect.definition_id == DARK and contains(
            ctx.state, zone, unit.location, unit.altitude
        ):
            hadar_damage(ctx, frame, zone, unit, "acid")


ACTIONS = tuple(
    Spell(spell, 3, partial(check_area, spell=spell), partial(place, spell=spell),
          concentration=True, traits=SpellTraits(duration=60),
          preview_area=partial(preview, spell=spell)).action() for spell in KINDS
)
BUFFS = (Buff(CLOUD, "spell:stinking-cloud"), Buff(SICK, "spell:stinking-cloud"),
         Buff(DARK, "spell:hunger-of-hadar"), Buff(ICE, "spell:sleet-storm"))
