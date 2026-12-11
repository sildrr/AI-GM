"""Sixth-rank walls, their terrain, and destructible ice sections."""

from collections import defaultdict
from math import hypot

from ...area_spells import validate_sculpt
from ...casting import Spell, point_target, spell_damage
from ...effects import trigger_zones, save
from ...geometry import at_distance, open_cell, world_position
from ...metamagic import SpellTraits, continuing_effect
from ...registry import Action
from ...rogue_paths import spell_blocked, theft
from ...state import BattleObject, CastFrame, Effect, Zone
from ..level_05.control import save_damage
from ..level_05.hand import check_object_attack, strike_object

BLADE = "spell.blade-barrier"
THORNS = "spell.wall-of-thorns"
ICE = "spell.wall-of-ice"
FRIGID = ICE + ".frigid"
ATTACK_ICE = ICE + ".attack-section"
WALL_TYPES = {
    BLADE: (90, 100, 30, 20),
    THORNS: (120, 60, 10, 10),
    ICE: (120, 100, 10, 10),
}


def projected(state, zone, point, altitude=0):
    ox, oy, floor = world_position(state, zone.center)
    x, y, z = world_position(state, point, altitude)
    dx, dy = x - ox, y - oy
    if zone.radius:
        return hypot(dx, dy) - zone.radius, 0, z - floor, True
    ex, ey, _ = world_position(state, zone.endpoint)
    length = hypot(ex - ox, ey - oy)
    ux, uy = (ex - ox) / length, (ey - oy) / length
    along = ux * dx + uy * dy
    return ux * dy - uy * dx, along, z - floor, -1e-6 <= along <= length + 1e-6


def on_wall(state, zone, point, altitude=0):
    offset, _, height, within = projected(state, zone, point, altitude)
    return within and abs(offset) <= 2.5 + 1e-6 and 0 <= height < zone.altitude


def create_wall(ctx, frame, spell):
    feet, length, radius, height = WALL_TYPES[spell]
    point_target(ctx, frame, feet, requires_sight=False)
    if frame.targets:
        raise ValueError("墙体按地格设置")
    state = ctx.state
    shape, _, side = (
        frame.option or ("line" if frame.companion_point else "ring")
    ).partition(":")
    if shape not in (
        {"line", "ring", "dome", "globe"} if spell == ICE else {"line", "ring"}
    ):
        raise ValueError("请选择受支持的墙体形状")
    if (
        side not in {"", "left", "right", "inside", "outside"}
        or (side and spell != ICE)
        or (side and ((shape == "line") != (side in {"left", "right"})))
    ):
        raise ValueError("请选择与墙形匹配的推离侧")
    if shape == "line":
        if not frame.companion_point:
            raise ValueError("直线墙需要选择终点")
        point_target(
            ctx,
            frame.model_copy(update={"point": frame.companion_point}),
            feet,
            requires_sight=False,
        )
        a, b = (world_position(state, p) for p in (frame.point, frame.companion_point))
        if b[2] != a[2] or not 0 < hypot(b[0] - a[0], b[1] - a[1]) <= length + 1e-6:
            raise ValueError("墙体端点须等高且长度合法")
    elif frame.companion_point:
        raise ValueError("环形墙只需要中心位置")
    if shape != "line" and frame.dice_count is not None:
        if not 5 <= frame.dice_count <= radius or frame.dice_count % 5:
            raise ValueError("环形墙半径须为有效的 5 尺倍数")
        radius = frame.dice_count
    zone = Zone(
        center=frame.point,
        endpoint=frame.companion_point,
        radius=radius if shape != "line" else None,
        altitude=20 if spell == THORNS and shape != "line" else height,
        cells=[],
        effect=Effect(
            instance_id=frame.id,
            definition_id=spell + ".wall",
            spell_id=spell,
            spell_rank=frame.slot,
            source_id=frame.actor_id,
            concentration_id=frame.id,
            option=side or ("left" if shape == "line" else "outside"),
            dc=state.creatures[frame.actor_id].spell_dc,
            metamagic=frame.metamagic,
            spell_source_point=frame.spell_source_point,
            spell_source_altitude=frame.spell_source_altitude,
        ),
        protected=list(frame.protected),
    )
    zone.cells = [
        cell.location for cell in state.cells if on_wall(state, zone, cell.location)
    ]
    if not zone.cells:
        raise ValueError("墙体需要覆盖至少一个地格")
    if frame.protected:
        validate_sculpt(ctx, frame, victims(state, zone))
    return zone


