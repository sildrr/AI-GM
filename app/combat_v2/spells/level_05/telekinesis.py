"""Level 5 spell telekinesis."""

from __future__ import annotations

from ... import fighter
from ...actions import actor_for, check_turn
from ...casting import Spell
from ...effects import buff, clear_matching, save
from ...fighter_psi import dc, lift_target, move_lifted, psi
from ...registry import Action, Buff
from ...state import CastFrame, Creature

TELEKINESIS = "spell.telekinesis"
ANCHOR = TELEKINESIS + ".concentration"
HOLD = TELEKINESIS + ".restrained"
CONTROL = TELEKINESIS + ".control"


def telekinesis_target(ctx, frame):
    if frame.targets or frame.point or frame.option or frame.altitude:
        lift_target(ctx, frame, telekinesis=True)


def telekinesis(ctx, frame):
    actor = actor_for(ctx, frame)
    buff(ctx, frame, actor, ANCHOR, concentration=True)
    if frame.targets:
        control_target(ctx, frame, actor, frame.id)


def control_target(ctx, frame, actor, concentration_id):
    unit, holder, point, altitude, footprint = lift_target(ctx, frame, telekinesis=True)
    grasped = isinstance(unit, Creature)
    victim = unit if grasped else holder
    from ...rogue_paths import theft, spell_blocked

    for other in ctx.state.creatures.values():
        if other is not unit:
            clear_matching(
                ctx,
                frame,
                other,
                lambda e: e.definition_id == HOLD and e.source_id == actor.id,
            )
    if victim:
        if frame.id == concentration_id:
            theft(ctx, frame, (victim,))
        if victim.id in frame.rogue_spell_protected or spell_blocked(
            ctx, frame, victim
        ):
            return
        if save(
            ctx,
            frame,
            victim,
            "str",
            dc(actor) if psi(actor, 18) else actor.spell_dc,
            spell=True,
        ):
            return
    if grasped:
        current = next(
            (
                e
                for e in unit.buff
                if e.definition_id == HOLD and e.source_id == actor.id
            ),
            None,
        )
        if current:
            current.expires_round = ctx.state.round + 1
        else:
            hold = frame.model_copy(update={"id": concentration_id})
            buff(ctx, hold, unit, HOLD, concentration=True, until_next_source_end=True)
    move_lifted(ctx, frame, unit, point, altitude, footprint)


def active(unit):
    return bool(
        unit.concentration
        and any(
            e.definition_id == ANCHOR and e.concentration_id == unit.concentration
            for e in unit.buff
        )
    )


def check_control(ctx, actor, frame):
    check_turn(ctx, actor)
    if not active(actor) or not fighter.magic_actions(actor):
        raise ValueError("需要维持心灵遥控并保留魔法动作")
    if frame:
        frame.spell_id = TELEKINESIS
        lift_target(ctx, frame, telekinesis=True)


def control(ctx, frame):
    actor = actor_for(ctx, frame)
    ctx.spend(frame, actor, action="actions", magic=True)
    control_target(ctx, frame, actor, actor.concentration)
    ctx.finish()


ACTIONS = (
    Action(CONTROL, "spell:telekinesis", check_control, control, CastFrame),
    Spell(TELEKINESIS, 5, telekinesis_target, telekinesis, concentration=True).action(),
)

BUFFS = (
    Buff(ANCHOR, "spell:telekinesis"),
    Buff(HOLD, "spell:telekinesis"),
)
