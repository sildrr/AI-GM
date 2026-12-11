"""Level 3 spell areas."""

from __future__ import annotations

from ...area_spells import BARRAGE, Burst, cast_ranged_area, ranged_area
from ...casting import Spell

ACTIONS = (
    Burst(
        "spell.fireball",
        3,
        "sphere",
        20,
        "dex",
        8,
        6,
        "fire",
        sculptable=True,
        cast_range=150,
        ignites_objects=True,
    ).action(),
    Burst(
        "spell.lightning-bolt",
        3,
        "line",
        100,
        "dex",
        8,
        6,
        "lightning",
        sculptable=True,
    ).action(),
    Spell(BARRAGE, 3, ranged_area, cast_ranged_area).action(),
)
