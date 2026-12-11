"""Bigby's Hand as an attackable battlefield object."""

from ...actions import actor_for, check_turn, combat_weapons, skill_check
from ...casting import Spell, point_target
from ...effects import buff, clear_matching, drop_concentration, has, save
from ...geometry import (
    at_distance,
    cell_at,
    object_position,
    separated,
    visible,
    world_position,
)
from ...metamagic import SpellTraits, continuing_effect
from ...paladin import allowed_budget, immune
from ...registry import Action, Buff
from ...state import AttackFrame, BattleObject, CastFrame, PendingAction
from ...weapon_mastery import push_target
from ..cantrips.effects import object_attack

HAND = "spell.bigby-s-hand"
LINK = HAND + ".effect"
HELD = HAND + ".grappled"
INTERPOSE = HAND + ".cover"
COMMAND = HAND + ".command"
ESCAPE = HAND + ".escape"
HIT_OBJECT = HAND + ".attack-object"


def active(ctx, caster):
    effect = next(
        (
            e
            for e in caster.buff
            if e.definition_id == LINK and e.concentration_id == caster.concentration
        ),
        None,
    )
    if not effect:
        return None, None
    return effect, ctx.state.objects.get(effect.option)


def gap(ctx, point, target, origin_altitude=0):
    loc, altitude = (
        object_position(ctx.state, target)
        if isinstance(target, BattleObject)
        else (target.location, target.altitude)
    )
    return at_distance(ctx.state, point, loc, origin_altitude, altitude), separated(
        ctx.state,
        point,
        loc,
        exclude_object=target.id if isinstance(target, BattleObject) else None,
    )


def held(ctx, effect):
    return next(
        (
            unit
            for unit in ctx.state.creatures.values()
            if unit.hp
            and any(
                e.definition_id == HELD
                and e.concentration_id == effect.concentration_id
                for e in unit.buff
            )
        ),
        None,
    )


def check_mode(ctx, frame, origin, destination, effect=None):
    if (
        not cell_at(ctx.state, destination)
        or at_distance(ctx.state, origin, destination) > 60
        or separated(ctx.state, origin, destination, movement=True)
    ):
        raise ValueError("巨手目的地须在 60 尺内且通路无阻")
    if frame.option in {None, "interpose"} and not frame.targets:
        return None
    if len(frame.targets) != 1 or frame.option not in {
        "fist",
        "push",
        "grapple",
        "crush",
    }:
        raise ValueError("请选择巨手招式和适用目标")
    key = frame.targets[0]
    target = ctx.state.creatures.get(key)
    if target is None and frame.option == "fist":
        target = ctx.state.objects.get(key)
    if (
        not target
        or not target.hp
        or isinstance(target, BattleObject)
        and target.condition == "destroyed"
    ):
        raise ValueError("巨手目标不可用")
    if not isinstance(target, BattleObject) and target.banished:
        raise ValueError("巨手目标不在战场")
    if frame.option == "crush" and (not effect or held(ctx, effect) is not target):
        raise ValueError("只能挤压巨手正擒抱的目标")
    distance, blocked = gap(ctx, destination, target)
    if (
        distance > 5
        or blocked
        or frame.option in {"push", "grapple"}
        and target.size > 4
    ):
        raise ValueError("巨手目标超出触及范围或体型过大")
    return target


def check_cast(ctx, frame):
    point_target(ctx, frame, 120, free=True)
    return check_mode(ctx, frame, frame.point, frame.companion_point or frame.point)


def release(ctx, frame, effect):
    for unit in ctx.state.creatures.values():
        clear_matching(
            ctx,
            frame,
            unit,
            lambda e: e.definition_id == HELD
            and e.concentration_id == effect.concentration_id,
        )


