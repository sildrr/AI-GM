"""Psi Warrior features and the shared Telekinesis spell."""

from . import fighter
from .actions import actor_for, attack_targets, check_turn, checked_weapons, nearby
from .d20 import ask
from .effects import buff, clear_matching, disabled, has, save, trigger_zones
from .geometry import at_distance, cell_at, open_cell, sees_creature, separated, visible
from .registry import Action, Buff
from .casting import Spell, targets
from .state import AttackFrame, CastFrame, Creature, Position
from .weapon_mastery import proficiency_bonus

ENERGY = "psi.energy"
MOVE_POOL = "psi.movement"
LEAP_POOL = "psi.leap"
BULWARK_POOL = "psi.bulwark"
MASTER_POOL = "psi.telekinesis"
FIELD = "fighter.psi_warrior.protective_field"
PSIONIC_STRIKE = "fighter.psi_warrior.psionic_strike"
THRUST = "fighter.psi_warrior.telekinetic_thrust"
MIND = "fighter.psi_warrior.guarded_mind"
MOVE = "fighter.psi_warrior.telekinetic_movement"
LEAP = "fighter.psi_warrior.psi_powered_leap"
FLIGHT = LEAP + ".effect"
BULWARK = "fighter.psi_warrior.bulwark_of_force"
COVER = BULWARK + ".effect"
BONUS_ATTACK = "fighter.psi_warrior.telekinetic_master.attack"


def psi(unit, rank=3):
    return fighter.subclass(unit, "psi-warrior", rank)


def intellect(unit):
    return fighter.modifier(unit, "int")


def dc(unit):
    return 8 + proficiency_bonus(unit) + intellect(unit)


def sides(unit):
    rank = fighter.level(unit)
    return 12 if rank >= 17 else 10 if rank >= 11 else 8 if rank >= 5 else 6


def psi_roll(ctx, frame, unit, key):
    ctx.spend(frame, unit, resource=ENERGY)
    return ctx.roll(frame, sides(unit), key) + intellect(unit)


def protective_field(ctx, frame, target, amount):
    if not amount or not ctx.journal:
        return amount
    for owner in ctx.state.creatures.values():
        if (
            psi(owner)
            and owner.reactions
            and owner.resources.get(ENERGY)
            and not disabled(owner)
            and nearby(ctx, owner, target, 30)
            and sees_creature(ctx.state, owner, target)
            and ask(ctx, frame, owner, FIELD, target, "damage")
        ):
            ctx.spend(frame, owner, action="reactions")
            amount = max(0, amount - max(1, psi_roll(ctx, frame, owner, FIELD)))
            if not amount:
                break
    return amount


def landing_points(ctx, actor, target, feet, *, radial=None):
    return {
        f"{cell.location.x},{cell.location.y}": cell.location
        for cell in ctx.state.cells
        if cell.location != target.location
        and at_distance(ctx.state, target.location, cell.location, target.altitude)
        <= feet
        and (
            radial is None
            or at_distance(ctx.state, actor.location, cell.location, actor.altitude)
            <= radial
        )
        and not separated(ctx.state, target.location, cell.location, movement=True)
        and open_cell(ctx.state, cell.location, target)
    }


def relocate(ctx, frame, unit, point, altitude=0):
    previous = unit.location, unit.altitude
    unit.location, unit.altitude = point, altitude
    ctx.emit(
        "forced_move",
        frame,
        target=unit.id,
        location=point.model_dump(),
        altitude=altitude,
    )
    trigger_zones(ctx, frame, unit, previous=previous)


def strike(ctx, frame, actor, target, weapon, dealt):
    from .paladin import immune

    key = f"{PSIONIC_STRIKE}:{actor.id}"
    if (
        not dealt
        or not target.hp
        or frame.spell_weapon
        or weapon.kind != "weapon"
        or ctx.state.current is not actor
        or not psi(actor)
        or not actor.resources.get(ENERGY)
        or key in ctx.state.used_this_turn
        or not nearby(ctx, actor, target, 30)
        or not ctx.journal
        or not ask(ctx, frame, actor, PSIONIC_STRIKE, target, "weapon-hit")
    ):
        return
    ctx.state.used_this_turn.append(key)
    ctx.damage(
        CastFrame(id=f"{frame.id}:psionic-strike", actor_id=actor.id),
        target,
        max(0, psi_roll(ctx, frame, actor, PSIONIC_STRIKE)),
        damage_type="force",
    )
    if not target.hp or not psi(actor, 7):
        return
    choices = landing_points(ctx, actor, target, 10)
    if not immune(ctx.state, target, "prone"):
        choices["prone"] = None
    if choices and (
        choice := ask(ctx, frame, actor, THRUST, target, "thrust", target_ids=choices)
    ):
        if not save(ctx, frame, target, "str", dc(actor)):
            if choice == "prone":
                target.prone = True
                ctx.emit("prone", frame, target=target.id)
            else:
                relocate(ctx, frame, target, choices[choice])


