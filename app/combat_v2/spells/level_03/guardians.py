"""Level 3 spell guardians."""

from __future__ import annotations

from ...casting import Spell
from ...effects import save
from ...geometry import at_distance, sees_creature, separated
from ...metamagic import damage_roll
from ...registry import Buff
from ...state import ActionFrame, Effect, Zone

GUARDIANS = "spell.spirit-guardians"
GUARD_ZONE = GUARDIANS + ".aura"


def check_guardians(ctx, frame):
    if (
        frame.option not in {None, "radiant", "necrotic"}
        or frame.point
        or len(set(frame.targets)) != len(frame.targets)
    ):
        raise ValueError("请选择伤害类型与免受影响的生物")
    unit = ctx.state.creatures[frame.actor_id]
    for key in frame.targets:
        target = ctx.state.creatures.get(key)
        if not target or not sees_creature(ctx.state, unit, target):
            raise ValueError("免疫名单中的生物必须可见")


def guardians(ctx, frame):
    owner = ctx.state.creatures[frame.actor_id]
    ctx.state.zones.append(
        Zone(
            effect=Effect(
                instance_id=frame.id,
                definition_id=GUARD_ZONE,
                source_id=owner.id,
                concentration_id=frame.id,
                dc=owner.spell_dc,
                option=frame.option or "radiant",
                spell_id=GUARDIANS,
                spell_rank=frame.slot,
            ),
            center=owner.location,
            cells=[],
            protected=list(frame.targets),
            damage_dice=frame.slot,
        )
    )


def guard_contains(state, zone, position, altitude=0, *, origin=None, source_z=None):
    caster = state.creatures[zone.effect.source_id]
    source = origin if origin is not None else caster.location
    z = caster.altitude if source_z is None else source_z
    return at_distance(state, source, position, z, altitude) <= 15 and not separated(
        state, source, position
    )


def guard_zones(ctx, frame, unit, previous):
    for zone in list(ctx.state.zones):
        if zone.effect.definition_id != GUARD_ZONE or zone not in ctx.state.zones:
            continue
        owner = ctx.state.creatures[zone.effect.source_id]
        if unit is owner and previous is None:
            continue
        # The aura can enter another unit's space when its caster moves.
        candidates = list(ctx.state.creatures.values()) if unit is owner else [unit]
        for target in candidates:
            if (
                zone not in ctx.state.zones
                or target is owner
                or target.id in zone.protected
                or not target.hp
                or target.banished
                or not guard_contains(ctx.state, zone, target.location, target.altitude)
            ):
                continue
            if previous and (
                (
                    unit is owner
                    and guard_contains(
                        ctx.state,
                        zone,
                        target.location,
                        target.altitude,
                        origin=previous[0],
                        source_z=previous[1],
                    )
                )
                or (unit is target and guard_contains(ctx.state, zone, *previous))
            ):
                continue
            key = f"guardian:{owner.id}:{target.id}"
            if key in ctx.state.used_this_turn:
                continue
            ctx.state.used_this_turn.append(key)
            from ...metamagic import continuing_effect

            damage_frame = continuing_effect(
                ActionFrame(id=f"{frame.id}:{key}", actor_id=owner.id), zone.effect
            )
            amount = damage_roll(ctx, damage_frame, [8] * zone.damage_dice, "guardians")
            if save(ctx, damage_frame, target, "wis", zone.effect.dc, spell=True):
                amount //= 2
            ctx.damage(
                damage_frame, target, amount, damage_type=zone.effect.option, spell=True
            )


GUARD_SLOWED = GUARDIANS + ".slowed"


def refresh_guardian_speed(ctx):
    from ...effects import movement_budget

    for target in ctx.state.creatures.values():
        zone = next(
            (
                z
                for z in ctx.state.zones
                if z.effect.definition_id == GUARD_ZONE
                and target.id != z.effect.source_id
                and target.id not in z.protected
                and target.hp
                and not target.banished
                and guard_contains(ctx.state, z, target.location, target.altitude)
            ),
            None,
        )
        affected = any(e.definition_id == GUARD_SLOWED for e in target.buff)
        if bool(zone) != affected:
            target.buff[:] = [e for e in target.buff if e.definition_id != GUARD_SLOWED]
            if zone:
                target.buff.append(
                    Effect(
                        instance_id=f"{zone.effect.instance_id}:{target.id}:slow",
                        definition_id=GUARD_SLOWED,
                        source_id=zone.effect.source_id,
                    )
                )
            target.movement = movement_budget(target)


ACTIONS = (
    Spell(GUARDIANS, 3, check_guardians, guardians, concentration=True).action(),
)

BUFFS = (
    Buff(GUARD_ZONE, "spell:spirit-guardians"),
    Buff(GUARD_SLOWED, "spell:spirit-guardians"),
)
