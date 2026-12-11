"""Stationary Globe of Invulnerability and its spell-effect boundary."""

from ...casting import Spell, check_self
from ...effects import effect_expiry
from ...geometry import at_distance, object_position
from ...metamagic import SpellTraits, duration_for
from ...state import BattleObject
from ..level_03.conjurations import zone_for

SPELL = "spell.globe-of-invulnerability"
GLOBE = SPELL + ".zone"


def inside(state, zone, point, altitude):
    return at_distance(state, zone.center, point, zone.altitude, altitude) <= 10


def create(ctx, frame):
    caster = ctx.state.creatures[frame.actor_id]
    zone = zone_for(ctx, frame, GLOBE, caster.location, altitude=caster.altitude)
    zone.effect.expires_round = effect_expiry(ctx.state, duration_for(frame, 60))
    zone.cells = [
        cell.location
        for cell in ctx.state.cells
        if inside(ctx.state, zone, cell.location, caster.altitude)
    ]


def blocked(ctx, frame, target):
    state = ctx.state
    barriers = [zone for zone in state.zones if zone.effect.definition_id == GLOBE]
    if not barriers:
        return False
    rank = getattr(frame, "slot", None) or getattr(frame, "spell_rank", None) or 0
    origin = getattr(frame, "spell_source_point", None)
    altitude = getattr(frame, "spell_source_altitude", 0)
    if origin is None:
        source = state.creatures.get(frame.actor_id)
        if source is None:
            return False
        origin, altitude = source.location, source.altitude
    point, height = (
        object_position(state, target)
        if isinstance(target, BattleObject)
        else (target.location, target.altitude)
    )
    return any(
        rank < zone.effect.spell_rank
        and inside(state, zone, point, height)
        and not inside(state, zone, origin, altitude)
        for zone in barriers
    )


ACTIONS = (
    Spell(
        SPELL,
        6,
        check_self,
        create,
        concentration=True,
        traits=SpellTraits(range_kind="self", duration=60),
    ).action(),
)
