"""Track a long casting without charging the slot before completion."""

from .casting import spend_spell_slot
from .effects import drop_concentration
from .state import Ritual


def check_long_cast(ctx, frame, spell):
    channel = ctx.state.creatures[frame.actor_id].ritual
    if channel and (
        channel.purpose != spell
        or channel.maintained_round == ctx.state.round
        or channel.slot != frame.slot
        or channel.target_ids != frame.targets
        or channel.point != frame.point
        or channel.companion_point != frame.companion_point
        or channel.option != frame.option
        or channel.dice_count != frame.dice_count
    ):
        raise ValueError("必须维持同一次施法和法术位，每轮至多一次")


def complete_cast(ctx, frame, spell, rounds):
    caster = ctx.state.creatures[frame.actor_id]
    channel = caster.ritual
    current = ctx.state.round
    if channel is None:
        caster.ritual = Ritual(
            id=frame.id,
            started_round=current,
            maintained_round=current,
            slot=frame.slot,
            purpose=spell,
            target_ids=frame.targets,
            point=frame.point,
            companion_point=frame.companion_point,
            option=frame.option,
            dice_count=frame.dice_count,
        )
        caster.concentration = frame.id
        ctx.emit("long_cast_started", frame, spell=spell, rounds=rounds)
        return False
    channel.maintained_round = current
    channel.rounds += 1
    if channel.rounds < rounds:
        ctx.emit(
            "long_cast_progress", frame, spell=spell, remaining=rounds - channel.rounds
        )
        return False
    spend_spell_slot(ctx, frame, caster, channel.slot, spell)
    drop_concentration(ctx, frame, caster)
    return True
