"""Circle of Power and Dominate Person."""

from ...actions import actor_for
from ...casting import Spell, check_self
from ...domination import DOMINATED, PERSON as DOMINATE, cast, target
from ...effects import buff
from ...metamagic import SpellTraits
from ...registry import Buff
from ..level_04.protection import aura_source

CIRCLE = "spell.circle-of-power"
POWER = CIRCLE + ".aura"


def circle(ctx, frame):
    buff(ctx, frame, actor_for(ctx, frame), POWER, seconds=600, concentration=True)


def protected_by_circle(ctx, unit):
    return aura_source(ctx.state, unit, POWER) is not None


def save_damage(ctx, unit, passed, amount, *, dex=False, frame=None):
    """Damage from a magical effect that normally deals half on a successful save."""
    if passed and protected_by_circle(ctx, unit):
        return 0
    if dex:
        from ...monk import evasion

        damage = evasion(unit, passed, amount)
        if passed and damage and frame is not None:
            from ...feats import shield_interpose

            if shield_interpose(ctx, frame, unit):
                return 0
        return damage
    return amount // 2 if passed else amount


ACTIONS = (
    Spell(
        CIRCLE,
        5,
        check_self,
        circle,
        concentration=True,
        traits=SpellTraits(range_kind="self", duration=600),
    ).action(),
    Spell(
        DOMINATE,
        5,
        lambda ctx, frame: target(ctx, frame, humanoid=True),
        cast,
        concentration=True,
        traits=SpellTraits(save=True, duration=60),
    ).action(),
)
BUFFS = (Buff(POWER, "spell:circle-of-power"), Buff(DOMINATED, "spell:dominate-person"))
