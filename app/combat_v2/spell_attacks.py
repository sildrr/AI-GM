"""Shared hit-triggered casting and splash damage."""

from __future__ import annotations

from .spells.level_05.control import save_damage
from .casting import spell_damage, spell_slots_allowed, spend_spell_slot
from .d20 import ask
from .effects import clear_matching, save
from .state import AttackFrame, CastFrame, PendingAction


def countered_hit_spell(ctx, frame, caster, rank, *, spell):
    from .actions import reveal
    from .spells.level_03.effects import COUNTER, counter_options, counterspell
    from .wizard import INVISIBLE

    clear_matching(ctx, frame, caster, lambda e: e.definition_id == INVISIBLE)
    reveal(ctx, frame, caster, "verbal_spell")
    cast = CastFrame(
        id=f"{frame.id}:{spell}", actor_id=caster.id, spell_id=spell, slot=rank
    )
    for key in ctx.state.order:
        unit = ctx.state.creatures[key]
        options = counter_options(ctx, caster, unit)
        if options is None:
            continue
        payment = ask(
            ctx, cast, unit, COUNTER, caster, "counter-spell", target_ids=options
        )
        if payment:
            previous = ctx.chosen_target_id
            ctx.chosen_target_id = payment if isinstance(payment, str) else None
            counterspell(ctx, cast, unit)
            ctx.chosen_target_id = previous
            if cast.stage == "canceled":
                return True
    return False


def spell_strike(ctx, frame, target, weapon, *, spell_id=None):
    frame.stage = "complete"
    ctx.state.pending = PendingAction(
        action_id="core.attack",
        parent=ctx.state.pending,
        frame=AttackFrame(
            id=f"{frame.id}:{weapon.id}",
            actor_id=frame.actor_id,
            target_id=target.id,
            weapon_id=weapon.id,
            spell_weapon=weapon,
            spell_id=spell_id,
            spell_rank=frame.slot if spell_id else None,
            spell_source_point=frame.spell_source_point,
            spell_source_altitude=frame.spell_source_altitude,
            overchannel=frame.overchannel,
        ),
    )


def attack_cast(ctx, frame, actor, target, spell, rank, *, concentration=False):
    from .spells.level_08.protection import can_use_magic
    from .spells.level_02.areas import blocks_verbal
    from .druid_traits import can_cast
    from .paladin import allowed_budget

    if (
        not ctx.journal
        or not actor.bonus_actions
        or ctx.state.current is not actor
        or spell not in {*actor.feature, *actor.rogue_stolen_spells}
        or not spell_slots_allowed(ctx, actor)
        or f"quickened-spell:{actor.id}" in ctx.state.used_this_turn
        or not can_use_magic(actor)
        or not can_cast(actor, spell)
        or blocks_verbal(ctx.state, actor)
    ):
        return
    try:
        allowed_budget(ctx, actor, "bonus_actions")
    except ValueError:
        return
    slots = [
        key for key, left in actor.spell_slots.items() if left and int(key) >= rank
    ]
    slot = (
        ask(ctx, frame, actor, spell, target, "weapon-attack", target_ids=slots)
        if slots
        else None
    )
    if slot:
        ctx.spend(frame, actor, action="bonus_actions")
        cast = CastFrame(
            id=f"{frame.id}:{spell}",
            actor_id=actor.id,
            spell_id=spell,
            slot=int(slot),
            targets=[target.id],
        )
        countered = countered_hit_spell(ctx, frame, actor, cast.slot, spell=spell)
        if concentration:
            from .effects import drop_concentration

            drop_concentration(ctx, cast, actor)
        if not countered:
            spend_spell_slot(ctx, cast, actor, cast.slot, spell)
        return cast, countered


def splash(
    ctx, cast, actor, center, radius, count, sides, element, *, include_target=False
):
    from .rogue_paths import theft
    from .actions import nearby
    from .geometry import separated

    victims = [
        unit
        for unit in ctx.state.creatures.values()
        if unit.hp
        and not unit.banished
        and (
            unit is center
            and include_target
            or unit is not center
            and nearby(ctx, center, unit, radius)
            and not separated(ctx.state, center.location, unit.location)
        )
    ]
    theft(ctx, cast, victims)
    rolled = spell_damage(ctx, cast, [sides] * count, cast.spell_id)
    for unit in victims:
        if unit.id in cast.rogue_spell_protected:
            continue
        success = save(ctx, cast, unit, "dex", actor.spell_dc, spell=True)
        amount = save_damage(ctx, unit, success, rolled, dex=True, frame=cast)
        ctx.damage(cast, unit, amount, damage_type=element, spell=True)
