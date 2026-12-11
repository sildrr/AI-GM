"""Shared Sneak Attack, Cunning Strike and Rogue defensive callbacks."""

from .actions import check_turn, forced_move, movement_routes
from .d20 import ask
from .effects import (
    BLINDED,
    POISONED,
    buff,
    clear_matching,
    disabled,
    has,
    movement_budget,
    save,
    speed,
)
from .geometry import at_distance, sees_creature, separated
from .registry import Action, Buff
from .state import CastFrame, UtilityFrame
from .weapon_mastery import proficiency_bonus, weapon_data

SNEAK = "rogue.sneak_attack"
AIM = "rogue.steady_aim"
AIMED = AIM + ".effect"
DODGE = "rogue.uncanny_dodge"
LUCK = "rogue.stroke_of_luck"
CUNNING = "rogue.cunning_strike"
DASH = "rogue.cunning_action.dash"
DISENGAGE = "rogue.cunning_action.disengage"
HIDE = "rogue.cunning_action.hide"
POISON = CUNNING + ".poison"
DAZE = CUNNING + ".daze"
DAZED = DAZE + ".active"
KNOCKED = CUNNING + ".unconscious"
OBSCURED = CUNNING + ".obscure"
STEALTH = CUNNING + ".stealth"
MOVED = "rogue.position_changed"
COST = {
    "poison": 1,
    "trip": 1,
    "withdraw": 1,
    "daze": 2,
    "knockout": 6,
    "obscure": 3,
    "stealth": 1,
}


def level(unit):
    return unit.classes.get("rogue", 0)


def subclass(unit, name, minimum):
    return level(unit) >= minimum and unit.rogue_subclass == name


def dexterity(unit):
    return (unit.ability_scores.get("dex", 10) - 10) // 2


def dc(unit):
    return 8 + proficiency_bonus(unit) + dexterity(unit)


def distance(ctx, a, b):
    return at_distance(ctx.state, a.location, b.location, a.altitude, b.altitude)


def check(ctx, unit, minimum, *, group=None, budget=None):
    check_turn(ctx, unit)
    if (
        level(unit) < minimum
        or group
        and not subclass(unit, group, minimum)
        or budget
        and not getattr(unit, budget)
    ):
        raise ValueError("游荡者等级、子职或动作不足")


def check_bonus(ctx, unit, frame):
    check(ctx, unit, 2, budget="bonus_actions")


def dash(ctx, frame):
    from .actions import dash as core_dash

    core_dash(ctx, frame, budget="bonus_actions")


def disengage(ctx, frame):
    from .actions import disengage as core_disengage

    core_disengage(ctx, frame, budget="bonus_actions")


def check_hide(ctx, unit, frame):
    from .actions import check_hide as core_check

    check_bonus(ctx, unit, frame)
    core_check(ctx, unit, frame, budget="bonus_actions")


def hide(ctx, frame):
    from .actions import hide as core_hide

    core_hide(ctx, frame, budget="bonus_actions")


def check_aim(ctx, unit, frame):
    check(ctx, unit, 3, budget="bonus_actions")
    if unit.movement_spent or f"{MOVED}:{unit.id}" in ctx.state.used_this_turn:
        raise ValueError("稳定瞄准需要本回合尚未移动")


def aim(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, action="bonus_actions")
    buff(ctx, frame, unit, AIMED)
    unit.movement = movement_budget(unit)
    ctx.finish()


def aiming_stops(unit):
    return has(unit, AIMED) and not subclass(unit, "assassin", 9)


def consume_aim(ctx, frame, unit):
    if has(unit, AIMED) and ctx.state.current is unit:
        # The movement penalty lasts even after the advantage has been used.
        effect = next(e for e in unit.buff if e.definition_id == AIMED)
        if not effect.option:
            effect.option = "used"
            return True
    return False


def suppress_advantage(unit):
    return level(unit) >= 18 and not disabled(unit)


def sneak_key(unit):
    return f"{SNEAK}:{unit.id}"


def can_sneak(ctx, frame, unit):
    from .actions import combat_weapons

    if (
        not (level(unit) or SNEAK in unit.feature)
        or frame.actor_id != unit.id
        or not frame.hit
        or sneak_key(unit) in ctx.state.used_this_turn
        or frame.spell_weapon is not None
    ):
        return False
    weapon = combat_weapons(unit, include_stowed=True).get(frame.weapon_id)
    if (
        not weapon
        or weapon.kind != "weapon"
        or not (
            weapon.finesse
            or weapon.mode == "ranged"
            or "finesse" in weapon_data(weapon).get("properties", ())
        )
    ):
        return False
    target = ctx.state.creatures[frame.target_id]
    if frame.disadvantage and not frame.advantage:
        return False
    return (
        frame.advantage
        and not frame.disadvantage
        or any(
            ally is not unit
            and ctx.state.allied(ally, unit)
            and not disabled(ally)
            and distance(ctx, ally, target) <= 5
            for ally in ctx.state.creatures.values()
        )
    )


