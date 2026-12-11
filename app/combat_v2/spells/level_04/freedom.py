"""Freedom of Movement and its movement-cost escape."""

from ...actions import check_turn
from ...casting import Spell, targets
from ...effects import buff, clear_matching, has, movement_budget, speed
from ...geometry import separated
from ...metamagic import SpellTraits
from ...monk import GRAPPLE
from ...paladin import allowed_budget
from ...registry import Action, Buff
from ...state import CastFrame
from ...warlock import spell_origin

FREEDOM = "spell.freedom-of-movement"
EFFECT = FREEDOM + ".effect"
ESCAPE = FREEDOM + ".escape"
SOURCE = "spell:freedom-of-movement"
ESCAPE_COST = 5

MAGICAL_RESTRAINTS = frozenset({
    "paladin.ancients.natures_wrath",
    "spell.entangle.restrained",
    "spell.evard-s-black-tentacles.restrained",
    "spell.telekinesis.restrained",
    "spell.web.restrained",
    "spell.flesh-to-stone.immobile",
    "spell.flesh-to-stone.restrained",
    "prismatic.indigo.restrained",
    "spell.otiluke-s-freezing-sphere.restrained",
})


def suppresses_condition(unit, key, spell_id):
    return (
        key in MAGICAL_RESTRAINTS
        or spell_id and key in {"condition.paralyzed", "condition.restrained"}
    ) and any(effect.definition_id == EFFECT for effect in unit.buff)


def willing_targets(ctx, frame):
    caster = spell_origin(ctx, frame, ctx.state.creatures[frame.actor_id])
    chosen = targets(ctx, frame, 5, maximum=frame.slot - 3, willing=True, requires_sight=False)
    if any(unit.dead or separated(ctx.state, caster.location, unit.location) for unit in chosen):
        raise ValueError("行动自如要求能够触及存活目标")
    return chosen


def cast(ctx, frame):
    for unit in willing_targets(ctx, frame):
        buff(ctx, frame, unit, EFFECT, seconds=3600)


def escape_sources(unit):
    return {
        effect.source_id for effect in unit.buff
        if effect.definition_id == GRAPPLE and not effect.spell_id
    }


def check_escape(ctx, unit, frame):
    check_turn(ctx, unit)
    allowed_budget(ctx, unit, "move")
    sources = escape_sources(unit)
    if (
        not has(unit, EFFECT) or not sources
        or speed(unit, ignore_grapple=True) * (1 + unit.dashes) - unit.movement_spent < ESCAPE_COST
        or frame is not None and (
            len(frame.targets) != 1 or frame.targets[0] not in sources
        )
    ):
        raise ValueError("行动自如需要选择非魔法擒抱者并花费 5 尺移动力")


def escape(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    allowed_budget(ctx, unit, "move", spend=True)
    unit.movement_spent += ESCAPE_COST
    clear_matching(
        ctx, frame, unit,
        lambda effect: effect.definition_id == GRAPPLE
        and effect.source_id == frame.targets[0] and not effect.spell_id,
    )
    unit.movement = movement_budget(unit)
    ctx.emit("grapple_escaped", frame, target=unit.id, cost=ESCAPE_COST)
    ctx.finish()


ACTIONS = (
    Spell(FREEDOM, 4, willing_targets, cast,
          traits=SpellTraits(range_kind="touch", duration=3600)).action(),
    Action(ESCAPE, SOURCE, check_escape, escape, CastFrame),
)
BUFFS = (Buff(EFFECT, SOURCE),)