def guarded_mind(ctx, frame, unit):
    from .paladin import CURES
    from .monk import CONDITIONS
    from .fighter_maneuvers import FEAR as MARTIAL_FEAR
    from .ranger import MASS_FEAR, TWIST_FEAR

    if not psi(unit, 10) or not unit.resources.get(ENERGY) or not ctx.journal:
        return
    keys = {
        *CURES["frightened"],
        *CONDITIONS["charmed"],
        *CONDITIONS["frightened"],
        MARTIAL_FEAR,
        MASS_FEAR,
        TWIST_FEAR,
    }
    if any(row.definition_id in keys for row in unit.buff) and ask(
        ctx, frame, unit, MIND, unit, "turn-start"
    ):
        ctx.spend(frame, unit, resource=ENERGY)
        clear_matching(ctx, frame, unit, lambda row: row.definition_id in keys)


def reset_payment(unit, charge, frame):
    pool = charge if unit.resources.get(charge) else ENERGY
    if not unit.resources.get(pool) or (
        frame and frame.payment is not None and frame.payment != pool
    ):
        raise ValueError("能力次数已耗尽，需要灵能骰")
    return pool


def check_power(ctx, unit, frame, *, rank, pool, budget):
    check_turn(ctx, unit)
    available = (
        fighter.magic_actions(unit) if budget == "actions" else getattr(unit, budget)
    )
    if not psi(unit, rank) or not available:
        raise ValueError("灵能能力当前不可用")
    reset_payment(unit, pool, frame)


def object_points(ctx, obj, point, *, origin=None):
    from app.battlefield import axial, offset

    origin = origin or obj.location
    x, y = axial(origin.model_dump())
    dest_x, dest_y = axial(point.model_dump())
    cells = []
    for tile in obj.footprint:
        q, r = axial(tile.model_dump())
        p = Position.model_validate(offset(q + dest_x - x, r + dest_y - y))
        if not cell_at(ctx.state, p) or not open_cell(
            ctx.state, p, exclude_object=obj.id
        ):
            raise ValueError("物件的占地无法放入目标位置")
        cells.append(p)
    return cells


def lift_target(ctx, frame, *, telekinesis=False):
    actor = actor_for(ctx, frame)
    if len(frame.targets) != 1 or (frame.point is None and not frame.option):
        raise ValueError("请选择要移动的单位或物件及目的地")
    target = ctx.state.creatures.get(frame.targets[0])
    obj = ctx.state.objects.get(frame.targets[0])
    distance = 60 if telekinesis else 30
    holder = ctx.state.creatures.get(obj.carried_by) if obj and obj.carried_by else None
    source = target or holder
    point = source.location if source else obj.location if obj else None
    altitude = source.altitude if source else 0
    if (
        point is None
        or at_distance(ctx.state, actor.location, point, actor.altitude, altitude)
        > distance
    ):
        raise ValueError("目标超出灵能范围")
    if source:
        if not source.hp or not sees_creature(ctx.state, actor, source):
            raise ValueError("灵能目标必须可见")
    elif not visible(ctx.state, actor, point):
        raise ValueError("灵能目标必须可见")
    if target and (
        target.size > 4
        or not telekinesis
        and (target is actor or not ctx.state.allied(target, actor))
    ):
        raise ValueError("选择合法体型的生物，念力控物需要自愿友方")
    if obj and (
        obj.size > (4 if telekinesis else 3)
        or (obj.anchored or obj.kind == "door")
        and not (telekinesis and frame.option)
        or obj.condition == "destroyed"
        or obj.hp == 0
        or holder
        and not telekinesis
    ):
        raise ValueError("物件不能被移走")
    if frame.option:
        interaction = obj.interactions.get(frame.option) if obj else None
        if (
            not telekinesis
            or not obj
            or holder
            or frame.point is not None
            or not interaction
            or interaction.from_state != obj.condition
        ):
            raise ValueError("请选择物件支持的交互")
        return obj, holder, None, 0, None
    dest = frame.point
    height = frame.altitude or 0
    if (
        not cell_at(ctx.state, dest)
        or height < 0
        or obj
        and height
        or not visible(ctx.state, actor, dest, height)
        or telekinesis
        and at_distance(ctx.state, actor.location, dest, actor.altitude, height) > 60
        or at_distance(ctx.state, point, dest, altitude, height) > 30
        or separated(
            ctx.state,
            point,
            dest,
            exclude_object=obj.id if obj else None,
            movement=True,
        )
    ):
        raise ValueError("目的地需要可见且在能力范围内")
    if target and not open_cell(ctx.state, dest, target, altitude=height):
        raise ValueError("目的地未空出")
    footprint = object_points(ctx, obj, dest, origin=point) if obj else None
    return target or obj, holder, dest, height, footprint


