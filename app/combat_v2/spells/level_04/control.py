"""Phantasmal Killer and Staggering Smite."""

from ..level_05.control import save_damage
from ...casting import Spell, spell_damage, targets
from ...effects import buff, clear_matching, save
from ...metamagic import SpellTraits, continuing_effect
from ...paladin import immune
from ...registry import Buff
from ...rogue_paths import theft
from ...spell_attacks import attack_cast

KILLER = "spell.phantasmal-killer"
NIGHTMARE = KILLER + ".nightmare"
STAGGERING = "spell.staggering-smite"
STUNNED = "condition.stunned"
TRIGGERED_RANKS = {STAGGERING: 4}


def killer_targets(ctx, frame):
    return targets(ctx, frame, 120)


def killer(ctx, frame):
    caster = ctx.state.creatures[frame.actor_id]
    target = killer_targets(ctx, frame)[0]
    passed = save(ctx, frame, target, "wis", caster.spell_dc, spell=True)
    amount = spell_damage(ctx, frame, [10] * frame.slot, "nightmare_damage")
    ctx.damage(
        frame, target, save_damage(ctx, target, passed, amount),
        damage_type="psychic", spell=True,
    )
    if not passed and target.hp:
        buff(ctx, frame, target, NIGHTMARE, seconds=60, concentration=True, dc=caster.spell_dc)


def end_turn(ctx, frame, unit):
    for effect in list(unit.buff):
        if effect.definition_id != NIGHTMARE or not unit.hp or unit.banished:
            continue
        cast = continuing_effect(frame, effect)
        if save(ctx, cast, unit, "wis", effect.dc, spell=True):
            clear_matching(ctx, frame, unit, lambda row: row.instance_id == effect.instance_id)
        else:
            amount = spell_damage(ctx, cast, [10] * cast.slot, "nightmare_damage", empower=False)
            ctx.damage(cast, unit, amount, damage_type="psychic", spell=True)


def staggering_before(ctx, frame, actor, target, weapon, multiplier):
    if frame.spell_weapon or weapon.mode != "melee" or weapon.kind not in {"weapon", "unarmed"}:
        return None, []
    result = attack_cast(ctx, frame, actor, target, STAGGERING, 4)
    if not result or result[1]:
        return None, []
    cast = result[0]
    theft(ctx, cast, (target,))
    if target.id in cast.rogue_spell_protected:
        return None, []
    amount = sum(ctx.roll(cast, 6, "staggering_smite") for _ in range(cast.slot * multiplier))
    return cast, [("psychic", amount)]


def staggering_after(ctx, caster, target, cast):
    if cast and target.hp and not immune(ctx.state, target, "stunned") and not save(
        ctx, cast, target, "wis", caster.spell_dc, spell=True, condition="stunned"
    ):
        buff(ctx, cast, target, STUNNED, until_next_source_end=True)


ACTIONS = (
    Spell(
        KILLER, 4, killer_targets, killer, concentration=True,
        traits=SpellTraits(save=True, damage=frozenset({"psychic"}), duration=60),
    ).action(),
)
BUFFS = (Buff(NIGHTMARE, "spell:phantasmal-killer"),)
