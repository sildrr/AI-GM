"""Level 5 spell effects."""

from __future__ import annotations

from ...casting import Spell, targets
from ...cleric import heal_spell_targets
from ...effects import clear_matching
from ...geometry import at_distance, separated
from ...metamagic import SpellTraits
from ...warlock import spell_origin
from ..level_02.conditions import paralyze

HOLD_MONSTER = "spell.hold-monster"
RESTORE = "spell.greater-restoration"


def mass_targets(ctx, frame):
    from ...warlock import spell_origin
    from ...geometry import cell_at, visible

    owner = ctx.state.creatures[frame.actor_id]
    source = spell_origin(ctx, frame, owner)
    if (
        not frame.point
        or not cell_at(ctx.state, frame.point)
        or at_distance(ctx.state, source.location, frame.point, source.altitude) > 60
        or not visible(
            ctx.state, owner if frame.through_duplicate else source, frame.point
        )
        or not 1 <= len(set(frame.targets)) == len(frame.targets) <= 6
    ):
        raise ValueError("请选择施法范围内一点及效应范围内至多六名生物")
    result = []
    for key in frame.targets:
        target = ctx.state.creatures.get(key)
        if (
            not target
            or target.banished
            or target.dead
            or at_distance(ctx.state, frame.point, target.location, 0, target.altitude)
            > 30
            or separated(ctx.state, frame.point, target.location)
        ):
            raise ValueError("该目标不在治疗区域")
        result.append(target)
    return result


def mass_cure(ctx, frame):
    heal_spell_targets(
        ctx,
        frame,
        ctx.state.creatures[frame.actor_id],
        mass_targets(ctx, frame),
        frame.slot,
        8,
    )


def hold_targets(ctx, frame):
    return targets(ctx, frame, 90, maximum=frame.slot - 4)


def hold_monster(ctx, frame):
    paralyze(ctx, frame, hold_targets(ctx, frame))


def restoration_target(ctx, frame):
    from ...bard_colleges import CHARMED
    from ..level_03.conditions import CURSED
    from ..level_03.fey import FEY_CHARM
    from ..level_04.behavior import COMPELLED
    from ...domination import CHARM_EFFECTS
    from ..level_08.compulsion import APPROACH
    from ..level_06.effects import MAX_HP_LOSS

    groups = {
        "charmed": {CHARMED, FEY_CHARM, COMPELLED, APPROACH, "condition.charmed"} | CHARM_EFFECTS,
        "petrified": {"condition.petrified"},
        "befuddlement": {"spell.befuddlement.effect"},
        "curse": {CURSED},
        "max-hp": {MAX_HP_LOSS},
    }
    target = targets(ctx, frame, 5, requires_sight=False)[0]
    origin = spell_origin(ctx, frame, ctx.state.creatures[frame.actor_id])
    if target.dead or separated(ctx.state, origin.location, target.location):
        raise ValueError("高等复原术需要可触及的存活目标")
    if frame.option not in groups:
        raise ValueError("请选择高等复原术要解除的效应")
    effects = [row for row in target.buff if row.definition_id in groups[frame.option]]
    if frame.secondary_target_id:
        effects = [row for row in effects if row.instance_id == frame.secondary_target_id]
        if not effects:
            raise ValueError("所选效应不在目标身上")
    if frame.option == "curse":
        effects = effects[-1:]
    return target, {effect.instance_id for effect in effects}


def restore(ctx, frame):
    target, effect_ids = restoration_target(ctx, frame)
    clear_matching(ctx, frame, target, lambda effect: effect.instance_id in effect_ids)


ACTIONS = (
    Spell("spell.mass-cure-wounds", 5, mass_targets, mass_cure, heals=True).action(),
    Spell(HOLD_MONSTER, 5, hold_targets, hold_monster, concentration=True,
          traits=SpellTraits(save=True, upcast_targets=True, duration=60)).action(),
    Spell(RESTORE, 5, restoration_target, restore,
          traits=SpellTraits(range_kind="touch")).action(),
)
