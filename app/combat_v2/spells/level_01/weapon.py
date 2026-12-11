"""Level 1 spell weapon."""

from __future__ import annotations

from ...casting import spell_damage
from ...d20 import ask
from ...effects import buff, save
from ...paladin import (
    FREE_SMITE,
    SMITE,
    SMITE_WARD,
    allowed_budget,
    immune,
    level,
    oath,
)
from ...registry import Action, Rule
from ...spell_attacks import attack_cast, countered_hit_spell, splash
from ...state import CastFrame


def can_smite(ctx, frame, unit):
    if (
        not level(unit)
        or not frame.hit
        or frame.spell_weapon
        or ctx.state.current is not unit
        or not unit.bonus_actions
    ):
        return False
    try:
        allowed_budget(ctx, unit, "bonus_actions")
    except ValueError:
        return False
    weapon = unit.weapons[frame.weapon_id]
    return weapon.kind in {"weapon", "unarmed"} and weapon.mode == "melee"


def divine_smite(ctx, frame, unit):
    target = ctx.state.creatures[frame.target_id]
    from ...casting import spend_spell_slot

    prepared = level(unit) >= 2 or SMITE in unit.feature
    slots = [
        f"slot:{key}"
        for key, value in unit.spell_slots.items()
        if value and prepared and f"spellslot:{unit.id}" not in ctx.state.used_this_turn
    ]
    if unit.resources.get(FREE_SMITE) and level(unit) >= 2:
        slots.append(FREE_SMITE)
    if not slots:
        return
    payment = ask(ctx, frame, unit, SMITE, target, "after-melee-hit", target_ids=slots)
    if not payment:
        return
    free = payment == FREE_SMITE
    rank = 1 if free else int(payment.removeprefix("slot:"))
    ctx.spend(
        frame, unit, action="bonus_actions", resource=FREE_SMITE if free else None
    )
    if countered_hit_spell(ctx, frame, unit, rank, spell=SMITE):
        return
    if not free:
        spend_spell_slot(ctx, frame, unit, rank, SMITE)
    frame.smite_dice = 1 + rank + (target.creature_type in {"fiend", "undead"})
    ctx.emit("divine_smite", frame, target=target.id, rank=rank)
    if oath(unit, "devotion", 15):
        ctx.refresh_self_buff(frame, unit, SMITE_WARD)
    frame.smite_cast = True


ENSNARING = "spell.ensnaring-strike"
HAIL = "spell.hail-of-thorns"
BREAK_VINES = ENSNARING + ".escape"
TRIGGERED_RANKS = {ENSNARING: 1, HAIL: 1}


def weapon_hit_spell(ctx, frame, actor, target, weapon):
    from ...paladin import RESTRAINED
    from ...rogue_paths import theft

    if frame.spell_weapon or weapon.kind != "weapon":
        return
    if target.hp and (
        result := attack_cast(
            ctx, frame, actor, target, ENSNARING, 1, concentration=True
        )
    ):
        cast, countered = result
        if countered:
            return
        theft(ctx, cast, (target,))
        if target.id in cast.rogue_spell_protected:
            return
        if not immune(ctx.state, target, "restrained") and not save(
            ctx,
            cast,
            target,
            "str",
            actor.spell_dc,
            advantage=target.size >= 3,
            spell=True,
        ):
            actor.concentration = cast.id
            buff(
                ctx,
                cast,
                target,
                RESTRAINED,
                seconds=60,
                concentration=True,
                option=ENSNARING,
                dc=actor.spell_dc,
            )
        return
    if weapon.mode == "ranged" and (
        result := attack_cast(ctx, frame, actor, target, HAIL, 1)
    ):
        cast, countered = result
        if not countered:
            splash(
                ctx,
                cast,
                actor,
                target,
                5,
                cast.slot,
                10,
                "piercing",
                include_target=True,
            )


def vines_tick(ctx, frame, unit):
    from ...metamagic import continuing_effect

    for effect in list(unit.buff):
        if effect.option != ENSNARING or not unit.hp or unit.banished:
            continue
        cast = continuing_effect(frame, effect)
        amount = spell_damage(ctx, cast, [6] * (effect.spell_rank or 1), ENSNARING)
        ctx.damage(cast, unit, amount, damage_type="piercing", spell=True)


def vine_choices(ctx, actor, target_id=None):
    from ...actions import nearby

    return [
        (unit, effect)
        for unit in ctx.state.creatures.values()
        if unit.hp
        and not unit.banished
        and nearby(ctx, actor, unit)
        and (target_id is None or target_id == unit.id)
        for effect in unit.buff
        if effect.option == ENSNARING and effect.dc is not None
    ]


def check_break_vines(ctx, actor, frame):
    from ...actions import plain_action

    plain_action(ctx, actor, frame)
    if (frame and len(frame.targets) != 1) or not vine_choices(
        ctx, actor, frame.targets[0] if frame else None
    ):
        raise ValueError("请选择触及范围内受藤蔓束缚的生物")


def break_vines(ctx, frame):
    from ...actions import skill_check
    from ...effects import clear_matching

    actor = ctx.state.creatures[frame.actor_id]
    target, effect = vine_choices(ctx, actor, frame.targets[0])[0]
    ctx.spend(frame, actor, action="actions")
    if skill_check(ctx, frame, actor, "athletics", effect.dc) >= effect.dc:
        clear_matching(
            ctx,
            frame,
            target,
            lambda current: effect.instance_id == current.instance_id,
        )
    ctx.finish()


ACTIONS = (
    Action(
        BREAK_VINES, "spell:ensnaring-strike", check_break_vines, break_vines, CastFrame
    ),
)


RULES = (
    Rule(
        SMITE,
        "spell:divine-smite",
        "modifier",
        "attack.final_hit",
        divine_smite,
        lambda c, f, u: u.id == f.actor_id and c.journal and can_smite(c, f, u),
        innate=True,
    ),
)