def check_strikes(unit, frame):
    if not frame.cunning_strikes:
        return
    selected = set(frame.cunning_strikes)
    rank = level(unit)
    allowed = {"poison", "trip", "withdraw"} if rank >= 5 else set()
    if rank >= 14:
        allowed.update({"daze", "knockout", "obscure"})
    if subclass(unit, "thief", 9):
        allowed.add("stealth")
    if (
        selected - allowed
        or len(selected) != len(frame.cunning_strikes)
        or len(selected) > (2 if rank >= 11 else 1)
        or sum(COST[key] for key in selected) > (rank + 1) // 2
        or "poison" in selected
        and not unit.rogue_poisoner_kit
        or "stealth" in selected
        and not (unit.hidden or frame.rogue_hidden)
    ):
        raise ValueError("诡诈打击选项、骰数或毒药工具不符合要求")


def sneak_attack(ctx, frame, unit):
    check_strikes(unit, frame)
    count = (max(1, level(unit)) + 1) // 2 - sum(
        COST[key] for key in frame.cunning_strikes
    )
    frame.extra_damage.extend([6] * count)
    frame.rogue_sneak = True
    frame.rogue_sneak_dice = count
    ctx.state.used_this_turn.append(sneak_key(unit))


def uncanny_dodge(ctx, frame, unit, source, amount):
    from .state import AttackFrame

    if (
        level(unit) >= 5
        and amount > 0
        and source
        and isinstance(frame, AttackFrame)
        and frame.target_id == unit.id
        and frame.hit
        and unit.reactions
        and not disabled(unit)
        and sees_creature(ctx.state, unit, source)
        and ctx.journal
        and ask(ctx, frame, unit, DODGE, source, "incoming-hit", option=str(amount))
    ):
        ctx.spend(frame, unit, action="reactions")
        return amount // 2
    return amount


def reliable(unit, skill):
    return 10 if level(unit) >= 7 and skill in unit.skill_proficiencies else 1


def stroke(ctx, frame, unit, purpose):
    if (
        level(unit) >= 20
        and unit.resources.get(LUCK)
        and ctx.journal
        and ask(ctx, frame, unit, LUCK, unit, purpose)
    ):
        ctx.spend(frame, unit, resource=LUCK)
        return True
    return False


def trip(ctx, frame, unit, target):
    from .paladin import immune

    if (
        target.hp
        and target.size <= 3
        and not immune(ctx.state, target, "prone")
        and not save(ctx, frame, target, "dex", dc(unit))
    ):
        target.prone = True
        ctx.emit("prone", frame, target=target.id)


def poison_damage(ctx, frame, unit, target):
    if (
        subclass(unit, "assassin", 13)
        and target.hp
        and "poison" not in target.damage_immunities
    ):
        amount = sum(ctx.roll(frame, 6, POISON) for _ in range(2))
        ctx.damage(frame, target, amount, damage_type="poison", bypass_resistance=True)


def apply_poison(ctx, frame, unit, target):
    if not save(ctx, frame, target, "con", dc(unit), condition="poisoned"):
        poison_damage(ctx, frame, unit, target)
        if target.hp:
            buff(ctx, frame, target, POISONED, seconds=60, dc=dc(unit), option=POISON)


def withdraw(ctx, frame, unit):
    from .paladin import fear_sources

    if not ctx.journal or disabled(unit):
        return
    fears = fear_sources(ctx.state, unit)

    def away(a, b):
        return all(
            at_distance(ctx.state, b, source.location, unit.altitude, source.altitude)
            >= at_distance(
                ctx.state, a, source.location, unit.altitude, source.altitude
            )
            for source in fears
        )

    routes = {
        f"{x},{y}": path
        for (x, y), (_, path) in movement_routes(
            ctx.state, unit, speed(unit) // 2, can_step=away
        ).items()
    }
    if routes and (
        choice := ask(
            ctx,
            frame,
            unit,
            CUNNING + ".withdraw",
            unit,
            "destination",
            target_ids=routes,
        )
    ):
        forced_move(ctx, frame, unit, routes[choice])


