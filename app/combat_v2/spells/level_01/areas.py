"""Level 1 spell areas."""

from __future__ import annotations

from ..level_05.control import save_damage
from functools import partial
from math import hypot

from .effects import NO_REACTIONS
from ...actions import actor_for, check_turn, nearby, skill_check
from ...area_spells import Area, Burst, area_creatures, make_area, validate_sculpt
from ...casting import Spell, spell_damage
from ...effects import (
    BLINDED,
    buff,
    clear_matching,
    drop_concentration,
    effect_expiry,
    has,
    has_concentration_effect,
    save,
)
from ...geometry import at_distance, separated, world_position
from ...metamagic import SpellTraits, continuing_effect, range_for
from ...registry import Action, Buff
from ...rogue_paths import theft
from ...state import CastFrame, Effect, Zone
from ...warlock import spell_origin, spell_range

HADAR = "spell.arms-of-hadar"
ENTANGLE = "spell.entangle"
VINES = ENTANGLE + ".terrain"
ENTANGLED = ENTANGLE + ".restrained"
ESCAPE = ENTANGLE + ".escape"
THUNDERWAVE = "spell.thunderwave"
SLEEP = "spell.sleep"
DROWSY = SLEEP + ".incapacitated"
ASLEEP = SLEEP + ".unconscious"
WAKE = SLEEP + ".wake"
FOG = "spell.fog-cloud"
FOGGED = FOG + ".zone"
WATER = "spell.create-or-destroy-water"


def area_for(ctx, frame, spell):
    caster = actor_for(ctx, frame)
    origin = spell_origin(ctx, frame, caster)
    if spell == HADAR:
        if frame.targets or frame.point:
            raise ValueError("哈达之臂以施法者为中心")
        return Area(
            "sphere",
            10,
            origin.location,
            world_position(ctx.state, origin.location, origin.altitude),
        )
    if spell == THUNDERWAVE:
        aim = make_area(ctx, frame, "cone", 15)
        dx, dy, _ = aim.direction
        length = hypot(dx, dy)
        if not length:
            raise ValueError("请选择水平施放方向")
        return Area(
            "facing_cube", 15, aim.origin, aim.position, (dx / length, dy / length, 0)
        )
    if spell == SLEEP:
        return make_area(ctx, frame.model_copy(update={"targets": []}), "sphere", 5, 60)
    return make_area(
        ctx,
        frame,
        "cube" if spell == ENTANGLE else "sphere",
        20 if spell == ENTANGLE else 20 * frame.slot,
        90 if spell == ENTANGLE else 120,
    )


def validate_area(ctx, frame, *, spell):
    area = area_for(ctx, frame, spell)
    creatures = area_creatures(ctx.state, area)
    if frame.protected:
        validate_sculpt(ctx, frame, creatures)
    if spell == SLEEP and (
        not frame.targets
        or len(set(frame.targets)) != len(frame.targets)
        or not set(frame.targets) <= {u.id for u in creatures}
    ):
        raise ValueError("请选择睡眠术区域内的不同生物")
    from ...metamagic import validate_save_targets

    validate_save_targets(
        frame, frame.targets if spell == SLEEP else (u.id for u in creatures)
    )
    return area


def damage_burst(ctx, frame, *, spell):
    from ...weapon_mastery import push_target

    area = area_for(ctx, frame, spell)
    caster = actor_for(ctx, frame)
    origin = spell_origin(ctx, frame, caster)
    victims = [unit for unit in area_creatures(ctx.state, area) if unit.id != origin.id]
    theft(ctx, frame, victims)
    amount = spell_damage(
        ctx, frame, [6 if spell == HADAR else 8] * (frame.slot + 1), "damage"
    )
    for target in victims:
        if target.id in frame.rogue_spell_protected or target.id in frame.protected:
            continue
        passed = save(
            ctx,
            frame,
            target,
            "str" if spell == HADAR else "con",
            caster.spell_dc,
            spell=True,
        )
        if spell == HADAR and not passed:
            buff(ctx, frame, target, NO_REACTIONS)
            target.reactions = 0
            target.buff[-1].expires_on_owner_turn_start = True
        ctx.damage(
            frame,
            target,
            save_damage(ctx, target, passed, amount),
            damage_type="necrotic" if spell == HADAR else "thunder",
            spell=True,
        )
        if spell == THUNDERWAVE and not passed and target.hp:
            push_target(ctx, frame, origin, target, 10)
    if spell == THUNDERWAVE:
        for obj in list(ctx.state.objects.values()):
            if (
                obj.anchored
                or obj.kind == "door"
                or obj.carried_by
                or obj.hp == 0
                or obj.condition == "destroyed"
            ):
                continue
            if all(
                area.reaches(ctx.state, tile, object_id=obj.id)
                for tile in obj.footprint
            ):
                shove_object(ctx, frame, origin, obj)
        ctx.emit("thunder", frame, radius=300)


