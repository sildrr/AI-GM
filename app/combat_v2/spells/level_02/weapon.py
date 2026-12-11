"""Level 2 spell weapon."""

from __future__ import annotations

from ...casting import Spell
from ...effects import buff, clear_matching, drop_concentration, has
from ...metamagic import SpellTraits
from ...cleric import WAR_GOD
from ...geometry import at_distance, separated
from ...registry import Action, Buff
from ...state import AttackFrame, CastFrame, Effect, PendingAction, Weapon, Zone

WEAPON = "spell.spiritual-weapon"
WEAPON_ZONE = WEAPON + ".force"
WEAPON_MOVE = WEAPON + ".move"


def weapon_zone(ctx, unit):
    return next(
        (
            z
            for z in ctx.state.zones
            if z.effect.definition_id == WEAPON_ZONE and z.effect.source_id == unit.id
        ),
        None,
    )


def weapon_target(ctx, frame, *, relocate=False):
    from ...geometry import cell_at
    from ...warlock import spell_origin

    caster = ctx.state.creatures[frame.actor_id]
    if relocate:
        active = weapon_zone(ctx, caster)
        origin, max_feet = active.center, 20
        point = frame.point or origin
    else:
        unit = spell_origin(ctx, frame, caster)
        origin, max_feet, point = unit.location, 60, frame.point
    if (
        point is None
        or cell_at(ctx.state, point) is None
        or at_distance(ctx.state, origin, point) > max_feet
        or separated(ctx.state, origin, point)
    ):
        raise ValueError("请选择灵体武器移动范围内的格")
    if not frame.targets:
        return point, None
    target = ctx.state.creatures.get(frame.targets[0])
    if (
        len(frame.targets) != 1
        or not target
        or not target.hp
        or target.banished
        or at_distance(ctx.state, point, target.location, 0, target.altitude) > 5
        or separated(ctx.state, point, target.location)
    ):
        raise ValueError("灵体武器无法触及该目标")
    return point, target


def strike_weapon(ctx, frame, unit, target, point, rank):
    frame.effect_index = 1
    ctx.state.pending = PendingAction(
        action_id="core.attack",
        parent=ctx.state.pending,
        frame=AttackFrame(
            id=f"{frame.id}:weapon",
            actor_id=unit.id,
            target_id=target.id,
            weapon_id=WEAPON,
            attack_origin_point=point,
            spell_id=WEAPON,
            spell_rank=rank,
            spell_weapon=Weapon(
                id=WEAPON,
                kind="spell",
                attack_bonus=unit.spell_attack,
                damage_dice=rank - 1,
                damage_sides=8,
                damage_bonus=unit.spell_modifier,
                damage_type="force",
            ),
        ),
    )


def weapon(ctx, frame):
    if frame.effect_index:
        return
    owner = ctx.state.creatures[frame.actor_id]
    point, target = weapon_target(ctx, frame)
    prior = weapon_zone(ctx, owner)
    if prior:
        ctx.state.zones.remove(prior)
    ctx.state.zones.append(
        Zone(
            effect=Effect(
                instance_id=frame.id,
                definition_id=WEAPON_ZONE,
                source_id=owner.id,
                concentration_id=None if frame.payment == WAR_GOD else frame.id,
                option=WAR_GOD if frame.payment == WAR_GOD else None,
                expires_round=ctx.state.round + 10,
                spell_id=WEAPON,
                spell_rank=frame.slot,
            ),
            center=point,
            cells=[],
            created_round=ctx.state.round,
        )
    )
    ctx.emit("spiritual_weapon", frame, target=owner.id, point=point.model_dump())
    if target:
        strike_weapon(ctx, frame, owner, target, point, frame.slot)
        return False


def check_weapon_move(ctx, unit, frame):
    from ...actions import check_turn

    check_turn(ctx, unit)
    if not weapon_zone(ctx, unit) or not unit.bonus_actions:
        raise ValueError("需要灵体武器和附赠动作")
    if frame:
        weapon_target(ctx, frame, relocate=True)


