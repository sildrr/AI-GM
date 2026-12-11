"""Sunburst's blinding light and dispelling of magical darkness."""

from ...area_spells import Burst
from ...effects import BLINDED, buff, clear_matching, drop_concentration, has_concentration_effect, save
from ...geometry import at_distance, object_position, separated
from ...metamagic import continuing_effect
from ...paladin import immune
from ..level_02.areas import MAGICAL_DARKNESS
from ..level_03.fey import FEY_DARKNESS
from ..level_03.hazards import DARK, contains

SUNBURST = "spell.sunburst"


def blind(ctx, frame, unit):
    if not immune(ctx.state, unit, "blinded"):
        caster = ctx.state.creatures[frame.actor_id]
        buff(ctx, frame, unit, BLINDED, seconds=60, dc=caster.spell_dc)


def overlaps_darkness(state, area, zone):
    key = zone.effect.definition_id
    if key == FEY_DARKNESS:
        return any(area.reaches(state, point) for point in zone.cells)
    if key == DARK:
        return area.reaches(state, zone.center, zone.altitude) or any(
            area.reaches(state, cell.location) and contains(state, zone, cell.location, 0)
            for cell in state.cells
        )
    if key != MAGICAL_DARKNESS:
        return False
    obj = state.objects.get(zone.effect.option)
    origin, altitude = object_position(state, obj) if obj else (zone.center, 0)
    if origin is None:
        return False
    return (
        at_distance(state, area.origin, origin, 0, altitude) <= area.size + 15
        and not separated(state, area.origin, origin, exclude_object=obj.id if obj else None)
    )


def dispel_darkness(ctx, frame, area):
    for zone in list(ctx.state.zones):
        if zone not in ctx.state.zones or not overlaps_darkness(ctx.state, area, zone):
            continue
        ctx.state.zones.remove(zone)
        effect = zone.effect
        owner = ctx.state.creatures.get(effect.source_id)
        if (
            owner and owner.concentration and owner.concentration == effect.concentration_id
            and not has_concentration_effect(ctx.state, owner.concentration)
        ):
            drop_concentration(ctx, frame, owner)
        ctx.emit("zone_dispelled", frame, definition_id=effect.definition_id, effect_id=effect.instance_id)


def end_turn(ctx, frame, unit):
    if not unit.hp or unit.banished:
        return
    for effect in list(unit.buff):
        if effect.spell_id == SUNBURST and effect.definition_id == BLINDED and save(
            ctx, continuing_effect(frame, effect), unit, "con", effect.dc, spell=True, condition="blinded"
        ):
            clear_matching(ctx, frame, unit, lambda row: row.instance_id == effect.instance_id)


ACTIONS = (
    Burst(
        SUNBURST, 8, "sphere", 60, "con", 12, 6, "radiant", cast_range=150,
        sculptable=True, dice_per_slot=0, on_failed_save=blind, on_area=dispel_darkness,
    ).action(),
)
