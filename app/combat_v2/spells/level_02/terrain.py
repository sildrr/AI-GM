"""Persistent second-level terrain, moving hazards, and their turn hooks."""

from ..level_05.control import save_damage
from functools import partial
from math import hypot

from ...actions import actor_for, check_turn, skill_check
from ...area_spells import area_creatures, make_area
from ...casting import Spell, point_target, spell_damage
from ...effects import (
    buff,
    clear_matching,
    drop_concentration,
    effect_expiry,
    has,
    save,
)
from ...geometry import (
    at_distance,
    cell_at,
    distance,
    open_cell,
    separated,
    world_position,
)
from ...metamagic import SpellTraits, continuing_effect
from ...paladin import immune
from ...registry import Action, Buff
from ...rogue_paths import theft
from ...state import CastFrame, Effect, Zone

SPINES = "spell.spike-growth.terrain"
SPIKE_GROWTH = "spell.spike-growth"
MOONBEAM = "spell.moonbeam"
MOONLIGHT = MOONBEAM + ".zone"
MOON_MOVE = MOONBEAM + ".move"
MOON_LOCK = MOONBEAM + ".shape-locked"
WEB = "spell.web"
WEBBED = WEB + ".zone"
RESTRAINED = WEB + ".restrained"
ESCAPE = WEB + ".escape"
SPHERE = "spell.flaming-sphere"
FLAMING = SPHERE + ".zone"
ROLL_SPHERE = SPHERE + ".move"


def grounds(ctx, frame, *, spell):
    if spell == SPIKE_GROWTH:
        return make_area(ctx, frame, "sphere", 20, 150)
    if spell == WEB:
        return make_area(ctx, frame, "cube", 20, 60)
    point_target(ctx, frame, 120 if spell == MOONBEAM else 60, requires_sight=False)
    if spell == SPHERE and not open_cell(ctx.state, frame.point):
        raise ValueError("炽焰法球必须出现在未占据的地面")
    if frame.targets:
        raise ValueError("请选择法术区域的位置")
    return None


def zone_cells(state, zone, position):
    zone.center = position
    if zone.effect.definition_id == FLAMING:
        zone.cells = [position]
        return
    zone.cells = moon_cells(state, position)


def moon_cells(state, position):
    return [
        cell.location
        for cell in state.cells
        if distance(state, position, cell.location) <= 5
        and not separated(state, position, cell.location)
    ]


def preview_grounds(ctx, frame, *, spell):
    area = grounds(ctx, frame, spell=spell)
    if spell == MOONBEAM:
        floor = cell_at(ctx.state, frame.point).height
        return [
            point for point in moon_cells(ctx.state, frame.point)
            if 0 <= cell_at(ctx.state, point).height - floor < 40
        ]
    return area


def place(ctx, frame, *, spell, key, seconds):
    caster = actor_for(ctx, frame)
    area = grounds(ctx, frame, spell=spell)
    zone = Zone(
        center=frame.point,
        cells=[],
        effect=Effect(
            instance_id=frame.id,
            definition_id=key,
            source_id=caster.id,
            concentration_id=frame.id,
            spell_id=spell,
            spell_rank=frame.slot,
            expires_round=effect_expiry(ctx.state, seconds),
            dc=caster.spell_dc,
            metamagic=frame.metamagic,
        ),
        created_round=ctx.state.round,
        created_turn=ctx.state.current.id,
    )
    if area is not None:
        zone.cells = [
            cell.location
            for cell in ctx.state.cells
            if area.reaches(ctx.state, cell.location)
        ]
        if key == SPINES:
            zone.known_to = [
                unit.id
                for unit in ctx.state.creatures.values()
                if unit is caster or visible_zone(ctx.state, unit, zone)
            ]
    else:
        zone_cells(ctx.state, zone, frame.point)
    ctx.state.zones.append(zone)
    ctx.emit(
        "zone",
        frame,
        definition_id=key,
        cells=[point.model_dump() for point in zone.cells],
    )
    if key == MOONLIGHT:
        sweep_moonbeam(ctx, frame, zone)
    elif key == FLAMING:
        ignite_at(ctx, frame, frame.point)


