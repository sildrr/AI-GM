"""Weapon, focus and defensive callbacks for the 2024 Monk."""

from .actions import ATTACK, EVASION, check_turn, legal_attack_target
from .d20 import ask
from .domination import CHARM_EFFECTS
from .effects import buff, clear_matching, disabled, has, movement_budget, save
from .geometry import at_distance, sees_creature
from .registry import Action, Buff
from .state import AttackFrame, CastFrame, PendingAction, Weapon
from .weapon_mastery import proficiency_bonus, weapon_data

FOCUS = "monk.focus"
METABOLISM = "monk.uncanny_metabolism"
UNARMED = "monk.bonus_unarmed_strike"
FLURRY = "monk.flurry_of_blows"
PATIENT = "monk.patient_defense"
WIND = "monk.step_of_the_wind"
WIND_ACTIVE = WIND + ".effect"
JUMP = "monk.step_of_the_wind.jump"
DEFLECT = "monk.deflect_attacks"
REDIRECT = DEFLECT + ".redirect"
SLOW_FALL = "monk.slow_fall"
STUNNING = "monk.stunning_strike"
STAGGER = STUNNING + ".stagger"
EXPOSED = STUNNING + ".exposed"
SURVIVOR = "monk.disciplined_survivor"
RESTORE = "monk.self_restoration"
DEFENSE = "monk.superior_defense"
GRAPPLE = "monk.unarmed.grapple"
ESCAPE = GRAPPLE + ".escape"
CONTROL = "monk.unarmed.control"
UNARMED_STYLE_GRAPPLE = "fighting-style.unarmed-fighting.grapple-damage"
ELEMENTS = frozenset({"acid", "cold", "fire", "lightning", "thunder"})
CONDITIONS = {
    "charmed": {
        "condition.charmed",
        "spell.summon-fey.step.charmed",
        "bard.glamour.beguiling_magic.charmed",
    } | CHARM_EFFECTS,
    "frightened": {
        "condition.frightened",
        "barbarian.berserker.intimidating_presence.effect",
        "bard.glamour.beguiling_magic.frightened",
        "paladin.abjure_foes.effect",
        "paladin.vengeance.avenging_angel.frightened",
        "spell.summon-undead.frightened",
    },
    "poisoned": {"condition.poisoned", "spell.stinking-cloud.poisoned"},
    "blinded": {"condition.blinded", "spell.color-spray.blinded"},
    "deafened": {"condition.deafened"},
    "paralyzed": {"condition.paralyzed"},
    "stunned": {"condition.stunned"},
}


def level(unit):
    return unit.classes.get("monk", 0)


def subclass_key(value):
    key = (
        (value or "")
        .removeprefix("warrior-of-the-")
        .removeprefix("warrior-of-")
        .removeprefix("way-of-the-")
        .removeprefix("way-of-")
    )
    return key if key in {"elements", "mercy", "shadow", "open-hand"} else None


def subclass(unit, key, minimum):
    return level(unit) >= minimum and subclass_key(unit.monk_subclass) == key


def modifier(unit, ability):
    return (unit.ability_scores.get(ability, 10) - 10) // 2


def dc(unit, ability="wis"):
    return 8 + proficiency_bonus(unit) + modifier(unit, ability)


def die(unit):
    return 6 + 2 * sum(level(unit) >= threshold for threshold in (5, 11, 17))


def unarmored(unit):
    return not (unit.armor_worn or unit.shield_worn or unit.form)


def martial_arts(unit):
    return (
        level(unit) >= 1
        and unarmored(unit)
        and all(monk_weapon(weapon) for weapon in unit.weapons.values())
    )


def monk_weapon(weapon):
    spec = weapon_data(weapon)
    return weapon.kind == "unarmed" or (
        weapon.kind == "weapon"
        and weapon.mode == "melee"
        and (not spec.get("martial") or "light" in spec.get("properties", ()))
    )


