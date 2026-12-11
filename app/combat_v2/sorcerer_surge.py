"""Wild Surge table selection and combat results that the core can resolve."""

from .d20 import ask
from .effects import (
    BLINDED,
    POISONED,
    buff,
    burn_object,
    clear_matching,
    has,
    drop_concentration,
)
from .geometry import at_distance, open_cell, sees_creature, separated, visible
from .metamagic import POINTS, sorcerer_spell
from .registry import Action, Buff
from .sorcerer import TIDES, TAMED, check, distance, level, subclass
from .state import ActionFrame, CastFrame

SURGE = "sorcerer.wild.surge"
REPEAT = SURGE + ".repeat"
HEAL = SURGE + ".heal"
NEXT_SAVE = SURGE + ".next_save"
QUICK = SURGE + ".quick"
MAXIMUM = SURGE + ".maximum"
RESISTANCE = SURGE + ".resistance"
PLANT = SURGE + ".plant"
TELEPORT = SURGE + ".teleport"
BLINK = SURGE + ".blink"
SHIELD = SURGE + ".shield"
GLOW = SURGE + ".glow"
PIERCING = SURGE + ".piercing"
PERCEPTION = SURGE + ".perception"
BIGGER = SURGE + ".larger"
FEAR = "condition.frightened"
EXILE = SURGE + ".exile"
IGNITION = SURGE + ".ignition"
REVIVAL = SURGE + ".revival"
REROLL_ROWS = {5, 17}


def choose(ctx, frame, unit, tag, subject, values):
    return (
        ask(ctx, frame, unit, SURGE + "." + tag, subject, tag, target_ids=values)
        if ctx.journal and values
        else None
    )


def nearby(ctx, unit, feet, *, allies=False):
    return [
        c
        for c in ctx.state.creatures.values()
        if c is not unit
        and c.hp
        and not c.banished
        and (not allies or ctx.state.allied(c, unit))
        and distance(ctx, unit, c) <= feet
    ]


def target_options(ctx, frame, unit, tag, *, feet=30, count=1, allies=False):
    available = {
        other.id: other
        for other in nearby(ctx, unit, feet, allies=allies)
        if sees_creature(ctx.state, unit, other)
    }
    result = []
    for _ in range(min(count, len(available))):
        target = choose(ctx, frame, unit, tag, unit, available)
        if not target:
            break
        result.append(available.pop(target))
    return result


def teleport_destinations(ctx, unit, feet):
    return {
        f"{p.x},{p.y}": p
        for tile in ctx.state.cells
        if (p := tile.location) != unit.location
        and at_distance(ctx.state, unit.location, p, unit.altitude) <= feet
        and visible(ctx.state, unit, p)
        and open_cell(ctx.state, p, unit)
    }


def teleport_once(ctx, frame, unit, feet):
    from .spells.level_02.step import teleport

    points = teleport_destinations(ctx, unit, feet)
    if choice := choose(ctx, frame, unit, "teleport-target", unit, points):
        teleport(ctx, frame, unit, points[choice])


def basic_effect(ctx, frame, unit, key):
    buff(ctx, frame, unit, key, seconds=60)


def roll_surge(ctx, frame, *, exclude_repeat):
    offset = 4 if exclude_repeat else 0
    while True:
        result = ctx.roll(frame, 100 - offset, SURGE) + offset
        row_start = result - (result - 1) % 4
        if row_start not in REROLL_ROWS:
            return result
        ctx.emit("wild_magic_surge_reroll", frame, result=result)


def surge_dice(ctx, frame, caster, *, exclude_repeat=False):
    first = roll_surge(ctx, frame, exclude_repeat=exclude_repeat)
    if subclass(caster, "wild", 14):
        second = roll_surge(ctx, frame, exclude_repeat=exclude_repeat)
        if first != second:
            value = choose(
                ctx, frame, caster, "choose-roll", caster, [str(first), str(second)]
            )
            if value:
                first = int(value)
    apply_surge(ctx, frame, caster, first)


def after_spell(ctx, frame, unit):
    if not subclass(unit, "wild", 3) or not sorcerer_spell(unit, frame.spell_id):
        return
    key = f"{SURGE}:{unit.id}"
    old = not unit.resources.get(TIDES, 1)
    if old:
        unit.resources[TIDES] = 1
    if subclass(unit, "wild", 18) and unit.resources.get(TAMED) and ctx.journal:
        row = ask(
            ctx,
            frame,
            unit,
            TAMED,
            unit,
            "choose-surge-row",
            target_ids=[str(row) for row in range(1, 97, 4) if row not in REROLL_ROWS],
        )
        if row:
            ctx.spend(frame, unit, resource=TAMED)
            ctx.state.used_this_turn.append(key)
            apply_surge(ctx, frame, unit, int(row))
            return
    if old:
        surge_dice(ctx, frame, unit)
    elif (
        key not in ctx.state.used_this_turn
        and ctx.journal
        and ask(ctx, frame, unit, SURGE, unit, "roll-trigger")
    ):
        ctx.state.used_this_turn.append(key)
        if ctx.roll(frame, 20, SURGE) == 20:
            surge_dice(ctx, frame, unit)


