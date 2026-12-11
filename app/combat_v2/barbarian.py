"""Shared rage, Reckless Attack and Brutal Strike rules for the 2024 Barbarian."""

from .actions import MOVE, check_turn, movement_routes, step_cost
from .d20 import ask
from .effects import (
    buff,
    clear_matching,
    disabled,
    drop_concentration,
    has,
    movement_budget,
    save,
    speed,
)
from .geometry import at_distance
from .registry import Action, Buff
from .state import CastFrame, MoveFrame, PendingAction, Weapon
from .weapon_mastery import proficiency_bonus, weapon_data

RAGE = "barbarian.rage"
RAGING = RAGE + ".effect"
EXTEND = RAGE + ".extend"
CALM = RAGE + ".end"
RECKLESS = "barbarian.reckless_attack"
RELENTLESS = "barbarian.relentless_rage"
PERSISTENT = "barbarian.persistent_rage"
PRIMAL = "barbarian.primal_knowledge"
BRUTAL = "barbarian.brutal_strike"
HAMSTRING = BRUTAL + ".hamstring"
STAGGER = BRUTAL + ".stagger"
STAGGER_SAVE = STAGGER + ".save"
SUNDER = BRUTAL + ".sunder"
PHYSICAL = {"bludgeoning", "piercing", "slashing"}
PRIMAL_SKILLS = {"acrobatics", "intimidation", "perception", "stealth", "survival"}


def level(unit):
    return unit.classes.get("barbarian", 0)


def subclass_key(value):
    key = (value or "").removeprefix("path-of-the-").removeprefix("path-of-")
    return key if key in {"berserker", "wild-heart", "world-tree", "zealot"} else None


def subclass(unit, key, minimum):
    return level(unit) >= minimum and subclass_key(unit.barbarian_subclass) == key


def modifier(unit, ability):
    return (unit.ability_scores.get(ability, 10) - 10) // 2


def dc(unit):
    return 8 + proficiency_bonus(unit) + modifier(unit, "str")


def uses(rank):
    return 2 + sum(rank >= threshold for threshold in (3, 6, 12, 17))


def mastery_count(rank):
    return 2 + sum(rank >= threshold for threshold in (4, 10))


def damage_bonus(unit):
    return 2 + sum(level(unit) >= threshold for threshold in (9, 16))


def speed_bonus(unit):
    return 10 if level(unit) >= 5 and not unit.heavy_armor else 0


def active(unit):
    return next(
        (effect for effect in unit.buff if effect.definition_id == RAGING), None
    )


def raging(unit):
    return active(unit) is not None and not unit.heavy_armor


def check(ctx, unit, minimum, *, group=None, budget=None):
    check_turn(ctx, unit)
    if (
        level(unit) < minimum
        or group
        and not subclass(unit, group, minimum)
        or budget
        and not getattr(unit, budget)
    ):
        raise ValueError("野蛮人等级、子职或动作不足")


def check_rage(ctx, unit, frame):
    from .barbarian_paths import validate_rage_options

    check(ctx, unit, 1, budget="bonus_actions")
    if unit.heavy_armor or raging(unit) or not unit.resources.get(RAGE):
        raise ValueError("重甲、已狂暴或剩余狂暴次数不足")
    if not frame:
        return
    validate_rage_options(ctx, unit, frame)
    if frame.barb_path:
        if level(unit) < 7 or frame.point:
            raise ValueError("莽驰须达到7级，并单独选择移动路线或传送")
        from .paladin import fear_sources

        threats = (
            () if subclass(unit, "berserker", 6) else fear_sources(ctx.state, unit)
        )
        origin = unit.location
        spent = 0
        for index, point in enumerate(frame.barb_path):
            if any(
                at_distance(
                    ctx.state, point, source.location, unit.altitude, source.altitude
                )
                < at_distance(
                    ctx.state, origin, source.location, unit.altitude, source.altitude
                )
                for source in threats
                if any(cell.location == point for cell in ctx.state.cells)
            ):
                raise ValueError("恐慌时不能主动接近恐惧来源")
            spent += step_cost(
                ctx.state,
                unit,
                origin,
                point,
                unit.altitude,
                transit=index < len(frame.barb_path) - 1,
            )
            origin = point
        if spent > speed(unit) // 2:
            raise ValueError("莽驰不能超过速度的一半")