def victims(state, zone):
    return [
        u
        for u in state.creatures.values()
        if u.hp and not u.banished and on_wall(state, zone, u.location, u.altitude)
    ]


def wound(ctx, frame, zone, unit, *, appearance=False):
    if not unit.hp or unit.banished or unit.id in zone.protected:
        return
    spell = zone.effect.spell_id
    key = f"wall:{zone.effect.instance_id}:{unit.id}"
    if key in ctx.state.used_this_turn:
        return
    ctx.state.used_this_turn.append(key)
    cast = continuing_effect(frame, zone.effect)
    theft(ctx, cast, (unit,))
    if spell_blocked(ctx, cast, unit):
        return
    rank = cast.slot
    if spell == BLADE:
        ability, size, count, kind = "dex", 10, 6, "force"
    elif spell == THORNS:
        ability, size, count, kind = (
            "dex",
            8,
            rank + 1,
            "piercing" if appearance else "slashing",
        )
    else:
        ability, size, count, kind = (
            ("dex", 6, 10 + 2 * (rank - 6), "cold")
            if appearance
            else ("con", 6, rank - 1, "cold")
        )
    passed = save(ctx, cast, unit, ability, zone.effect.dc, spell=True)
    amount = spell_damage(ctx, cast, [size] * count, f"{spell}:damage")
    ctx.damage(
        cast,
        unit,
        save_damage(ctx, unit, passed, amount, dex=ability == "dex", frame=cast),
        damage_type=kind,
        spell=True,
    )


def push_off(ctx, frame, zone, unit):
    state = ctx.state
    side = zone.effect.option
    destination = []
    for cell in state.cells:
        point = cell.location
        distance = at_distance(state, unit.location, point)
        if (
            not 0 < distance <= 15
            or on_wall(state, zone, point, unit.altitude)
            or not open_cell(state, point, unit, unit.altitude)
        ):
            continue
        offset = projected(state, zone, point, unit.altitude)[0]
        on_chosen_side = (offset >= 0) == (side in {"left", "outside"})
        destination.append((not on_chosen_side, distance, cell))
    if destination:
        old = unit.location, unit.altitude
        _, _, cell = min(destination, key=lambda item: item[:2])
        unit.location = cell.location
        ctx.emit(
            "forced_move", frame, target=unit.id, location=cell.location.model_dump()
        )
        trigger_zones(ctx, frame, unit, previous=old, traversed=True)


def install_ice(state, frame, zone):
    sections = defaultdict(list)
    for point in zone.cells:
        if zone.radius:
            from math import atan2, pi

            ax, ay, _ = world_position(state, zone.center)
            x, y, _ = world_position(state, point)
            index = int((atan2(y - ay, x - ax) + pi) * zone.radius / 10)
        else:
            along = projected(state, zone, point)[1]
            index = min(9, max(0, int(along / 10)))
        sections[index].append(point)
    for index, cells in sections.items():
        key = f"{frame.id}:ice:{index}"
        state.objects[key] = BattleObject(
            id=key,
            name="冰墙区段",
            location=cells[0],
            cells=cells,
            hp=30,
            max_hp=30,
            ac=12,
            blocks_movement=True,
            blocks_sight=True,
            magical=True,
            anchored=True,
            height=10,
            payload=zone.effect.model_copy(update={"option": ICE}),
            damage_immunities=["cold", "poison", "psychic"],
            damage_vulnerabilities=["fire"],
        )


def place(ctx, frame, spell):
    state = ctx.state
    zone = create_wall(ctx, frame, spell)
    initial = victims(state, zone)
    state.zones.append(zone)
    if spell == ICE:
        install_ice(state, frame, zone)
    ctx.emit(
        "zone",
        frame,
        definition_id=zone.effect.definition_id,
        cells=[p.model_dump() for p in zone.cells],
    )
    for unit in initial:
        if zone not in state.zones:
            break
        if spell == ICE and not spell_blocked(ctx, frame, unit):
            push_off(ctx, frame, zone, unit)
        wound(ctx, frame, zone, unit, appearance=True)