def move_lifted(ctx, frame, item, point, altitude, footprint):
    if isinstance(item, Creature):
        relocate(ctx, frame, item, point, altitude)
    elif frame.option:
        item.condition = item.interactions[frame.option].to_state
        ctx.emit(
            "object_interaction",
            frame,
            target=item.id,
            interaction=frame.option,
            condition=item.condition,
        )
    else:
        item.location = point
        item.carried_by = None
        if item.cells:
            item.cells = footprint
        ctx.emit("object_moved", frame, target=item.id, point=point.model_dump())


def check_movement(ctx, actor, frame):
    check_power(ctx, actor, frame, rank=3, pool=MOVE_POOL, budget="actions")
    if frame:
        lift_target(ctx, frame)


def movement(ctx, frame):
    actor = actor_for(ctx, frame)
    item, _, point, altitude, footprint = lift_target(ctx, frame)
    if (
        isinstance(item, Creature)
        and ctx.state.controller_for(item) != ctx.state.controller_for(actor)
        and (not ctx.journal or not ask(ctx, frame, item, MOVE, actor, "willing"))
    ):
        ctx.finish()
        return
    ctx.spend(
        frame,
        actor,
        action="actions",
        resource=reset_payment(actor, MOVE_POOL, frame),
        magic=True,
    )
    move_lifted(ctx, frame, item, point, altitude, footprint)
    if isinstance(item, Creature) and altitude:
        from .effects import settle_flight

        settle_flight(ctx, frame, item)
    ctx.finish()


def check_leap(ctx, actor, frame):
    check_power(ctx, actor, frame, rank=7, pool=LEAP_POOL, budget="bonus_actions")


def leap(ctx, frame):
    actor = actor_for(ctx, frame)
    ctx.spend(
        frame,
        actor,
        action="bonus_actions",
        resource=reset_payment(actor, LEAP_POOL, frame),
    )
    buff(ctx, frame, actor, FLIGHT)
    ctx.finish()


def check_bulwark(ctx, actor, frame):
    check_power(ctx, actor, frame, rank=15, pool=BULWARK_POOL, budget="bonus_actions")
    if frame:
        targets(ctx, frame, 30, maximum=max(1, intellect(actor)))


def bulwark(ctx, frame):
    actor = actor_for(ctx, frame)
    ctx.spend(
        frame,
        actor,
        action="bonus_actions",
        resource=reset_payment(actor, BULWARK_POOL, frame),
    )
    for unit in targets(ctx, frame, 30, maximum=max(1, intellect(actor))):
        buff(ctx, frame, unit, COVER, seconds=60)
    ctx.finish()


def expire_bulwarks(ctx, frame, source):
    if not psi(source, 15):
        return
    for unit in ctx.state.creatures.values():
        clear_matching(
            ctx,
            frame,
            unit,
            lambda e: e.definition_id == COVER and e.source_id == source.id,
        )


def half_cover(state, unit):
    return (
        2
        if any(
            effect.definition_id == COVER
            and not disabled(state.creatures[effect.source_id])
            for effect in unit.buff
        )
        else 0
    )


def payments(unit, spell):
    from .spells.level_05.telekinesis import TELEKINESIS

    if spell != TELEKINESIS or not psi(unit, 18):
        return set()
    if unit.resources.get(MASTER_POOL):
        return {MASTER_POOL}
    return {ENERGY} if unit.resources.get(ENERGY) else set()


def check_bonus_attack(ctx, actor, frame):
    from .spells.level_05.telekinesis import active

    check_turn(ctx, actor)
    if not psi(actor, 18) or not active(actor) or not actor.bonus_actions:
        raise ValueError("需要念力宗师以及附赠动作")
    weapons = [weapon for weapon in checked_weapons(actor, frame).values() if weapon.kind == "weapon"]
    attack_targets(ctx, actor, frame, weapons)


def bonus_attack(ctx, frame):
    from .actions import attack

    if frame.stage == "build":
        ctx.spend(frame, actor_for(ctx, frame), action="bonus_actions")
        frame.free_strike = True
    attack(ctx, frame)


def end_turn(ctx, frame, unit):
    clear_matching(ctx, frame, unit, lambda e: e.definition_id == FLIGHT)


PSI_ACTIONS = (
    Action(
        MOVE,
        "feature:psi-warrior-3-telekinetic-movement",
        check_movement,
        movement,
        CastFrame,
    ),
    Action(LEAP, "feature:psi-warrior-7-psi-powered-leap", check_leap, leap, CastFrame),
    Action(
        BULWARK,
        "feature:psi-warrior-15-bulwark-of-force",
        check_bulwark,
        bulwark,
        CastFrame,
    ),
    Action(
        BONUS_ATTACK,
        "feature:psi-warrior-18-telekinetic-master",
        check_bonus_attack,
        bonus_attack,
        AttackFrame,
    ),
)
PSI_BUFFS = (
    Buff(FLIGHT, "feature:psi-warrior-7-psi-powered-leap"),
    Buff(COVER, "feature:psi-warrior-15-bulwark-of-force"),
)
