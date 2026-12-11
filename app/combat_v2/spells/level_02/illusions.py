"""Level 2 spell illusions."""

from __future__ import annotations

from ... import wizard
from ...casting import Spell, check_self, targets
from ...effects import BLINDED, buff, clear_matching, has
from ...registry import Buff
from ...metamagic import SpellTraits

MIRROR = "spell.mirror-image"
DUPLICATES = MIRROR + ".duplicates"


def mirror(ctx, frame):
    buff(
        ctx,
        frame,
        ctx.state.creatures[frame.actor_id],
        DUPLICATES,
        seconds=60,
        option="3",
    )


def redirect(ctx, frame, attacker, target):
    effect = next((row for row in target.buff if row.definition_id == DUPLICATES), None)
    if (
        not effect
        or not frame.hit
        or has(attacker, BLINDED)
        or attacker.blindsight
        or attacker.true_sight
    ):
        return False
    from ...warlock import WITCH, invoked
    from ...wizard import TRUE_SIGHT

    if invoked(attacker, WITCH) or has(attacker, TRUE_SIGHT):
        return False
    count = int(effect.option)
    if max(ctx.roll(frame, 6, DUPLICATES) for _ in range(count)) < 3:
        return False
    if count == 1:
        clear_matching(ctx, frame, target, lambda row: row is effect)
    else:
        effect.option = str(count - 1)
    ctx.emit("mirror_image", frame, target=target.id, remaining=count - 1)
    return True


def cast_see(ctx, frame):
    buff(
        ctx,
        frame,
        ctx.state.creatures[frame.actor_id],
        wizard.SEE_INVISIBLE,
        seconds=3600,
    )


def cast_invisible(ctx, frame):
    for unit in targets(
        ctx, frame, 5, willing=True, maximum=frame.slot - 1, requires_sight=False
    ):
        buff(ctx, frame, unit, wizard.INVISIBLE, seconds=3600, concentration=True)


ACTIONS = (
    Spell(MIRROR, 2, check_self, mirror).action(),
    Spell("spell.see-invisibility", 2, check_self, cast_see).action(),
    Spell(
        "spell.invisibility",
        2,
        lambda c, f: targets(
            c, f, 5, willing=True, maximum=f.slot - 1, requires_sight=False
        ),
        cast_invisible,
        concentration=True,
    ).action(),
)

BUFFS = (Buff(DUPLICATES, "spell:mirror-image"),)


BLUR = "spell.blur.effect"


def blur(ctx, frame):
    buff(
        ctx,
        frame,
        ctx.state.creatures[frame.actor_id],
        BLUR,
        seconds=60,
        concentration=True,
    )


def blurred_against(state, attacker, defender):
    from ...geometry import at_distance
    from ...warlock import WITCH, invoked
    from ...wizard import TRUE_SIGHT

    if not has(defender, BLUR):
        return False
    distance = at_distance(
        state,
        attacker.location,
        defender.location,
        attacker.altitude,
        defender.altitude,
    )
    special = max(
        attacker.blindsight,
        attacker.true_sight,
        120 if has(attacker, TRUE_SIGHT) else 0,
        30 if invoked(attacker, WITCH) else 0,
    )
    return not special or distance > special


ACTIONS += (
    Spell(
        "spell.blur",
        2,
        check_self,
        blur,
        concentration=True,
        traits=SpellTraits(range_kind="self", duration=60),
    ).action(),
)
BUFFS += (Buff(BLUR, "spell:blur"),)