def shove_object(ctx, frame, origin, obj):
    from ...fighter_psi import object_points
    from ...weapon_mastery import push_path

    position, footprint = None, None
    for point in push_path(origin.location, obj.location, 10):
        try:
            footprint = object_points(ctx, obj, point)
        except ValueError:
            break
        position = point
    if position is not None:
        obj.location = position
        if obj.cells:
            obj.cells = footprint
        ctx.emit("object_moved", frame, target=obj.id, point=position.model_dump())


def install_zone(ctx, frame, key, area, seconds):
    ground = [
        cell.location
        for cell in ctx.state.cells
        if area.reaches(ctx.state, cell.location)
    ]
    zone = Zone(
        center=frame.point,
        cells=ground,
        radius=area.size if key == FOGGED else None,
        effect=Effect(
            instance_id=frame.id,
            definition_id=key,
            source_id=frame.actor_id,
            concentration_id=frame.id,
            spell_id=frame.spell_id,
            spell_rank=frame.slot,
            expires_round=effect_expiry(ctx.state, seconds),
        ),
    )
    ctx.state.zones.append(zone)
    ctx.emit(
        "zone", frame, definition_id=key, cells=[cell.model_dump() for cell in ground]
    )


def entangle(ctx, frame):
    from ...paladin import immune

    area = area_for(ctx, frame, ENTANGLE)
    caster = actor_for(ctx, frame)
    victims = [
        u for u in area_creatures(ctx.state, area) if u is not caster and not u.altitude
    ]
    theft(ctx, frame, victims)
    install_zone(ctx, frame, VINES, area, 60)
    for unit in victims:
        if (
            unit.id not in frame.rogue_spell_protected
            and not immune(ctx.state, unit, "restrained")
            and not save(ctx, frame, unit, "str", caster.spell_dc, spell=True)
        ):
            buff(
                ctx,
                frame,
                unit,
                ENTANGLED,
                seconds=60,
                dc=caster.spell_dc,
                concentration=True,
            )


def check_escape(ctx, actor, frame):
    check_turn(ctx, actor)
    if not actor.actions or not has(actor, ENTANGLED):
        raise ValueError("需要一个动作且正被纠缠术束缚")


def escape(ctx, frame):
    unit = actor_for(ctx, frame)
    effect = next(e for e in unit.buff if e.definition_id == ENTANGLED)
    ctx.spend(frame, unit, action="actions")
    if skill_check(ctx, frame, unit, "athletics", effect.dc) >= effect.dc:
        clear_matching(
            ctx, frame, unit, lambda row: row.instance_id == effect.instance_id
        )
    ctx.finish()


def no_sleep(unit):
    return unit.sleep_immune or "exhaustion" in unit.condition_immunities


def sleep(ctx, frame):
    caster = actor_for(ctx, frame)
    victims = [ctx.state.creatures[key] for key in frame.targets]
    for unit in victims:
        if caster.concentration != frame.id:
            break
        if (
            unit.id in frame.rogue_spell_protected
            or no_sleep(unit)
            or "incapacitated" in unit.condition_immunities
        ):
            continue
        if not save(ctx, frame, unit, "wis", caster.spell_dc, spell=True):
            buff(
                ctx,
                frame,
                unit,
                DROWSY,
                seconds=60,
                dc=caster.spell_dc,
                concentration=True,
            )
            effect = next(
                e
                for e in unit.buff
                if e.definition_id == DROWSY and e.source_id == caster.id
            )
            effect.started_round = ctx.state.round + int(
                ctx.state.order.index(unit.id) <= ctx.state.turn_index
            )
            if unit.concentration:
                drop_concentration(ctx, frame, unit)