def visible_zone(state, unit, zone):
    from ...geometry import visible

    return any(visible(state, unit, point) for point in zone.cells)


def inside(state, zone, point, altitude):
    if point not in zone.cells:
        return False
    key = zone.effect.definition_id
    if key == SPINES:
        return altitude == 0
    difference = (
        cell_at(state, point).height + altitude - cell_at(state, zone.center).height
    )
    if key == MOONLIGHT:
        return 0 <= difference < 40
    if key == WEBBED:
        return 0 <= altitude < 5
    return key == FLAMING and altitude == 0


def terrain_difficult(state, point, altitude):
    return any(
        zone.effect.definition_id in {SPINES, WEBBED}
        and inside(state, zone, point, altitude)
        for zone in state.zones
    )


def web_obscures(state, point, altitude):
    return any(
        zone.effect.definition_id == WEBBED and inside(state, zone, point, altitude)
        for zone in state.zones
    )


def active(ctx, caster, key):
    return next(
        (
            zone
            for zone in ctx.state.zones
            if zone.effect.definition_id == key
            and zone.effect.concentration_id == caster.concentration
        ),
        None,
    )


def check_move(ctx, caster, frame, *, key):
    check_turn(ctx, caster)
    budget = caster.actions if key == MOONLIGHT else caster.bonus_actions
    zone = active(ctx, caster, key)
    if (
        not budget
        or zone is None
        or (
            ctx.state.round == zone.created_round
            and ctx.state.current.id == zone.created_turn
            and key == MOONLIGHT
        )
    ):
        raise ValueError("缺少可移动的法术区域或所需动作")
    if not frame:
        return
    if key == MOONLIGHT:
        if (
            not frame.point
            or not cell_at(ctx.state, frame.point)
            or (at_distance(ctx.state, zone.center, frame.point) > 60)
        ):
            raise ValueError("请选择距月光柱当前中心不超过 60 尺的地格")
    else:
        path = frame.barb_path or ([frame.point] if frame.point else [])
        check_sphere_path(ctx, zone, path)


def sphere_occupants(state, point):
    return [
        unit
        for unit in state.creatures.values()
        if unit.hp
        and not unit.banished
        and unit.location == point
        and unit.altitude == 0
    ]


def check_sphere_path(ctx, zone, path):
    if not 1 <= len(path) <= 6:
        raise ValueError("火球需要提供最多 30 尺的地面路线")
    origin = zone.center
    gaps = 0
    for index, point in enumerate(path):
        here, there = cell_at(ctx.state, origin), cell_at(ctx.state, point)
        if (
            not there
            or distance(ctx.state, origin, point) != 5
            or abs(here.height - there.height) > 5
        ):
            raise ValueError("火球必须逐格移动，至多跨过 5 尺高度差")
        obstacles = [
            obj
            for obj in ctx.state.objects.values()
            if obj.blocks_movement
            and point in obj.footprint
            and obj.hp != 0
            and obj.condition not in {"open", "destroyed"}
        ]
        if any(obj.height > 5 for obj in obstacles):
            raise ValueError("火球路线被高障碍物阻挡")
        gaps = gaps + 1 if there.surface == "gap" else 0
        if gaps > 2 or index == len(path) - 1 and (gaps or obstacles):
            raise ValueError("火球必须落在地面，可跳过至多 10 尺的缺口")
        if sphere_occupants(ctx.state, point) and index != len(path) - 1:
            raise ValueError("火球撞上生物后必须停止移动")
        origin = point


