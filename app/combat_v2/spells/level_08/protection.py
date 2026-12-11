"""Holy Aura's chosen beneficiaries and suppression inside Antimagic Field."""

from ...casting import Spell, check_self
from ...effects import BLINDED, buff, has, save
from ...geometry import at_distance, separated
from ...metamagic import SpellTraits, continuing_effect, duration_for
from ...paladin import immune
from ...registry import Buff
from ...state import BattleObject

ANTIMAGIC = "spell.antimagic-field"
FIELD = ANTIMAGIC + ".field"
HOLY = "spell.holy-aura"
AURA = HOLY + ".aura"
PRISMATIC_WALL = "spell.prismatic-wall"


def field(ctx, frame):
    buff(
        ctx,
        frame,
        ctx.state.creatures[frame.actor_id],
        FIELD,
        concentration=True,
        seconds=3600,
    )


def inside(state, point, altitude=0):
    return any(
        source.hp
        and not source.banished
        and any(
            e.definition_id == FIELD and e.concentration_id == source.concentration
            for e in source.buff
        )
        and at_distance(state, source.location, point, source.altitude, altitude) <= 10
        and not separated(state, source.location, point)
        for source in state.creatures.values()
    )


def refresh(state):
    from ...effects import movement_budget

    changed = []
    for unit in state.creatures.values():
        active = not unit.banished and inside(state, unit.location, unit.altitude)
        if active != unit.in_antimagic:
            unit.in_antimagic = active
            changed.append(unit)
    for unit in changed:
        unit.movement = movement_budget(unit)


def magical_effect(effect):
    return effect.spell_id not in {None, ANTIMAGIC, PRISMATIC_WALL}


def suppressed(unit, effect):
    return unit.in_antimagic and magical_effect(effect)


def blocks(ctx, frame, target):
    from ...geometry import object_position

    if frame.spell_id in {ANTIMAGIC, PRISMATIC_WALL}:
        return False
    point, altitude = (
        object_position(ctx.state, target)
        if isinstance(target, BattleObject)
        else (target.location, target.altitude)
    )
    return inside(ctx.state, point, altitude)


def can_use_magic(unit):
    return not unit.in_antimagic and not has(unit, "spell.befuddlement.effect")


def prevents_magic(ctx, unit):
    if inside(ctx.state, unit.location, unit.altitude):
        raise ValueError("反魔法场内无法施法或执行魔法动作")
    if has(unit, "spell.befuddlement.effect"):
        raise ValueError("摧心术期间无法施法或执行魔法动作")


def aura_targets(ctx, frame):
    state = ctx.state
    if (
        frame.point
        or not frame.targets
        or len(set(frame.targets)) != len(frame.targets)
        or any(
            key not in state.creatures
            or state.creatures[key].dead
            or state.creatures[key].banished
            for key in frame.targets
        )
    ):
        raise ValueError("请选择受圣洁灵光保护的生物")


def bless_aura(ctx, frame):
    caster = ctx.state.creatures[frame.actor_id]
    buff(
        ctx,
        frame,
        caster,
        AURA,
        concentration=True,
        seconds=duration_for(frame, 60),
        dc=caster.spell_dc,
    )
    effect = next(
        (
            e
            for e in caster.buff
            if e.definition_id == AURA and e.concentration_id == frame.id
        ),
        None,
    )
    if effect:
        effect.target_ids = list(frame.targets)


def holy_source(state, unit):
    if unit.banished or unit.in_antimagic:
        return None
    for actor in state.creatures.values():
        if (
            not actor.hp
            or actor.banished
            or actor.in_antimagic
            or (
                at_distance(
                    state, actor.location, unit.location, actor.altitude, unit.altitude
                )
                > 30
                or separated(state, actor.location, unit.location)
            )
        ):
            continue
        for effect in actor.buff:
            if (
                effect.definition_id == AURA
                and effect.concentration_id == actor.concentration
                and unit.id in effect.target_ids
            ):
                return effect
    return None


def holy_disadvantage(state, actor, target):
    return holy_source(state, target) is not None and holy_source(state, actor) is None


def after_hit(ctx, frame, attacker, target, weapon):
    effect = holy_source(ctx.state, target)
    if (
        not effect
        or not frame.hit
        or weapon.mode != "melee"
        or (
            attacker.creature_type not in {"fiend", "undead"}
            or not attacker.hp
            or immune(ctx.state, attacker, "blinded")
        )
    ):
        return
    cast = continuing_effect(frame, effect)
    if not save(ctx, cast, attacker, "con", effect.dc, spell=True, condition="blinded"):
        from ..cantrips.effects import next_turn_round

        buff(ctx, cast, attacker, BLINDED, dc=effect.dc)
        for flag in attacker.buff:
            if flag.definition_id == BLINDED and flag.spell_id == HOLY:
                flag.expires_on_target_turn_end = True
                flag.expires_round = next_turn_round(ctx.state, attacker)


ACTIONS = (
    Spell(
        ANTIMAGIC,
        8,
        check_self,
        field,
        concentration=True,
        traits=SpellTraits(range_kind="self", duration=3600),
    ).action(),
    Spell(
        HOLY,
        8,
        aura_targets,
        bless_aura,
        concentration=True,
        traits=SpellTraits(range_kind="self", duration=60),
    ).action(),
)
BUFFS = (Buff(FIELD, "spell:antimagic-field"), Buff(AURA, "spell:holy-aura"))