def sleep_end_turn(ctx, frame, unit):
    for effect in list(unit.buff):
        if (
            effect.definition_id != DROWSY
            or not unit.hp
            or ctx.state.round < effect.started_round
        ):
            continue
        check = continuing_effect(frame, effect)
        if (
            no_sleep(unit)
            or save(ctx, check, unit, "wis", effect.dc, spell=True)
            or "unconscious" in unit.condition_immunities
        ):
            clear_matching(
                ctx, frame, unit, lambda row: row.instance_id == effect.instance_id
            )
        else:
            effect.definition_id = ASLEEP
            unit.prone = True
            ctx.emit("sleep_unconscious", frame, target=unit.id)


def end_sleep(ctx, frame, unit):
    clear_matching(ctx, frame, unit, lambda e: e.definition_id in {DROWSY, ASLEEP})


def wakeable(ctx, actor, frame):
    return [
        unit
        for unit in ctx.state.creatures.values()
        if unit is not actor
        and unit.hp
        and nearby(ctx, actor, unit)
        and not separated(ctx.state, actor.location, unit.location)
        and any(e.definition_id in {DROWSY, ASLEEP} for e in unit.buff)
        and (not frame or frame.targets == [unit.id])
    ]


def check_wake(ctx, actor, frame):
    check_turn(ctx, actor)
    if not actor.actions or not wakeable(ctx, actor, frame):
        raise ValueError("需要一个动作并选择 5 尺内的睡眠术目标")


def wake(ctx, frame):
    actor = actor_for(ctx, frame)
    ctx.spend(frame, actor, action="actions")
    end_sleep(ctx, frame, wakeable(ctx, actor, frame)[0])
    ctx.finish()


def fog(ctx, frame):
    install_zone(ctx, frame, FOGGED, area_for(ctx, frame, FOG), 3600)


def fog_obscures(state, observer, point, altitude):
    from app.battlefield import segment_distance
    from ...cloud_zones import HEAVY_CLOUDS

    clouds = [
        z
        for z in state.zones
        if z.effect.definition_id in HEAVY_CLOUDS | {FOGGED} and z.center and z.radius
    ]
    if not clouds:
        return False
    start, end = world_position(
        state, observer.location, observer.altitude
    ), world_position(state, point, altitude)
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = dx * dx + dy * dy
    for zone in clouds:
        center_x, center_y, center_z = world_position(state, zone.center)
        for cell in zone.cells:
            x, y, _ = world_position(state, cell)
            fraction = (
                max(0, min(1, ((x - start[0]) * dx + (y - start[1]) * dy) / length))
                if length
                else 1
            )
            z = start[2] + (end[2] - start[2]) * fraction
            if (x - center_x) ** 2 + (y - center_y) ** 2 + (
                z - center_z
            ) ** 2 > zone.radius**2 + 1e-6:
                continue
            if (
                segment_distance(
                    {"x": x, "y": y},
                    {"x": start[0], "y": start[1]},
                    {"x": end[0], "y": end[1]},
                )
                < 2.5
            ):
                return True
    return False


def water_target(ctx, frame):
    from ...geometry import object_position

    if frame.option in {"rain", "clear-fog"}:
        return make_area(ctx, frame, "cube", 30 + 5 * (frame.slot - 1), 30)
    obj = ctx.state.objects.get(frame.targets[0]) if len(frame.targets) == 1 else None
    caster = actor_for(ctx, frame)
    origin = spell_origin(ctx, frame, caster)
    if (
        frame.option not in {"create", "destroy"}
        or frame.point
        or not obj
        or obj.kind != "container"
        or obj.condition != "open"
    ):
        raise ValueError("请选择雨水、清除雾气或一个打开的容器")
    loc, altitude = object_position(ctx.state, obj)
    if at_distance(
        ctx.state, origin.location, loc, origin.altitude, altitude
    ) > range_for(frame, spell_range(caster, WATER, 30)) or separated(
        ctx.state, origin.location, loc, exclude_object=obj.id
    ):
        raise ValueError("容器超出施法距离或受到完全掩护")
    return obj