def after_hit(ctx, frame, unit, target, weapon):
    from .rogue_paths import rend, versatile_trip

    if not frame.rogue_sneak:
        return
    if "stealth" in frame.cunning_strikes and frame.rogue_hidden:
        unit.hidden = frame.rogue_hidden.model_copy(deep=True)
        buff(ctx, frame, unit, STEALTH)
        ctx.emit("sneak_hidden", frame, actor=unit.id)
    for choice in frame.cunning_strikes:
        if choice == "withdraw":
            withdraw(ctx, frame, unit)
        elif not target.hp or target.banished:
            continue
        elif choice == "poison":
            apply_poison(ctx, frame, unit, target)
        elif choice == "trip":
            trip(ctx, frame, unit, target)
            versatile_trip(ctx, frame, unit, target)
        elif choice == "daze" and not save(ctx, frame, target, "con", dc(unit)):
            buff(ctx, frame, target, DAZE)
        elif choice == "knockout":
            from .paladin import immune
            from .effects import drop_concentration

            if not immune(ctx.state, target, "unconscious") and not save(
                ctx, frame, target, "con", dc(unit), condition="unconscious"
            ):
                buff(ctx, frame, target, KNOCKED, seconds=60, dc=dc(unit))
                target.prone = True
                drop_concentration(ctx, frame, target)
        elif choice == "obscure":
            from .paladin import immune

            if not immune(ctx.state, target, "blinded") and not save(
                ctx, frame, target, "dex", dc(unit), condition="blinded"
            ):
                buff(ctx, frame, target, BLINDED, option=OBSCURED)
                target.buff[-1].expires_round = ctx.state.round + int(
                    ctx.state.order.index(target.id) <= ctx.state.turn_index
                )
    rend(ctx, frame, unit, target, weapon)


def allowed_budget(ctx, unit, kind, spend):
    if (
        kind not in {"actions", "bonus_actions", "move"}
        or ctx.state.current is not unit
        or not has(unit, DAZED)
    ):
        return
    prefix = f"{DAZED}:{unit.id}:"
    used = next(
        (key for key in ctx.state.used_this_turn if key.startswith(prefix)), None
    )
    if used and (kind != "move" or used != prefix + kind):
        raise ValueError("恍惚时只能选择移动、一个动作或一个附赠动作")
    if spend and not used:
        ctx.state.used_this_turn.append(prefix + kind)


def start_turn(ctx, frame, unit):
    if has(unit, DAZE):
        clear_matching(ctx, frame, unit, lambda row: row.definition_id == DAZE)
        buff(ctx, frame, unit, DAZED)


def end_turn(ctx, frame, unit):
    if has(unit, STEALTH) and unit.hidden:
        from .actions import reveal

        for key in list(unit.hidden.from_ids):
            observer = ctx.state.creatures.get(key)
            if observer and not separated(ctx.state, observer.location, unit.location):
                reveal(ctx, frame, unit, "stealth_cover", key)
    clear_matching(
        ctx,
        frame,
        unit,
        lambda row: row.definition_id in {DAZED, AIMED, STEALTH}
        or row.definition_id == BLINDED
        and row.option == OBSCURED
        and row.expires_round <= ctx.state.round,
    )
    if not unit.hp or unit.banished:
        return
    for effect in list(unit.buff):
        if (
            effect.option not in {POISON, "rogue.soulknife.rend_mind"}
            and effect.definition_id != KNOCKED
        ):
            continue
        source = ctx.state.creatures.get(effect.source_id)
        if not source:
            continue
        rider = CastFrame(
            id=f"{frame.id}:rogue:{effect.instance_id}", actor_id=source.id
        )
        if save(
            ctx,
            rider,
            unit,
            "wis" if effect.option == "rogue.soulknife.rend_mind" else "con",
            effect.dc,
        ):
            clear_matching(ctx, frame, unit, lambda row: row is effect)
        elif effect.option == POISON:
            poison_damage(ctx, rider, source, unit)


def pools(rank):
    if rank >= 20:
        yield LUCK, "幸运一击", 1, 1


ROGUE_ACTIONS = (
    Action(AIM, "feature:rogue-3-steady-aim", check_aim, aim, CastFrame),
    Action(DASH, "feature:rogue-2-cunning-action", check_bonus, dash, UtilityFrame),
    Action(
        DISENGAGE,
        "feature:rogue-2-cunning-action",
        check_bonus,
        disengage,
        UtilityFrame,
    ),
    Action(HIDE, "feature:rogue-2-cunning-action", check_hide, hide, UtilityFrame),
)
ROGUE_BUFFS = tuple(
    Buff(key, source)
    for key, source in (
        (AIMED, "feature:rogue-3-steady-aim"),
        (DAZE, "feature:rogue-14-devious-strikes"),
        (DAZED, "feature:rogue-14-devious-strikes"),
        (KNOCKED, "feature:rogue-14-devious-strikes"),
        (STEALTH, "feature:thief-9-supreme-sneak"),
    )
)
