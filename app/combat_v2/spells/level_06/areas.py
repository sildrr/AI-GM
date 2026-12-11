"""Sixth-level instantaneous area spells."""

from ...area_spells import Burst


ACTIONS = (
    Burst(
        "spell.circle-of-death", 6, "sphere", 60, "con", 8, 8, "necrotic",
        cast_range=150, dice_per_slot=2,
    ).action(),
)
