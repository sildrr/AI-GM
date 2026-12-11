"""Shared board queries for preview and resolution."""

from math import dist

from app.battlefield import center

from .state import BattleObject, BattleState, Creature, Position


def cell_at(state: BattleState, position: Position):
    if state.terrain:
        width = state.terrain["width"]
        index = position.y * width + position.x
        if 0 <= position.x < width and 0 <= index < len(state.cells):
            cell = state.cells[index]
            if cell.location == position:
                return cell
    return next((cell for cell in state.cells if cell.location == position), None)


def distance(state: BattleState, origin: Position, destination: Position):
    start, end = cell_at(state, origin), cell_at(state, destination)
    if start is None or end is None:
        raise ValueError("Position outside map")
    a, b = center(origin.model_dump()), center(destination.model_dump())
    return round(dist((a["x"], a["y"], start.height), (b["x"], b["y"], end.height)), 6)


def occupants(state: BattleState, position: Position):
    return tuple(
        entity
        for entity in [*state.creatures.values(), *state.objects.values()]
        if not getattr(entity, "banished", False)
        and position
        in (entity.footprint if isinstance(entity, BattleObject) else [entity.location])
    )


def at_distance(state, first, second, first_altitude=0, second_altitude=0):
    start, end = cell_at(state, first), cell_at(state, second)
    a, b = center(first.model_dump()), center(second.model_dump())
    return round(
        dist(
            (a["x"], a["y"], start.height + first_altitude),
            (b["x"], b["y"], end.height + second_altitude),
        ),
        6,
    )


def map_wall(state, obj):
    if not obj.map_obstacle_id or not state.terrain:
        return None
    return next((wall for wall in state.terrain["obstacles"] if wall["id"] == obj.map_obstacle_id), None)


def separated(state, first, second, *, exclude_object=None, movement=False, first_altitude=0, second_altitude=0):
    from app.battlefield import ground_blocks_sight, obstacle_blocks, segment_distance

    start, end = first.model_dump(), second.model_dump()
    a, b = center(start), center(end)
    if state.terrain:
        eye = 0 if movement else 2.5
        za = cell_at(state, first).height + first_altitude + eye
        zb = cell_at(state, second).height + second_altitude + eye
        if not movement and ground_blocks_sight(state.terrain, start, end, za, zb, include_endpoints=True):
            return True
    if state.terrain and state.terrain["obstacles"]:
        walls = [
            {**wall, "is_open": state.objects[f"map:{wall['id']}"].condition in {"open", "destroyed"}}
            if f"map:{wall['id']}" in state.objects else wall
            for wall in state.terrain["obstacles"] if f"map:{wall['id']}" != exclude_object
        ]
        view = {"obstacles": walls}
        if obstacle_blocks(view, a, b, za, zb, "movement" if movement else "vision"):
            return True
    for obj in state.objects.values():
        if (
            obj.id == exclude_object
            or obj.map_obstacle_id
            or not (obj.blocks_movement if movement else obj.blocks_sight)
            or obj.condition in {"open", "destroyed"}
            or obj.hp == 0
        ):
            continue
        for cell in obj.footprint:
            point = center(cell.model_dump())
            if cell != first and segment_distance(point, a, b) < 2.5:
                return True
    return False


def magical_darkness(state, position, altitude, *, ignore_monk=None):
    from .spells.level_03.fey import FEY_DARKNESS

    from .spells.level_02.areas import MAGICAL_DARKNESS

    for zone in state.zones:
        if zone.effect.definition_id != MAGICAL_DARKNESS:
            continue
        if (
            ignore_monk
            and zone.effect.source_id == ignore_monk
            and zone.effect.skill == "monk.shadow.darkness"
        ):
            continue
        object_id = zone.effect.option
        obj = state.objects.get(object_id) if object_id else None
        if object_id and (
            obj is None or obj.covered or obj.hp == 0 or obj.condition == "destroyed"
        ):
            continue
        origin = obj.location if obj else zone.center
        if at_distance(state, origin, position, 0, altitude) <= 15 and not separated(
            state, origin, position, exclude_object=obj.id if obj else None
        ):
            return True
    elevation = cell_at(state, position).height + altitude
    return any(
        zone.effect.definition_id == FEY_DARKNESS
        and position in zone.cells
        and cell_at(state, zone.center).height
        <= elevation
        < cell_at(state, zone.center).height + 10
        for zone in state.zones
    )


