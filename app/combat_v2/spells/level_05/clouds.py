"""Cloudkill and Insect Plague."""

from ...cloud_zones import CLOUDKILL, PLAGUE, Cloud

CLOUDS = (
    Cloud(CLOUDKILL, 5, 120, 600, 5, scales=True),
    Cloud(PLAGUE, 5, 300, 600, 4, scales=True),
)
ACTIONS = tuple(cloud.action() for cloud in CLOUDS)
BUFFS = tuple(cloud.effect() for cloud in CLOUDS)
