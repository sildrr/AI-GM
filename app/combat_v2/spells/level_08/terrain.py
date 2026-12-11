"""Earthquake and Tsunami ground, movement and creature resolution."""

from math import hypot

from app.battlefield import axial, neighbors, offset

from ...actions import check_turn, skill_check
from ...casting import Spell, point_target, spell_damage
from ...effects import (
    buff,
    clear_matching,
    drop_concentration,
    effect_expiry,
    has,
    save,
)
from ...geometry import at_distance, cell_at, open_cell, separated, world_position
from ...metamagic import SpellTraits, continuing_effect, duration_for
from ...registry import Action, Buff
from ...rogue_paths import spell_blocked
from ...spell_casting_time import check_long_cast, complete_cast
from ...state import CastFrame, Effect, Position, Zone
from ..level_03.conjurations import zone_for
from ..level_05.control import save_damage

QUAKE = "spell.earthquake"
TREMOR = QUAKE + ".tremor"
FISSURE = QUAKE + ".fissure"
BURIED = QUAKE + ".buried"
TRAPPED = QUAKE + ".fallen"
ESCAPE = QUAKE + ".escape"
TSUNAMI = "spell.tsunami"
WAVE = TSUNAMI + ".wave"
SWIM = TSUNAMI + ".swim"


def quake_target(ctx, frame):
    if frame.targets or frame.option not in {None, "fissures", "structures", "both"}:
        raise ValueError("请选择震中及可选的裂隙、结构破坏效果")
    point_target(ctx, frame, 500)
    if len(frame.area_points) > 6 or any(
        not cell_at(ctx.state, p) or at_distance(ctx.state, frame.point, p) > 100
        for p in frame.area_points
    ):
        raise ValueError("最多指定六个震区内的裂隙起始格")


def on_ground(unit):
    return unit.hp and not unit.banished and not unit.altitude


def in_quake(state, zone, point):
    x, y, _ = world_position(state, point)
    a, b, _ = world_position(state, zone.center)
    return hypot(x - a, y - b) <= 100 + 1e-6


def quake(ctx, frame):
    zone = zone_for(ctx, frame, TREMOR, frame.point)
    zone.cells = [
        c.location for c in ctx.state.cells if in_quake(ctx.state, zone, c.location)
    ]
    zone.effect.expires_round = effect_expiry(ctx.state, duration_for(frame, 60))
    zone.effect.points = list(frame.area_points)
    quake_pulse(ctx, frame, zone)


def quake_pulse(ctx, frame, zone):
    state = ctx.state
    cast = continuing_effect(frame, zone.effect)
    for unit in list(state.creatures.values()):
        if zone not in state.zones:
            return
        if (
            on_ground(unit)
            and unit.location in zone.cells
            and not spell_blocked(ctx, cast, unit)
            and (not save(ctx, cast, unit, "dex", zone.effect.dc, spell=True))
        ):
            unit.prone = True
            drop_concentration(ctx, cast, unit)
            ctx.emit("prone", cast, target=unit.id)
    if zone.effect.option not in {"structures", "both"} or zone not in state.zones:
        return
    for obj in list(state.objects.values()):
        if (
            not obj.structure
            or not obj.hp
            or obj.carried_by
            or not any(p in zone.cells for p in obj.footprint)
        ):
            continue
        ctx.damage_object(cast, obj, 50, "bludgeoning")
        if obj.hp:
            continue
        for unit in list(state.creatures.values()):
            if (
                not unit.hp
                or unit.banished
                or spell_blocked(ctx, cast, unit)
                or not any(
                    at_distance(state, p, unit.location, 0, unit.altitude)
                    <= obj.height / 2
                    for p in obj.footprint
                )
            ):
                continue
            passed = save(ctx, cast, unit, "dex", zone.effect.dc, spell=True)
            damage = spell_damage(ctx, cast, [6] * 12, "collapse")
            ctx.damage(
                cast,
                unit,
                save_damage(ctx, unit, passed, damage, dex=True, frame=cast),
                damage_type="bludgeoning",
                spell=True,
            )
            if not passed and unit.hp:
                unit.prone = True
                buff(ctx, cast, unit, BURIED, dc=20)


