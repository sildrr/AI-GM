"""Healing features that spend a bonus action and a class resource."""

from .actions import check_turn
from .registry import Action
from .casting import targets
from .state import CastFrame

SECOND_WIND = "fighter.second_wind"
HEALING_LIGHT = "warlock.celestial.healing_light"


def check_healing_feature(ctx, actor, feature, class_id, minimum_level):
    check_turn(ctx, actor)
    if (
        feature not in actor.feature
        and feature != SECOND_WIND
        or actor.classes.get(class_id, 0) < minimum_level
        or not actor.bonus_actions
        or not actor.resources.get(feature, 0)
    ):
        raise ValueError("Healing feature unavailable")


def check_second_wind(ctx, actor, frame):
    check_healing_feature(ctx, actor, SECOND_WIND, "fighter", 1)
    if frame and (frame.targets not in ([], [actor.id]) or frame.point is not None):
        raise ValueError("Second Wind can only heal the actor")


def second_wind(ctx, frame):
    actor = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, actor, action="bonus_actions", resource=SECOND_WIND)
    amount = ctx.roll(frame, 10, "healing") + actor.classes["fighter"]
    ctx.heal(frame, actor, amount)
    from .fighter import SHIFT, free_move, level, speed

    if level(actor) >= 5:
        free_move(ctx, frame, actor, speed(actor) // 2, SHIFT)
    ctx.finish()


def healing_light_targets(ctx, frame):
    result = targets(ctx, frame, 60, requires_sight=frame.targets != [frame.actor_id])
    if result[0].dead:
        raise ValueError("Healing Light requires a living creature")
    return result


def check_healing_light(ctx, actor, frame):
    check_healing_feature(ctx, actor, HEALING_LIGHT, "warlock", 3)
    if frame is not None:
        healing_light_targets(ctx, frame)
        charisma = (actor.ability_scores.get("cha", 10) - 10) // 2
        available = min(actor.resources[HEALING_LIGHT], max(1, charisma))
        if (frame.dice_count or 1) > available:
            raise ValueError("Too many Healing Light dice")


def healing_light(ctx, frame):
    actor = ctx.state.creatures[frame.actor_id]
    (target,) = healing_light_targets(ctx, frame)
    count = frame.dice_count or 1
    ctx.spend(
        frame,
        actor,
        action="bonus_actions",
        resource=HEALING_LIGHT,
        resource_amount=count,
    )
    ctx.heal(frame, target, sum(ctx.roll(frame, 6, "healing") for _ in range(count)))
    ctx.finish()


HEALING_FEATURES = (
    Action(
        SECOND_WIND,
        "feature:fighter-1-second-wind",
        check_second_wind,
        second_wind,
        CastFrame,
    ),
    Action(
        HEALING_LIGHT,
        "feature:celestial-patron-3-healing-light",
        check_healing_light,
        healing_light,
        CastFrame,
    ),
)
