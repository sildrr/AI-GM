"""Freezing Sphere's impact, water ice, and portable delayed orb."""

from ...actions import actor_for, check_turn, nearby, skill_check
from ...area_spells import Area, area_creatures, validate_sculpt
from ...casting import Spell, point_target, spell_damage
from ...effects import buff, clear_matching, effect_expiry, has, save
from ...geometry import at_distance, cell_at, object_position, separated, world_position
from ...metamagic import SpellTraits, continuing_effect
from ...paladin import allowed_budget, immune
from ...registry import Action, Buff
from ...rogue_paths import spell_blocked, theft
from ...state import BattleObject, CastFrame, Effect, Zone
from ..level_05.control import save_damage

SPELL = "spell.otiluke-s-freezing-sphere"
ORB = SPELL + ".orb"
SHEET = SPELL + ".ice"
TRAPPED = SPELL + ".restrained"
THROW = SPELL + ".throw"
PASS = SPELL + ".pass"
DROP = SPELL + ".drop"
PICKUP = SPELL + ".pickup"
ESCAPE = SPELL + ".escape"


def area(state, point):
    return Area("sphere", 60, point, world_position(state, point))


def preview_area(ctx, frame):
    cast_target(ctx, frame)
    return area(ctx.state, frame.point) if frame.point else None


def cast_target(ctx, frame):
    if frame.option == "hold":
        if frame.point or frame.targets or frame.protected:
            raise ValueError("保留冰球时无需指定爆点、目标或塑形对象")
        return
    if frame.targets or frame.option not in {None, "impact"}:
        raise ValueError("请选择冰球爆点或保留冰球")
    point_target(ctx, frame, 300, requires_sight=False)
    if frame.protected:
        validate_sculpt(
            ctx, frame, area_creatures(ctx.state, area(ctx.state, frame.point))
        )


def freeze_water(ctx, frame, point):
    state = ctx.state
    if cell_at(state, point).surface != "water":
        return
    source = state.creatures[frame.actor_id]
    x, y, z = world_position(state, point)
    cells = []
    for cell in state.cells:
        px, py, pz = world_position(state, cell.location)
        if (
            cell.surface == "water"
            and pz == z
            and abs(px - x) <= 15
            and abs(py - y) <= 15
        ):
            cells.append(cell.location)
    effect = Effect(
        instance_id=frame.id + ":water",
        definition_id=SHEET,
        source_id=source.id,
        spell_id=SPELL,
        spell_rank=frame.slot,
        expires_round=effect_expiry(state, 60),
        dc=source.spell_dc,
    )
    state.zones.append(Zone(center=point, cells=cells, effect=effect))
    for unit in list(state.creatures.values()):
        if (
            unit.hp
            and not unit.banished
            and unit.location in cells
            and unit.altitude == 0
            and not immune(state, unit, "restrained")
        ):
            buff(
                ctx,
                frame,
                unit,
                TRAPPED,
                seconds=60,
                dc=effect.dc,
                option=effect.instance_id,
            )
    ctx.emit("zone", frame, definition_id=SHEET, cells=[p.model_dump() for p in cells])


def frozen(state, position):
    from ...effects import expired

    return any(
        z.effect.definition_id == SHEET
        and not expired(z.effect, state.round)
        and position in z.cells
        for z in state.zones
    )


def detonate(ctx, frame, point):
    caster = ctx.state.creatures[frame.actor_id]
    targets = [
        u
        for u in area_creatures(ctx.state, area(ctx.state, point))
        if u.id not in frame.protected
    ]
    theft(ctx, frame, targets)
    damage = spell_damage(ctx, frame, [6] * (frame.slot + 4), "freezing_sphere")
    for unit in targets:
        if not spell_blocked(ctx, frame, unit):
            passed = save(ctx, frame, unit, "con", caster.spell_dc, spell=True)
            ctx.damage(
                frame,
                unit,
                save_damage(ctx, unit, passed, damage),
                damage_type="cold",
                spell=True,
            )
    freeze_water(ctx, frame, point)


def cast(ctx, frame):
    if frame.option != "hold":
        detonate(ctx, frame, frame.point)
        return
    caster = actor_for(ctx, frame)
    key = frame.id + ":orb"
    ctx.state.objects[key] = BattleObject(
        id=key,
        name="冰封法球",
        location=caster.location,
        carried_by=caster.id,
        magical=True,
        hp=1,
        max_hp=1,
        size=0,
        payload=Effect(
            instance_id=frame.id,
            definition_id=ORB,
            spell_id=SPELL,
            source_id=caster.id,
            spell_rank=frame.slot,
            expires_round=effect_expiry(ctx.state, 60),
            metamagic=frame.metamagic,
            spell_source_point=frame.spell_source_point,
            spell_source_altitude=frame.spell_source_altitude,
        ),
    )
    ctx.emit("object_created", frame, target=key, name="冰封法球")