def object_position(state, obj):
    holder = state.creatures.get(obj.carried_by)
    return (holder.location, holder.altitude) if holder else (obj.location, 0)


def brightness(state, position, altitude=0):
    from .druid_traits import constellation
    from .spells.level_03.hazards import in_dark

    if in_dark(state, position, altitude) or magical_darkness(state, position, altitude):
        return "dark"
    base = {"dark": 0, "dim": 1, "bright": 2}[cell_at(state, position).brightness]
    if base == 2:
        return "bright"
    for source in (state.terrain or {}).get("light_sources", []):
        origin = Position.model_validate(source["position"])
        feet = at_distance(state, origin, position, 0, altitude)
        if feet > source["dim_ft"] or separated(state, origin, position, second_altitude=altitude):
            continue
        if source["bright_ft"] and feet <= source["bright_ft"]:
            return "bright"
        base = 1
    from .spells.level_01.effects import FAERIE
    from .spells.level_03.effects import daylight_sources
    from .spells.cantrips.effects import FLAME_LIGHT, LANTERN, WISP_GLOW
    from .effects import has
    from .spells.level_02.attacks import blade_effect
    from .spells.level_02.terrain import FLAMING, MOONLIGHT, inside
    from .spells.level_02.weapon import SHINES
    from .spells.level_04.protection import SHIELD_EFFECT
    from .spells.level_04.auras import MOON_AURA

    if any(
        zone.effect.definition_id == MOONLIGHT
        and inside(state, zone, position, altitude)
        for zone in state.zones
    ):
        base = max(base, 1)
    for point, obj_id in daylight_sources(state):
        feet = at_distance(state, point, position, 0, altitude)
        if not separated(state, point, position, exclude_object=obj_id):
            base = max(base, 2 if feet <= 60 else 1 if feet <= 120 else 0)
    for unit in state.creatures.values():
        if (
            not unit.banished
            and (has(unit, FAERIE) or has(unit, WISP_GLOW))
            and at_distance(state, unit.location, position, unit.altitude, altitude)
            <= 10
        ):
            if not separated(state, unit.location, position):
                base = max(base, 1)
    for obj in state.objects.values():
        if (
            obj.covered
            or obj.condition == "destroyed"
            or not any(
                effect.definition_id in {FAERIE, WISP_GLOW} for effect in obj.light
            )
        ):
            continue
        point, height = object_position(state, obj)
        if at_distance(
            state, point, position, height, altitude
        ) <= 10 and not separated(state, point, position, exclude_object=obj.id):
            base = max(base, 1)
    for zone in state.zones:
        if zone.effect.definition_id == LANTERN and zone.center is not None:
            if at_distance(
                state, zone.center, position, 0, altitude
            ) <= 10 and not separated(state, zone.center, position):
                base = max(base, 1)
    lights = (
        [
            (*object_position(state, obj), 20)
            for obj in state.objects.values()
            if any(
                effect.definition_id not in {FAERIE, WISP_GLOW} for effect in obj.light
            )
            and not obj.covered
            and obj.hp != 0
            and obj.condition != "destroyed"
        ]
        + [
            (unit.location, unit.altitude, 10)
            for unit in state.creatures.values()
            if not unit.banished and (constellation(unit) or has(unit, SHIELD_EFFECT))
        ]
        + [
            (unit.location, unit.altitude, 20)
            for unit in state.creatures.values()
            if not unit.banished and (has(unit, FLAME_LIGHT) or has(unit, MOON_AURA))
        ]
    )
    lights += [
        (zone.center, 0, 20)
        for zone in state.zones
        if zone.effect.definition_id == FLAMING
    ]
    for unit in state.creatures.values():
        if unit.banished:
            continue
        if (
            has(unit, SHINES)
            and at_distance(state, unit.location, position, unit.altitude, altitude) <= 5
            and not separated(state, unit.location, position)
        ):
            return "bright"
        if (blade := blade_effect(unit)) and blade.option != "dropped":
            lights.append((unit.location, unit.altitude, 10))
    from .cleric import CORONA_EFFECT

    for unit in state.creatures.values():
        if (
            not unit.banished
            and has(unit, CORONA_EFFECT)
            and not separated(state, unit.location, position)
        ):
            feet = at_distance(state, unit.location, position, unit.altitude, altitude)
            base = max(base, 2 if feet <= 60 else 1 if feet <= 90 else 0)
    from .paladin import aura_lighting

    base = max((base, *aura_lighting(state, position, altitude)))
    from .spells.level_07.conjurations import PILLAR, in_pillar
    from .spells.level_09.prismatic import WALL as PRISMATIC
    from .spells.level_08.protection import inside

    for zone in state.zones:
        if zone.effect.definition_id==PILLAR and not inside(state,position,altitude) and in_pillar(state,zone.center,position,altitude):
            base=2
        elif zone.effect.definition_id==PRISMATIC:
            feet=min((at_distance(state,p,position,0,altitude) for p in zone.cells),default=201)
            base=max(base,2 if feet<=100 else 1 if feet<=200 else 0)
    from .spells.level_06.rays import light_effect as sunbeam_light

    lights.extend((u.location, u.altitude, 30) for u in state.creatures.values()
                  if u.hp and not u.banished and sunbeam_light(u))
    from .sorcerer_surge import GLOW

    if any(
        has(unit, GLOW)
        and at_distance(state, unit.location, position, unit.altitude, altitude) <= 30
        and not separated(state, unit.location, position)
        for unit in state.creatures.values()
    ):
        base = 2
    if base == 2:
        return "bright"
    for origin, light_altitude, radius in lights:
        feet = at_distance(state, origin, position, light_altitude, altitude)
        if feet > radius * 2 or (origin != position and separated(state, origin, position)):
            continue
        if feet <= radius:
            return "bright"
        base = 1
    return ("dark", "dim", "bright")[base]