def start_rage(ctx, frame):
    from .barbarian_paths import start_rage_options

    unit = ctx.state.creatures[frame.actor_id]
    if frame.effect_index:
        ctx.finish()
        return
    ctx.spend(frame, unit, action="bonus_actions", resource=RAGE)
    drop_concentration(ctx, frame, unit)
    buff(ctx, frame, unit, RAGING, option=frame.option, until_next_source_end=True)
    effect = active(unit)
    effect.started_round = ctx.state.round
    if level(unit) >= 15:
        effect.expires_round = ctx.state.round + 100
    start_rage_options(ctx, frame, unit, effect)
    if frame.barb_path and not disabled(unit):
        frame.effect_index = 1
        ctx.state.pending = PendingAction(
            action_id=MOVE,
            parent=ctx.state.pending,
            frame=MoveFrame(
                id=f"{frame.id}:pounce",
                actor_id=unit.id,
                path=frame.barb_path,
                free_movement=speed(unit) // 2,
            ),
        )
        return
    ctx.finish()


def sustain(ctx, source, target):
    if (
        source is None
        or ctx.state.current is not source
        or ctx.state.allied(target, source)
    ):
        return
    extend(source, ctx.state.round)


def extend(unit, round_number):
    if (effect := active(unit)) and level(unit) < 15:
        started = (
            effect.started_round if effect.started_round is not None else round_number
        )
        effect.expires_round = min(
            started + 100, max(effect.expires_round or 0, round_number + 1)
        )


def check_extend(ctx, unit, frame):
    check(ctx, unit, 1, budget="bonus_actions")
    if not raging(unit) or level(unit) >= 15:
        raise ValueError("当前无需延续狂暴")


def extend_action(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, action="bonus_actions")
    extend(unit, ctx.state.round)
    ctx.finish()


def check_end(ctx, unit, frame):
    check(ctx, unit, 1, budget="bonus_actions")
    if not raging(unit):
        raise ValueError("当前没有狂暴")


def end_action(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, action="bonus_actions")
    clear_matching(ctx, frame, unit, lambda effect: effect.definition_id == RAGING)
    ctx.finish()


def refresh(ctx, frame, unit):
    from .barbarian_paths import GODS_FORM

    if active(unit) and (
        unit.heavy_armor
        or not unit.hp
        or unit.unconscious
        or has(unit, "condition.unconscious")
        or level(unit) < 15
        and disabled(unit)
    ):
        clear_matching(ctx, frame, unit, lambda effect: effect.definition_id == RAGING)
    if not unit.hp and has(unit, GODS_FORM):
        clear_matching(
            ctx, frame, unit, lambda effect: effect.definition_id == GODS_FORM
        )


def strength_attack(unit, weapon):
    if weapon.kind == "spell":
        return False
    if weapon.attack_ability:
        return weapon.attack_ability == "str"
    props = weapon_data(weapon).get("properties", ())
    if weapon.finesse or "finesse" in props:
        return modifier(unit, "str") >= modifier(unit, "dex")
    return weapon.mode == "melee" or "thrown" in props


def unarmed_weapon(unit):
    return Weapon(
        id="unarmed",
        kind="unarmed",
        attack_ability="str",
        damage_type="bludgeoning",
        attack_bonus=modifier(unit, "str") + proficiency_bonus(unit),
        damage_dice=0,
        damage_bonus=max(0, 1 + modifier(unit, "str")),
    )


def attack_modes(ctx, frame, unit, target, weapon):
    from .barbarian_paths import animal_attack_modes, ZEALOUS_EFFECT

    if frame.reckless is True and level(unit) < 2:
        raise ValueError("鲁莽攻击尚未解锁")
    if level(unit) >= 2 and ctx.state.current is unit:
        marker = f"{RECKLESS}:checked:{unit.id}"
        if marker not in ctx.state.used_this_turn:
            ctx.state.used_this_turn.append(marker)
            choose = (
                frame.reckless
                if frame.reckless is not None
                else (
                    ctx.journal
                    and ask(ctx, frame, unit, RECKLESS, target, "first-attack")
                )
            )
            if choose:
                ctx.refresh_self_buff(frame, unit, RECKLESS)
        elif frame.reckless is True and not has(unit, RECKLESS):
            raise ValueError("只能在本回合第一次攻击检定时开启鲁莽攻击")
    wild_advantage, wild_disadvantage = animal_attack_modes(ctx, unit, target)
    advantage = (
        has(target, RECKLESS)
        or has(unit, RECKLESS)
        and strength_attack(unit, weapon)
        or has(unit, ZEALOUS_EFFECT)
        or wild_advantage
    )
    return advantage, wild_disadvantage


