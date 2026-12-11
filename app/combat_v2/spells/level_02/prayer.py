"""Prayer of Healing's maintained cast and short-rest recovery."""

from ...casting import Spell, spend_spell_slot, targets
from ...cleric import INTERVENTION
from ...effects import drop_concentration
from ...geometry import at_distance
from ...metamagic import SpellTraits
from ...state import Ritual

PRAYER = "spell.prayer-of-healing"
ROUNDS = 100


def eligible(state, caster, target):
    return (
        target.hp
        and not target.banished
        and not target.prayer_received
        and at_distance(
            state, caster.location, target.location, caster.altitude, target.altitude
        )
        <= 30
    )


def check_prayer(ctx, frame):
    if frame.allocations:
        raise ValueError("治疗祷言仅恢复固定短休资源")
    caster = ctx.state.creatures[frame.actor_id]
    ritual = caster.ritual
    if ritual:
        if ritual.purpose != PRAYER or ritual.maintained_round == ctx.state.round:
            raise ValueError("已在维持另一项长时施法，或本轮已维持治疗祷言")
        if (
            frame.slot != ritual.slot
            or frame.targets
            and set(frame.targets) != set(ritual.target_ids)
        ):
            raise ValueError("继续治疗祷言时须保持原环位和目标")
        return
    units = targets(ctx, frame, 30, maximum=5, requires_sight=False)
    if not all(eligible(ctx.state, caster, unit) for unit in units):
        raise ValueError("目标须存活、在范围内，且上次长休后未享受过治疗祷言")


def maintain_targets(ctx, frame):
    for caster in ctx.state.creatures.values():
        ritual = caster.ritual
        if not ritual or ritual.purpose != PRAYER:
            continue
        ritual.target_ids[:] = [
            key
            for key in ritual.target_ids
            if eligible(ctx.state, caster, ctx.state.creatures[key])
        ]
        if not ritual.target_ids:
            drop_concentration(ctx, frame, caster)


def recover(ctx, frame, unit):
    from ...barbarian import RAGE
    from ...bard import INSPIRATION
    from ...cleric import CHANNEL
    from ...druid_traits import WILD_SHAPE
    from ...fighter import SURGE
    from ...monk import FOCUS

    if unit.classes.get("warlock"):
        for rank, maximum in unit.spell_slot_maxima.items():
            unit.spell_slots[rank] = max(unit.spell_slots.get(rank, 0), maximum)
    for key, count in unit.short_rest_recovery.items():
        maximum = unit.resource_maxima.get(key, 0)
        if maximum:
            unit.resources[key] = min(maximum, unit.resources.get(key, 0) + count)
    for key, cls, minimum in (
        (RAGE, "barbarian", 1),
        (WILD_SHAPE, "druid", 2),
        (CHANNEL, "cleric", 2),
        (SURGE, "fighter", 2),
        (INSPIRATION, "bard", 5),
        (FOCUS, "monk", 2),
    ):
        rank = unit.classes.get(cls, 0)
        if (
            rank >= minimum
            and key in unit.resources
            and key not in unit.short_rest_recovery
        ):
            current = unit.resources[key]
            maximum = unit.resource_maxima.get(key)
            if maximum is not None:
                unit.resources[key] = (
                    min(maximum, current + 1)
                    if key in {RAGE, WILD_SHAPE, CHANNEL}
                    else maximum
                )
    ctx.emit("prayer_short_rest", frame, target=unit.id)


def pray(ctx, frame):
    caster = ctx.state.creatures[frame.actor_id]
    if frame.payment == INTERVENTION:
        complete(ctx, frame, frame.targets)
        return
    if not caster.ritual:
        caster.ritual = Ritual(
            id=frame.id,
            started_round=ctx.state.round,
            maintained_round=ctx.state.round,
            purpose=PRAYER,
            slot=frame.slot,
            target_ids=frame.targets.copy(),
        )
        caster.concentration = frame.id
        ctx.emit("long_cast_started", frame, rounds=ROUNDS)
        return
    maintain_targets(ctx, frame)
    ritual = caster.ritual
    if not ritual:
        return
    ritual.maintained_round = ctx.state.round
    ritual.rounds += 1
    if ritual.rounds < ROUNDS:
        ctx.emit("long_cast_progress", frame, rounds=ritual.rounds)
        return
    spend_spell_slot(ctx, frame, caster, ritual.slot, PRAYER)
    recipients = ritual.target_ids.copy()
    drop_concentration(ctx, frame, caster)
    complete(ctx, frame, recipients)


def complete(ctx, frame, recipients):
    amount = sum(ctx.roll(frame, 8, "prayer_of_healing") for _ in range(frame.slot))
    for key in recipients:
        unit = ctx.state.creatures[key]
        if unit.id not in frame.rogue_spell_protected:
            unit.prayer_received = True
            recover(ctx, frame, unit)
            ctx.heal(frame, unit, amount)


ACTIONS = (
    Spell(
        PRAYER,
        2,
        check_prayer,
        pray,
        long_cast=True,
        verbal=True,
        traits=SpellTraits(visible_material=False),
    ).action(),
)