def move(ctx, frame, *, key):
    caster = actor_for(ctx, frame)
    zone = active(ctx, caster, key)
    ctx.spend(
        frame,
        caster,
        action="actions" if key == MOONLIGHT else "bonus_actions",
        magic=key == MOONLIGHT,
    )
    if key == MOONLIGHT:
        zone_cells(ctx.state, zone, frame.point)
        for unit in ctx.state.creatures.values():
            release_moon_lock(ctx, frame, unit)
        sweep_moonbeam(ctx, frame, zone)
    else:
        path = frame.barb_path or [frame.point]
        for point in path:
            zone_cells(ctx.state, zone, point)
            ignite_at(ctx, frame, point)
        for unit in sphere_occupants(ctx.state, zone.center):
            sphere_damage(ctx, frame, zone, unit)
    ctx.emit("zone_moved", frame, definition_id=key, point=zone.center.model_dump())
    ctx.finish()


def ignite_at(ctx, frame, point):
    ignite_web_at(ctx, frame, point)
    for obj in ctx.state.objects.values():
        if (
            obj.flammable
            and not obj.burning
            and not obj.carried_by
            and obj.hp != 0
            and obj.condition != "destroyed"
            and point in obj.footprint
        ):
            obj.burning = True
            ctx.emit("ignite", frame, target=obj.id)


def sphere_damage(ctx, frame, zone, unit):
    cast = continuing_effect(frame, zone.effect)
    cast.id = f"{frame.id}:{zone.effect.instance_id}:fire:{unit.id}"
    theft(ctx, cast, (unit,))
    if unit.id not in cast.rogue_spell_protected:
        amount = spell_damage(ctx, cast, [6] * cast.slot, "flaming_sphere")
        passed = save(ctx, cast, unit, "dex", zone.effect.dc, spell=True)
        ctx.damage(
            cast, unit, save_damage(ctx, unit, passed, amount, dex=True, frame=cast), damage_type="fire", spell=True
        )


def moon_hit(ctx, frame, zone, unit):
    key = f"zone-hit:{zone.effect.instance_id}:{unit.id}"
    if key in ctx.state.used_this_turn:
        return
    ctx.state.used_this_turn.append(key)
    cast = continuing_effect(frame, zone.effect)
    cast.id = f"{frame.id}:{zone.effect.instance_id}:moon:{unit.id}"
    theft(ctx, cast, (unit,))
    if unit.id in cast.rogue_spell_protected:
        return
    amount = spell_damage(ctx, cast, [10] * cast.slot, "moonbeam")
    passed = save(ctx, cast, unit, "con", zone.effect.dc, spell=True)
    ctx.damage(
        cast, unit, save_damage(ctx, unit, passed, amount), damage_type="radiant", spell=True
    )
    if not passed and (unit.form or unit.beast_form):
        from ...forms import revert
        from ..level_04.polymorph import end_form

        if zone in ctx.state.zones:
            effect = continuing_effect(frame, zone.effect)
            effect.id = zone.effect.instance_id
            buff(ctx, effect, unit, MOON_LOCK, concentration=True)
        if unit.form:
            revert(ctx, cast, unit)
        else:
            end_form(ctx, cast, unit)


def release_moon_lock(ctx, frame, unit):
    active_zones = {
        zone.effect.instance_id
        for zone in ctx.state.zones
        if zone.effect.definition_id == MOONLIGHT
        and inside(ctx.state, zone, unit.location, unit.altitude)
    }
    clear_matching(
        ctx,
        frame,
        unit,
        lambda e: e.definition_id == MOON_LOCK
        and e.concentration_id not in active_zones,
    )


def sweep_moonbeam(ctx, frame, zone):
    for unit in list(ctx.state.creatures.values()):
        if zone not in ctx.state.zones:
            return
        if (
            unit.hp
            and not unit.banished
            and inside(ctx.state, zone, unit.location, unit.altitude)
        ):
            moon_hit(ctx, frame, zone, unit)


def check_web_save(ctx, frame, zone, unit):
    key = f"web-save:{zone.effect.instance_id}:{unit.id}"
    if key in ctx.state.used_this_turn:
        return
    ctx.state.used_this_turn.append(key)
    cast = continuing_effect(frame, zone.effect)
    cast.id = zone.effect.instance_id
    theft(ctx, cast, (unit,))
    if (
        unit.id not in cast.rogue_spell_protected
        and not immune(ctx.state, unit, "restrained")
        and not save(ctx, cast, unit, "dex", zone.effect.dc, spell=True)
    ):
        buff(ctx, cast, unit, RESTRAINED, concentration=True, dc=zone.effect.dc)


