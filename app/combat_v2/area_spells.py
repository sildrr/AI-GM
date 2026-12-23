"""Shared area geometry and saving-throw resolution."""

from __future__ import annotations

from .spells.level_05.control import save_damage
from collections.abc import Callable
from dataclasses import dataclass
from math import dist, hypot
from typing import Literal

from .casting import Spell, spell_damage
from .effects import BLINDED, buff, save
from .geometry import sees_creature, separated, world_position
from .registry import AreaRule
from .state import Position
from .wizard import potent_cantrip, school

SCULPT = "wizard.evoker.sculpt_spells"


@dataclass(frozen=True)
class Area:
    shape: Literal["cone", "line", "sphere", "cube", "facing_cube", "cylinder"]
    size: int
    origin: Position
    position: tuple[float, float, float]
    direction: tuple[float, float, float] | None = None
    height: int = 40

    def contains(self, point):
        offset = tuple(value - origin for value, origin in zip(point, self.position))
        if self.shape == "sphere":
            return dist(point, self.position) <= self.size + 1e-6
        if self.shape == "cylinder":
            x, y, z = offset
            return hypot(x, y) <= self.size + 1e-6 and 0 <= z <= self.height
        if self.shape == "cube":
            x, y, z = offset
            return (
                abs(x) <= self.size / 2
                and abs(y) <= self.size / 2
                and 0 <= z < self.size
            )
        along = sum(a * b for a, b in zip(offset, self.direction))
        if self.shape == "facing_cube":
            x, y, z = offset
            dx, dy, _ = self.direction
            return (
                1e-6 < along <= self.size + 1e-6
                and abs(x * dy - y * dx) <= self.size / 2
                and abs(z) <= self.size / 2
            )
        if not 1e-6 < along <= self.size + 1e-6:
            return False
        sideways = hypot(
            *(value - axis * along for value, axis in zip(offset, self.direction))
        )
        width = along if self.shape == "cone" else 5
        return sideways <= width / 2 + 1e-6

    def reaches(self, state, position, altitude=0, *, object_id=None):
        from .spells.level_06.walls import THORNS, crosses_type

        end = world_position(state, position, altitude)
        return self.contains(end) and not (
            separated(state, self.origin, position, exclude_object=object_id)
            or crosses_type(state, THORNS, self.position, end)
        )


def area_cells(state, *areas):
    return [
        cell.location for cell in state.cells
        if any(area.reaches(state, cell.location) for area in areas)
    ]


def make_area(ctx, frame, shape, size, cast_range=60):
    from .warlock import spell_origin, spell_range

    unit = ctx.state.creatures[frame.actor_id]
    caster = spell_origin(ctx, frame, unit)
    from .metamagic import range_for

    cast_range = range_for(frame, spell_range(unit, frame.spell_id, cast_range))
    if not frame.point or frame.targets:
        raise ValueError(
            "Select an area point or direction; targets are determined by the area"
        )
    aim = world_position(ctx.state, frame.point)
    start = world_position(ctx.state, caster.location, caster.altitude)
    if shape in {"cone", "line"}:
        length = dist(start, aim)
        if length < 1e-6:
            raise ValueError("Select a direction away from the caster")
        direction = tuple((b - a) / length for a, b in zip(start, aim))
        return Area(shape, size, caster.location, start, direction)
    if dist(start, aim) > cast_range + 1e-6 or separated(
        ctx.state, caster.location, frame.point
    ):
        raise ValueError("Area point is out of range or blocked")
    return Area(shape, size, frame.point, aim)


def area_creatures(state, area):
    return [
        state.creatures[key]
        for key in state.order
        if state.creatures[key].hp
        and not state.creatures[key].banished
        and area.reaches(
            state, state.creatures[key].location, state.creatures[key].altitude
        )
    ]


def can_sculpt(caster):
    return SCULPT in caster.feature or school(caster, "evoker", 6)


def validate_sculpt(ctx, frame, creatures):
    caster = ctx.state.creatures[frame.actor_id]
    if not can_sculpt(caster):
        raise ValueError("Caster has not unlocked Sculpt Spells")
    ids = set(frame.protected)
    if len(ids) != len(frame.protected) or len(ids) > 1 + frame.slot:
        raise ValueError("Invalid Sculpt Spells target count")
    eligible = {
        target.id
        for target in creatures
        if target.id != caster.id and sees_creature(ctx.state, caster, target)
    }
    if not ids <= eligible:
        raise ValueError(
            "Sculpt Spells requires visible creatures in the area other than the caster"
        )


