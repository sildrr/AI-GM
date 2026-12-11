"""Druid Wild Shape with the wolf stat block."""

from .actions import check_turn
from .druid_traits import WILD_SHAPE, circle, wisdom
from .effects import effect_expiry, movement_budget, settle_flight
from .geometry import at_distance
from .registry import Action
from .state import CastFrame, Weapon, WolfForm

REVERT = "druid.wild_shape.revert"


def check_shape(ctx, actor, frame):
    from .effects import has
    from .spells.level_02.terrain import MOON_LOCK

    check_turn(ctx, actor)
    if has(actor, MOON_LOCK):
        raise ValueError("在月华之光范围内不能变形")
    if (
        actor.classes.get("druid", 0) < 2
        or not actor.resources.get(WILD_SHAPE)
        or not actor.bonus_actions
    ):
        raise ValueError("Wild Shape unavailable")
    if frame and (
        frame.slot
        or frame.targets
        or frame.point is not None
        or frame.option not in (None, "wolf")
    ):
        raise ValueError("Only the wolf form is currently available")


def revert(ctx, frame, actor):
    original = actor.form
    actor.ac, actor.speed, actor.size = original.ac, original.speed, original.size
    actor.darkvision = original.darkvision
    actor.natural_flight = original.natural_flight
    if original.skills is not None:
        actor.skills = original.skills
    for key in ("str", "dex", "con"):
        actor.ability_scores.pop(key, None)
    actor.ability_scores.update(original.physical_scores)
    actor.saves = original.saves
    actor.weapons = original.weapons
    actor.form = None
    actor.movement = movement_budget(actor)
    ctx.emit("form_ended", frame, target=actor.id)
    settle_flight(ctx, frame, actor)


def wild_shape(ctx, frame):
    actor = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, actor, action="bonus_actions", resource=WILD_SHAPE)
    if actor.form:
        revert(ctx, frame, actor)
    level = actor.classes["druid"]
    physical = {"str": 12, "dex": 15, "con": 12}
    actor.form = WolfForm(
        ac=actor.ac,
        speed=actor.speed,
        size=actor.size,
        darkvision=actor.darkvision,
        natural_flight=actor.natural_flight,
        skills=actor.skills.copy(),
        physical_scores={
            key: actor.ability_scores[key]
            for key in physical
            if key in actor.ability_scores
        },
        saves=actor.saves.copy(),
        weapons=actor.weapons,
        expires_round=effect_expiry(ctx.state, level * 1800),
    )
    for ability, score in physical.items():
        if ability in actor.saves:
            before = actor.ability_scores.get(ability, 10)
            actor.saves[ability] += (score - 10) // 2 - (before - 10) // 2
    actor.skills["perception"] = max(actor.skills.get("perception", wisdom(actor)), 5)
    if "stealth" in actor.skills:
        actor.skills["stealth"] = max(
            4,
            actor.skills["stealth"]
            + 2
            - (actor.ability_scores.get("dex", 10) - 10) // 2,
        )
    else:
        actor.skills["stealth"] = 4
    actor.ability_scores.update(physical)
    actor.natural_flight = 0
    actor.ac, actor.speed, actor.size, actor.darkvision = 12, 40, 2, 60
    moon = circle(actor, "moon")
    if moon:
        actor.ac = max(actor.ac, 13 + wisdom(actor))
    actor.weapons = {
        "bite": Weapon(
            id="bite",
            attack_bonus=4,
            damage_sides=6,
            damage_bonus=2,
            damage_type="piercing",
            pack_tactics=True,
            topple_medium=True,
        )
    }
    actor.movement = movement_budget(actor)
    ctx.grant_temp_hp(frame, actor, level * (3 if moon else 1))
    ctx.emit("form", frame, target=actor.id, shape="wolf")
    settle_flight(ctx, frame, actor)
    ctx.finish()


def check_revert(ctx, actor, frame):
    check_turn(ctx, actor)
    if not actor.form or not actor.bonus_actions:
        raise ValueError("No active Wild Shape or bonus action")


def end_shape(ctx, frame):
    actor = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, actor, action="bonus_actions")
    revert(ctx, frame, actor)
    ctx.finish()


def pack_advantage(state, actor, target, weapon):
    from .effects import disabled

    return weapon.pack_tactics and any(
        ally.id != actor.id
        and state.allied(ally, actor)
        and not disabled(ally)
        and at_distance(
            state, ally.location, target.location, ally.altitude, target.altitude
        )
        <= 5
        for ally in state.creatures.values()
    )


FORM_ACTIONS = (
    Action(
        WILD_SHAPE, "feature:druid-2-wild-shape", check_shape, wild_shape, CastFrame
    ),
    Action(REVERT, "feature:druid-2-wild-shape", check_revert, end_shape, CastFrame),
)