def validate_brutal(ctx, frame, unit, weapon):
    if not frame.brutal_strikes:
        return
    cap = 2 if level(unit) >= 17 else 1
    allowed = {"forceful", "hamstring"} | (
        {"staggering", "sundering"} if level(unit) >= 13 else set()
    )
    effects = set(frame.brutal_strikes)
    if (
        level(unit) < 9
        or ctx.state.current is not unit
        or not has(unit, RECKLESS)
        or not strength_attack(unit, weapon)
        or frame.disadvantage
        or not frame.advantage
        or not 1 <= len(effects) == len(frame.brutal_strikes) <= cap
        or not effects <= allowed
        or f"{BRUTAL}:{unit.id}" in ctx.state.used_this_turn
    ):
        raise ValueError("凶蛮打击要求本回合尚未使用、鲁莽且无劣势的力量攻击")
    ctx.state.used_this_turn.append(f"{BRUTAL}:{unit.id}")
    frame.advantage = False


def sundering_bonus(ctx, frame, unit, target):
    effects = [
        effect
        for effect in target.buff
        if effect.definition_id == SUNDER and effect.source_id != unit.id
    ]
    if not effects:
        return 0
    clear_matching(ctx, frame, target, lambda effect: effect is effects[0])
    return 5


def attack_damage(ctx, frame, unit, weapon, multiplier):
    from .barbarian_paths import FRENZY

    strength = strength_attack(unit, weapon)
    rage_bonus = damage_bonus(unit) if strength and raging(unit) else 0
    dice = [10] * (2 if level(unit) >= 17 else 1) if frame.brutal_strikes else []
    frenzy = f"{FRENZY}:{unit.id}"
    if (
        rage_bonus
        and has(unit, RECKLESS)
        and subclass(unit, "berserker", 3)
        and ctx.state.current is unit
        and frenzy not in ctx.state.used_this_turn
    ):
        ctx.state.used_this_turn.append(frenzy)
        dice.extend([6] * rage_bonus)
    return rage_bonus + sum(
        ctx.roll(frame, sides, BRUTAL if sides == 10 else FRENZY)
        for sides in dice * multiplier
    )


def on_hit(ctx, frame, unit, target, weapon, dealt):
    from .barbarian_paths import animal_hit, roots_mastery
    from .weapon_mastery import effect_mark, push

    if not level(unit) or not target.hp:
        return
    if "forceful" in frame.brutal_strikes:
        push(
            ctx,
            frame.model_copy(update={"push_distance": 15}),
            unit,
            target,
            weapon,
            dealt,
            maximum_size=None,
        )
        pursue(ctx, frame, unit, target)
    if "hamstring" in frame.brutal_strikes:
        clear_matching(
            ctx, frame, target, lambda effect: effect.definition_id == HAMSTRING
        )
        effect_mark(ctx, frame, target, HAMSTRING)
        target.movement = movement_budget(target)
    if "staggering" in frame.brutal_strikes:
        buff(ctx, frame, target, STAGGER_SAVE)
        effect_mark(ctx, frame, target, STAGGER)
    if "sundering" in frame.brutal_strikes:
        effect_mark(ctx, frame, target, SUNDER)
    animal_hit(ctx, frame, unit, target, weapon)
    roots_mastery(ctx, frame, unit, target, weapon, dealt)


def pursue(ctx, frame, unit, target):
    from .actions import forced_move
    from .paladin import fear_sources

    if not ctx.journal or disabled(unit):
        return
    state = ctx.state

    def distance(point):
        return at_distance(
            state, point, target.location, unit.altitude, target.altitude
        )

    threats = fear_sources(state, unit)

    def can_step(origin, destination):
        return distance(destination) < distance(origin) and all(
            at_distance(
                state, destination, threat.location, unit.altitude, threat.altitude
            )
            >= at_distance(
                state, origin, threat.location, unit.altitude, threat.altitude
            )
            for threat in threats
        )

    routes = {
        f"{x},{y}": path
        for (x, y), (_, path) in movement_routes(
            state, unit, speed(unit) // 2, can_step=can_step
        ).items()
    }
    if routes and (
        choice := ask(
            ctx,
            frame,
            unit,
            BRUTAL + ".pursue",
            target,
            "after-push",
            target_ids=routes,
        )
    ):
        forced_move(ctx, frame, unit, routes[choice])


