"""Resolution shared by prismatic rays and the layers of Prismatic Wall."""

from ...area_spells import area_creatures, make_area, validate_sculpt
from ...casting import Spell, spell_damage
from ...effects import BLINDED, buff, clear_matching, drop_concentration, save
from ...metamagic import SpellTraits, continuing_effect
from ...paladin import immune
from ...registry import Buff
from ...rogue_paths import spell_blocked, theft
from ..level_05.control import save_damage

SPRAY = "spell.prismatic-spray"
COLORS = {1: "fire", 2: "acid", 3: "lightning", 4: "poison", 5: "cold"}
INDIGO = "prismatic.indigo.restrained"
VIOLET = "prismatic.violet.blinded"
PETRIFIED = "condition.petrified"


def spray_area(ctx, frame):
    area = make_area(ctx, frame, "cone", 60)
    if frame.protected:
        validate_sculpt(ctx, frame, area_creatures(ctx.state, area))
    return area


def ray(ctx, frame, unit, color, dc, *, passed=None):
    if spell_blocked(ctx, frame, unit):
        return
    if passed is None:
        passed = save(ctx, frame, unit, "dex", dc, spell=True)
    if color in COLORS:
        damage = spell_damage(ctx, frame, [6] * 12, "prismatic-ray")
        ctx.damage(
            frame,
            unit,
            save_damage(ctx, unit, passed, damage, dex=True, frame=frame),
            damage_type=COLORS[color],
            spell=True,
        )
    elif not passed and unit.hp:
        if color == 6 and not immune(ctx.state, unit, "restrained"):
            buff(ctx, frame, unit, INDIGO, dc=dc)
        if color == 7 and not immune(ctx.state, unit, "blinded"):
            buff(ctx, frame, unit, VIOLET, dc=dc)


def spray(ctx, frame):
    dc = ctx.state.creatures[frame.actor_id].spell_dc
    victims = [
        u
        for u in area_creatures(ctx.state, spray_area(ctx, frame))
        if u.id not in frame.protected
    ]
    theft(ctx, frame, victims)
    for unit in victims:
        if spell_blocked(ctx, frame, unit):
            continue
        passed = save(ctx, frame, unit, "dex", dc, spell=True)
        first = ctx.roll(frame, 8, "prismatic-color")
        colors = (
            [first]
            if first != 8
            else [ctx.roll(frame, 7, "prismatic-color") for _ in range(2)]
        )
        for color in colors:
            if unit.hp:
                ray(ctx, frame, unit, color, dc, passed=passed)


def indigo_end(ctx, frame, unit):
    from ..level_08.protection import suppressed

    for effect in list(unit.buff):
        if (
            suppressed(unit, effect)
            or effect.definition_id != INDIGO
            or not unit.hp
            or unit.banished
        ):
            continue
        cast = continuing_effect(frame, effect)
        if save(ctx, cast, unit, "con", effect.dc, spell=True):
            effect.successes += 1
        else:
            effect.failures += 1
        if effect.failures >= 3 and not immune(ctx.state, unit, "petrified"):
            buff(ctx, cast, unit, PETRIFIED, dc=effect.dc)
            drop_concentration(ctx, cast, unit)
        if max(effect.successes, effect.failures) >= 3:
            clear_matching(ctx, frame, unit, lambda e: e is effect)


def violet_start(ctx, frame, actor):
    for unit in list(ctx.state.creatures.values()):
        for effect in list(unit.buff):
            if effect.definition_id != VIOLET or effect.source_id != actor.id:
                continue
            cast = continuing_effect(frame, effect)
            if (
                not spell_blocked(ctx, cast, unit)
                and unit.hp
                and not unit.banished
                and not save(ctx, cast, unit, "wis", effect.dc, spell=True)
            ):
                drop_concentration(ctx, cast, unit)
                unit.banished = True
                ctx.emit("banished", cast, target=unit.id)
            clear_matching(ctx, frame, unit, lambda e: e is effect)


ACTIONS = (
    Spell(
        SPRAY,
        7,
        spray_area,
        spray,
        sculptable=True,
        preview_area=spray_area,
        traits=SpellTraits(save=True, range_kind="self"),
    ).action(),
)
BUFFS = (Buff(INDIGO, "spell:prismatic-spray"), Buff(VIOLET, "spell:prismatic-spray"))