def execute(ctx, frame, caster, effect, obj, destination, target):
    obj.location = destination
    mode = frame.option or "interpose"
    if mode != "crush":
        release(ctx, frame, effect)
    effect.skill = INTERPOSE if mode == "interpose" else None
    ctx.emit(
        "hand_command", frame, target=obj.id, mode=mode, point=destination.model_dump()
    )
    cast = continuing_effect(frame, effect)
    if mode == "fist":
        from ...state import Weapon

        weapon = Weapon(
            id="bigby-fist",
            kind="spell",
            attack_bonus=caster.spell_attack,
            damage_sides=8,
            damage_dice=5 + 2 * (effect.spell_rank - 5),
            damage_type="force",
        )
        if isinstance(target, BattleObject):
            origin = caster.model_copy(update={"location": obj.location, "altitude": 0})
            object_attack(ctx, cast, weapon, target, origin=origin)
        else:
            child = AttackFrame(
                id=frame.id + ":fist",
                actor_id=caster.id,
                target_id=target.id,
                weapon_id=weapon.id,
                spell_id=HAND,
                spell_rank=effect.spell_rank,
                attack_origin_point=obj.location,
                spell_weapon=weapon,
            )
            frame.stage = "complete"
            ctx.state.pending = PendingAction(
                action_id="core.attack", frame=child, parent=ctx.state.pending
            )
            return True
    elif mode == "push" and not save(ctx, cast, target, "str", effect.dc, spell=True):
        origin = caster.model_copy(update={"location": obj.location, "altitude": 0})
        previous = target.location
        push_target(ctx, cast, origin, target, max(0, 5 * (1 + caster.spell_modifier)))
        if target.location != previous:
            from app.battlefield import neighbors
            from ...state import Position

            points = [
                Position.model_validate(p)
                for p in neighbors(target.location.model_dump())
            ]
            choices = [
                p
                for p in points
                if cell_at(ctx.state, p)
                and at_distance(ctx.state, p, target.location, 0, target.altitude) <= 5
                and not separated(ctx.state, obj.location, p, movement=True)
            ]
            if choices:
                obj.location = min(
                    choices, key=lambda p: at_distance(ctx.state, p, previous)
                )
    elif (
        mode == "grapple"
        and not immune(ctx.state, target, "grappled")
        and not save(ctx, cast, target, "dex", effect.dc, spell=True)
    ):
        cast.id = effect.concentration_id
        buff(ctx, cast, target, HELD, dc=effect.dc, concentration=True)
    elif mode == "crush":
        amount = sum(
            ctx.roll(cast, 6, "bigby_crush")
            for _ in range(4 + 2 * (effect.spell_rank - 5))
        )
        ctx.damage(
            cast,
            target,
            max(0, amount + caster.spell_modifier),
            damage_type="bludgeoning",
            spell=True,
        )
    return False


def summon(ctx, frame):
    caster = actor_for(ctx, frame)
    target = check_cast(ctx, frame)
    key = frame.id + ":hand"
    obj = BattleObject(
        id=key,
        name="毕格比之手",
        location=frame.point,
        hp=caster.max_hp,
        max_hp=caster.max_hp,
        ac=20,
        magical=True,
        anchored=True,
        size=3,
    )
    ctx.state.objects[key] = obj
    buff(
        ctx,
        frame,
        caster,
        LINK,
        seconds=60,
        concentration=True,
        option=key,
        dc=caster.spell_dc,
    )
    effect, _ = active(ctx, caster)
    ctx.state.used_this_turn.append(f"{HAND}:{caster.id}")
    return not execute(
        ctx, frame, caster, effect, obj, frame.companion_point or frame.point, target
    )


def check_command(ctx, caster, frame):
    check_turn(ctx, caster)
    allowed_budget(ctx, caster, "bonus_actions")
    effect, obj = active(ctx, caster)
    if (
        not obj
        or not obj.hp
        or not caster.bonus_actions
        or f"{HAND}:{caster.id}" in ctx.state.used_this_turn
    ):
        raise ValueError("巨手需要在施法后的回合用附赠动作操纵")
    if frame:
        check_mode(ctx, frame, obj.location, frame.point or obj.location, effect)


def command(ctx, frame):
    if frame.stage == "complete":
        ctx.finish()
        return
    caster = actor_for(ctx, frame)
    effect, obj = active(ctx, caster)
    dest = frame.point or obj.location
    target = check_mode(ctx, frame, obj.location, dest, effect)
    ctx.spend(frame, caster, action="bonus_actions")
    if not execute(ctx, frame, caster, effect, obj, dest, target):
        ctx.finish()


def refresh(ctx, frame):
    for unit in list(ctx.state.creatures.values()):
        effect, obj = active(ctx, unit)
        if not effect:
            continue
        if obj is None or not obj.hp or obj.condition == "destroyed":
            drop_concentration(ctx, frame, unit)
            continue
        target = held(ctx, effect)
        if target and (
            target.banished or (g := gap(ctx, obj.location, target))[0] > 5 or g[1]
        ):
            release(ctx, frame, effect)


