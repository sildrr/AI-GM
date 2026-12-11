"""Persistent spherical hazards with per-turn exposure limits."""

from .spells.level_05.control import save_damage
from dataclasses import dataclass

from app.battlefield import center, neighbors

from .area_spells import area_creatures, make_area
from .casting import Spell, spell_damage
from .effects import effect_expiry, save
from .geometry import cell_at, separated
from .metamagic import SpellTraits, continuing_effect, duration_for, validate_save_targets
from .registry import Buff
from .state import Effect, Position, Zone

CLOUDKILL = "spell.cloudkill"
PLAGUE = "spell.insect-plague"
INCENDIARY = "spell.incendiary-cloud"
CLOUDKILL_ZONE = CLOUDKILL + ".zone"
PLAGUE_ZONE = PLAGUE + ".zone"
INCENDIARY_ZONE = INCENDIARY + ".zone"
HEAVY_CLOUDS = {CLOUDKILL_ZONE, INCENDIARY_ZONE}
ZONE_DAMAGE = {
    CLOUDKILL_ZONE: ("con", 8, "poison"),
    PLAGUE_ZONE: ("con", 10, "piercing"),
    INCENDIARY_ZONE: ("dex", 8, "fire"),
}


def vector(start, finish):
    origin, destination = center(start.model_dump()), center(finish.model_dump())
    return destination["x"] - origin["x"], destination["y"] - origin["y"]


def projection(step, direction):
    return step[0] * direction[0] + step[1] * direction[1]


def direction_for(ctx, frame):
    if not frame.companion_point or not cell_at(ctx.state, frame.companion_point):
        raise ValueError("焚云术需要指定扩散方向")
    direction = vector(frame.point, frame.companion_point)
    caster = ctx.state.creatures[frame.actor_id]
    outward = vector(caster.location, frame.point)
    if not any(direction) or (any(outward) and projection(direction, outward) <= 0):
        raise ValueError("焚云术的移动方向须远离施法者")
    return list(direction)


@dataclass(frozen=True)
class Cloud:
    spell: str
    rank: int
    cast_range: int
    duration: int
    dice: int
    scales: bool = False

    @property
    def key(self):
        return self.spell + ".zone"

    def area(self, ctx, frame):
        area = make_area(ctx, frame, "sphere", 20, self.cast_range)
        if self.spell == INCENDIARY:
            direction_for(ctx, frame)
        validate_save_targets(frame, (unit.id for unit in area_creatures(ctx.state, area)))
        return area

    def cast(self, ctx, frame):
        self.area(ctx, frame)
        caster = ctx.state.creatures[frame.actor_id]
        zone = Zone(
            center=frame.point, radius=20, cells=[],
            damage_dice=self.dice + (frame.slot - self.rank if self.scales else 0),
            effect=Effect(
                instance_id=frame.id, definition_id=self.key, spell_id=self.spell,
                spell_rank=frame.slot, source_id=caster.id, concentration_id=frame.id,
                dc=caster.spell_dc, metamagic=frame.metamagic,
                expires_round=effect_expiry(ctx.state, duration_for(frame, self.duration)),
                direction=direction_for(ctx, frame) if self.spell == INCENDIARY else None,
            ),
        )
        update_cells(ctx.state, zone)
        ctx.state.zones.append(zone)
        ctx.emit("zone", frame, definition_id=self.key, point=zone.center.model_dump())
        for unit in tuple(ctx.state.creatures.values()):
            if contains(ctx.state, zone, unit.location, unit.altitude):
                expose(ctx, frame, zone, unit)

    def action(self):
        return Spell(
            self.spell, self.rank, self.area, self.cast, concentration=True,
            traits=SpellTraits(save=True, duration=self.duration, damage=frozenset({ZONE_DAMAGE[self.key][2]})),
            preview_area=self.preview_area,
        ).action()

    def preview_area(self, ctx, frame):
        from .spells.level_03.hazards import ground_cells

        make_area(ctx, frame, "sphere", 20, self.cast_range)
        return ground_cells(ctx.state, frame.point)

    def effect(self):
        return Buff(self.key, self.spell.replace(".", ":", 1))


def update_cells(state, zone):
    from .spells.level_03.hazards import ground_cells

    zone.cells = ground_cells(state, zone.center, zone.radius)


def contains(state, zone, point, altitude):
    from .spells.level_03.hazards import contains as sphere_contains

    return sphere_contains(state, zone, point, altitude)


def expose(ctx, frame, zone, unit):
    key = f"cloud-exposure:{zone.effect.instance_id}:{unit.id}"
    if (
        zone not in ctx.state.zones or not unit.hp or unit.banished
        or key in ctx.state.used_this_turn
    ):
        return
    ctx.state.used_this_turn.append(key)
    cast = continuing_effect(frame, zone.effect)
    ability, sides, kind = ZONE_DAMAGE[zone.effect.definition_id]
    passed = save(ctx, cast, unit, ability, zone.effect.dc, spell=True)
    amount = spell_damage(ctx, cast, [sides] * zone.damage_dice, "cloud_exposure", empower=False)
    damage = save_damage(ctx, unit, passed, amount, dex=ability == "dex", frame=cast)
    ctx.damage(cast, unit, damage, damage_type=kind, spell=True)


def trigger(ctx, frame, unit, previous=None):
    for zone in list(ctx.state.zones):
        if (
            zone.effect.definition_id in ZONE_DAMAGE
            and contains(ctx.state, zone, unit.location, unit.altitude)
            and (previous is None or not contains(ctx.state, zone, *previous))
        ):
            expose(ctx, frame, zone, unit)


def plague_obscures(state, point, altitude):
    return any(
        zone.effect.definition_id == PLAGUE_ZONE and contains(state, zone, point, altitude)
        for zone in state.zones
    )


def drift(ctx, frame, caster):
    state = ctx.state
    for zone in list(state.zones):
        if zone not in state.zones or zone.effect.source_id != caster.id or zone.effect.definition_id not in HEAVY_CLOUDS:
            continue
        direction = zone.effect.direction or vector(caster.location, zone.center)
        if not any(direction):
            direction = (1, 0)
        for _ in range(2):
            if zone not in state.zones:
                break
            next_point = max(
                (Position.model_validate(raw) for raw in neighbors(zone.center.model_dump())),
                key=lambda point: projection(vector(zone.center, point), direction),
            )
            if not cell_at(state, next_point) or separated(state, zone.center, next_point):
                break
            previous = zone.model_copy()
            zone.center = next_point
            update_cells(state, zone)
            ctx.emit("zone_moved", frame, definition_id=zone.effect.definition_id, point=next_point.model_dump())
            for unit in tuple(state.creatures.values()):
                if contains(state, zone, unit.location, unit.altitude) and not contains(
                    state, previous, unit.location, unit.altitude
                ):
                    expose(ctx, frame, zone, unit)