def ignite_in_reach(ctx, frame, unit):
    if not unit.hp or unit.banished or not has(unit, IGNITION):
        return
    for obj in ctx.state.objects.values():
        if (
            obj.hp
            and not obj.burning
            and obj.condition != "destroyed"
            and obj.carried_by is None
            and any(
                at_distance(ctx.state, unit.location, point, unit.altitude) <= 5
                and not separated(
                    ctx.state, unit.location, point, exclude_object=obj.id
                )
                for point in obj.footprint
            )
        ):
            obj.burning = True
            ctx.emit("ignite", frame, target=obj.id, rule_id=IGNITION)
            burn_object(ctx, frame, obj, purpose="surge_ignition")


def revive_on_fatal_hit(ctx, frame, unit):
    if not has(unit, REVIVAL):
        return False
    clear_matching(ctx, frame, unit, lambda effect: effect.definition_id == REVIVAL)
    unit.hp = unit.max_hp
    unit.stable = False
    unit.death_successes = unit.death_failures = 0
    ctx.emit("heal", frame, target=unit.id, amount=unit.hp, rule_id=REVIVAL)
    return True


def unsupported(ctx, frame, unit, roll, detail):
    ctx.emit("surge_adjudication", frame, target=unit.id, roll=roll, detail=detail)


def apply_surge(ctx, original, unit, roll):
    from .wizard import INVISIBLE, SEE_INVISIBLE

    frame = ActionFrame(id=f"{original.id}:surge:{roll}", actor_id=unit.id)
    row = (roll - 1) // 4
    ctx.emit("wild_magic_surge", frame, target=unit.id, result=roll)
    if row in {0, 2, 3, 5, 7, 8, 10, 12, 20, 23}:
        key = {
            0: REPEAT,
            2: HEAL,
            3: NEXT_SAVE,
            5: QUICK,
            7: MAXIMUM,
            8: RESISTANCE,
            10: TELEPORT,
            12: SHIELD,
            20: GLOW,
            23: PIERCING,
        }[row]
        basic_effect(ctx, frame, unit, key)
    elif row == 6:
        unit.banished = True
        drop_concentration(ctx, frame, unit)
        buff(ctx, frame, unit, EXILE, seconds=6)
    elif row == 9:
        ctx.refresh_self_buff(frame, unit, PLANT)
        drop_concentration(ctx, frame, unit)
    elif row == 11:
        for target in [unit, *target_options(ctx, frame, unit, "invisible", count=3)]:
            buff(ctx, frame, target, INVISIBLE, seconds=60, option=SURGE)
    elif row == 13:
        unit.actions += 1
    elif row == 14:
        spell = ctx.roll(frame, 10, "surge_spell")
        if spell == 10:
            buff(ctx, frame, unit, SEE_INVISIBLE, seconds=3600)
        elif spell == 4:
            from .effects import FLY

            choices = [unit, *nearby(ctx, unit, 60)]
            buff(
                ctx,
                frame,
                choices[ctx.roll(frame, len(choices), "surge_target") - 1],
                FLY,
                seconds=600,
            )
        elif spell == 5:
            from .spells.level_01.effects import grease

            grease(
                ctx,
                CastFrame(
                    id=frame.id,
                    actor_id=unit.id,
                    point=unit.location,
                    slot=1,
                    spell_id="spell.grease",
                ),
            )
        else:
            unsupported(ctx, frame, unit, roll, f"free-spell:{spell}")
    elif row == 15:
        basic_effect(ctx, frame, unit, IGNITION)
        ignite_in_reach(ctx, frame, unit)
    elif row == 16:
        buff(ctx, frame, unit, REVIVAL, seconds=3600)
    elif row == 17:
        options = {target.id: target for target in nearby(ctx, unit, 60)}
        if options:
            source = next(iter(options.values()))
            fear = ActionFrame(id=frame.id, actor_id=source.id)
            buff(ctx, fear, unit, FEAR, seconds=6)
    elif row == 18:
        teleport_once(ctx, frame, unit, 60)
    elif row == 19:
        choices = [unit, *nearby(ctx, unit, 60)]
        who = choices[ctx.roll(frame, len(choices), "surge_target") - 1]
        buff(
            ctx,
            frame,
            who,
            POISONED,
            seconds=3600 * ctx.roll(frame, 4, "poison_duration"),
        )
    elif row in {21, 22}:
        for target in target_options(ctx, frame, unit, "surge-target", count=3):
            damage = sum(
                ctx.roll(frame, 10, "surge_damage")
                for _ in range(1 if row == 21 else 4)
            )
            before = target.hp + target.temp_hp
            ctx.damage(
                frame,
                target,
                damage,
                damage_type="necrotic" if row == 21 else "lightning",
            )
            if row == 21:
                ctx.heal(frame, unit, before - target.hp - target.temp_hp)
    elif row == 24:
        recovery = ctx.roll(frame, 6, "surge_recovery")
        while recovery == 6:
            recovery = ctx.roll(frame, 6, "surge_recovery")
        if recovery in {1, 2, 3, 4}:
            targets = (
                [unit]
                if recovery in {1, 3}
                else target_options(
                    ctx, frame, unit, "recovery-target", feet=300, allies=True
                )
            )
            for target in targets:
                if recovery in {1, 2}:
                    ctx.heal(
                        frame,
                        target,
                        sum(ctx.roll(frame, 10, "surge_heal") for _ in range(2)),
                    )
                else:
                    for key, maximum in sorted(target.spell_slot_maxima.items()):
                        if (
                            target.spell_slots.get(key, 0)
                            - target.created_slots.get(key, 0)
                            < maximum
                        ):
                            target.spell_slots[key] = target.spell_slots.get(key, 0) + 1
                            break
        else:
            unit.resources[POINTS] = level(unit)