def make_fissures(ctx, frame, zone):
    state = ctx.state
    if zone.effect.option not in {"fissures", "both"}:
        return
    rows = sorted({p.y for p in zone.cells}, key=lambda y: (abs(y - zone.center.y), y))
    preferred = list(dict.fromkeys(p.y for p in zone.effect.points))
    rows = preferred + [row for row in rows if row not in preferred]
    structures = {
        p.key()
        for obj in state.objects.values()
        if obj.structure and obj.hp
        for p in obj.footprint
    }
    count = ctx.roll(frame, 6, "earthquake_fissures")
    for row in rows[:count]:
        cells = [
            p for p in zone.cells if p.y in {row, row + 1} and p.key() not in structures
        ]
        if not cells:
            continue
        depth = 10 * ctx.roll(frame, 10, "earthquake_depth")
        fissure = Zone(
            cells=cells,
            center=cells[0],
            altitude=depth,
            effect=zone.effect.model_copy(
                update={
                    "instance_id": f"{zone.effect.instance_id}:fissure:{row}",
                    "concentration_id": None,
                    "definition_id": FISSURE,
                    "expires_round": None,
                }
            ),
        )
        state.zones.append(fissure)
        for unit in list(state.creatures.values()):
            if on_ground(unit) and unit.location in cells:
                fall(ctx, frame, fissure, unit)