def unarmed_weapon(unit):
    from .monk_subclasses import ATTUNEMENT

    ability = (
        "dex"
        if martial_arts(unit) and modifier(unit, "dex") >= modifier(unit, "str")
        else "str"
    )
    bonus = modifier(unit, ability)
    return Weapon(
        id="unarmed",
        kind="unarmed",
        damage_type="bludgeoning",
        attack_ability=ability,
        attack_bonus=bonus + proficiency_bonus(unit),
        damage_sides=die(unit),
        damage_dice=int(martial_arts(unit)),
        damage_bonus=bonus if martial_arts(unit) else max(0, 1 + bonus),
        reach=15 if has(unit, ATTUNEMENT) and not disabled(unit) else 5,
    )


def weapon_for(unit, weapon):
    if not level(unit) or unit.form:
        return weapon
    if weapon.kind == "unarmed":
        return unarmed_weapon(unit)
    if not martial_arts(unit) or not monk_weapon(weapon):
        return weapon
    original = weapon.attack_ability or "str"
    ability = max((original, "dex"), key=lambda key: modifier(unit, key))
    difference = modifier(unit, ability) - modifier(unit, original)
    return weapon.model_copy(
        update={
            "attack_ability": ability,
            "attack_bonus": weapon.attack_bonus + difference,
            "damage_bonus": weapon.damage_bonus + difference,
            "damage_sides": (
                max(die(unit), weapon.damage_sides)
                if weapon.damage_dice == 1
                else weapon.damage_sides
            ),
        }
    )


def speed_bonus(unit):
    rank = level(unit)
    if rank < 2 or not unarmored(unit):
        return 0
    return 10 + 5 * sum(rank >= threshold for threshold in (6, 10, 14, 18))


def acrobatic(unit):
    return level(unit) >= 9 and unarmored(unit)


def check(ctx, unit, minimum, *, group=None, budget=None, focus=0):
    check_turn(ctx, unit)
    if (
        level(unit) < minimum
        or group
        and not subclass(unit, group, minimum)
        or budget
        and not getattr(unit, budget)
        or unit.resources.get(FOCUS, 0) < focus
    ):
        raise ValueError("武僧等级、动作或功力不足")


def spend(ctx, frame, unit, *, budget=None, focus=0):
    ctx.spend(
        frame,
        unit,
        action=budget,
        resource=FOCUS if focus else None,
        resource_amount=max(1, focus),
    )


def flurry_cost(unit):
    from .monk_subclasses import CLOAK_EFFECT

    return int(not has(unit, CLOAK_EFFECT))


def strikes(frame):
    from .state import MonkStrike

    return frame.monk_strikes or [MonkStrike(target=key) for key in frame.targets]


def check_strikes(ctx, unit, frame, *, flurry=False, origin=None):
    from .monk_subclasses import HEALING, HEALING_FLURRY

    if unit.form:
        raise ValueError("当前形态不可使用武僧的徒手打击")
    source = origin or unit
    weapon = unarmed_weapon(unit)
    if frame is None:
        eligible = any(
            legal_attack_target(ctx.state, source, target, weapon)
            for target in ctx.state.creatures.values()
        )
        if not eligible and not (flurry and subclass(unit, "mercy", 3)):
            raise ValueError("触及范围内没有可用目标")
        return
    if frame.monk_strikes and frame.targets:
        raise ValueError("请选择一种方式提交徒手打击目标")
    choices = strikes(frame)
    limit = (3 if level(unit) >= 10 else 2) if flurry else 1
    if not 1 <= len(choices) <= limit:
        raise ValueError("所选徒手打击次数不合法")
    healing = sum(choice.mode == "heal" for choice in choices)
    if healing and (
        not flurry
        or not subclass(unit, "mercy", 3)
        or healing > 1
        and not (subclass(unit, "mercy", 11) and unit.resources.get(HEALING_FLURRY))
    ):
        raise ValueError(f"当前不能用 {HEALING} 替换这些打击")
    for choice in choices:
        target = ctx.state.creatures.get(choice.target)
        if target is None or target.banished:
            raise ValueError("目标不存在或不在战场")
        if choice.mode == "heal":
            from .geometry import separated

            if (
                target.dead
                or distance(ctx, source, target) > 5
                or separated(ctx.state, source.location, target.location)
                or choice.condition
                and level(unit) < 6
                or choice.damage_type
                or choice.technique
            ):
                raise ValueError("予命之手需要触及一个活着的目标")
        elif (
            not legal_attack_target(ctx.state, source, target, weapon)
            or choice.mode != "damage"
            and target.size > unit.size + 1
            or choice.damage_type
            and not valid_damage_type(unit, choice.damage_type)
            or choice.condition
            or choice.technique
            and not (
                flurry and subclass(unit, "open-hand", 3) and choice.mode == "damage"
            )
        ):
            raise ValueError("徒手打击目标、体型或伤害类型不合法")


