"""Incendiary Cloud."""

from ...cloud_zones import INCENDIARY, Cloud

CLOUD = Cloud(INCENDIARY, 8, 150, 60, 10)
ACTIONS = (CLOUD.action(),)
BUFFS = (CLOUD.effect(),)
