"""Meteor Swarm's simultaneous impact areas."""

from dataclasses import dataclass

from ...area_spells import Burst, make_area
from ...geometry import visible
from ...warlock import spell_origin

METEOR = "spell.meteor-swarm"


@dataclass(frozen=True)
class ImpactAreas:
    areas: tuple
    shape = "sphere"

    def reaches(self, state, point, altitude=0, *, object_id=None):
        return any(area.reaches(state, point, altitude, object_id=object_id) for area in self.areas)


class MeteorSwarm(Burst):
    def area_for(self, ctx, frame):
        return self.impacts(ctx, frame, minimum=4)

    def preview_area(self, ctx, frame):
        return self.impacts(ctx, frame, minimum=1)

    def impacts(self, ctx, frame, *, minimum):
        points = frame.area_points
        if frame.point or frame.targets or not minimum <= len(points) <= 4 or len({point.key() for point in points}) != len(points):
            raise ValueError("流星爆需要四个不同的落点")
        caster = ctx.state.creatures[frame.actor_id]
        origin = spell_origin(ctx, frame, caster)
        areas = []
        for point in points:
            aimed = frame.model_copy(update={"point": point})
            areas.append(make_area(ctx, aimed, self.shape, self.size, self.cast_range))
            if not visible(ctx.state, caster if frame.through_duplicate else origin, point):
                raise ValueError("流星爆的落点必须可见")
        return ImpactAreas(tuple(areas))


ACTIONS = (
    MeteorSwarm(
        METEOR, 9, "sphere", 40, "dex", 20, 6, "fire",
        cast_range=5280, sculptable=True, ignites_objects=True, ignites_magical_objects=False,
        damages_objects=True, secondary_damage=("bludgeoning", 20, 6, 0),
        area_points_limit=4,
    ).action(),
)
