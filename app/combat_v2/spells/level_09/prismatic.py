"""Prismatic Wall terrain and ordered, individually removable layers."""

from ...casting import Spell, point_target
from ...effects import BLINDED, buff, effect_expiry, save
from ...geometry import at_distance, object_position, separated, world_position
from ...metamagic import SpellTraits, continuing_effect
from ...paladin import immune
from ...state import BattleObject, Effect, Zone
from ..level_06.walls import crosses, on_wall
from ..level_07.prismatic import ray

SPELL = "spell.prismatic-wall"
WALL = SPELL + ".wall"
FRONT = SPELL + ".layer"
COUNTERS = {
    1: ("cold", 25),
    2: ("strong-wind", 0),
    3: ("force", 60),
    4: ("portal", 0),
    5: ("fire", 25),
    6: ("daylight", 0),
    7: ("dispel", 0),
}


def layout(ctx, frame):
    state = ctx.state
    point_target(ctx, frame, 60, requires_sight=False)
    if (
        len(set(frame.targets)) != len(frame.targets)
        or not set(frame.targets) <= state.creatures.keys()
    ):
        raise ValueError("请选择有效的安全通行者")
    form = frame.option or ("line" if frame.companion_point else "globe")
    if form not in {"line", "globe"}:
        raise ValueError("请选择直墙或球形虹光法墙")
    if form == "line":
        if not frame.companion_point:
            raise ValueError("请选择直墙终点")
        point_target(
            ctx,
            frame.model_copy(update={"point": frame.companion_point}),
            60,
            requires_sight=False,
        )
        if not 0 < at_distance(state, frame.point, frame.companion_point) <= 90 or (
            world_position(state, frame.point)[2]
            != world_position(state, frame.companion_point)[2]
        ):
            raise ValueError("墙体端点须同高，长度不能超过 90 尺")
        radius = None
    else:
        radius = frame.dice_count or 15
        if frame.companion_point or not 5 <= radius <= 15:
            raise ValueError("球形墙只需要中心与 5 至 15 尺的半径")
    zone = Zone(
        center=frame.point,
        endpoint=frame.companion_point,
        radius=radius,
        altitude=30,
        cells=[],
        protected=[frame.actor_id, *frame.targets],
        damage_dice=1,
        effect=Effect(
            definition_id=WALL,
            instance_id=frame.id,
            source_id=frame.actor_id,
            spell_id=SPELL,
            spell_rank=9,
            dc=state.creatures[frame.actor_id].spell_dc,
            expires_round=effect_expiry(state, 600),
            spell_source_point=frame.spell_source_point,
            spell_source_altitude=frame.spell_source_altitude,
        ),
    )
    zone.cells = [
        cell.location for cell in state.cells if on_wall(state, zone, cell.location)
    ]
    if not zone.cells:
        raise ValueError("虹光法墙须覆盖至少一格")
    return zone


def build(ctx, frame):
    state = ctx.state
    zone = layout(ctx, frame)
    if any(
        u.hp and not u.banished and on_wall(state, zone, u.location, u.altitude)
        for u in state.creatures.values()
    ):
        ctx.emit("spell_failed", frame, spell=SPELL, reason="occupied")
        return
    state.zones.append(zone)
    key = zone.effect.instance_id + ":layer"
    state.objects[key] = BattleObject(
        id=key,
        name="虹光法墙外层",
        location=zone.cells[0],
        cells=zone.cells,
        hp=1,
        max_hp=1,
        ac=10,
        height=30,
        magical=True,
        anchored=True,
        payload=zone.effect.model_copy(update={"definition_id": FRONT}),
    )
    ctx.emit(
        "zone", frame, definition_id=WALL, cells=[p.model_dump() for p in zone.cells]
    )


def wall_of(state, obj):
    if obj.payload and obj.payload.definition_id == FRONT:
        return next(
            (z for z in state.zones if z.effect.instance_id == obj.payload.instance_id),
            None,
        )
    return None


def break_layer(ctx, frame, zone, method, amount=0):
    if zone not in ctx.state.zones:
        return False
    kind, threshold = COUNTERS[zone.damage_dice]
    if method != kind or amount < threshold:
        return False
    ctx.emit(
        "prismatic_layer_removed",
        frame,
        target=zone.effect.instance_id,
        layer=zone.damage_dice,
    )
    zone.damage_dice += 1
    if zone.damage_dice > 7:
        ctx.state.zones.remove(zone)
        ctx.state.objects.pop(zone.effect.instance_id + ":layer", None)
    return True


