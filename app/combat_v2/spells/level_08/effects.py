"""Level 8 spell effects."""

from __future__ import annotations

from ...casting import Spell, check_self, targets
from ...domination import (
    MONSTER,
    MONSTER_DOMINATED,
    cast as dominate,
    target as dominate_target,
)
from ...effects import buff
from ...metamagic import SpellTraits
from ...registry import Buff

STUNNED = "condition.stunned"
IMMOBILE = "spell.power-word-stun.immobile"


def spell_stun(ctx, frame):
    from ...druid_traits import immune_to
    from ...effects import drop_concentration

    owner = ctx.state.creatures[frame.actor_id]
    target = targets(ctx, frame, 60)[0]
    if target.hp <= 150:
        if not immune_to(target, "stunned"):
            buff(ctx, frame, target, STUNNED, dc=owner.spell_dc)
            drop_concentration(ctx, frame, target)
    else:
        buff(ctx, frame, target, IMMOBILE)
        expiration = ctx.state.round + (
            ctx.state.order.index(target.id) >= ctx.state.turn_index
        )
        # Source-turn expiration is checked even when the caster is not the target.
        target.buff[-1].expires_round = max(ctx.state.round + 1, expiration)


ACTIONS = (
    Spell(
        MONSTER,
        8,
        dominate_target,
        dominate,
        concentration=True,
        traits=SpellTraits(save=True, duration=3600),
    ).action(),
    Spell(
        "spell.power-word-stun", 8, lambda c, f: targets(c, f, 60), spell_stun
    ).action(),
)

BUFFS = (
    Buff(MONSTER_DOMINATED, "spell:dominate-monster"),
    Buff(STUNNED, "spell:power-word-stun"),
    Buff(IMMOBILE, "spell:power-word-stun"),
)


BEFUDDLE = "spell.befuddlement"
BLOCKED = BEFUDDLE + ".effect"
GLIB = "spell.glibness"
GLIB_EFFECT = GLIB + ".effect"


def befuddle(ctx, frame):
    from ...casting import spell_damage
    from ...effects import save
    from ...rogue_paths import spell_blocked
    from ..level_05.control import save_damage

    caster = ctx.state.creatures[frame.actor_id]
    unit = targets(ctx, frame, 150)[0]
    if spell_blocked(ctx, frame, unit):
        return
    passed = save(ctx, frame, unit, "int", caster.spell_dc, spell=True)
    damage = spell_damage(ctx, frame, [12] * 10, "befuddlement")
    ctx.damage(
        frame,
        unit,
        save_damage(ctx, unit, passed, damage),
        spell=True,
        damage_type="psychic",
    )
    if unit.hp and not passed:
        buff(ctx, frame, unit, BLOCKED, dc=caster.spell_dc)


def glibness(ctx, frame):
    buff(ctx, frame, ctx.state.creatures[frame.actor_id], GLIB_EFFECT, seconds=3600)


def charisma_roll(ctx, frame, unit, natural):
    from ...d20 import ask
    from ...effects import has

    if (
        natural < 15
        and has(unit, GLIB_EFFECT)
        and ctx.journal
        and ask(ctx, frame, unit, GLIB, unit, "charisma-check", option=str(natural))
    ):
        return 15
    return natural


ACTIONS += (
    Spell(
        BEFUDDLE,
        8,
        lambda c, f: targets(c, f, 150),
        befuddle,
        traits=SpellTraits(save=True, damage=frozenset({"psychic"})),
    ).action(),
    Spell(
        GLIB,
        8,
        check_self,
        glibness,
        traits=SpellTraits(range_kind="self", duration=3600),
    ).action(),
)
BUFFS += (Buff(BLOCKED, "spell:befuddlement"), Buff(GLIB_EFFECT, "spell:glibness"))
