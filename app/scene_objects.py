"""Measured scene geometry, shared by physical spell effects and psionics."""

from typing import Annotated
from pydantic import Field
from .rule_contract import Contract


class Dimensions(Contract):
    x_ft: Annotated[float, Field(gt=0, le=1000, allow_inf_nan=False)]
    y_ft: Annotated[float, Field(gt=0, le=1000, allow_inf_nan=False)]
    z_ft: Annotated[float, Field(gt=0, le=1000, allow_inf_nan=False)]


def corners(room, obj, position=None, elevation_ft=None):
    from . import battlefield as grid
    from itertools import product

    dims = Dimensions.model_validate(obj.get("dimensions_ft"))
    point = position or obj["position"]
    center = grid.center(point)
    base = obj.get("elevation_ft", grid.elevation(room["combat"]["map"], point)) if elevation_ft is None else elevation_ft
    return [[center["x"] + sx * dims.x_ft / 2, center["y"] + sy * dims.y_ft / 2, base + sz * dims.z_ft]
            for sx, sy, sz in product((-1, 1), (-1, 1), (0, 1))]