def save_options(ctx, frame, unit, ability):
    from .barbarian_paths import ZEALOUS_EFFECT

    staggered = has(unit, STAGGER_SAVE)
    if staggered:
        first = next(
            effect for effect in unit.buff if effect.definition_id == STAGGER_SAVE
        )
        clear_matching(ctx, frame, unit, lambda effect: effect is first)
    advance = has(unit, ZEALOUS_EFFECT) or (
        ability == "str"
        and raging(unit)
        or ability == "dex"
        and level(unit) >= 2
        and not disabled(unit)
    )
    return advance, staggered


def check_total(unit, ability, total):
    return (
        max(total, unit.ability_scores.get("str", 10))
        if ability == "str" and level(unit) >= 18
        else total
    )


def skill_ability(ctx, frame, unit, skill, ability):
    if (
        ability != "str"
        and skill in PRIMAL_SKILLS
        and level(unit) >= 3
        and raging(unit)
        and ctx.journal
        and ask(ctx, frame, unit, PRIMAL, unit, f"check:{skill}")
    ):
        return "str"
    return ability


def relentless(ctx, frame, target, lethal):
    if (
        lethal
        or level(target) < 11
        or not raging(target)
        or not ctx.journal
        or not ask(ctx, frame, target, RELENTLESS, target, "drop-to-zero")
    ):
        return False
    dc_value = 10 + 5 * target.resources.get(RELENTLESS, 0)
    target.resources[RELENTLESS] = (dc_value - 10) // 5 + 1
    if not save(ctx, frame, target, "con", dc_value):
        return False
    target.hp = min(target.max_hp, 2 * level(target))
    target.stable = False
    target.death_successes = target.death_failures = 0
    ctx.emit(
        "death_prevented", frame, target=target.id, rule_id=RELENTLESS, hp=target.hp
    )
    return True


def initiative(ctx, frame, unit):
    if (
        level(unit) >= 15
        and unit.hp
        and unit.resources.get(PERSISTENT)
        and unit.resources.get(RAGE, 0) < uses(level(unit))
        and ctx.journal
        and ask(ctx, frame, unit, PERSISTENT, unit, "initiative")
    ):
        ctx.spend(frame, unit, resource=PERSISTENT)
        unit.resources[RAGE] = uses(level(unit))
        ctx.emit(
            "recovered_resource",
            frame,
            owner=unit.id,
            resource=RAGE,
            remaining=unit.resources[RAGE],
        )


def pools(key, rank):
    from .barbarian_paths import GODS, HEALING, INTIMIDATE, ZEALOUS

    yield RAGE, "狂暴", uses(rank), 1
    if rank >= 15:
        yield PERSISTENT, "持久狂暴", 1, 0
    key = subclass_key(key)
    if key == "berserker" and rank >= 14:
        yield INTIMIDATE, "威慑之姿", 1, 0
    if key == "zealot" and rank >= 3:
        yield HEALING, "神之勇者", 4 + sum(
            rank >= threshold for threshold in (6, 12, 17)
        ), 0
        if rank >= 10:
            yield ZEALOUS, "狂热威仪", 1, 0
        if rank >= 14:
            yield GODS, "神之狂暴", 1, 0


BARBARIAN_ACTIONS = (
    Action(RAGE, "feature:barbarian-1-rage", check_rage, start_rage, CastFrame),
    Action(EXTEND, "feature:barbarian-1-rage", check_extend, extend_action, CastFrame),
    Action(CALM, "feature:barbarian-1-rage", check_end, end_action, CastFrame),
)
BARBARIAN_BUFFS = tuple(
    Buff(key, source)
    for key, source in (
        (RAGING, "feature:barbarian-1-rage"),
        (RECKLESS, "feature:barbarian-2-reckless-attack"),
        (HAMSTRING, "feature:barbarian-9-brutal-strike"),
        (STAGGER, "feature:barbarian-13-improved-brutal-strike"),
        (STAGGER_SAVE, "feature:barbarian-13-improved-brutal-strike"),
        (SUNDER, "feature:barbarian-13-improved-brutal-strike"),
    )
)
