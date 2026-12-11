"""Level 2 spell effects."""

from __future__ import annotations

from functools import partial

from ...casting import Spell, check_self, targets
from ...effects import BLINDED, POISONED, buff, clear_matching, has
from ...geometry import at_distance, object_position, separated
from ...metamagic import SpellTraits, range_for
from ...state import Effect
from ...warlock import spell_origin, spend_hit_dice
from ...registry import Buff
from ...spell_summons import SUMMON_BEAST, summon_spirit, summon_target

AID = "spell.aid.effect"
CONDITIONS = {
    "blinded": {BLINDED, "condition.blinded"},
    "deafened": {"condition.deafened"},
    "poisoned": {POISONED},
    "paralyzed": {"condition.paralyzed"},
}


def aid(ctx, frame):
    amount = 5 * (frame.slot - 1)
    for target in targets(ctx, frame, 30, maximum=3):
        old = max(
            (int(e.option) for e in target.buff if e.definition_id == AID), default=0
        )
        if amount > old and not target.dead:
            clear_matching(ctx, frame, target, lambda e: e.definition_id == AID)
            target.max_hp += amount
            target.hp += amount
            target.stable = False
            target.death_successes = target.death_failures = 0
            buff(ctx, frame, target, AID, seconds=28800, option=str(amount))


def cleanse(ctx, frame):
    target = targets(ctx, frame, 5, requires_sight=False)[0]
    if frame.option not in CONDITIONS:
        raise ValueError("请选择要解除的状态")
    return target


def restoration(ctx, frame):
    target = cleanse(ctx, frame)
    clear_matching(
        ctx, frame, target, lambda e: e.definition_id in CONDITIONS[frame.option]
    )


ACTIONS = (
    Spell("spell.aid", 2, lambda c, f: targets(c, f, 30, maximum=3), aid).action(),
    Spell("spell.lesser-restoration", 2, cleanse, restoration, bonus=True).action(),
    Spell(
        SUMMON_BEAST,
        2,
        lambda c, f: summon_target(c, f, SUMMON_BEAST),
        summon_spirit,
        concentration=True,
    ).action(),
)

BUFFS = (Buff(AID, "spell:aid"),)


DARKVISION = "spell.darkvision.effect"
BARKSKIN = "spell.barkskin.effect"
ANTITOXIN = "spell.protection-from-poison.effect"
BOND = "spell.warding-bond.effect"
FLAME_LIGHT = "spell.continual-flame.light"
VIGOR = "spell.arcane-vigor"


def touch(ctx, frame, *, willing=False):
    return targets(ctx, frame, 5, willing=willing, requires_sight=False)[0]


def grant_effect(ctx, frame, *, key, seconds):
    buff(ctx, frame, touch(ctx, frame, willing=True), key, seconds=seconds)


def protect_from_poison(ctx, frame):
    unit = touch(ctx, frame)
    clear_matching(ctx, frame, unit, lambda e: e.definition_id == POISONED)
    buff(ctx, frame, unit, ANTITOXIN, seconds=3600)


def bonded_target(ctx, frame):
    caster = ctx.state.creatures[frame.actor_id]
    target = touch(ctx, frame, willing=True)
    if target is caster or not target.hp:
        raise ValueError("守护之链需要另一名存活的自愿生物")
    return target


def warding_bond(ctx, frame):
    target = bonded_target(ctx, frame)
    participants = {frame.actor_id, target.id}
    for unit in ctx.state.creatures.values():
        clear_matching(
            ctx,
            frame,
            unit,
            lambda e: e.definition_id == BOND
            and (e.source_id in participants or unit.id in participants),
        )
    buff(ctx, frame, target, BOND, seconds=3600)


def bond_source(state, target):
    for effect in target.buff:
        if effect.definition_id != BOND:
            continue
        owner = state.creatures.get(effect.source_id)
        if (
            owner
            and owner.hp
            and not owner.banished
            and not target.banished
            and at_distance(
                state, owner.location, target.location, owner.altitude, target.altitude
            )
            <= 60
        ):
            return owner
    return None