def release_web(ctx, frame, unit):
    active_webs = {
        z.effect.instance_id
        for z in ctx.state.zones
        if z.effect.definition_id == WEBBED
        and inside(ctx.state, z, unit.location, unit.altitude)
    }
    clear_matching(
        ctx,
        frame,
        unit,
        lambda e: e.definition_id == RESTRAINED
        and e.concentration_id not in active_webs,
    )


def position_changed(ctx, frame, unit, previous, *, traversed=False):
    release_web(ctx, frame, unit)
    release_moon_lock(ctx, frame, unit)
    for zone in list(ctx.state.zones):
        key = zone.effect.definition_id
        if not unit.hp or unit.banished:
            break
        if key not in {WEBBED, SPINES, MOONLIGHT} or not inside(
            ctx.state, zone, unit.location, unit.altitude
        ):
            continue
        was_inside = inside(ctx.state, zone, *previous)
        if key == WEBBED and not was_inside:
            check_web_save(ctx, frame, zone, unit)
        elif key == MOONLIGHT and not was_inside:
            moon_hit(ctx, frame, zone, unit)
        elif key == SPINES and traversed and previous[0] != unit.location:
            if unit.id not in zone.known_to:
                zone.known_to.append(unit.id)
            cast = continuing_effect(frame, zone.effect)
            amount = spell_damage(ctx, cast, [4, 4], "spike_growth", empower=False)
            ctx.damage(cast, unit, amount, damage_type="piercing", spell=True)


def end_turn(ctx, frame, unit):
    for zone in list(ctx.state.zones):
        if not unit.hp or unit.banished:
            break
        key = zone.effect.definition_id
        if key == MOONLIGHT and inside(ctx.state, zone, unit.location, unit.altitude):
            moon_hit(ctx, frame, zone, unit)
        elif (
            key == FLAMING
            and at_distance(ctx.state, zone.center, unit.location, 0, unit.altitude)
            <= 5
            and not separated(ctx.state, zone.center, unit.location)
        ):
            sphere_damage(ctx, frame, zone, unit)


def start_turn(ctx, frame, unit):
    burn_away(ctx, frame)
    for zone in list(ctx.state.zones):
        if (
            not unit.hp
            or unit.banished
            or zone.effect.definition_id != WEBBED
            or not inside(ctx.state, zone, unit.location, unit.altitude)
        ):
            continue
        if cell_key(unit.location) in zone.burning_cells:
            cast = continuing_effect(frame, zone.effect)
            ctx.damage(
                cast,
                unit,
                spell_damage(ctx, cast, [4, 4], "burning_web"),
                damage_type="fire",
                spell=True,
            )
        if unit.hp:
            check_web_save(ctx, frame, zone, unit)


def cell_key(point):
    return f"{point.x},{point.y}"


def ignite_web_at(ctx, frame, point, altitude=0):
    for zone in ctx.state.zones:
        if zone.effect.definition_id == WEBBED and inside(
            ctx.state, zone, point, altitude
        ):
            key = cell_key(point)
            if key not in zone.burning_cells:
                zone.burning_cells[key] = ctx.state.round + 1
                zone.burning_turns[key] = ctx.state.current.id
                ctx.emit("web_ignited", frame, point=point.model_dump())


def burn_away(ctx, frame):
    for zone in list(ctx.state.zones):
        if zone.effect.definition_id != WEBBED:
            continue
        order = {key: index for index, key in enumerate(ctx.state.order)}
        burned = {
            key
            for key, deadline in zone.burning_cells.items()
            if deadline < ctx.state.round
            or deadline == ctx.state.round
            and order.get(zone.burning_turns.get(key), 0) <= ctx.state.turn_index
        }
        if not burned:
            continue
        zone.cells[:] = [point for point in zone.cells if cell_key(point) not in burned]
        for key in burned:
            zone.burning_cells.pop(key)
            zone.burning_turns.pop(key, None)
        if not zone.cells:
            source = ctx.state.creatures[zone.effect.source_id]
            if source.concentration == zone.effect.instance_id:
                drop_concentration(ctx, frame, source)
        for unit in ctx.state.creatures.values():
            release_web(ctx, frame, unit)