def choose_orb(ctx, actor, frame, *, ground=False):
    candidates = {
        obj.id: obj
        for obj in ctx.state.objects.values()
        if obj.payload
        and obj.payload.definition_id == ORB
        and obj.hp
        and (
            obj.carried_by == actor.id
            if not ground
            else obj.carried_by is None
            and at_distance(ctx.state, actor.location, obj.location, actor.altitude)
            <= 5
            and not separated(ctx.state, actor.location, obj.location)
        )
    }
    if (
        not candidates
        or frame
        and (len(frame.targets) != 1 or frame.targets[0] not in candidates)
    ):
        raise ValueError("请选择手中的或触手可及的冰球")
    return candidates[frame.targets[0]] if frame else None


def check_handling(ctx, actor, frame, mode):
    check_turn(ctx, actor)
    obj = choose_orb(ctx, actor, frame, ground=mode == PICKUP)
    if mode == THROW:
        allowed_budget(ctx, actor, "actions")
        if not actor.actions:
            raise ValueError("投掷冰球需要一个动作")
    if frame is None:
        return
    if mode == THROW:
        sling = next(
            (
                weapon
                for weapon in actor.weapons.values()
                if weapon.base_id == "sling" or weapon.id == "sling"
            ),
            None,
        )
        feet = 30 if frame.option == "sling" else 40
        if (
            frame.option not in {None, "throw", "sling"}
            or frame.option == "sling"
            and sling is None
        ):
            raise ValueError("请选择投掷或使用已装备的投石索")
        point_target(ctx, frame, feet, requires_sight=False)
    if mode == PASS:
        ally = ctx.state.creatures.get(frame.secondary_target_id)
        if (
            not ally
            or ally is actor
            or not ally.hp
            or ally.banished
            or not nearby(ctx, actor, ally)
        ):
            raise ValueError("请选择可触及的接收者")
    return obj


def implode(ctx, frame, obj, point=None):
    payload = obj.payload
    if not payload or payload.definition_id != ORB:
        return
    landing, _ = object_position(ctx.state, obj)
    ctx.state.objects.pop(obj.id, None)
    cast = continuing_effect(frame, payload).model_copy(
        update={"id": payload.instance_id + ":impact"}
    )
    detonate(ctx, cast, point or landing)


def handle(ctx, frame, mode):
    actor = actor_for(ctx, frame)
    obj = ctx.state.objects[frame.targets[0]]
    if mode == THROW:
        ctx.spend(frame, actor, action="actions")
        implode(ctx, frame, obj, frame.point)
    elif mode == PASS:
        obj.carried_by = frame.secondary_target_id
    elif mode == DROP:
        obj.location, obj.carried_by = actor.location, None
    else:
        obj.carried_by = actor.id
    ctx.emit("freezing_sphere_handled", frame, target=obj.id, mode=mode)
    ctx.finish()


def round_start(ctx, frame):
    from ...effects import expired

    for obj in list(ctx.state.objects.values()):
        if (
            obj.payload
            and obj.payload.definition_id == ORB
            and expired(obj.payload, ctx.state.round)
        ):
            implode(ctx, frame, obj)
    ctx.state.zones[:] = [
        zone
        for zone in ctx.state.zones
        if zone.effect.definition_id != SHEET
        or not expired(zone.effect, ctx.state.round)
    ]
    for unit in list(ctx.state.creatures.values()):
        if has(unit, TRAPPED):
            release_outside_ice(ctx, frame, unit)


def release_outside_ice(ctx, frame, unit):
    active = {
        z.effect.instance_id
        for z in ctx.state.zones
        if z.effect.definition_id == SHEET
        and unit.location in z.cells
        and unit.altitude == 0
    }
    clear_matching(
        ctx,
        frame,
        unit,
        lambda e: e.definition_id == TRAPPED and e.option not in active,
    )


def check_escape(ctx, caster, frame):
    check_turn(ctx, caster)
    allowed_budget(ctx, caster, "actions")
    if not caster.actions or not has(caster, TRAPPED) or frame and frame.targets:
        raise ValueError("破冰需要在冰层中受束缚且有一个动作")


def escape(ctx, frame):
    unit = actor_for(ctx, frame)
    effect = next(e for e in unit.buff if e.definition_id == TRAPPED)
    ctx.spend(frame, unit, action="actions")
    if skill_check(ctx, frame, unit, "athletics", effect.dc) >= effect.dc:
        clear_matching(ctx, frame, unit, lambda e: e is effect)
    ctx.finish()


ACTIONS = (
    Spell(
        SPELL,
        6,
        cast_target,
        cast,
        sculptable=True,
        preview_area=preview_area,
        traits=SpellTraits(save=True, damage=frozenset({"cold"})),
    ).action(),
    *(
        Action(
            mode,
            "spell:otiluke-s-freezing-sphere",
            lambda c, a, f, key=mode: check_handling(c, a, f, key),
            lambda c, f, key=mode: handle(c, f, key),
            CastFrame,
        )
        for mode in (THROW, PASS, DROP, PICKUP)
    ),
    Action(ESCAPE, "spell:otiluke-s-freezing-sphere", check_escape, escape, CastFrame),
)
BUFFS = (Buff(TRAPPED, "spell:otiluke-s-freezing-sphere"),)