def exposed_to_daylight(ctx, frame):
    from ..level_03.effects import daylight_sources

    state = ctx.state
    for zone in list(state.zones):
        if (
            zone.effect.definition_id == WALL
            and zone.damage_dice == 6
            and any(
                at_distance(state, source, cell) <= 60
                and not separated(state, source, cell, exclude_object=obj)
                for source, obj in daylight_sources(state)
                for cell in zone.cells
            )
        ):
            break_layer(ctx, frame, zone, "daylight")


def between(state, zone, start, finish, start_altitude=0, finish_altitude=0):
    return crosses(
        state,
        zone,
        world_position(state, start, start_altitude),
        world_position(state, finish, finish_altitude),
    )


def blocks_attack(state, actor, target, weapon):
    if weapon.mode != "ranged":
        return False
    magical = weapon.magical or weapon.kind == "spell"
    return any(
        zone.effect.definition_id == WALL
        and zone.damage_dice <= (2 if magical else 1)
        and between(
            state,
            zone,
            actor.location,
            target.location,
            actor.altitude,
            target.altitude,
        )
        for zone in state.zones
    )


def ray_blocked(state, origin, point, altitude=0, origin_altitude=0, *, exclude=None):
    return any(
        zone is not exclude
        and zone.effect.definition_id == WALL
        and zone.damage_dice <= 6
        and between(state, zone, origin, point, origin_altitude, altitude)
        for zone in state.zones
    )


def obstructs_spell(ctx, frame, target):
    if frame.spell_id in {SPELL, "spell.dispel-magic", "spell.daylight"}:
        return False
    state = ctx.state
    source = state.creatures.get(frame.actor_id)
    if not source:
        return False
    origin = frame.spell_source_point or source.location
    origin_altitude = (
        frame.spell_source_altitude if frame.spell_source_point else source.altitude
    )
    point, altitude = (
        object_position(state, target)
        if isinstance(target, BattleObject)
        else (target.location, target.altitude)
    )
    exclude = wall_of(state, target) if isinstance(target, BattleObject) else None
    return ray_blocked(state, origin, point, altitude, origin_altitude, exclude=exclude)


def near(state, zone, unit):
    return any(
        at_distance(state, p, unit.location, 0, min(unit.altitude, 30)) <= 20
        for p in zone.cells
    )


def exposes(ctx, frame, zone, unit):
    state = ctx.state
    if (
        unit.id in zone.protected
        or not unit.hp
        or unit.banished
        or immune(state, unit, "blinded")
    ):
        return
    from ...geometry import visible

    if not any(
        at_distance(state, p, unit.location, 0, unit.altitude) <= 20
        and visible(state, unit, p)
        for p in zone.cells
    ):
        return
    cast = continuing_effect(frame, zone.effect)
    if not save(ctx, cast, unit, "con", zone.effect.dc, spell=True):
        buff(ctx, cast, unit, BLINDED, seconds=60, dc=zone.effect.dc)


def moved(ctx, frame, unit, previous, *, traversed):
    if previous is None or not unit.hp or unit.banished:
        return
    state = ctx.state
    for zone in list(state.zones):
        if zone.effect.definition_id != WALL or unit.id in zone.protected:
            continue
        if near(state, zone, unit) and not any(
            at_distance(state, p, previous[0], 0, previous[1]) <= 20 for p in zone.cells
        ):
            exposes(ctx, frame, zone, unit)
        if (
            traversed
            and not on_wall(state, zone, *previous)
            and between(
                state, zone, previous[0], unit.location, previous[1], unit.altitude
            )
        ):
            cast = continuing_effect(frame, zone.effect)
            for layer in range(zone.damage_dice, 8):
                if unit.hp and not unit.banished:
                    ray(ctx, cast, unit, layer, zone.effect.dc)


def start(ctx, frame, unit):
    exposed_to_daylight(ctx, frame)
    for zone in list(ctx.state.zones):
        if zone.effect.definition_id == WALL:
            exposes(ctx, frame, zone, unit)


ACTIONS = (
    Spell(
        SPELL, 9, layout, build, traits=SpellTraits(duration=600, save=True)
    ).action(),
)