def refresh_bonds(ctx, frame):
    for unit in ctx.state.creatures.values():
        if has(unit, BOND) and not bond_source(ctx.state, unit):
            clear_matching(ctx, frame, unit, lambda e: e.definition_id == BOND)


def bond_ac(unit):
    return 1


def continual_target(ctx, frame):
    origin = spell_origin(ctx, frame, ctx.state.creatures[frame.actor_id])
    obj = ctx.state.objects.get(frame.targets[0]) if len(frame.targets) == 1 else None
    if frame.point or not obj or obj.hp == 0 or obj.condition == "destroyed":
        raise ValueError("请选择一个可触碰的物件")
    point, altitude = object_position(ctx.state, obj)
    if at_distance(
        ctx.state, origin.location, point, origin.altitude, altitude
    ) > range_for(frame, 5) or separated(
        ctx.state, origin.location, point, exclude_object=obj.id
    ):
        raise ValueError("物件不在触及范围内")
    return obj


def continual_flame(ctx, frame):
    obj = continual_target(ctx, frame)
    obj.light[:] = [e for e in obj.light if e.definition_id != FLAME_LIGHT]
    obj.light.append(
        Effect(
            instance_id=frame.id,
            definition_id=FLAME_LIGHT,
            source_id=frame.actor_id,
            spell_id=frame.spell_id,
            spell_rank=frame.slot,
        )
    )
    ctx.emit("light", frame, target=obj.id, radius=20)


def check_vigor(ctx, frame):
    check_self(ctx, frame)
    actor = ctx.state.creatures[frame.actor_id]
    if not 1 <= (frame.dice_count or 1) <= min(frame.slot, actor.hit_dice):
        raise ValueError("复苏秘法需要选择可用且不超过所用环位的生命骰")


def vigor(ctx, frame):
    actor = ctx.state.creatures[frame.actor_id]
    count = frame.dice_count or 1
    spend_hit_dice(ctx, frame, actor, count)
    amount = sum(ctx.roll(frame, actor.hit_die, "arcane_vigor") for _ in range(count))
    ctx.heal(frame, actor, max(0, amount + actor.spell_modifier))


ACTIONS += (
    Spell(
        "spell.darkvision",
        2,
        partial(touch, willing=True),
        partial(grant_effect, key=DARKVISION, seconds=28800),
        traits=SpellTraits(range_kind="touch", duration=28800),
    ).action(),
    Spell(
        "spell.barkskin",
        2,
        partial(touch, willing=True),
        partial(grant_effect, key=BARKSKIN, seconds=3600),
        bonus=True,
        traits=SpellTraits(range_kind="touch", duration=3600),
    ).action(),
    Spell(
        "spell.protection-from-poison",
        2,
        touch,
        protect_from_poison,
        traits=SpellTraits(range_kind="touch", duration=3600),
    ).action(),
    Spell(
        "spell.warding-bond",
        2,
        bonded_target,
        warding_bond,
        traits=SpellTraits(range_kind="touch", duration=3600),
    ).action(),
    Spell(
        "spell.continual-flame",
        2,
        continual_target,
        continual_flame,
        traits=SpellTraits(range_kind="touch"),
    ).action(),
    Spell(
        VIGOR,
        2,
        check_vigor,
        vigor,
        bonus=True,
        heals=True,
        traits=SpellTraits(range_kind="self"),
    ).action(),
)
BUFFS += (
    Buff(DARKVISION, "spell:darkvision"),
    Buff(BARKSKIN, "spell:barkskin"),
    Buff(ANTITOXIN, "spell:protection-from-poison"),
    Buff(BOND, "spell:warding-bond", bond_ac),
    Buff(FLAME_LIGHT, "spell:continual-flame"),
)
