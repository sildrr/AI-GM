"""Inspiration and D20 callbacks for the 2024 Bard."""

from .actions import check_turn
from .d20 import ask
from .effects import buff, clear_matching, disabled, has
from .geometry import at_distance, sees_creature, separated
from .registry import Action, Buff
from .state import CastFrame
from .weapon_mastery import proficiency_bonus

INSPIRATION = "bard.inspiration"
INSPIRED = INSPIRATION + ".die"
FONT = "bard.font_of_inspiration"
COUNTERCHARM = "bard.countercharm"
CUTTING = "bard.lore.cutting_words"
PEERLESS = "bard.lore.peerless_skill"
VALOR_DEFENSE = "bard.valor.combat_inspiration.defense"
VALOR_OFFENSE = "bard.valor.combat_inspiration.offense"


def level(unit):
    return unit.classes.get("bard", 0)


def subclass_key(value):
    key = (value or "").removeprefix("college-of-").removeprefix("the-")
    return key if key in {"dance", "glamour", "lore", "valor"} else None


def subclass(unit, key, minimum):
    return level(unit) >= minimum and subclass_key(unit.bard_college) == key


def maximum(charisma):
    return max(1, charisma)


def charisma(unit):
    return (unit.ability_scores.get("cha", 10) - 10) // 2


def die(unit):
    return 6 + 2 * sum(level(unit) >= threshold for threshold in (5, 10, 15))


def distance(ctx, source, target):
    return at_distance(
        ctx.state, source.location, target.location, source.altitude, target.altitude
    )


def audible(ctx, listener, source):
    from .spells.level_02.areas import cuts_sound

    return (
        not has(listener, "condition.deafened")
        and not has(source, "condition.silenced")
        and not cuts_sound(ctx.state, source, listener)
        and not separated(ctx.state, listener.location, source.location)
    )


def perceives(ctx, listener, source):
    return sees_creature(ctx.state, listener, source) or audible(ctx, listener, source)


def check(ctx, unit, minimum, *, group=None, budget=None, pool=None):
    check_turn(ctx, unit)
    if (
        level(unit) < minimum
        or group
        and not subclass(unit, group, minimum)
        or budget
        and not getattr(unit, budget)
        or pool
        and not unit.resources.get(pool)
    ):
        raise ValueError("吟游诗人等级、学院、动作或资源不足")


def attainable(ctx, unit, targets):
    return [
        target.id
        for target in targets
        if target is not unit
        and target.hp
        and not target.banished
        and distance(ctx, unit, target) <= 60
        and perceives(ctx, target, unit)
    ]


def check_inspiration(ctx, unit, frame):
    check(ctx, unit, 1, budget="bonus_actions", pool=INSPIRATION)
    choices = attainable(ctx, unit, ctx.state.creatures.values())
    if (
        not choices
        or frame
        and (len(frame.targets) != 1 or frame.targets[0] not in choices)
    ):
        raise ValueError("诗人激励需要60尺内能感知到你的一名其他生物")


def inspire(ctx, frame):
    from .bard_colleges import agile_strike

    source = ctx.state.creatures[frame.actor_id]
    target = ctx.state.creatures[frame.targets[0]]
    ctx.spend(frame, source, action="bonus_actions", resource=INSPIRATION)
    clear_matching(ctx, frame, target, lambda effect: effect.definition_id == INSPIRED)
    buff(
        ctx,
        frame,
        target,
        INSPIRED,
        seconds=3600,
        dc=die(source),
        option="valor" if subclass(source, "valor", 3) else None,
    )
    agile_strike(ctx, frame, source)
    ctx.finish()


def check_font(ctx, unit, frame):
    check(ctx, unit, 5)
    if (
        unit.resources.get(INSPIRATION, 0) >= maximum(charisma(unit))
        or not any(unit.spell_slots.values())
        or frame
        and not unit.spell_slots.get(str(frame.slot))
    ):
        raise ValueError("激励次数已满或所选法术位不可用")


def font(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, slot=str(frame.slot))
    unit.resources[INSPIRATION] = unit.resources.get(INSPIRATION, 0) + 1
    ctx.emit(
        "recovered_resource",
        frame,
        owner=unit.id,
        resource=INSPIRATION,
        remaining=unit.resources[INSPIRATION],
    )
    ctx.finish()


def held(unit, *, valor=False):
    return next(
        (
            e
            for e in unit.buff
            if e.definition_id == INSPIRED and (not valor or e.option == "valor")
        ),
        None,
    )


def use_die(ctx, frame, unit, effect, purpose):
    clear_matching(ctx, frame, unit, lambda current: current is effect)
    return ctx.roll(frame, effect.dc, purpose)


def improve_failure(ctx, frame, unit, purpose, total, dc):
    if total >= dc or not ctx.journal:
        return total
    if (effect := held(unit)) and ask(
        ctx, frame, unit, INSPIRED, unit, purpose, option=str(total)
    ):
        total += use_die(ctx, frame, unit, effect, INSPIRED)
    if (
        total < dc
        and purpose in {"attack", "check"}
        and subclass(unit, "lore", 14)
        and unit.resources.get(INSPIRATION)
        and ask(ctx, frame, unit, PEERLESS, unit, purpose, option=str(total))
    ):
        total += ctx.roll(frame, die(unit), PEERLESS)
        if total >= dc:
            ctx.spend(frame, unit, resource=INSPIRATION)
    return total


