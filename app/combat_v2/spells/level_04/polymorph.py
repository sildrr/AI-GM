"""Polymorph and reversible beast statistics."""

from ...casting import Spell, targets
from ...effects import buff, clear_matching, has, movement_budget, save, settle_flight
from ...forms import revert
from ...metamagic import SpellTraits
from ...registry import Buff
from ...state import BeastForm, BeastStatistics, Weapon
from ..level_02.terrain import MOON_LOCK

POLYMORPH = "spell.polymorph"
FORM = POLYMORPH + ".form"
BEAST_ACTIONS = frozenset({
    "core.attack", "core.move", "core.stand", "core.dash", "core.disengage",
    "core.dodge", "core.hide", "core.search_hidden", "core.help",
    "spell.evard-s-black-tentacles.escape", "spell.grasping-vine.escape",
    "monk.unarmed.grapple.escape", "spell.freedom-of-movement.escape",
    "spell.animal-shapes.change", "spell.animal-shapes.end",
})


def beast(ac, speed, size, scores, attacks, **traits):
    return BeastStatistics(
        ac=ac, speed=speed, size=size,
        ability_scores=dict(zip(("str", "dex", "con", "int", "wis", "cha"), scores)),
        weapons={attack.id: attack for attack in attacks}, **traits,
    )


FORMS = {
    "cat": (0, 2, beast(12, 40, 0, (3, 15, 10, 3, 12, 7), [
        Weapon(id="scratch", damage_type="slashing", attack_bonus=4, damage_sides=2, damage_dice=0, damage_bonus=1),
    ], climb_speed=30, darkvision=60, skills={"perception": 3, "stealth": 4})),
    "wolf": (0.25, 11, beast(12, 40, 2, (12, 15, 12, 3, 12, 6), [
        Weapon(id="bite", damage_type="piercing", attack_bonus=4, damage_sides=6, damage_bonus=2,
               pack_tactics=True, topple_medium=True),
    ], darkvision=60, skills={"perception": 5, "stealth": 4})),
    "brown-bear": (1, 22, beast(11, 40, 3, (17, 12, 15, 2, 13, 7), [
        Weapon(id="claw", damage_type="slashing", attack_bonus=5, damage_sides=8, damage_bonus=3),
        Weapon(id="bite", damage_type="piercing", attack_bonus=5, damage_sides=8, damage_bonus=3),
    ], climb_speed=30, darkvision=60, skills={"perception": 3})),
    "giant-eagle": (1, 26, beast(13, 10, 3, (16, 17, 13, 8, 14, 10), [
        Weapon(id="talon", damage_type="slashing", attack_bonus=5, damage_sides=6, damage_bonus=3),
        Weapon(id="beak", damage_type="piercing", attack_bonus=5, damage_sides=6, damage_bonus=3),
    ], natural_flight=80, skills={"perception": 6})),
    "giant-ape": (7, 157, beast(12, 40, 4, (23, 14, 18, 7, 12, 7), [
        Weapon(id="fist", damage_type="bludgeoning", attack_bonus=9, reach=10,
               damage_dice=3, damage_sides=10, damage_bonus=6),
        Weapon(id="rock", mode="ranged", damage_type="bludgeoning", attack_bonus=9, reach=50,
               damage_dice=7, damage_sides=6, damage_bonus=6),
    ], climb_speed=40, skills={"athletics": 9, "perception": 4})),
}


def validate_action(unit, action):
    if unit.beast_form and action not in BEAST_ACTIONS:
        raise ValueError("变形期间只能执行新形态允许的战斗动作")


def selected_form(ctx, frame):
    target = targets(ctx, frame, 60)[0]
    name = frame.option or "wolf"
    if name not in FORMS:
        raise ValueError("请选择可用的野兽形态")
    rating = target.challenge_rating
    if rating is None:
        stats = target.beast_form.original if target.beast_form else target
        rating = sum(stats.classes.values())
    if not target.hp or target.dead or has(target, MOON_LOCK) or FORMS[name][0] > rating:
        raise ValueError("目标当前无法变为所选形态")
    return target, name


def apply_statistics(unit, stats):
    snapshot = stats.model_copy(deep=True)
    for key in BeastStatistics.model_fields:
        setattr(unit, key, getattr(snapshot, key))


def install_form(ctx, frame, unit, name, *, key=FORM, preserve_mental=False):
    if unit.beast_form:
        end_form(ctx, frame, unit)
    if unit.form:
        revert(ctx, frame, unit)
    original = BeastStatistics.model_validate({
        key: getattr(unit, key) for key in BeastStatistics.model_fields
    }).model_copy(deep=True)
    buff(ctx, frame, unit, key, seconds=3600 if key == FORM else 86400, concentration=key == FORM)
    effect = next((row for row in unit.buff
                   if row.instance_id == f"{frame.id}:{unit.id}:{key}"), None)
    if not effect:
        return
    unit.beast_form = BeastForm(name=name, original=original, effect_id=effect.instance_id)
    _, hp, _ = FORMS[name]
    unit.temp_hp, unit.temp_hp_source = hp, effect.instance_id
    change_shape(ctx, frame, unit, name, preserve_mental=preserve_mental)


def change_shape(ctx, frame, unit, name, *, preserve_mental):
    _, _, stats = FORMS[name]
    unit.beast_form.name = name
    if preserve_mental:
        original = unit.beast_form.original
        scores = dict(stats.ability_scores)
        scores.update({key: original.ability_scores.get(key, 10) for key in ("int", "wis", "cha")})
        stats = stats.model_copy(update={"ability_scores": scores})
    apply_statistics(unit, stats)
    unit.movement = movement_budget(unit)
    ctx.emit("form", frame, target=unit.id, shape=name)
    settle_flight(ctx, frame, unit)


def restore_form(ctx, frame, unit):
    shape = unit.beast_form
    if not shape:
        return
    unit.beast_form = None
    apply_statistics(unit, shape.original)
    if unit.temp_hp_source == shape.effect_id:
        unit.temp_hp, unit.temp_hp_source = 0, None
    unit.movement = movement_budget(unit)
    ctx.emit("form_ended", frame, target=unit.id)
    settle_flight(ctx, frame, unit)


def end_form(ctx, frame, unit):
    shape = unit.beast_form
    if shape:
        clear_matching(ctx, frame, unit, lambda effect: effect.instance_id == shape.effect_id)


def ends_with_temp_hp(unit):
    from ..level_08.animal_shapes import FORM as ANIMAL_FORM

    return unit.beast_form and any(
        effect.instance_id == unit.beast_form.effect_id
        and effect.definition_id in {FORM, ANIMAL_FORM}
        for effect in unit.buff
    )


def transform(ctx, frame):
    target, name = selected_form(ctx, frame)
    caster = ctx.state.creatures[frame.actor_id]
    if not save(ctx, frame, target, "wis", caster.spell_dc, spell=True):
        install_form(ctx, frame, target, name)


ACTIONS = (
    Spell(POLYMORPH, 4, selected_form, transform, concentration=True,
          traits=SpellTraits(save=True, duration=3600)).action(),
)
BUFFS = (Buff(FORM, "spell:polymorph"),)