def water(ctx, frame):
    from ...geometry import object_position

    target = water_target(ctx, frame)
    if frame.option == "rain":
        for obj in ctx.state.objects.values():
            point, altitude = object_position(ctx.state, obj)
            if (
                obj.burning
                and not obj.covered
                and target.reaches(ctx.state, point, altitude, object_id=obj.id)
            ):
                obj.burning = False
                ctx.emit("fire_extinguished", frame, target=obj.id)
    elif frame.option == "clear-fog":
        for zone in list(ctx.state.zones):
            if zone.effect.definition_id != FOGGED:
                continue
            zone.cells[:] = [
                cell for cell in zone.cells if not target.reaches(ctx.state, cell)
            ]
            if not zone.cells:
                ctx.state.zones.remove(zone)
                caster = ctx.state.creatures[zone.effect.source_id]
                if (
                    caster.concentration == zone.effect.concentration_id
                    and not has_concentration_effect(ctx.state, caster.concentration)
                ):
                    drop_concentration(ctx, frame, caster)
        ctx.emit("fog_cleared", frame, point=frame.point.model_dump())
    else:
        change = 10 * frame.slot
        if frame.option == "create":
            limit = target.water_capacity_gallons
            maximum = target.water_gallons + change
            target.water_gallons = min(maximum, limit) if limit is not None else maximum
        else:
            target.water_gallons = max(0, target.water_gallons - change)
        ctx.emit(
            "container_water", frame, target=target.id, gallons=target.water_gallons
        )


ACTIONS = (
    Burst(
        "spell.burning-hands",
        1,
        "cone",
        15,
        "dex",
        3,
        6,
        "fire",
        sculptable=True,
        ignites_objects=True,
    ).action(),
    Burst("spell.color-spray", 1, "cone", 15, "con").action(),
    Spell(
        HADAR,
        1,
        partial(validate_area, spell=HADAR),
        partial(damage_burst, spell=HADAR),
        preview_area=partial(area_for, spell=HADAR),
        area_origin_self=True,
        traits=SpellTraits(
            range_kind="self", save=True, damage=frozenset({"necrotic"})
        ),
    ).action(),
    Spell(
        ENTANGLE,
        1,
        partial(validate_area, spell=ENTANGLE),
        entangle,
        preview_area=partial(area_for, spell=ENTANGLE),
        concentration=True,
        traits=SpellTraits(save=True, duration=60),
    ).action(),
    Spell(
        THUNDERWAVE,
        1,
        partial(validate_area, spell=THUNDERWAVE),
        partial(damage_burst, spell=THUNDERWAVE),
        preview_area=partial(area_for, spell=THUNDERWAVE),
        sculptable=True,
        traits=SpellTraits(range_kind="self", save=True, damage=frozenset({"thunder"})),
    ).action(),
    Spell(
        SLEEP,
        1,
        partial(validate_area, spell=SLEEP),
        sleep,
        preview_area=partial(area_for, spell=SLEEP),
        concentration=True,
        traits=SpellTraits(save=True, duration=60),
    ).action(),
    Spell(
        FOG,
        1,
        partial(validate_area, spell=FOG),
        fog,
        preview_area=partial(area_for, spell=FOG),
        concentration=True,
        traits=SpellTraits(duration=3600),
    ).action(),
    Spell(WATER, 1, water_target, water).action(),
    Action(ESCAPE, "spell:entangle", check_escape, escape, CastFrame),
    Action(WAKE, "spell:sleep", check_wake, wake, CastFrame),
)

BUFFS = (
    Buff(BLINDED, "spell:color-spray"),
    *(
        Buff(key, source)
        for key, source in (
            (VINES, "spell:entangle"),
            (ENTANGLED, "spell:entangle"),
            (DROWSY, "spell:sleep"),
            (ASLEEP, "spell:sleep"),
            (FOGGED, "spell:fog-cloud"),
        )
    ),
)