def jack_bonus(unit, skill, bonus, ability_modifier):
    if (
        level(unit) >= 2
        and skill not in unit.skill_proficiencies
        and bonus == ability_modifier
    ):
        return proficiency_bonus(unit) // 2
    return 0


def countercharm(ctx, frame, target, condition):
    if condition not in {"charmed", "frightened"} or not ctx.journal:
        return False
    for owner in ctx.state.creatures.values():
        if (
            level(owner) >= 7
            and owner.reactions
            and not disabled(owner)
            and distance(ctx, owner, target) <= 30
            and ask(ctx, frame, owner, COUNTERCHARM, target, condition)
        ):
            ctx.spend(frame, owner, action="reactions")
            return True
    return False


def cutting(ctx, frame, subject, purpose, total):
    if not ctx.journal:
        return 0
    for owner in ctx.state.creatures.values():
        if (
            owner is not subject
            and subclass(owner, "lore", 3)
            and owner.reactions
            and not disabled(owner)
            and owner.resources.get(INSPIRATION)
            and distance(ctx, owner, subject) <= 60
            and sees_creature(ctx.state, owner, subject)
            and ask(ctx, frame, owner, CUTTING, subject, purpose, option=str(total))
        ):
            ctx.spend(frame, owner, action="reactions", resource=INSPIRATION)
            return ctx.roll(frame, die(owner), CUTTING)
    return 0


def attack_cut(ctx, frame, unit, target):
    if frame.hit and not frame.critical:
        frame.total -= cutting(ctx, frame, unit, "attack", frame.total)
        ctx.adjudicate(frame)


def improve_attack(ctx, frame, unit, target):
    if not frame.hit and frame.natural != 1:
        frame.total = improve_failure(
            ctx,
            frame,
            unit,
            "attack",
            frame.total,
            ctx.armor_class(target) + frame.attack_ac_bonus,
        )
        ctx.adjudicate(frame)


def valor_defense(ctx, frame, unit, target):
    if (
        frame.hit
        and not frame.critical
        and target.reactions
        and not disabled(target)
        and (effect := held(target, valor=True))
        and ctx.journal
        and ask(ctx, frame, target, VALOR_DEFENSE, unit, "on-hit")
    ):
        ctx.spend(frame, target, action="reactions")
        frame.attack_ac_bonus += use_die(ctx, frame, target, effect, VALOR_DEFENSE)
        ctx.adjudicate(frame)


def valor_damage(ctx, frame, unit, target):
    if (
        (effect := held(unit, valor=True))
        and ctx.journal
        and ask(ctx, frame, unit, VALOR_OFFENSE, target, "on-hit")
    ):
        return use_die(ctx, frame, unit, effect, VALOR_OFFENSE)
    return 0


def cutting_shared(ctx, frame, source, amount):
    if not amount:
        return amount
    ctx.shared_damage_frames.add(frame.id)
    return max(0, amount - cutting(ctx, frame, source, "damage", amount))


def cutting_damage(ctx, frame, source, parts):
    if (
        not source
        or frame.id in ctx.shared_damage_frames
        or not any(parts.values())
        or not any(
            event["kind"] == "roll"
            and event["attack_id"] == frame.id
            and "damage" in event.get("purpose", "")
            for event in ctx.events
        )
    ):
        return
    amount = cutting(ctx, frame, source, "damage", sum(parts.values()))
    for key in parts:
        if not amount:
            break
        removed = min(amount, max(0, parts[key]))
        parts[key] -= removed
        amount -= removed


def initiative(ctx, frame, unit):
    if level(unit) >= 18:
        minimum = min(2, maximum(charisma(unit)))
        current = unit.resources.get(INSPIRATION, 0)
        if current < minimum:
            unit.resources[INSPIRATION] = minimum
            ctx.emit(
                "recovered_resource",
                frame,
                owner=unit.id,
                resource=INSPIRATION,
                remaining=minimum,
            )


def pools(key, rank, cha):
    from .bard_colleges import BEGUILING, MAJESTY, UNBREAKABLE

    count = maximum(cha)
    yield INSPIRATION, "诗人激励", count, count if rank >= 5 else 0
    if subclass_key(key) == "glamour" and rank >= 3:
        yield BEGUILING, "惑心魔法", 1, 0
        if rank >= 6:
            yield MAJESTY, "威仪作锦", 1, 0
        if rank >= 14:
            yield UNBREAKABLE, "不破威仪", 1, 1


BARD_ACTIONS = (
    Action(
        INSPIRATION,
        "feature:bard-1-bardic-inspiration",
        check_inspiration,
        inspire,
        CastFrame,
    ),
    Action(FONT, "feature:bard-5-font-of-inspiration", check_font, font, CastFrame),
)
BARD_BUFFS = (Buff(INSPIRED, "feature:bard-1-bardic-inspiration"),)