def fall(ctx, frame, zone, unit):
    state = ctx.state
    if has(unit, TRAPPED) or has(unit, BURIED):
        return
    cast = continuing_effect(frame, zone.effect)
    if spell_blocked(ctx, cast, unit):
        return
    passed = save(ctx, cast, unit, "dex", zone.effect.dc, spell=True)
    if not passed:
        damage = sum(
            ctx.roll(cast, 6, "fissure_fall") for _ in range(zone.altitude // 10)
        )
        ctx.damage(cast, unit, damage, damage_type="bludgeoning")
        if unit.hp:
            unit.prone = True
            buff(ctx, cast, unit, TRAPPED, dc=zone.effect.dc)
        return
    candidates = [
        Position.model_validate(raw) for raw in neighbors(unit.location.model_dump())
    ]
    point = next(
        (p for p in candidates if p not in zone.cells and open_cell(state, p, unit)),
        None,
    )
    if point:
        unit.location = point
        ctx.emit("forced_move", cast, target=unit.id, location=point.model_dump())


def trigger(ctx, frame, unit, previous):
    from ...spells.level_08.protection import inside

    if previous is None or not on_ground(unit) or inside(ctx.state, unit.location):
        return
    for zone in ctx.state.zones:
        if (
            zone.effect.definition_id == FISSURE
            and unit.location in zone.cells
            and previous[0] not in zone.cells
        ):
            fall(ctx, frame, zone, unit)


def difficult(state, point, altitude):
    from .protection import inside

    return (
        not altitude
        and not inside(state, point, altitude)
        and any(
            zone.effect.definition_id == TREMOR and point in zone.cells
            for zone in state.zones
        )
    )


def check_escape(ctx, unit, frame):
    check_turn(ctx, unit)
    if (
        not unit.actions
        or not (has(unit, TRAPPED) or has(unit, BURIED))
        or frame
        and frame.targets
    ):
        raise ValueError("脱离裂隙或瓦砾需要一个动作")


def escape(ctx, frame):
    state = ctx.state
    unit = state.creatures[frame.actor_id]
    effect = next(e for e in unit.buff if e.definition_id in {TRAPPED, BURIED})
    ctx.spend(frame, unit, action="actions")
    if skill_check(ctx, frame, unit, "athletics", effect.dc) >= effect.dc:
        crossed = {
            p.key()
            for zone in state.zones
            if zone.effect.definition_id == FISSURE
            for p in zone.cells
        }
        if effect.definition_id == TRAPPED:
            candidates = [
                c.location
                for c in state.cells
                if c.location.key() not in crossed
                and open_cell(state, c.location, unit)
            ]
            if not candidates:
                ctx.finish()
                return
            edge = min(candidates, key=lambda p: at_distance(state, unit.location, p))
            unit.location = edge
            ctx.emit("forced_move", frame, target=unit.id, location=edge.model_dump())
        clear_matching(ctx, frame, unit, lambda e: e is effect)
    ctx.finish()


def wave_target(ctx, frame):
    from ...cloud_zones import direction_for

    if (
        frame.targets
        or frame.dice_count is not None
        and not 5 <= frame.dice_count <= 300
    ):
        raise ValueError("海啸长度须在 5 至 300 尺之间")
    point_target(ctx, frame, 5280, requires_sight=False)
    direction_for(ctx, frame)
    check_long_cast(ctx, frame, TSUNAMI)


def wave_cells(state, zone):
    ox, oy, _ = world_position(state, zone.center)
    dx, dy = zone.effect.direction
    length = hypot(dx, dy)
    result = []
    for cell in state.cells:
        x, y, _ = world_position(state, cell.location)
        x, y = x - ox, y - oy
        if (
            abs(dx * x + dy * y) <= 25 * length
            and abs(dx * y - dy * x) <= zone.radius * length
        ):
            result.append(cell.location)
    return result


def surge(ctx, frame):
    from ...cloud_zones import direction_for

    if not complete_cast(ctx, frame, TSUNAMI, 10):
        return
    caster = ctx.state.creatures[frame.actor_id]
    caster.concentration = frame.id
    zone = zone_for(ctx, frame, WAVE, frame.point)
    zone.radius = (frame.dice_count or 300) // 2
    zone.altitude = 300
    zone.damage_dice = 5
    zone.effect.expires_round = ctx.state.round + 6
    zone.effect.direction = direction_for(ctx, frame)
    zone.cells = wave_cells(ctx.state, zone)
    for unit in list(ctx.state.creatures.values()):
        if in_wave(ctx.state, zone, unit):
            wave_damage(ctx, frame, zone, unit, initial=True)


def water_at(state, zone, point, altitude):
    from .protection import inside

    return (
        point in zone.cells
        and 0
        <= world_position(state, point, altitude)[2]
        - world_position(state, zone.center)[2]
        < zone.altitude
        and not inside(state, point, altitude)
    )


def water_terrain(state, point, altitude):
    return any(
        zone.effect.definition_id == WAVE and water_at(state, zone, point, altitude)
        for zone in state.zones
    )


def in_wave(state, zone, unit):
    return (
        unit.hp
        and not unit.banished
        and water_at(state, zone, unit.location, unit.altitude)
    )


def wave_damage(ctx, frame, zone, unit, *, initial=False):
    if zone not in ctx.state.zones or not unit.hp or unit.banished:
        return
    if not initial and unit.size > 4:
        return
    cast = continuing_effect(frame, zone.effect)
    if spell_blocked(ctx, cast, unit):
        return
    passed = save(ctx, cast, unit, "str", zone.effect.dc, spell=True)
    if initial or not passed:
        amount = spell_damage(
            ctx, cast, [10] * (6 if initial else zone.damage_dice), "tsunami"
        )
        ctx.damage(
            cast,
            unit,
            save_damage(ctx, unit, passed, amount) if initial else amount,
            damage_type="bludgeoning",
            spell=True,
        )


def drift(ctx, frame, zone):
    from ...cloud_zones import projection, vector

    state = ctx.state
    caster = state.creatures[zone.effect.source_id]
    direction = vector(caster.location, zone.center)
    if hypot(*direction) < 1e-6:
        direction = zone.effect.direction
    zone.effect.direction = list(direction)
    carried = {
        u.id
        for u in state.creatures.values()
        if u.size <= 4 and in_wave(state, zone, u)
    }
    exposed = set(carried)
    for _ in range(10):
        if zone not in state.zones:
            return
        old = zone.center
        step = max(
            (Position.model_validate(p) for p in neighbors(old.model_dump())),
            key=lambda p: projection(vector(old, p), direction),
        )
        if not cell_at(state, step):
            break
        first, second = axial(old.model_dump()), axial(step.model_dump())
        zone.center = step
        zone.cells = wave_cells(state, zone)
        for unit in list(state.creatures.values()):
            if unit.id in carried and unit.hp:
                q, r = axial(unit.location.model_dump())
                dest = Position.model_validate(
                    offset(q + second[0] - first[0], r + second[1] - first[1])
                )
                if open_cell(state, dest, unit, unit.altitude) and not separated(
                    state, unit.location, dest, movement=True
                ):
                    from ...effects import trigger_zones

                    old_location = unit.location
                    unit.location = dest
                    ctx.emit(
                        "forced_move", frame, target=unit.id, location=dest.model_dump()
                    )
                    trigger_zones(
                        ctx,
                        frame,
                        unit,
                        previous=(old_location, unit.altitude),
                        traversed=True,
                    )
            if in_wave(state, zone, unit):
                exposed.add(unit.id)
    ctx.emit("zone_move", frame, definition_id=WAVE, point=zone.center.model_dump())
    for key in sorted(exposed):
        wave_damage(ctx, frame, zone, state.creatures[key])


def wave_for(state, unit):
    return next(
        (
            zone
            for zone in state.zones
            if zone.effect.definition_id == WAVE and in_wave(state, zone, unit)
        ),
        None,
    )


def requires_swim(ctx, unit):
    if (
        wave_for(ctx.state, unit)
        and f"{SWIM}:{unit.id}" not in ctx.state.used_this_turn
    ):
        raise ValueError("在海啸中移动前须成功进行运动检定")


def check_swim(ctx, unit, frame):
    check_turn(ctx, unit)
    if (
        not wave_for(ctx.state, unit)
        or not unit.movement
        or any(
            key in ctx.state.used_this_turn
            for key in (f"{SWIM}:{unit.id}", f"{SWIM}:failed:{unit.id}")
        )
        or frame
        and frame.targets
    ):
        raise ValueError("只有在海啸中且尚未尝试时可检定游泳")


def swim(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    dc = wave_for(ctx.state, unit).effect.dc
    key = (
        f"{SWIM}:{unit.id}"
        if skill_check(ctx, frame, unit, "athletics", dc) >= dc
        else f"{SWIM}:failed:{unit.id}"
    )
    ctx.state.used_this_turn.append(key)
    ctx.finish()


def start(ctx, frame, caster):
    for zone in list(ctx.state.zones):
        if zone.effect.source_id == caster.id and zone.effect.definition_id == WAVE:
            drift(ctx, frame, zone)


def end(ctx, frame, caster):
    for zone in list(ctx.state.zones):
        if zone.effect.source_id != caster.id or zone not in ctx.state.zones:
            continue
        if zone.effect.definition_id == TREMOR:
            if not zone.effect.travel_spent:
                zone.effect.travel_spent = True
                make_fissures(ctx, frame, zone)
            quake_pulse(ctx, frame, zone)
        elif zone.effect.definition_id == WAVE:
            zone.altitude -= 50
            if zone.effect.travel_spent:
                zone.damage_dice -= 1
            zone.effect.travel_spent = True
            if zone.altitude <= 0:
                drop_concentration(ctx, frame, caster)


ACTIONS = (
    Spell(
        QUAKE,
        8,
        quake_target,
        quake,
        concentration=True,
        traits=SpellTraits(save=True, duration=60),
    ).action(),
    Spell(
        TSUNAMI,
        8,
        wave_target,
        surge,
        long_cast=True,
        traits=SpellTraits(save=True, duration=36),
    ).action(),
    Action(ESCAPE, "spell:earthquake", check_escape, escape, CastFrame),
    Action(SWIM, "spell:tsunami", check_swim, swim, CastFrame),
)
BUFFS = (Buff(BURIED, "spell:earthquake"), Buff(TRAPPED, "spell:earthquake"))
