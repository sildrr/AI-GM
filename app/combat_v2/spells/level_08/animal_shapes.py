"""Animal Shapes and its voluntary changes and reversions."""

from ...actions import check_turn
from ...casting import Spell, targets
from ...effects import has
from ...metamagic import SpellTraits
from ...paladin import allowed_budget
from ...registry import Action, Buff
from ...state import CastFrame
from ..level_02.terrain import MOON_LOCK
from ..level_04.polymorph import FORMS, change_shape, end_form, install_form

ANIMAL = "spell.animal-shapes"
FORM = ANIMAL + ".form"
CHANGE = ANIMAL + ".change"
END = ANIMAL + ".end"
SOURCE = "spell:animal-shapes"
SHAPES = {name for name, (rating, _, stats) in FORMS.items() if rating <= 4 and stats.size <= 3}


def choices(frame, units):
    names = frame.shape_choices or {unit.id: frame.option for unit in units}
    if names.keys() != {unit.id for unit in units} or any(name not in SHAPES for name in names.values()):
        raise ValueError("请为每名目标选择大型或以下、挑战等级不超过 4 的野兽形态")
    if any(not unit.hp or unit.dead or has(unit, MOON_LOCK) for unit in units):
        raise ValueError("所有目标必须存活且可以变形")
    return [(unit, names[unit.id]) for unit in units]


def initial_targets(ctx, frame):
    return [
        unit for unit, _ in choices(
            frame, targets(ctx, frame, 30, maximum=len(ctx.state.creatures), willing=True)
        )
    ]


def cast(ctx, frame):
    for unit, name in choices(frame, initial_targets(ctx, frame)):
        install_form(ctx, frame, unit, name, key=FORM, preserve_mental=True)
    ctx.state.used_this_turn.append(f"animal-shapes:{frame.actor_id}")


def active_form(unit, source=None):
    return unit.beast_form and any(
        effect.instance_id == unit.beast_form.effect_id and effect.definition_id == FORM
        and (source is None or effect.source_id == source)
        for effect in unit.buff
    )


def change_targets(ctx, caster, frame):
    candidates = {
        unit.id: unit for unit in ctx.state.creatures.values()
        if not unit.banished and unit.hp and active_form(unit, caster.id)
    }
    if not candidates:
        raise ValueError("没有仍处于此法术形态的目标")
    if frame is None:
        return []
    if (
        not frame.targets or len(frame.targets) != len(set(frame.targets))
        or not set(frame.targets) <= candidates.keys()
    ):
        raise ValueError("只可更换自己以动物形态变形的生物")
    return choices(frame, [candidates[key] for key in frame.targets])


def check_change(ctx, caster, frame):
    check_turn(ctx, caster)
    allowed_budget(ctx, caster, "actions")
    if caster.actions <= caster.fighter_surge_actions or f"animal-shapes:{caster.id}" in ctx.state.used_this_turn:
        raise ValueError("换形需要后续回合的魔法动作")
    change_targets(ctx, caster, frame)


def change(ctx, frame):
    caster = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, caster, action="actions", magic=True)
    for unit, name in change_targets(ctx, caster, frame):
        change_shape(ctx, frame, unit, name, preserve_mental=True)
    ctx.finish()


def check_end(ctx, unit, frame):
    check_turn(ctx, unit)
    allowed_budget(ctx, unit, "bonus_actions")
    if not active_form(unit) or not unit.bonus_actions or frame and frame.targets:
        raise ValueError("需要处于动物形态且具有附赠动作")


def end(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, action="bonus_actions")
    end_form(ctx, frame, unit)
    ctx.finish()


ACTIONS = (
    Spell(ANIMAL, 8, initial_targets, cast, traits=SpellTraits(duration=86400)).action(),
    Action(CHANGE, SOURCE, check_change, change, CastFrame),
    Action(END, SOURCE, check_end, end, CastFrame),
)
BUFFS = (Buff(FORM, SOURCE),)