def visible(state, observer, position, altitude=0, *, exclude_object=None):
    from .effects import BLINDED, has
    from .wizard import EYE_DARKVISION, TRUE_SIGHT

    from .warlock import DEVIL, WITCH, invoked

    feet = at_distance(state, observer.location, position, observer.altitude, altitude)
    if (
        not observer.banished
        and 0 < observer.blindsight
        and feet <= observer.blindsight
    ):
        return not separated(state, observer.location, position, exclude_object=exclude_object, first_altitude=observer.altitude, second_altitude=altitude)
    from .spells.level_01.areas import fog_obscures
    from .spells.level_03.hazards import in_dark, obscures
    from .spells.level_04.fire_wall import obscures as wall_obscures
    from .spells.level_05.zones import blinded as storm_blinded

    from .spells.level_06.walls import THORNS, crosses_type
    from .spells.level_09.prismatic import WALL as PRISMATIC, between

    if any(zone.effect.definition_id==PRISMATIC and position not in zone.cells and between(
        state,zone,observer.location,position,observer.altitude,altitude
    ) for zone in state.zones):
        return False

    if (
        crosses_type(state, THORNS, world_position(state, observer.location, observer.altitude), world_position(state, position, altitude))
        or in_dark(state, observer.location, observer.altitude)
        or in_dark(state, position, altitude)
        or fog_obscures(state, observer, position, altitude)
        or obscures(state, observer, position, altitude)
        or wall_obscures(state, observer, position, altitude)
    ):
        return False
    true_sight = max(observer.true_sight, 30 if invoked(observer, WITCH) else 0)
    fiend_sight = observer.summon_spell == "spell.summon-fiend" and observer.summon_option == "devil"
    special_vision = (true_sight and feet <= true_sight) or (fiend_sight and feet <= observer.darkvision) or (
        (observer.magic_darkvision or invoked(observer, DEVIL)) and feet <= 120
    )
    from .monk import subclass

    from .barbarian_paths import aspect

    shadow_monk = subclass(observer, "shadow", 3)
    magic_dark = magical_darkness(state, position, altitude)
    own_dark = (
        shadow_monk
        and magic_dark
        and not magical_darkness(state, position, altitude, ignore_monk=observer.id)
    )
    from .ranger import subclass as ranger_subclass

    vision = max(
        observer.darkvision
        + 60
        * (
            int(shadow_monk)
            + int(aspect(observer, "owl"))
            + int(ranger_subclass(observer, "gloom-stalker"))
        ),
        120 if has(observer, EYE_DARKVISION) or has(observer, TRUE_SIGHT) else 0,
        150 if has(observer, "spell.darkvision.effect") else 0,
    )
    return (
        not observer.banished
        and not has(observer, BLINDED)
        and not storm_blinded(state, observer)
        and not separated(state, observer.location, position, exclude_object=exclude_object, first_altitude=observer.altitude, second_altitude=altitude)
        and (
            special_vision
            or own_dark
            or brightness(state, position, altitude) != "dark"
            or (
                vision > 0
                and (not magic_dark or has(observer, TRUE_SIGHT))
                and at_distance(
                    state, observer.location, position, observer.altitude, altitude
                )
                <= vision
            )
        )
    )