def valid_damage_type(unit, kind):
    from .monk_subclasses import ATTUNEMENT

    return (
        kind in {"bludgeoning", "force"} and (kind != "force" or level(unit) >= 6)
    ) or (kind in ELEMENTS and has(unit, ATTUNEMENT))


def distance(ctx, first, second):
    return at_distance(
        ctx.state, first.location, second.location, first.altitude, second.altitude
    )


def check_unarmed(ctx, unit, frame):
    check(ctx, unit, 1, budget="bonus_actions")
    if not martial_arts(unit):
        raise ValueError("附赠徒手打击需要满足武艺条件")
    check_strikes(ctx, unit, frame)


def check_flurry(ctx, unit, frame):
    check(ctx, unit, 2, budget="bonus_actions", focus=flurry_cost(unit))
    check_strikes(ctx, unit, frame, flurry=True)


def launch(ctx, frame, unit, target, choice, *, flurry=False):
    from .monk_subclasses import hand_heal
    from .paladin import immune

    if target.dead or target.banished:
        return False
    if choice.mode == "heal":
        from .geometry import separated

        if distance(ctx, unit, target) <= 5 and not separated(
            ctx.state, unit.location, target.location
        ):
            hand_heal(ctx, frame, unit, target, choice.condition)
        return False
    weapon = unarmed_weapon(unit)
    if not legal_attack_target(ctx.state, unit, target, weapon):
        return False
    if choice.mode != "damage":
        if target.size > unit.size + 1:
            return False
        ability = (
            "dex"
            if martial_arts(unit) and modifier(unit, "dex") > modifier(unit, "str")
            else "str"
        )
        if save(
            ctx,
            frame,
            target,
            "dex" if modifier(target, "dex") > modifier(target, "str") else "str",
            dc(unit, ability),
        ):
            return False
        if choice.mode == "grapple":
            if not immune(ctx.state, target, "grappled"):
                for previous in ctx.state.creatures.values():
                    clear_matching(
                        ctx,
                        frame,
                        previous,
                        lambda e: e.definition_id == GRAPPLE and e.source_id == unit.id,
                    )
                buff(ctx, frame, target, GRAPPLE, dc=dc(unit, ability))
        elif choice.mode == "prone":
            if not immune(ctx.state, target, "prone"):
                target.prone = True
                ctx.emit("prone", frame, target=target.id)
        else:
            shift(ctx, frame, unit, target, 5)
        return False
    ctx.state.pending = PendingAction(
        action_id=ATTACK,
        parent=ctx.state.pending,
        frame=AttackFrame(
            id=f"{frame.id}:strike:{frame.effect_index}",
            actor_id=unit.id,
            target_id=target.id,
            weapon_id="unarmed",
            free_strike=True,
            monk_flurry=flurry,
            damage_choice=choice.damage_type,
            monk_technique=choice.technique,
        ),
    )
    return True