def breached(ctx, frame, obj):
    effect = obj.payload
    if not effect or effect.option != ICE:
        return
    obj.payload = None
    ctx.state.zones.append(
        Zone(
            effect=effect.model_copy(
                update={"instance_id": obj.id, "definition_id": FRIGID}
            ),
            center=obj.location,
            cells=list(obj.footprint),
            altitude=obj.height,
        )
    )
    ctx.emit(
        "zone",
        frame,
        definition_id=FRIGID,
        cells=[p.model_dump() for p in obj.footprint],
    )


def ice_objects(state, cast_id):
    return [
        obj
        for obj in state.objects.values()
        if obj.payload
        and obj.payload.option == ICE
        and obj.payload.concentration_id == cast_id
    ]


def trigger(ctx, frame, unit, previous=None, *, traversed=False):
    state = ctx.state
    for zone in list(state.zones):
        if zone not in state.zones:
            continue
        kind = zone.effect.definition_id
        if kind in {BLADE + ".wall", THORNS + ".wall"}:
            here = on_wall(state, zone, unit.location, unit.altitude)
            if previous is None:
                enters = here
            else:
                enters = not on_wall(state, zone, *previous) and (
                    here
                    or traversed
                    and crosses(
                        state,
                        zone,
                        world_position(state, *previous),
                        world_position(state, unit.location, unit.altitude),
                    )
                )
            if enters:
                wound(ctx, frame, zone, unit)
        elif kind == FRIGID and previous is not None and traversed:
            if unit.location in zone.cells and unit.altitude < zone.altitude:
                if previous[0] not in zone.cells or previous[1] >= zone.altitude:
                    wound(ctx, frame, zone, unit)


def terrain_multiplier(state, origin, destination, altitude, old_altitude):
    for zone in state.zones:
        if zone.effect.definition_id == THORNS + ".wall" and (
            on_wall(state, zone, origin, old_altitude)
            or on_wall(state, zone, destination, altitude)
        ):
            return 4
    return (
        2
        if any(
            z.effect.definition_id == BLADE + ".wall"
            and on_wall(state, z, destination, altitude)
            for z in state.zones
        )
        else 1
    )


def crosses(state, zone, start, end):
    from math import ceil, dist

    # Sample the segment in map coordinates without snapping it back to tiles.
    ox, oy, floor = world_position(state, zone.center)
    radius = zone.radius
    if not radius:
        ex, ey, _ = world_position(state, zone.endpoint)
        length = hypot(ex - ox, ey - oy)
        ux, uy = (ex - ox) / length, (ey - oy) / length
    steps = max(1, ceil(dist(start, end)))
    for index in range(steps + 1):
        x, y, z = (a + (b - a) * index / steps for a, b in zip(start, end))
        dx, dy = x - ox, y - oy
        if not 0 <= z - floor < zone.altitude:
            continue
        if radius and abs(hypot(dx, dy) - radius) <= 2.5:
            return True
        if (
            not radius
            and 0 <= ux * dx + uy * dy <= length
            and abs(ux * dy - uy * dx) <= 2.5
        ):
            return True
    return False


def crosses_type(state, kind, start, end):
    return any(
        z.effect.definition_id == kind + ".wall" and crosses(state, z, start, end)
        for z in state.zones
    )


def cover(state, unit, source):
    if source is None or source.id == unit.id:
        return 0
    return (
        5
        if crosses_type(
            state,
            BLADE,
            world_position(state, source.location, source.altitude),
            world_position(state, unit.location, unit.altitude),
        )
        else 0
    )


def ice_target(ctx, actor, frame):
    targets = (
        obj.id
        for obj in ctx.state.objects.values()
        if obj.payload and obj.payload.option == ICE and obj.hp
    )
    check_object_attack(ctx, actor, frame, object_ids=targets)


ACTIONS = (
    *(
        Spell(
            spell,
            6,
            lambda c, f, key=spell: create_wall(c, f, key),
            lambda c, f, key=spell: place(c, f, key),
            concentration=True,
            sculptable=spell != THORNS,
            traits=SpellTraits(save=True, damage=frozenset({kind}), duration=600),
        ).action()
        for spell, kind in ((BLADE, "force"), (THORNS, "piercing"), (ICE, "cold"))
    ),
    Action(ATTACK_ICE, "spell:wall-of-ice", ice_target, strike_object, CastFrame),
)
