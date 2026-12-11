"""Cantrip areas."""

from __future__ import annotations

from ...area_spells import Burst

ACTIONS = (
    Burst(
        "spell.acid-splash", 0, "sphere", 5, "dex", 1, 6, "acid", sculptable=True
    ).action(),
)
