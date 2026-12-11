"""Fire Storm and Delayed Blast Fireball."""

from ...area_spells import Area, area_cells, area_creatures
from ...casting import Spell, point_target, spell_damage
from ...effects import drop_concentration, effect_expiry, save
from ...geometry import at_distance, separated, world_position
from ...metamagic import SpellTraits, continuing_effect, duration_for
from ...registry import Action
from ...rogue_paths import spell_blocked, theft
from ...state import CastFrame
from ..level_03.conjurations import zone_for
from ..level_05.control import save_damage

STORM = "spell.fire-storm"
DELAYED = "spell.delayed-blast-fireball"
BEAD = DELAYED + ".bead"
RELEASE = DELAYED + ".detonate"
TOUCH = DELAYED + ".touch"


def storm_area(ctx, frame):
    points = frame.area_points or ([frame.point] if frame.point else [])
    if frame.targets or not 1 <= len(set(p.key() for p in points)) == len(points) <= 10:
        raise ValueError("请选择 1 到 10 个不同的火焰方块中心")
    state = ctx.state
    for point in points:
        point_target(
            ctx, frame.model_copy(update={"point": point}), 150, requires_sight=False
        )
    linked = {0}
    while True:
        next_linked = linked | {
            i
            for i, p in enumerate(points)
            if any(at_distance(state, p, points[j]) <= 10 for j in linked)
        }
        if next_linked == linked:
            break
        linked = next_linked
    if len(linked) != len(points):
        raise ValueError("火焰方块须组成连通区域")
    from ...area_spells import validate_sculpt

    areas = [Area("cube", 10, p, world_position(state, p)) for p in points]
    if frame.protected:
        validate_sculpt(
            ctx,
            frame,
            [
                u
                for u in state.creatures.values()
                if any(a.reaches(state, u.location, u.altitude) for a in areas)
            ],
        )
    return areas


def burn(ctx, frame, areas, dice, dc):
    state = ctx.state
    units = {
        u.id: u
        for area in areas
        for u in area_creatures(state, area)
        if u.id not in frame.protected
    }
    theft(ctx, frame, units.values())
    damage = spell_damage(ctx, frame, dice, "fire")
    for unit in units.values():
        if not spell_blocked(ctx, frame, unit):
            passed = save(ctx, frame, unit, "dex", dc, spell=True)
            ctx.damage(
                frame,
                unit,
                save_damage(ctx, unit, passed, damage, dex=True, frame=frame),
                spell=True,
                damage_type="fire",
            )
    for obj in state.objects.values():
        if (
            obj.flammable
            and not obj.carried_by
            and not obj.weapon_owner
            and obj.condition != "destroyed"
            and any(
                area.reaches(state, point, object_id=obj.id)
                for area in areas
                for point in obj.footprint
            )
            and not spell_blocked(ctx, frame, obj)
        ):
            obj.burning = True
            ctx.emit("ignite", frame, target=obj.id)


def fire_storm(ctx, frame):
    burn(
        ctx,
        frame,
        storm_area(ctx, frame),
        [10] * 7,
        ctx.state.creatures[frame.actor_id].spell_dc,
    )


def place_bead(ctx, frame):
    zone = zone_for(ctx, frame, BEAD, frame.point)
    zone.damage_dice = frame.slot + 5
    zone.effect.expires_round = effect_expiry(ctx.state, duration_for(frame, 60))


def explode(ctx, frame, bead):
    cast = continuing_effect(frame, bead.effect)
    area = Area("sphere", 20, bead.center, world_position(ctx.state, bead.center))
    burn(ctx, cast, [area], [6] * bead.damage_dice, bead.effect.dc)


def bead_for(ctx, actor):
    return next(
        (
            z
            for z in ctx.state.zones
            if z.effect.definition_id == BEAD
            and z.effect.source_id == actor.id
            and z.effect.concentration_id == actor.concentration
        ),
        None,
    )


def charge(ctx, actor):
    if bead := bead_for(ctx, actor):
        bead.damage_dice += 1


def check_release(ctx, actor, frame):
    from ...actions import check_turn

    check_turn(ctx, actor)
    if not bead_for(ctx, actor) or (frame and (frame.targets or frame.point)):
        raise ValueError("需要维持延迟爆裂火球")


def release(ctx, frame):
    drop_concentration(ctx, frame, ctx.state.creatures[frame.actor_id])
    ctx.finish()


def touchable(ctx, actor):
    return [
        z
        for z in ctx.state.zones
        if z.effect.definition_id == BEAD
        and at_distance(ctx.state, actor.location, z.center, actor.altitude) <= 5
        and not separated(ctx.state, actor.location, z.center)
    ]


def check_touch(ctx, actor, frame):
    from ...actions import check_turn

    check_turn(ctx, actor)
    beads = touchable(ctx, actor)
    if (
        not actor.actions
        or not beads
        or (
            frame
            and (
                len(frame.targets) != 1
                or not any(z.effect.instance_id == frame.targets[0] for z in beads)
            )
        )
    ):
        raise ValueError("需要一个动作触碰射程内的火球珠")
    if frame and frame.point:
        from ...geometry import cell_at

        if (
            not cell_at(ctx.state, frame.point)
            or at_distance(ctx.state, actor.location, frame.point, actor.altitude) > 40
        ):
            raise ValueError("火球珠只能投掷至 40 尺内的地格")


def touch(ctx, frame):
    actor = ctx.state.creatures[frame.actor_id]
    bead = next(
        z for z in touchable(ctx, actor) if z.effect.instance_id == frame.targets[0]
    )
    ctx.spend(frame, actor, action="actions")
    cast = continuing_effect(frame, bead.effect)
    caster = ctx.state.creatures[bead.effect.source_id]
    if not save(ctx, cast, actor, "dex", bead.effect.dc, spell=True):
        drop_concentration(ctx, frame, caster)
    elif frame.point:
        from app.battlefield import center, segment_distance

        start, end = center(bead.center.model_dump()), center(frame.point.model_dump())
        state = ctx.state
        occupied = [
            u.location
            for u in state.creatures.values()
            if u.hp and not u.banished and not u.altitude and u is not actor
        ]
        occupied += [
            p
            for o in state.objects.values()
            if o.blocks_movement and o.condition not in {"open", "destroyed"}
            for p in o.footprint
        ]
        collision = [
            p
            for p in occupied
            if p != bead.center
            and segment_distance(center(p.model_dump()), start, end) < 2.5
        ]
        bead.center = (
            min(collision, key=lambda p: at_distance(state, bead.center, p))
            if collision
            else frame.point
        )
        bead.cells = [bead.center]
        if collision:
            drop_concentration(ctx, frame, caster)
    ctx.finish()


ACTIONS = (
    Spell(
        STORM,
        7,
        storm_area,
        fire_storm,
        sculptable=True,
        preview_area=lambda ctx, frame: area_cells(ctx.state, *storm_area(ctx, frame)),
        area_points_limit=10,
        traits=SpellTraits(save=True, damage=frozenset({"fire"})),
    ).action(),
    Spell(
        DELAYED,
        7,
        lambda c, f: point_target(c, f, 150, requires_sight=False),
        place_bead,
        concentration=True,
        traits=SpellTraits(save=True, duration=60, damage=frozenset({"fire"})),
    ).action(),
    Action(RELEASE, "spell:delayed-blast-fireball", check_release, release, CastFrame),
    Action(TOUCH, "spell:delayed-blast-fireball", check_touch, touch, CastFrame),
)