def skip_exiled_turn(ctx, unit):
    if not has(unit, EXILE):
        return False
    from .warlock_patrons import return_exile

    frame = ActionFrame(
        id=f"{ctx.state.id}:exile:{ctx.state.revision}", actor_id=unit.id
    )
    clear_matching(ctx, frame, unit, lambda effect: effect.definition_id == EXILE)
    return_exile(ctx, frame, unit)
    return True


def start_turn(ctx, frame, unit):
    if unit.hp and not unit.banished:
        ignite_in_reach(ctx, frame, unit)
        if has(unit, HEAL):
            ctx.heal(frame, unit, 5)
        if has(unit, REPEAT):
            surge_dice(ctx, frame, unit, exclude_repeat=True)


def end_turn(ctx, frame, unit):
    for source in ctx.state.creatures.values():
        if (
            source is not unit
            and has(source, GLOW)
            and distance(ctx, source, unit) <= 5
        ):
            fx = ActionFrame(id=frame.id, actor_id=unit.id)
            buff(ctx, fx, unit, BLINDED, until_next_source_end=True)


def check_blink(ctx, unit, frame):
    check(ctx, unit, 3, group="wild", budget="bonus_actions")
    if (
        not has(unit, TELEPORT)
        or frame
        and frame.point not in teleport_destinations(ctx, unit, 20).values()
    ):
        raise ValueError("请选择浪涌允许传送的空格")


def blink(ctx, frame):
    from .spells.level_02.step import teleport

    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, action="bonus_actions")
    teleport(ctx, frame, unit, frame.point)
    ctx.finish()


SURGE_ACTION = Action(
    BLINK,
    "feature:wild-magic-sorcery-3-wild-magic-surge",
    check_blink,
    blink,
    CastFrame,
)
SURGE_BUFFS = tuple(
    Buff(key, "feature:wild-magic-sorcery-3-wild-magic-surge")
    for key in (
        REPEAT,
        HEAL,
        NEXT_SAVE,
        QUICK,
        MAXIMUM,
        RESISTANCE,
        PLANT,
        TELEPORT,
        GLOW,
        PIERCING,
        PERCEPTION,
        EXILE,
        BIGGER,
        IGNITION,
        REVIVAL,
    )
) + (Buff(SHIELD, "feature:wild-magic-sorcery-3-wild-magic-surge", lambda _: 2),)


def tag_spell(ctx, frame, unit, spell):
    from .metamagic import traits

    info = traits(spell)
    for key, eligible, field in (
        (NEXT_SAVE, info.save, "surge_save_disadvantage"),
        (MAXIMUM, bool(info.damage), "surge_max_damage"),
    ):
        if eligible and has(unit, key):
            setattr(frame, field, True)
            clear_matching(ctx, frame, unit, lambda effect: effect.definition_id == key)