SCULPT_RULE = AreaRule(SCULPT, "feature:evoker-6-sculpt-spells", validate_sculpt)


@dataclass(frozen=True)
class Burst:
    spell_id: str
    rank: int
    shape: Literal["cone", "line", "sphere", "cylinder"]
    size: int
    ability: str
    dice: int = 0
    sides: int = 6
    damage_type: str | None = None
    sculptable: bool = False
    cast_range: int = 60
    ignites_objects: bool = False
    ignites_magical_objects: bool = True
    damages_objects: bool = False
    disadvantaged_creature_type: str | None = None
    dice_per_slot: int = 1
    secondary_damage: tuple[str, int, int, int] | None = None
    on_failed_save: Callable | None = None
    on_area: Callable | None = None
    area_points_limit: int = 0

    def area_for(self, ctx, frame):
        return make_area(ctx, frame, self.shape, self.size, self.cast_range)

    def preview_area(self, ctx, frame):
        return self.area_for(ctx, frame)

    def creatures_for(self, ctx, frame, area):
        return area_creatures(ctx.state, area)

    def secondary_for(self, frame):
        return self.secondary_damage

    def validate(self, ctx, frame):
        area = self.area_for(ctx, frame)
        creatures = self.creatures_for(ctx, frame, area)
        from .metamagic import validate_save_targets

        validate_save_targets(
            frame, (unit.id for unit in creatures)
        )
        if frame.protected:
            rule = ctx.registry.area_rules.get(SCULPT)
            if rule is None:
                raise ValueError("Sculpt Spells is not installed")
            rule.validate(ctx, frame, creatures)

    def resolve(self, ctx, frame):
        area = self.area_for(ctx, frame)
        caster = ctx.state.creatures[frame.actor_id]
        creatures = self.creatures_for(ctx, frame, area)
        from .rogue_paths import theft

        theft(ctx, frame, creatures)
        protected = set(frame.protected) | set(frame.rogue_spell_protected)

        objects = [
            obj
            for obj in ctx.state.objects.values()
            if obj.carried_by is None
            and obj.condition != "destroyed"
            and obj.hp != 0
            and area.reaches(ctx.state, obj.location, object_id=obj.id)
        ]
        damage_objects = [
            obj
            for obj in objects
            if self.damages_objects and not obj.magical and obj.hp is not None
        ]
        amount = 0
        if self.dice and (
            any(unit.id not in protected for unit in creatures) or damage_objects
        ):
            count = (
                self.dice + (frame.slot - self.rank) * self.dice_per_slot
                if self.rank
                else 1
                + sum(
                    sum(caster.classes.values()) >= threshold
                    for threshold in (5, 11, 17)
                )
            )
            amount = max(
                0, spell_damage(ctx, frame, [self.sides] * count, "area_damage", damage_kind=self.damage_type)
            )
        if amount and self.damage_type:
            from .metamagic import damage_type
            from .sorcerer import affinity_damage

            amount = affinity_damage(
                ctx, frame, caster, damage_type(ctx, frame, self.damage_type), amount
            )
        from .bard import cutting_shared

        extra = []
        secondary_damage = self.secondary_for(frame)
        if secondary_damage and (
            any(unit.id not in protected for unit in creatures) or damage_objects
        ):
            from .metamagic import damage_type
            from .sorcerer import affinity_damage

            kind, count, sides, dice_per_slot = secondary_damage
            count += (frame.slot - self.rank) * dice_per_slot
            secondary = spell_damage(ctx, frame, [sides] * count, "area_damage", empower=False, damage_kind=kind)
            kind = damage_type(ctx, frame, kind)
            secondary = affinity_damage(ctx, frame, caster, kind, secondary)
            extra.append((kind, secondary))
        total = amount + sum(value for _, value in extra)
        reduction = total - cutting_shared(ctx, frame, caster, total)
        extra = [
            (kind, max(0, value - max(0, reduction - amount))) for kind, value in extra
        ]
        amount = max(0, amount - reduction)
        ctx.emit(
            "area",
            frame,
            spell=self.spell_id,
            shape=area.shape,
            cells=[point.model_dump() for point in area_cells(ctx.state, area)],
            targets=[unit.id for unit in creatures],
            protected=frame.protected,
        )
        from .bard_colleges import evasion_users

        half = self.rank or potent_cantrip(caster, self.spell_id)
        dancers = (
            evasion_users(
                ctx, frame, [unit for unit in creatures if unit.id not in protected]
            )
            if self.damage_type and self.ability == "dex" and half
            else set()
        )
        saves = []
        for unit in creatures:
            if unit.id in protected:
                if unit.id in frame.protected:
                    ctx.emit("sculpted", frame, target=unit.id, success=True)
                continue
            success = save(
                ctx,
                frame,
                unit,
                self.ability,
                caster.spell_dc,
                disadvantage=bool(self.disadvantaged_creature_type)
                and unit.creature_type == self.disadvantaged_creature_type,
                spell=True,
            )
            saves.append((unit, success))
        for unit, success in saves:
            if self.damage_type:
                from .feats import shield_interpose

                if (
                    half and success and self.ability == "dex"
                    and unit.id not in dancers
                    and any(
                        save_damage(ctx, unit, success, value, dex=True)
                        for value in [amount, *(value for _, value in extra)]
                    )
                    and shield_interpose(ctx, frame, unit)
                ):
                    continue

                def after_save(value):
                    if unit.id in dancers:
                        return 0 if success else value // 2
                    if half:
                        return save_damage(ctx, unit, success, value, dex=self.ability == "dex")
                    return 0 if success else value

                damage = after_save(amount)
                supplemental = [(kind, after_save(value)) for kind, value in extra]
                if damage or any(value for _, value in supplemental):
                    ctx.damage(
                        frame, unit, damage, damage_type=self.damage_type,
                        extra=supplemental, spell=True,
                    )
                if not success and unit.hp and self.on_failed_save:
                    self.on_failed_save(ctx, frame, unit)
            elif not success:
                buff(ctx, frame, unit, BLINDED, until_next_source_end=True)
        if self.ignites_objects:
            from .spells.level_02.terrain import ignite_web_at

            for cell in ctx.state.cells:
                if area.reaches(ctx.state, cell.location):
                    ignite_web_at(ctx, frame, cell.location)
            for obj in objects:
                if obj.flammable and not obj.burning and (self.ignites_magical_objects or not obj.magical):
                    obj.burning = True
                    ctx.emit("ignite", frame, target=obj.id)
        for obj in damage_objects:
            for kind, value in [(self.damage_type, amount), *extra]:
                if value:
                    ctx.damage_object(frame, obj, value, kind)
        if self.on_area:
            self.on_area(ctx, frame, area)

    def action(self):
        return Spell(
            self.spell_id,
            self.rank,
            self.validate,
            self.resolve,
            sculptable=self.sculptable,
            preview_area=self.preview_area,
            area_points_limit=self.area_points_limit,
        ).action()