def cover(ctx, owner, source):
    from app.battlefield import segment_distance

    effect, obj = active(ctx, owner)
    if (
        not source
        or source is owner
        or not obj
        or not obj.hp
        or effect.skill != INTERPOSE
    ):
        return 0
    a = world_position(ctx.state, source.location, source.altitude)
    b = world_position(ctx.state, owner.location, owner.altitude)
    p = world_position(ctx.state, obj.location)
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = dx * dx + dy * dy
    ratio = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length if length else 0
    z = a[2] + (b[2] - a[2]) * ratio
    return (
        2
        if 0 <= ratio <= 1
        and p[2] <= z <= p[2] + 5
        and segment_distance(
            {"x": p[0], "y": p[1]}, {"x": a[0], "y": a[1]}, {"x": b[0], "y": b[1]}
        )
        < 2.5
        else 0
    )


def difficult(ctx_state, actor, point):
    return any(
        effect.definition_id == LINK
        and effect.skill == INTERPOSE
        and (obj := ctx_state.objects.get(effect.option))
        and obj.hp
        and obj.location == point
        and not ctx_state.allied(owner, actor)
        for owner in ctx_state.creatures.values()
        for effect in owner.buff
    )


def check_escape(ctx, unit, frame):
    check_turn(ctx, unit)
    allowed_budget(ctx, unit, "actions")
    if not unit.actions or not has(unit, HELD):
        raise ValueError("需要被巨手擒抱且有可用动作")


def escape(ctx, frame):
    unit = actor_for(ctx, frame)
    effect = next(e for e in unit.buff if e.definition_id == HELD)
    ctx.spend(frame, unit, action="actions")
    skill = frame.option or "athletics"
    if skill not in {"athletics", "acrobatics"}:
        raise ValueError("请选择运动或体操")
    if skill_check(ctx, frame, unit, skill, effect.dc) >= effect.dc:
        clear_matching(ctx, frame, unit, lambda e: e.instance_id == effect.instance_id)
    ctx.finish()


def object_aim(ctx, actor, obj, weapon):
    position, altitude = object_position(ctx.state, obj)
    points = [position] if obj.carried_by else obj.footprint
    return next(
        (point for point in points if at_distance(ctx.state, actor.location, point, actor.altitude, altitude) <= weapon.reach
         and not separated(ctx.state, actor.location, point, exclude_object=obj.id)),
        None,
    )


def check_object_attack(ctx, actor, frame, *, object_ids=None):
    check_turn(ctx, actor)
    allowed_budget(ctx, actor, "actions")
    if not actor.actions:
        raise ValueError("攻击物件需要一个动作")
    keys = object_ids if object_ids is not None else (
        effect.option for unit in ctx.state.creatures.values() for effect in unit.buff
        if effect.definition_id == LINK
    )
    weapons = combat_weapons(actor)
    for key in keys:
        obj = ctx.state.objects.get(key)
        if not obj or not obj.hp or frame and frame.targets != [key]:
            continue
        if any((not frame or w.id == frame.option) and object_aim(ctx, actor, obj, w)
               for w in weapons.values()):
            return
    raise ValueError("请选择可用武器及其射程内无遮挡的物件")


def strike_object(ctx, frame):
    actor = actor_for(ctx, frame)
    obj = ctx.state.objects[frame.targets[0]]
    weapon = combat_weapons(actor)[frame.option]
    ctx.spend(frame, actor, action="actions")
    object_attack(ctx, frame, weapon, obj, aim=object_aim(ctx, actor, obj, weapon))
    refresh(ctx, frame)
    ctx.finish()


ACTIONS = (
    Spell(
        HAND, 5, check_cast, summon, concentration=True, traits=SpellTraits(duration=60)
    ).action(),
    Action(COMMAND, "spell:bigby-s-hand", check_command, command, CastFrame),
    Action(ESCAPE, "spell:bigby-s-hand", check_escape, escape, CastFrame),
    Action(
        HIT_OBJECT, "spell:bigby-s-hand", check_object_attack, strike_object, CastFrame
    ),
)
BUFFS = (Buff(LINK, "spell:bigby-s-hand"), Buff(HELD, "spell:bigby-s-hand"))