def weapon_move(ctx, frame):
    if not frame.effect_index:
        unit = ctx.state.creatures[frame.actor_id]
        point, target = weapon_target(ctx, frame, relocate=True)
        zone = weapon_zone(ctx, unit)
        ctx.spend(frame, unit, action="bonus_actions")
        zone.center = point
        ctx.emit("spiritual_weapon", frame, target=unit.id, point=point.model_dump())
        if target:
            strike_weapon(ctx, frame, unit, target, point, zone.effect.spell_rank)
            return
    ctx.finish()


ACTIONS = (
    Spell(WEAPON, 2, weapon_target, weapon, bonus=True, concentration=True).action(),
    Action(
        WEAPON_MOVE, "spell:spiritual-weapon", check_weapon_move, weapon_move, CastFrame
    ),
)

BUFFS = (Buff(WEAPON_ZONE, "spell:spiritual-weapon"),)


MAGIC_WEAPON = "spell.magic-weapon"
ENCHANTED = MAGIC_WEAPON + ".effect"
SHINING = "spell.shining-smite"
SHINES = SHINING + ".effect"
TRIGGERED_RANKS = {SHINING: 2}


def mundane_weapon(ctx, frame):
    from .effects import touch

    holder = touch(ctx, frame) if frame.targets else ctx.state.creatures[frame.actor_id]
    weapon = holder.weapons.get(frame.option or "")
    if (
        not weapon
        or weapon.id in holder.fighter_unavailable_weapons
        or weapon.kind != "weapon"
        or weapon.magical
        or any(
            e.definition_id == ENCHANTED
            and e.option == frame.option
            and e.source_id != frame.actor_id
            for e in holder.buff
        )
    ):
        raise ValueError("请选择触及范围内的一件非魔法武器")
    return holder


def enchant(ctx, frame):
    holder = mundane_weapon(ctx, frame)
    for unit in ctx.state.creatures.values():
        clear_matching(
            ctx,
            frame,
            unit,
            lambda e: e.definition_id == ENCHANTED and e.source_id == frame.actor_id,
        )
    dc = 1 if frame.slot == 2 else 2 if frame.slot <= 5 else 3
    buff(ctx, frame, holder, ENCHANTED, seconds=3600, option=frame.option, dc=dc)


def enchanted_weapon(actor, weapon):
    bonus = max(
        (
            e.dc
            for e in actor.buff
            if e.definition_id == ENCHANTED and e.option == weapon.id
        ),
        default=0,
    )
    if not bonus:
        return weapon
    return weapon.model_copy(
        update={
            "magical": True,
            "attack_bonus": weapon.attack_bonus + bonus,
            "damage_bonus": weapon.damage_bonus + bonus,
        }
    )


def shining_before(ctx, frame, actor, target, weapon, multiplier):
    from ...spell_attacks import attack_cast
    from ...rogue_paths import theft

    if (
        frame.spell_weapon
        or weapon.mode != "melee"
        or weapon.kind not in {"weapon", "unarmed"}
    ):
        return None, []
    result = attack_cast(ctx, frame, actor, target, SHINING, 2)
    if not result:
        return None, []
    cast, countered = result
    if countered:
        return None, []
    drop_concentration(ctx, cast, actor)
    theft(ctx, cast, (target,))
    if target.id in cast.rogue_spell_protected:
        return None, []
    return cast, [
        (
            "radiant",
            sum(
                ctx.roll(cast, 6, "shining_smite")
                for _ in range(cast.slot * multiplier)
            ),
        )
    ]


def shining_after(ctx, caster, target, cast):
    if cast and target.hp and caster.hp:
        caster.concentration = cast.id
        buff(ctx, cast, target, SHINES, seconds=60, concentration=True)
        if not has(target, SHINES):
            drop_concentration(ctx, cast, caster)


ACTIONS += (
    Spell(
        MAGIC_WEAPON,
        2,
        mundane_weapon,
        enchant,
        bonus=True,
        traits=SpellTraits(range_kind="touch", duration=3600),
    ).action(),
)
BUFFS += (
    Buff(ENCHANTED, "spell:magic-weapon"),
    Buff(SHINES, "spell:shining-smite"),
)