def revealed_invisible(state, observer, target):
    from .effects import has
    from .wizard import SEE_INVISIBLE, TRUE_SIGHT

    from .warlock import WITCH, invoked

    reach = max(
        observer.true_sight,
        30 if invoked(observer, WITCH) else 0,
        120 if has(observer, TRUE_SIGHT) else 0,
    )
    from .sorcerer import flesh_has

    return (
        (
            flesh_has(observer, "see")
            and at_distance(
                state,
                observer.location,
                target.location,
                observer.altitude,
                target.altitude,
            )
            <= 60
        )
        or has(observer, SEE_INVISIBLE)
        or (
            observer.blindsight > 0
            and at_distance(
                state,
                observer.location,
                target.location,
                observer.altitude,
                target.altitude,
            )
            <= observer.blindsight
        )
        or (
            reach > 0
            and at_distance(
                state,
                observer.location,
                target.location,
                observer.altitude,
                target.altitude,
            )
            <= reach
        )
    )


def invisible(unit):
    from .effects import has
    from .wizard import GREATER_INVISIBLE, INVISIBLE
    from .feats import NIGHT_SPIRIT

    from .warlock_patrons import DISAPPEAR
    from .spells.level_01.effects import FAERIE
    from .monk_subclasses import CLOAK_EFFECT
    from .rogue_paths import VEILED
    from .ranger import VEILED as NATURE_VEIL

    from .spells.cantrips.effects import WISP_GLOW

    return not (
        has(unit, FAERIE)
        or has(unit, WISP_GLOW)
        or has(unit, "spell.shining-smite.effect")
    ) and any(
        has(unit, condition)
        for condition in (
            INVISIBLE,
            GREATER_INVISIBLE,
            DISAPPEAR,
            CLOAK_EFFECT,
            VEILED,
            NATURE_VEIL,
            NIGHT_SPIRIT,
        )
    )


def sees_creature(state, observer, target):
    from .ranger import umbral_hidden
    from .effects import has
    from .spells.level_01.effects import FAERIE
    from .spells.cantrips.effects import WISP_GLOW

    from .spells.level_02.conditions import tracks

    tracking = tracks(observer, target)
    return target is observer or (
        not target.banished
        and (not target.summon_cast or target.hp > 0)
        and (tracking or not target.hidden or observer.id not in target.hidden.from_ids)
        and (
            tracking
            or not invisible(target)
            or revealed_invisible(state, observer, target)
        )
        and (
            has(target, FAERIE)
            or has(target, WISP_GLOW)
            or not umbral_hidden(state, observer, target)
        )
        and visible(state, observer, target.location, target.altitude)
    )


def open_cell(
    state, position, actor=None, altitude=0, transit=False, *, exclude_object=None
):
    cell = cell_at(state, position)
    if cell is None:
        return False
    if (
        not altitude
        and cell.surface == "gap"
        and not any(
            position in obj.footprint
            and obj.supports_ground
            and obj.condition not in {"closed", "locked", "destroyed"}
            and obj.hp != 0
            for obj in state.objects.values()
        )
    ):
        return False
    return all(
        entity is actor
        or entity.id == exclude_object
        or (
            isinstance(entity, Creature)
            and (
                entity.altitude != altitude
                or (
                    (
                        entity.hp == 0
                        and (transit or entity.familiar or entity.summon_cast)
                    )
                    or transit
                    and actor
                    and any(
                        e.definition_id == "monk.shadow.cloak_of_shadows.effect"
                        for e in actor.buff
                    )
                )
            )
        )
        or (
            isinstance(entity, BattleObject)
            and (
                altitude > entity.height
                or not entity.blocks_movement
                or entity.condition in {"open", "destroyed"}
                or entity.hp == 0
            )
        )
        for entity in occupants(state, position)
    )


def world_position(state, position, altitude=0):
    cell = cell_at(state, position)
    if cell is None:
        raise ValueError("Area point is outside the map")
    xy = center(position.model_dump())
    return xy["x"], xy["y"], cell.height + altitude