def check_escape(ctx, caster, frame):
    check_turn(ctx, caster)
    if not caster.actions or not has(caster, RESTRAINED):
        raise ValueError("需要一个动作且正被蛛网束缚")


def escape(ctx, frame):
    unit = actor_for(ctx, frame)
    effect = max(
        (e for e in unit.buff if e.definition_id == RESTRAINED), key=lambda e: e.dc
    )
    ctx.spend(frame, unit, action="actions")
    if skill_check(ctx, frame, unit, "athletics", effect.dc) >= effect.dc:
        clear_matching(ctx, frame, unit, lambda e: e.instance_id == effect.instance_id)
    ctx.finish()


def check_search_spikes(ctx, unit, frame):
    check_turn(ctx, unit)
    if not unit.actions or not any(
        z.effect.definition_id == SPINES
        and unit.id not in z.known_to
        and visible_zone(ctx.state, unit, z)
        for z in ctx.state.zones
    ):
        raise ValueError("附近没有可搜索的未知危险地形")
    if frame and frame.option not in {None, "perception", "survival"}:
        raise ValueError("搜索荆棘只能使用察觉或求生")


def search_spikes(ctx, frame):
    unit = actor_for(ctx, frame)
    ctx.spend(frame, unit, action="actions")
    if frame.option not in {None, "perception", "survival"}:
        raise ValueError("搜索荆棘只能使用察觉或求生")
    for zone in ctx.state.zones:
        if (
            zone.effect.definition_id != SPINES
            or unit.id in zone.known_to
            or not visible_zone(ctx.state, unit, zone)
        ):
            continue
        if (
            skill_check(ctx, frame, unit, frame.option or "perception", zone.effect.dc)
            >= zone.effect.dc
        ):
            zone.known_to.append(unit.id)
            ctx.emit(
                "hazard_found",
                frame,
                target=unit.id,
                definition_id=SPINES,
                cells=[point.model_dump() for point in zone.cells],
            )
    ctx.finish()


ACTIONS = (
    *(
        Spell(
            spell,
            2,
            partial(grounds, spell=spell),
            partial(place, spell=spell, key=key, seconds=seconds),
            concentration=True,
            traits=SpellTraits(duration=seconds),
            preview_area=partial(preview_grounds, spell=spell) if spell != SPHERE else None,
        ).action()
        for spell, key, seconds in (
            (SPIKE_GROWTH, SPINES, 600),
            (WEB, WEBBED, 3600),
            (SPHERE, FLAMING, 60),
            (MOONBEAM, MOONLIGHT, 60),
        )
    ),
    Action(
        MOON_MOVE,
        "spell:moonbeam",
        partial(check_move, key=MOONLIGHT),
        partial(move, key=MOONLIGHT),
        CastFrame,
    ),
    Action(
        ROLL_SPHERE,
        "spell:flaming-sphere",
        partial(check_move, key=FLAMING),
        partial(move, key=FLAMING),
        CastFrame,
    ),
    Action(ESCAPE, "spell:web", check_escape, escape, CastFrame),
    Action(
        "spell.spike-growth.search",
        "spell:spike-growth",
        check_search_spikes,
        search_spikes,
        CastFrame,
    ),
)
BUFFS = (
    Buff(SPINES, "spell:spike-growth"),
    Buff(MOONLIGHT, "spell:moonbeam"),
    Buff(MOON_LOCK, "spell:moonbeam"),
    Buff(FLAMING, "spell:flaming-sphere"),
    Buff(WEBBED, "spell:web"),
    Buff(RESTRAINED, "spell:web"),
)