def run_strikes(ctx, frame, *, flurry=False):
    from .monk_subclasses import HEALING_FLURRY, offer_fleet

    unit = ctx.state.creatures[frame.actor_id]
    choices = strikes(frame)
    if frame.stage == "build":
        spend(
            ctx,
            frame,
            unit,
            budget="bonus_actions",
            focus=flurry_cost(unit) if flurry else 0,
        )
        if flurry and sum(choice.mode == "heal" for choice in choices) > 1:
            ctx.spend(frame, unit, resource=HEALING_FLURRY)
            frame.monk_mercy_used = True
        frame.stage = "resolve"
    while frame.effect_index < len(choices) and not disabled(unit):
        choice = choices[frame.effect_index]
        frame.effect_index += 1
        if launch(
            ctx, frame, unit, ctx.state.creatures[choice.target], choice, flurry=flurry
        ):
            return
    offer_fleet(ctx, frame, unit)
    ctx.finish()


def flurry(ctx, frame):
    run_strikes(ctx, frame, flurry=True)


def check_control(ctx, unit, frame):
    check_turn(ctx, unit)
    if not level(unit) and "unarmed-fighting" not in unit.fighting_styles:
        raise ValueError("需要武僧或徒手战斗风格")
    if not (unit.actions or unit.monk_attacks):
        raise ValueError("没有可用的攻击动作")
    frame = control_strike(frame)
    if frame and any(
        choice.mode not in {"grapple", "shove", "prone"} for choice in strikes(frame)
    ):
        raise ValueError("请选择擒抱或推撞")
    check_strikes(ctx, unit, frame)


def control_strike(frame):
    if frame and not frame.monk_strikes and frame.option in {"grapple", "shove", "prone"} and len(frame.targets) == 1:
        from .state import MonkStrike

        return frame.model_copy(update={
            "targets": [],
            "monk_strikes": [MonkStrike(target=frame.targets[0], mode=frame.option)],
        })
    return frame


def spend_attack(ctx, frame, unit):
    if unit.monk_attacks:
        unit.monk_attacks -= 1
    else:
        spend(ctx, frame, unit, budget="actions")
        unit.monk_attacks = int(level(unit) >= 5)


