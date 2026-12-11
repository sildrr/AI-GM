"""Fourth-level offensive auras."""

from ..level_05.control import save_damage
from functools import partial

from ...actions import check_turn, disengage
from ...casting import Spell, check_self, spell_damage
from ...d20 import ask
from ...effects import BLINDED, buff, disabled, has, save
from ...geometry import at_distance, sees_creature, separated
from ...metamagic import SpellTraits, continuing_effect
from ...paladin import allowed_budget, immune
from ...registry import Action, Buff
from ...rogue_paths import theft
from ...state import UtilityFrame
from ..level_01.effects import current_effect

ELEMENTALS = "spell.conjure-minor-elementals"
ELEMENTAL_AURA = ELEMENTALS + ".aura"
MOON = "spell.fount-of-moonlight"
MOON_AURA = MOON + ".aura"
WOODLAND = "spell.conjure-woodland-beings"
WOODLAND_AURA = WOODLAND + ".aura"
WOODLAND_DISENGAGE = WOODLAND + ".disengage"
ELEMENTS = ("acid", "cold", "fire", "lightning")


def cast_aura(ctx, frame, *, key):
    caster = ctx.state.creatures[frame.actor_id]
    buff(ctx, frame, caster, key, seconds=600, concentration=True, dc=caster.spell_dc)


def within(state, source, point, altitude, feet):
    return at_distance(state, source.location, point, source.altitude, altitude) <= feet and not separated(
        state, source.location, point
    )


def difficult(state, mover, point, altitude):
    return any(
        not state.allied(unit, mover) and unit.hp and not unit.banished
        and has(unit, ELEMENTAL_AURA) and within(state, unit, point, altitude, 15)
        for unit in state.creatures.values()
    )


def hit_damage(ctx, frame, actor, target, weapon, multiplier):
    extra = []
    if weapon.mode == "melee" and has(actor, MOON_AURA):
        amount = sum(ctx.roll(frame, 6, "moonlight_damage") for _ in range(2 * multiplier))
        extra.append(("radiant", amount))
    effect = current_effect(actor, ELEMENTAL_AURA)
    if effect and within(ctx.state, actor, target.location, target.altitude, 15):
        kind = (
            ask(ctx, frame, actor, ELEMENTALS, target, "damage-type", target_ids=ELEMENTS)
            if ctx.journal else None
        ) or ELEMENTS[0]
        count = (effect.spell_rank - 2) * multiplier
        amount = sum(ctx.roll(frame, 8, "minor_elementals_damage") for _ in range(count))
        extra.append((kind, amount))
    return extra


def react(ctx, frame, owner, source):
    effect = current_effect(owner, MOON_AURA)
    if (
        not effect or source is None or source is owner or not source.hp
        or disabled(owner) or not owner.reactions or not ctx.journal
        or not within(ctx.state, owner, source.location, source.altitude, 60)
        or not sees_creature(ctx.state, owner, source)
        or immune(ctx.state, source, "blinded")
    ):
        return
    try:
        allowed_budget(ctx, owner, "reactions")
    except ValueError:
        return
    if not ask(ctx, frame, owner, MOON, source, "blind-attacker"):
        return
    ctx.spend(frame, owner, action="reactions")
    cast = continuing_effect(frame, effect)
    if not save(ctx, cast, source, "con", effect.dc, spell=True, condition="blinded"):
        buff(ctx, cast, source, BLINDED, until_next_source_end=True)


def woodland_trigger(ctx, frame, unit, previous=None):
    state = ctx.state
    for source in state.creatures.values():
        effect = current_effect(source, WOODLAND_AURA)
        if not effect or disabled(source):
            continue
        candidates = list(state.creatures.values()) if previous and source is unit else [unit]
        for target in candidates:
            if not has(source, WOODLAND_AURA):
                break
            if (
                not target.hp or target.banished
                or not within(state, source, target.location, target.altitude, 10)
                or not sees_creature(state, source, target)
            ):
                continue
            if previous:
                if source is unit:
                    if target is source or (
                        at_distance(state, previous[0], target.location, previous[1], target.altitude) <= 10
                        and not separated(state, previous[0], target.location)
                    ):
                        continue
                elif within(state, source, *previous, 10):
                    continue
            key = f"woodland:{effect.instance_id}:{target.id}"
            if key in state.used_this_turn or ctx.journal is None or not ask(
                ctx, frame, source, WOODLAND, target, "woodland-save"
            ):
                continue
            state.used_this_turn.append(key)
            cast = continuing_effect(frame, effect)
            theft(ctx, cast, (target,))
            if target.id in cast.rogue_spell_protected:
                continue
            passed = save(ctx, cast, target, "wis", effect.dc, spell=True)
            amount = spell_damage(ctx, cast, [8] * (cast.slot + 1), "woodland_damage", empower=False)
            ctx.damage(cast, target, save_damage(ctx, target, passed, amount), damage_type="force", spell=True)


def check_woodland_disengage(ctx, caster, frame):
    check_turn(ctx, caster)
    allowed_budget(ctx, caster, "bonus_actions")
    if not has(caster, WOODLAND_AURA) or not caster.bonus_actions or frame and frame.target_id:
        raise ValueError("需要维持咒唤林地卫士并具有附赠动作")


ACTIONS = (
    Spell(
        ELEMENTALS, 4, check_self, partial(cast_aura, key=ELEMENTAL_AURA),
        concentration=True, traits=SpellTraits(range_kind="self", duration=600),
    ).action(),
    Spell(
        MOON, 4, check_self, partial(cast_aura, key=MOON_AURA),
        concentration=True, traits=SpellTraits(range_kind="self", duration=600),
    ).action(),
    Spell(
        WOODLAND, 4, check_self, partial(cast_aura, key=WOODLAND_AURA),
        concentration=True, traits=SpellTraits(range_kind="self", duration=600),
    ).action(),
    Action(
        WOODLAND_DISENGAGE, "spell:conjure-woodland-beings", check_woodland_disengage,
        partial(disengage, budget="bonus_actions"), UtilityFrame,
    ),
)
BUFFS = (
    Buff(ELEMENTAL_AURA, "spell:conjure-minor-elementals"),
    Buff(MOON_AURA, "spell:fount-of-moonlight"),
    Buff(WOODLAND_AURA, "spell:conjure-woodland-beings"),
)
