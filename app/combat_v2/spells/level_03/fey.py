"""Level 3 spell fey."""

from __future__ import annotations

from ...actions import check_turn
from ...casting import point_target
from ...effects import buff, save, trigger_zones
from ...geometry import at_distance, cell_at, sees_creature, world_position
from ...registry import Action, Buff
from ...spell_summons import SUMMON_FEY
from ...state import CastFrame, Effect, Zone

FEY_STEP = "spell.summon-fey.step"
FEY_FUMING = FEY_STEP + ".fuming"
FEY_CHARM = FEY_STEP + ".charmed"
FEY_DARKNESS = FEY_STEP + ".darkness"


def charmed_by(actor, target_id):
    return any(
        effect.definition_id == FEY_CHARM
        and target_id in {effect.source_id, effect.option}
        for effect in actor.buff
    )


def fey_step_target(ctx, actor, frame):
    point_target(ctx, frame, 30, free=True)
    if actor.summon_option == "fuming":
        if frame.targets or frame.companion_point:
            raise ValueError("Fuming Fey Step requires only a destination")
    elif actor.summon_option == "mirthful":
        if len(frame.targets) != 1 or frame.companion_point:
            raise ValueError("Choose a creature within ten feet of the destination")
        target = ctx.state.creatures.get(frame.targets[0])
        observer = actor.model_copy(update={"location": frame.point, "altitude": 0})
        if (
            not target
            or not target.hp
            or target.id == actor.id
            or at_distance(ctx.state, frame.point, target.location, 0, target.altitude)
            > 10
            or not sees_creature(ctx.state, observer, target)
        ):
            raise ValueError("Mirthful target is unavailable")
        return target
    else:
        dark = frame.companion_point
        if (
            frame.targets
            or not dark
            or not cell_at(ctx.state, dark)
            or at_distance(ctx.state, frame.point, dark) > 5
        ):
            raise ValueError(
                "Choose a darkness point within five feet of the destination"
            )


def check_fey_step(ctx, actor, frame):
    check_turn(ctx, actor)
    if actor.summon_spell != SUMMON_FEY or not actor.bonus_actions:
        raise ValueError("Fey Step is unavailable")
    if frame:
        fey_step_target(ctx, actor, frame)


def fey_step(ctx, frame):
    from ...area_spells import Area

    actor = ctx.state.current
    target = fey_step_target(ctx, actor, frame)
    ctx.spend(frame, actor, action="bonus_actions")
    previous = actor.location, actor.altitude
    actor.location, actor.altitude = frame.point, 0
    ctx.emit("teleport", frame, target=actor.id, point=frame.point.model_dump())
    if actor.summon_option == "fuming":
        buff(ctx, frame, actor, FEY_FUMING, seconds=6)
    elif (
        actor.summon_option == "mirthful"
        and "charmed" not in target.condition_immunities
    ):
        if not save(ctx, frame, target, "wis", actor.spell_dc, condition="charmed"):
            buff(ctx, frame, target, FEY_CHARM, seconds=60, option=actor.summoner)
    elif actor.summon_option == "tricksy":
        point = frame.companion_point
        area = Area("cube", 10, point, world_position(ctx.state, point))
        zone = Zone(
            cells=[
                cell.location
                for cell in ctx.state.cells
                if area.reaches(ctx.state, cell.location)
            ],
            center=point,
            effect=Effect(
                instance_id=frame.id,
                definition_id=FEY_DARKNESS,
                source_id=actor.id,
                expires_round=ctx.state.round + 1,
                expires_on_source_turn_end=True,
            ),
        )
        ctx.state.zones.append(zone)
        ctx.emit(
            "zone",
            frame,
            definition_id=FEY_DARKNESS,
            cells=[cell.model_dump() for cell in zone.cells],
        )
    trigger_zones(ctx, frame, actor, previous=previous)
    ctx.finish()


ACTIONS = (Action(FEY_STEP, "spell:summon-fey", check_fey_step, fey_step, CastFrame),)

BUFFS = (
    Buff(FEY_FUMING, "spell:summon-fey"),
    Buff(FEY_CHARM, "spell:summon-fey"),
)