def control(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    spend_attack(ctx, frame, unit)
    choice = strikes(control_strike(frame))[0]
    launch(ctx, frame, unit, ctx.state.creatures[choice.target], choice)
    ctx.finish()


def clear_grapples(ctx, frame, target):
    def out_of_reach(effect):
        if effect.definition_id != GRAPPLE:
            return False
        source = ctx.state.creatures.get(effect.source_id)
        return (
            not source
            or disabled(source)
            or target.banished
            or not target.hp
            or distance(ctx, source, target) > unarmed_weapon(source).reach
        )

    clear_matching(ctx, frame, target, out_of_reach)


def grappled_targets(state, unit):
    return (
        target for target in state.creatures.values()
        if target.hp and not target.banished
        and any(
            effect.definition_id == GRAPPLE and effect.source_id == unit.id
            for effect in target.buff
        )
    )


def grappled_by(state, unit):
    from .feats import has_feat

    if not level(unit) and "unarmed-fighting" not in unit.fighting_styles and not has_feat(unit, "grappler"):
        return None
    return next(grappled_targets(state, unit), None)


def dragging_cost(state, unit):
    from .feats import has_feat

    target = grappled_by(state, unit)
    if target and has_feat(unit, "grappler") and target.size <= unit.size:
        return False
    return bool(target and target.size > 0 and unit.size - target.size < 2)


def drag_grappled(ctx, frame, unit, previous, altitude):
    from .effects import trigger_zones
    from .geometry import open_cell, separated

    target = grappled_by(ctx.state, unit)
    if (
        not target
        or disabled(unit)
        or at_distance(ctx.state, previous, target.location, altitude, target.altitude)
        > unarmed_weapon(unit).reach
        or not open_cell(ctx.state, previous, target, altitude)
        or separated(ctx.state, target.location, previous)
    ):
        return
    origin = target.location, target.altitude
    target.location, target.altitude = previous, altitude
    ctx.emit("forced_move", frame, target=target.id, location=previous.model_dump())
    trigger_zones(ctx, frame, target, previous=origin)


def check_escape(ctx, unit, frame):
    check_turn(ctx, unit)
    effects = [row for row in unit.buff if row.definition_id == GRAPPLE]
    if (
        not unit.actions
        or not effects
        or frame
        and (
            frame.option not in {"athletics", "acrobatics"}
            or len(frame.targets) != 1
            or frame.targets[0] not in {row.source_id for row in effects}
        )
    ):
        raise ValueError("选择擒抱者和运动或特技检定")


def escape(ctx, frame):
    from .actions import skill_check

    unit = ctx.state.creatures[frame.actor_id]
    effect = next(
        e
        for e in unit.buff
        if e.definition_id == GRAPPLE and e.source_id == frame.targets[0]
    )
    ctx.spend(frame, unit, action="actions")
    if skill_check(ctx, frame, unit, frame.option, effect.dc) >= effect.dc:
        clear_matching(ctx, frame, unit, lambda other: other is effect)
    ctx.finish()


def check_jump(ctx, unit, frame):
    from .paladin import jump_cost

    check(ctx, unit, 2)
    if not has(unit, WIND_ACTIVE) or not unit.movement:
        raise ValueError("需要功力强化的疾步如风及剩余移动力")
    if frame:
        jump_cost(ctx, unit, frame, multiplier=2, bonus=0)


def jump(ctx, frame):
    from .actions import MOVE
    from .paladin import jump_cost
    from .state import MoveFrame

    unit = ctx.state.creatures[frame.actor_id]
    if frame.effect_index:
        ctx.finish()
        return
    cost = jump_cost(ctx, unit, frame, multiplier=2, bonus=0)
    frame.effect_index = 1
    ctx.state.pending = PendingAction(
        action_id=MOVE,
        parent=ctx.state.pending,
        frame=MoveFrame(
            id=f"{frame.id}:jump", actor_id=unit.id, path=[frame.point], jump_cost=cost
        ),
    )


def stance_check(ctx, unit, frame):
    check(
        ctx,
        unit,
        2,
        budget="bonus_actions",
        focus=int(bool(frame and frame.payment == FOCUS)),
    )
    if frame and frame.payment not in {None, FOCUS}:
        raise ValueError("请选择免费或功力强化版本")


def patient(ctx, frame):
    from .monk_subclasses import offer_fleet

    unit = ctx.state.creatures[frame.actor_id]
    enhanced = frame.payment == FOCUS
    spend(ctx, frame, unit, budget="bonus_actions", focus=int(enhanced))
    if enhanced:
        ctx.refresh_self_buff(frame, unit, EVASION)
        if level(unit) >= 10:
            ctx.grant_temp_hp(
                frame, unit, sum(ctx.roll(frame, die(unit), PATIENT) for _ in range(2))
            )
    ctx.state.used_this_turn.append(f"disengage:{unit.id}")
    offer_fleet(ctx, frame, unit)
    ctx.finish()


def check_wind(ctx, unit, frame):
    stance_check(ctx, unit, frame)
    if frame and frame.targets:
        target = ctx.state.creatures.get(frame.targets[0])
        if (
            level(unit) < 10
            or frame.payment != FOCUS
            or len(frame.targets) != 1
            or not target
            or target is unit
            or not ctx.state.allied(target, unit)
            or not target.hp
            or target.banished
            or target.size > 3
            or distance(ctx, unit, target) > 5
        ):
            raise ValueError("疾步如风须选择触及范围内一名大型或更小的自愿盟友")


def apply_wind(ctx, frame, unit, enhanced):
    from .monk_subclasses import ATTUNEMENT, DESTRUCTIVE

    unit.dashes += 1
    if enhanced:
        buff(
            ctx,
            frame,
            unit,
            WIND_ACTIVE,
            option=frame.targets[0] if frame.targets else None,
            seconds=6,
        )
        ctx.state.used_this_turn.append(f"disengage:{unit.id}")
    if subclass(unit, "elements", 17) and has(unit, ATTUNEMENT):
        buff(ctx, frame, unit, DESTRUCTIVE, seconds=6)
    unit.movement = movement_budget(unit)
    ctx.emit("dash", frame, actor=unit.id, movement=unit.movement)


def wind(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    enhanced = frame.payment == FOCUS
    spend(ctx, frame, unit, budget="bonus_actions", focus=int(enhanced))
    apply_wind(ctx, frame, unit, enhanced)
    ctx.finish()


def shift(ctx, frame, unit, target, feet, *, pull=False):
    from .actions import forced_move, movement_routes

    def distance_at(point):
        return at_distance(
            ctx.state, unit.location, point, unit.altitude, target.altitude
        )

    routes = movement_routes(
        ctx.state,
        target,
        feet,
        can_step=lambda a, b: (
            distance_at(b) < distance_at(a) if pull else distance_at(b) > distance_at(a)
        ),
    )
    if routes:
        _, path = min(
            routes.values(),
            key=lambda r: ((1 if pull else -1) * distance_at(r[1][-1]), r[0]),
        )
        forced_move(ctx, frame, target, path)


def initiative(ctx, frame, unit):
    if level(unit) < 2 or not unit.hp or unit.banished:
        return
    if (
        unit.resources.get(METABOLISM)
        and (unit.resources.get(FOCUS, 0) < level(unit) or unit.hp < unit.max_hp)
        and ctx.journal
        and ask(ctx, frame, unit, METABOLISM, unit, "initiative")
    ):
        ctx.spend(frame, unit, resource=METABOLISM)
        unit.resources[FOCUS] = level(unit)
        ctx.emit(
            "recovered_resource",
            frame,
            owner=unit.id,
            resource=FOCUS,
            remaining=level(unit),
        )
        ctx.heal(frame, unit, level(unit) + ctx.roll(frame, die(unit), METABOLISM))
    elif level(unit) >= 15 and unit.resources.get(FOCUS, 0) < 4:
        unit.resources[FOCUS] = 4
        ctx.emit(
            "recovered_resource", frame, owner=unit.id, resource=FOCUS, remaining=4
        )


def slow_fall(ctx, frame, unit, amount):
    if (
        level(unit) >= 4
        and unit.reactions
        and not disabled(unit)
        and ctx.journal
        and ask(ctx, frame, unit, SLOW_FALL, unit, "fall")
    ):
        ctx.spend(frame, unit, action="reactions")
        return max(0, amount - 5 * level(unit))
    return amount


def deflect(ctx, frame, unit, source, parts, amount):
    if (
        level(unit) < 3
        or not isinstance(frame, AttackFrame)
        or not frame.hit
        or frame.target_id != unit.id
        or not source
        or not amount
        or not unit.reactions
        or disabled(unit)
        or not ctx.journal
        or level(unit) < 13
        and not {"bludgeoning", "piercing", "slashing"}.intersection(parts)
        or not ask(
            ctx, frame, unit, DEFLECT, source, "reduce-damage", option=str(amount)
        )
    ):
        return amount
    ctx.spend(frame, unit, action="reactions")
    remaining = max(
        0,
        amount
        - max(0, ctx.roll(frame, 10, DEFLECT) + modifier(unit, "dex") + level(unit)),
    )
    if not remaining and unit.resources.get(FOCUS):
        from .actions import combat_weapons

        weapon = frame.spell_weapon or combat_weapons(source).get(frame.weapon_id)
        reach = 5 if weapon and weapon.mode == "melee" else 60
        choices = {
            target.id: target
            for target in ctx.state.creatures.values()
            if target is not unit
            and target.hp
            and not target.banished
            and distance(ctx, unit, target) <= reach
            and sees_creature(ctx.state, unit, target)
        }
        if choices and (
            key := ask(
                ctx, frame, unit, REDIRECT, source, "redirect", target_ids=choices
            )
        ):
            spend(ctx, frame, unit, focus=1)
            retaliation = CastFrame(id=f"{frame.id}:deflect", actor_id=unit.id)
            target = choices[key]
            if not save(ctx, retaliation, target, "dex", dc(unit)):
                damage = sum(
                    ctx.roll(retaliation, die(unit), REDIRECT) for _ in range(2)
                ) + modifier(unit, "dex")
                kind = next((key for key in parts if key != "untyped"), None)
                ctx.damage(retaliation, target, max(0, damage), damage_type=kind)
    return remaining


def resist(unit, kind):
    from .monk_subclasses import ATTUNEMENT

    return not disabled(unit) and (
        kind != "force"
        and has(unit, DEFENSE)
        or any(
            effect.definition_id == ATTUNEMENT and effect.option == kind
            for effect in unit.buff
        )
    )


def evasion(unit, passed, amount):
    return (
        (0 if passed else amount // 2)
        if (level(unit) >= 7 or unit.classes.get("rogue", 0) >= 7)
        and not disabled(unit)
        else (amount // 2 if passed else amount)
    )


def reroll_save(ctx, frame, unit, ability):
    if (
        level(unit) >= 14
        and unit.resources.get(FOCUS)
        and ctx.journal
        and ask(ctx, frame, unit, SURVIVOR, unit, f"save:{ability}")
    ):
        spend(ctx, frame, unit, focus=1)
        return True
    return False


def before_hit(ctx, frame, unit, target, weapon):
    from .monk_subclasses import on_hit

    if not level(unit) or not monk_weapon(weapon):
        return
    key = f"{STUNNING}:{unit.id}"
    if (
        level(unit) >= 5
        and target.hp
        and unit.resources.get(FOCUS)
        and key not in ctx.state.used_this_turn
        and ctx.journal
        and ask(ctx, frame, unit, STUNNING, target, "hit")
    ):
        from .paladin import immune

        ctx.state.used_this_turn.append(key)
        spend(ctx, frame, unit, focus=1)
        if save(ctx, frame, target, "con", dc(unit), condition="stunned"):
            buff(ctx, frame, target, STAGGER, seconds=6)
            expires_on_monk_turn(ctx, unit, target)
            buff(ctx, frame, target, EXPOSED, seconds=6)
            expires_on_monk_turn(ctx, unit, target)
        elif not immune(ctx.state, target, "stunned"):
            buff(ctx, frame, target, "condition.stunned", seconds=6)
            expires_on_monk_turn(ctx, unit, target)
            from .effects import drop_concentration

            drop_concentration(ctx, frame, target)
    if weapon.kind == "unarmed":
        on_hit(ctx, frame, unit, target)


def expires_on_monk_turn(ctx, unit, target):
    state = ctx.state
    target.buff[-1].expires_round = state.round + int(
        state.order.index(unit.id) <= state.turn_index
    )


def consume_advantage(ctx, frame, unit, target, weapon):
    from .monk_subclasses import SHADOW_ADVANTAGE

    exposed = has(target, EXPOSED)
    shadow = weapon.mode == "melee" and has(unit, SHADOW_ADVANTAGE)
    if exposed:
        clear_matching(
            ctx, frame, target, lambda effect: effect.definition_id == EXPOSED
        )
    if shadow:
        clear_matching(
            ctx, frame, unit, lambda effect: effect.definition_id == SHADOW_ADVANTAGE
        )
    return exposed or shadow


def cleanse(ctx, frame, unit, condition):
    if condition in CONDITIONS:
        clear_matching(
            ctx,
            frame,
            unit,
            lambda effect: effect.definition_id in CONDITIONS[condition],
        )


def start_turn(ctx, frame, unit):
    from .monk_subclasses import start_subclass_turn

    if disabled(unit) or not ctx.journal:
        return
    if "unarmed-fighting" in unit.fighting_styles:
        victims = [
            target.id for target in grappled_targets(ctx.state, unit)
            if distance(ctx, unit, target) <= unarmed_weapon(unit).reach
        ]
        if victims and (choice := ask(
            ctx, frame, unit, UNARMED_STYLE_GRAPPLE, unit, "grapple-damage", target_ids=victims
        )):
            ctx.damage(
                frame, ctx.state.creatures[choice],
                ctx.roll(frame, 4, "unarmed_grapple_damage"), damage_type="bludgeoning",
            )
    if not level(unit):
        return
    if (
        level(unit) >= 18
        and not has(unit, DEFENSE)
        and unit.resources.get(FOCUS, 0) >= 3
        and ask(ctx, frame, unit, DEFENSE, unit, "start-turn")
    ):
        spend(ctx, frame, unit, focus=3)
        buff(ctx, frame, unit, DEFENSE, seconds=60)
    start_subclass_turn(ctx, frame, unit)


def end_turn(ctx, frame, unit):
    from .monk_subclasses import end_subclass_turn

    clear_matching(ctx, frame, unit, lambda e: e.definition_id == WIND_ACTIVE)
    end_subclass_turn(ctx, frame, unit)
    if level(unit) >= 10 and unit.hp and not unit.banished and ctx.journal:
        choices = [
            key
            for key in ("charmed", "frightened", "poisoned")
            if any(has(unit, effect) for effect in CONDITIONS[key])
        ]
        if choices and (
            choice := ask(
                ctx, frame, unit, RESTORE, unit, "end-turn", target_ids=choices
            )
        ):
            cleanse(ctx, frame, unit, choice)


def pools(key, rank, wis):
    from .monk_subclasses import HEALING_FLURRY, ULTIMATE, WHOLENESS

    if rank >= 2:
        yield FOCUS, "功力", rank, rank
        yield METABOLISM, "运转周天", 1, 0
    if subclass_key(key) == "mercy" and rank >= 11:
        yield HEALING_FLURRY, "生杀予夺", max(1, wis), 0
        if rank >= 17:
            yield ULTIMATE, "命极之手", 1, 0
    if subclass_key(key) == "open-hand" and rank >= 6:
        yield WHOLENESS, "混元体", max(1, wis), 0


MONK_ACTIONS = (
    Action(
        UNARMED,
        "feature:monk-1-bonus-unarmed-strike",
        check_unarmed,
        run_strikes,
        CastFrame,
    ),
    Action(FLURRY, "feature:monk-2-flurry-of-blows", check_flurry, flurry, CastFrame),
    Action(PATIENT, "feature:monk-2-patient-defense", stance_check, patient, CastFrame),
    Action(WIND, "feature:monk-2-step-of-the-wind", check_wind, wind, CastFrame),
    Action(JUMP, "feature:monk-2-step-of-the-wind", check_jump, jump, CastFrame),
    Action(CONTROL, "action:unarmed-strike", check_control, control, CastFrame),
    Action(ESCAPE, "condition:grappled", check_escape, escape, CastFrame),
)
MONK_BUFFS = tuple(
    Buff(key, source)
    for key, source in (
        (DEFENSE, "feature:monk-18-superior-defense"),
        (STAGGER, "feature:monk-5-stunning-strike"),
        (EXPOSED, "feature:monk-5-stunning-strike"),
        (WIND_ACTIVE, "feature:monk-2-step-of-the-wind"),
        (GRAPPLE, "action:unarmed-strike"),
    )
)
