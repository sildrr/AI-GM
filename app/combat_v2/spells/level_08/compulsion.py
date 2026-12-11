"""Antipathy/Sympathy attaches to a creature or to a battlefield object."""

from ...actions import movement_routes
from ...casting import Spell
from ...effects import buff, clear_matching, disabled, save
from ...geometry import at_distance, object_position
from ...metamagic import SpellTraits, continuing_effect
from ...paladin import immune
from ...registry import Buff
from ...rogue_paths import spell_blocked
from ...spell_casting_time import check_long_cast, complete_cast
from ...state import Effect, MoveFrame, PendingAction, Zone
from ..level_06.rays import entities

SPELL = "spell.antipathy-sympathy"
ANCHOR = SPELL + ".anchor"
AVOID = SPELL + ".antipathy"
APPROACH = SPELL + ".sympathy"
PROTECTED = SPELL + ".immune"
MODES = {"antipathy": AVOID, "sympathy": APPROACH}


def target(ctx, frame):
    mode, _, kind = (frame.option or "").partition(":")
    kind = kind.strip()
    if mode not in MODES or not kind:
        raise ValueError("请选择嫌恶或关怀，以及一个生物类型或名称")
    unit = entities(ctx, frame, 60)[0]
    if unit.size > 4:
        raise ValueError("嫌恶术/关怀术的目标须为巨型或更小")
    check_long_cast(ctx, frame, SPELL)
    return unit


def anchor_position(state, zone):
    key = zone.effect.option
    if unit := state.creatures.get(key):
        return None if unit.banished else (unit.location, unit.altitude)
    if (obj := state.objects.get(key)) and obj.condition != "destroyed":
        return object_position(state, obj)
    return None


def within(state, unit, anchor):
    return at_distance(state, unit.location, anchor[0], unit.altitude, anchor[1]) <= 120


def matches(unit, kind):
    return kind in {unit.creature_type.casefold(), unit.name.strip().casefold()}


def subject_effect(unit, zone):
    return next(
        (
            e
            for e in unit.buff
            if e.spell_id == SPELL and e.option == zone.effect.instance_id
        ),
        None,
    )


def resolve(ctx, frame, unit, zone):
    position = anchor_position(ctx.state, zone)
    if (
        not position
        or not unit.hp
        or unit.banished
        or not matches(unit, zone.effect.path_power)
        or not within(ctx.state, unit, position)
        or subject_effect(unit, zone)
    ):
        return
    key = MODES[zone.effect.skill]
    condition = "frightened" if key == AVOID else "charmed"
    cast = continuing_effect(frame, zone.effect)
    if immune(ctx.state, unit, condition) or spell_blocked(ctx, cast, unit):
        return
    success = save(
        ctx, cast, unit, "wis", zone.effect.dc, spell=True, condition=condition
    )
    buff(
        ctx,
        cast,
        unit,
        PROTECTED if success else key,
        seconds=60 if success else None,
        dc=zone.effect.dc,
        option=zone.effect.instance_id,
    )


def cast(ctx, frame):
    chosen = target(ctx, frame)
    if not complete_cast(ctx, frame, SPELL, 600):
        return
    mode, _, kind = frame.option.partition(":")
    state = ctx.state
    zone = Zone(
        center=chosen.location,
        cells=[],
        effect=Effect(
            instance_id=frame.id,
            definition_id=ANCHOR,
            source_id=frame.actor_id,
            spell_id=SPELL,
            spell_rank=frame.slot,
            dc=state.creatures[frame.actor_id].spell_dc,
            option=chosen.id,
            skill=mode,
            path_power=kind.strip().casefold(),
            spell_source_point=frame.spell_source_point,
            spell_source_altitude=frame.spell_source_altitude,
        ),
    )
    state.zones.append(zone)
    ctx.emit("zone", frame, definition_id=ANCHOR, point=chosen.location.model_dump())
    for unit in state.creatures.values():
        resolve(ctx, frame, unit, zone)


def moved(ctx, frame, unit):
    for zone in list(ctx.state.zones):
        if zone.effect.definition_id != ANCHOR:
            continue
        for target in (
            ctx.state.creatures.values() if unit.id == zone.effect.option else (unit,)
        ):
            resolve(ctx, frame, target, zone)


def influenced(state, unit):
    from .protection import inside, suppressed

    for zone in state.zones:
        if (
            zone.effect.definition_id == ANCHOR
            and (effect := subject_effect(unit, zone))
            and effect.definition_id in {AVOID, APPROACH}
        ):
            condition = "frightened" if effect.definition_id == AVOID else "charmed"
            if (
                (anchor := anchor_position(state, zone))
                and not inside(state, *anchor)
                and not immune(state, unit, condition)
                and not suppressed(unit, effect)
            ):
                yield zone, effect, anchor


def compelled_turn(ctx, frame, unit):
    moved(ctx, frame, unit)
    if disabled(unit):
        return False
    state = ctx.state
    for _, effect, anchor in influenced(state, unit):

        def distance(point):
            return at_distance(state, point, anchor[0], unit.altitude, anchor[1])

        away = effect.definition_id == AVOID
        path_choices = movement_routes(
            state,
            unit,
            unit.movement,
            avoid_hazards=True,
            can_step=lambda a, b: (
                distance(b) >= distance(a) if away else distance(b) <= distance(a)
            ),
        )
        candidates = [
            (cost, path)
            for cost, path in path_choices.values()
            if (
                distance(path[-1]) > distance(unit.location)
                if away
                else distance(unit.location) > 5
                and distance(path[-1]) < distance(unit.location)
            )
        ]
        if candidates:
            _, path = min(
                candidates,
                key=lambda item: ((-1 if away else 1) * distance(item[1][-1]), item[0]),
            )
            state.pending = PendingAction(
                action_id="core.move",
                frame=MoveFrame(
                    id=frame.id + ":compelled", actor_id=unit.id, path=path
                ),
            )
            return True
    return False


def check_step(state, unit, start, end, altitude):
    for _, effect, anchor in influenced(state, unit):
        if effect.definition_id != APPROACH:
            continue
        before = at_distance(state, start, anchor[0], unit.altitude, anchor[1])
        after = at_distance(state, end, anchor[0], altitude, anchor[1])
        if before <= 5 and after > before:
            raise ValueError("关怀术期间不能主动远离身边的受术对象")


def charmed_by(state, unit, source_id):
    return any(
        effect.definition_id == APPROACH and zone.effect.option == source_id
        for zone, effect, _ in influenced(state, unit)
    )


def recover(ctx, frame, unit, *, attacker=None):
    for zone, effect, anchor in list(influenced(ctx.state, unit)):
        if (
            attacker is None
            and within(ctx.state, unit, anchor)
            or attacker is not None
            and not (
                effect.definition_id == APPROACH and zone.effect.option == attacker
            )
        ):
            continue
        cast = continuing_effect(frame, zone.effect)
        if save(ctx, cast, unit, "wis", effect.dc, spell=True):
            clear_matching(ctx, cast, unit, lambda e: e is effect)
            buff(ctx, cast, unit, PROTECTED, seconds=60, option=zone.effect.instance_id)


ACTIONS = (
    Spell(
        SPELL,
        8,
        target,
        cast,
        long_cast=True,
        traits=SpellTraits(save=True, duration=864000),
    ).action(),
)
BUFFS = tuple(
    Buff(key, "spell:antipathy-sympathy") for key in (AVOID, APPROACH, PROTECTED)
)