BARRAGE = "spell.conjure-barrage"
VOLLEY = "spell.conjure-volley"


def ranged_area(ctx, frame):
    from math import hypot

    caster = ctx.state.creatures[frame.actor_id]
    if frame.spell_id == BARRAGE:
        area = make_area(ctx, frame.model_copy(update={"targets": []}), "cone", 60)
        candidates = area_creatures(ctx.state, area)
    else:
        from .casting import point_target

        point_target(ctx, frame, 150)
        ox, oy, oz = world_position(ctx.state, frame.point)
        candidates = []
        for unit in ctx.state.creatures.values():
            x, y, z = world_position(ctx.state, unit.location, unit.altitude)
            if (
                unit.hp
                and not unit.banished
                and hypot(x - ox, y - oy) <= 40
                and 0 <= z - oz <= 20
            ):
                candidates.append(unit)
    eligible = {
        unit.id: unit for unit in candidates if sees_creature(ctx.state, caster, unit)
    }
    if (
        not frame.targets
        or len(set(frame.targets)) != len(frame.targets)
        or any(key not in eligible for key in frame.targets)
    ):
        raise ValueError("请选择区域内可见的不同生物")
    return [eligible[key] for key in frame.targets]


def cast_ranged_area(ctx, frame):
    caster = ctx.state.creatures[frame.actor_id]
    victims = ranged_area(ctx, frame)
    count = 5 + frame.slot - 3 if frame.spell_id == BARRAGE else 8
    damage = spell_damage(ctx, frame, [8] * count, frame.spell_id)
    for target in victims:
        half = save(ctx, frame, target, "dex", caster.spell_dc, spell=True)
        ctx.damage(
            frame,
            target,
            save_damage(ctx, target, half, damage, dex=True, frame=frame),
            damage_type="force",
            spell=True,
        )
