"""Combat actions for the four 2024 Monk traditions."""

from . import monk
from .d20 import ask
from .effects import buff, clear_matching, disabled, drop_concentration, has, save
from .geometry import (
    at_distance,
    brightness,
    open_cell,
    separated,
    visible,
)
from .registry import Action, Buff
from .state import CastFrame

ATTUNEMENT = "monk.elements.attunement"
BURST = "monk.elements.elemental_burst"
DESTRUCTIVE = "monk.elements.destructive_stride"
EPITOME = "monk.elements.epitome"
ELEMENT_STRIKE = "monk.elements.elemental_strike"
HARM = "monk.mercy.hand_of_harm"
HEALING = "monk.mercy.hand_of_healing"
HEALING_FLURRY = "monk.mercy.flurry_of_healing_and_harm"
ULTIMATE = "monk.mercy.hand_of_ultimate_mercy"
DARKNESS = "monk.shadow.darkness"
MOVE_DARKNESS = DARKNESS + ".move"
SHADOW_STEP = "monk.shadow.shadow_step"
SHADOW_ADVANTAGE = SHADOW_STEP + ".advantage"
CLOAK = "monk.shadow.cloak_of_shadows"
CLOAK_EFFECT = CLOAK + ".effect"
TECHNIQUE = "monk.open_hand.technique"
ADDLE = TECHNIQUE + ".addle"
WHOLENESS = "monk.open_hand.wholeness_of_body"
FLEET = "monk.open_hand.fleet_step"
PALM = "monk.open_hand.quivering_palm"
PALM_RELEASE = PALM + ".release"
PALM_DISMISS = PALM + ".dismiss"
MERCY_CONDITIONS = {"blinded", "deafened", "paralyzed", "poisoned", "stunned"}


def only_target(ctx, unit, frame, *, dead=False):
    target = (
        ctx.state.creatures.get(frame.targets[0]) if len(frame.targets) == 1 else None
    )
    if (
        not target
        or target.dead != dead
        or target.banished
        or monk.distance(ctx, unit, target) > 5
        or separated(ctx.state, unit.location, target.location)
    ):
        raise ValueError("请选择触及范围内符合条件的目标")
    return target


def check_heal(ctx, unit, frame):
    monk.check(ctx, unit, 3, group="mercy", budget="actions", focus=1)
    if frame:
        only_target(ctx, unit, frame)
        if frame.option and (
            monk.level(unit) < 6 or frame.option not in MERCY_CONDITIONS
        ):
            raise ValueError("生死之触不能解除该状态")


def hand_heal(ctx, frame, unit, target, condition):
    ctx.heal(
        frame,
        target,
        ctx.roll(frame, monk.die(unit), HEALING) + monk.modifier(unit, "wis"),
    )
    if monk.level(unit) >= 6 and condition in MERCY_CONDITIONS:
        monk.cleanse(ctx, frame, target, condition)


def healing(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    monk.spend(ctx, frame, unit, budget="actions", focus=1)
    hand_heal(ctx, frame, unit, only_target(ctx, unit, frame), frame.option)
    ctx.finish()


def check_ultimate(ctx, unit, frame):
    monk.check(ctx, unit, 17, group="mercy", budget="actions", focus=5)
    if not unit.resources.get(ULTIMATE):
        raise ValueError("命极之手次数已用")
    if frame:
        target = only_target(ctx, unit, frame, dead=True)
        if not open_cell(ctx.state, target.location, target, target.altitude):
            raise ValueError("复活目标的站位已被占据或不可用")


def ultimate(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    target = only_target(ctx, unit, frame, dead=True)
    monk.spend(ctx, frame, unit, budget="actions", focus=5)
    ctx.spend(frame, unit, resource=ULTIMATE)
    target.dead = target.stable = False
    target.died_round = None
    amount = max(
        1,
        sum(ctx.roll(frame, 10, ULTIMATE) for _ in range(4))
        + monk.modifier(unit, "wis"),
    )
    target.hp = min(target.max_hp, amount)
    target.death_successes = target.death_failures = 0
    for condition in sorted(MERCY_CONDITIONS):
        monk.cleanse(ctx, frame, target, condition)
    ctx.emit("revived", frame, target=target.id, hp=target.hp)
    ctx.finish()


def check_burst(ctx, unit, frame):
    monk.check(ctx, unit, 6, group="elements", budget="actions", focus=2)
    if frame:
        from .area_spells import make_area

        if frame.option not in monk.ELEMENTS:
            raise ValueError("请选择元能爆发的元素伤害类型")
        make_area(ctx, frame, "sphere", 20, 120)


def burst(ctx, frame):
    from .area_spells import area_creatures, make_area
    from .spells.level_05.control import save_damage

    unit = ctx.state.creatures[frame.actor_id]
    monk.spend(ctx, frame, unit, budget="actions", focus=2)
    area = make_area(ctx, frame, "sphere", 20, 120)
    amount = sum(ctx.roll(frame, monk.die(unit), BURST) for _ in range(3))
    from .bard_colleges import evasion_users

    affected = area_creatures(ctx.state, area)
    dancers = evasion_users(ctx, frame, affected)
    for target in affected:
        passed = save(ctx, frame, target, "dex", monk.dc(unit), magical=True)
        damage = (
            (0 if passed else amount // 2)
            if target.id in dancers
            else save_damage(ctx, target, passed, amount, dex=True, frame=frame)
        )
        ctx.damage(
            frame,
            target,
            damage,
            damage_type=frame.option,
        )
    ctx.finish()


def check_shadow_step(ctx, unit, frame):
    monk.check(ctx, unit, 6, group="shadow", budget="bonus_actions")
    if frame:
        improved = frame.payment == monk.FOCUS
        if (
            improved
            and (monk.level(unit) < 11 or not unit.resources.get(monk.FOCUS))
            or frame.payment not in {None, monk.FOCUS}
        ):
            raise ValueError("无影步不可用")
        point = frame.point
        if (
            not point
            or point == unit.location
            or not open_cell(ctx.state, point, unit)
            or at_distance(ctx.state, unit.location, point, unit.altitude) > 60
            or not visible(ctx.state, unit, point)
            or not improved
            and (
                not in_shadow(ctx.state, unit)
                or brightness(ctx.state, point) == "bright"
            )
        ):
            raise ValueError("请选择暗影步范围内可见的合法空格")
        if frame.targets or frame.monk_strikes:
            if not improved:
                raise ValueError("只有无影步可以附带徒手打击")
            monk.check_strikes(
                ctx,
                unit,
                frame,
                origin=unit.model_copy(update={"location": point, "altitude": 0}),
            )
    elif not in_shadow(ctx.state, unit) and not (
        monk.level(unit) >= 11 and unit.resources.get(monk.FOCUS)
    ):
        raise ValueError("需要处于微光或黑暗中")


def in_shadow(state, unit):
    return brightness(state, unit.location, unit.altitude) != "bright"


def shadow_step(ctx, frame):
    from .spells.level_02.step import teleport

    unit = ctx.state.creatures[frame.actor_id]
    if not frame.effect_index:
        frame.effect_index = 1
        improved = frame.payment == monk.FOCUS
        monk.spend(ctx, frame, unit, budget="bonus_actions", focus=int(improved))
        teleport(ctx, frame, unit, frame.point)
        buff(ctx, frame, unit, SHADOW_ADVANTAGE, seconds=6)
        if improved and not disabled(unit) and (choices := monk.strikes(frame)):
            choice = choices[0]
            if monk.launch(
                ctx, frame, unit, ctx.state.creatures[choice.target], choice
            ):
                return
    ctx.finish()


def check_darkness(ctx, unit, frame):
    from .spells.level_02.areas import darkness_target

    monk.check(ctx, unit, 3, group="shadow", budget="actions", focus=1)
    if frame:
        darkness_target(ctx, frame)


def darkness(ctx, frame):
    from .spells.level_02.areas import darkness as make_darkness

    unit = ctx.state.creatures[frame.actor_id]
    monk.spend(ctx, frame, unit, budget="actions", focus=1)
    drop_concentration(ctx, frame, unit)
    frame.spell_id = "spell.darkness"
    frame.slot = 2
    unit.concentration = frame.id
    make_darkness(ctx, frame)
    ctx.state.zones[-1].effect.skill = DARKNESS
    ctx.finish()


def shadow_zone(state, unit):
    return next(
        (
            zone
            for zone in state.zones
            if zone.effect.skill == DARKNESS
            and zone.effect.concentration_id == unit.concentration
        ),
        None,
    )


def check_cloak(ctx, unit, frame):
    monk.check(ctx, unit, 17, group="shadow", budget="actions", focus=3)
    if not in_shadow(ctx.state, unit):
        raise ValueError("幽影斗篷需要微光或黑暗")


def cloak(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    monk.spend(ctx, frame, unit, budget="actions", focus=3)
    buff(ctx, frame, unit, CLOAK_EFFECT, seconds=60)
    ctx.finish()


def check_wholeness(ctx, unit, frame):
    monk.check(ctx, unit, 6, group="open-hand", budget="bonus_actions")
    if not unit.resources.get(WHOLENESS):
        raise ValueError("混元体次数已用")


def wholeness(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, action="bonus_actions", resource=WHOLENESS)
    ctx.heal(
        frame,
        unit,
        max(1, ctx.roll(frame, monk.die(unit), WHOLENESS) + monk.modifier(unit, "wis")),
    )
    offer_fleet(ctx, frame, unit)
    ctx.finish()


def fleet_key(unit):
    return f"{FLEET}:{unit.id}"


def check_fleet(ctx, unit, frame):
    monk.check(ctx, unit, 11, group="open-hand")
    if fleet_key(unit) not in ctx.state.used_this_turn:
        raise ValueError("流星步需紧接其他附赠动作")
    if frame:
        monk.check_wind(ctx, unit.model_copy(update={"bonus_actions": 1}), frame)


def fleet(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    ctx.state.used_this_turn.remove(fleet_key(unit))
    enhanced = frame.payment == monk.FOCUS
    monk.spend(ctx, frame, unit, focus=int(enhanced))
    monk.apply_wind(ctx, frame, unit, enhanced)
    ctx.finish()


def offer_fleet(ctx, frame, unit):
    if (
        fleet_key(unit) not in ctx.state.used_this_turn
        or disabled(unit)
        or not ctx.journal
    ):
        return
    choices = ["free"] + (["focus"] if unit.resources.get(monk.FOCUS) else [])
    if choice := ask(
        ctx, frame, unit, FLEET, unit, "after-bonus-action", target_ids=choices
    ):
        ctx.state.used_this_turn.remove(fleet_key(unit))
        enhanced = choice == "focus"
        monk.spend(ctx, frame, unit, focus=int(enhanced))
        monk.apply_wind(ctx, CastFrame(id=frame.id, actor_id=unit.id), unit, enhanced)


def palm_target(ctx, unit):
    return next(
        (
            target
            for target in ctx.state.creatures.values()
            if any(
                e.definition_id == PALM and e.source_id == unit.id for e in target.buff
            )
        ),
        None,
    )


def check_palm(ctx, unit, frame):
    monk.check(ctx, unit, 17, group="open-hand")
    target = palm_target(ctx, unit)
    if (
        not target
        or not target.hp
        or target.banished
        or not (unit.actions or unit.monk_attacks)
    ):
        raise ValueError("没有可引爆的内劲或攻击资源")
    if frame and (frame.targets != [target.id] or frame.option not in {None, "attack"}):
        raise ValueError("请选择要引爆内劲的目标")


def release(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    target = palm_target(ctx, unit)
    monk.spend_attack(ctx, frame, unit)
    clear_matching(
        ctx, frame, target, lambda e: e.definition_id == PALM and e.source_id == unit.id
    )
    amount = sum(ctx.roll(frame, 12, PALM) for _ in range(10))
    if save(ctx, frame, target, "con", monk.dc(unit)):
        amount //= 2
    ctx.damage(frame, target, amount, damage_type="force")
    ctx.finish()


def check_dismiss(ctx, unit, frame):
    monk.check(ctx, unit, 17, group="open-hand")
    if not palm_target(ctx, unit):
        raise ValueError("没有可解除的内劲")


def dismiss(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    clear_matching(
        ctx,
        frame,
        palm_target(ctx, unit),
        lambda e: e.definition_id == PALM and e.source_id == unit.id,
    )
    ctx.finish()


def on_hit(ctx, frame, unit, target):
    if not ctx.journal:
        return
    if monk.subclass(unit, "mercy", 3):
        prepare_harm(ctx, frame, unit, target)
    if (
        monk.subclass(unit, "open-hand", 17)
        and unit.resources.get(monk.FOCUS, 0) >= 4
        and ask(ctx, frame, unit, PALM, target, "mark")
    ):
        monk.spend(ctx, frame, unit, focus=4)
        if previous := palm_target(ctx, unit):
            clear_matching(
                ctx,
                frame,
                previous,
                lambda e: e.definition_id == PALM and e.source_id == unit.id,
            )
        buff(ctx, frame, target, PALM)


def prepare_harm(ctx, frame, unit, target):
    remaining = unit.resources.get(monk.FOCUS, 0)
    parent = ctx.state.pending.parent if ctx.state.pending else None
    flurry = parent.frame if frame.monk_flurry and parent else None
    free = bool(
        flurry
        and monk.level(unit) >= 11
        and (flurry.monk_mercy_used or unit.resources.get(HEALING_FLURRY))
    )
    marker = f"{HARM}:{unit.id}"
    if marker in ctx.state.used_this_turn or not (free or remaining):
        return
    options = (["free"] if free else []) + (["focus"] if remaining else [])
    if choice := ask(ctx, frame, unit, HARM, target, "hit", target_ids=options):
        if choice == "free":
            if not flurry.monk_mercy_used:
                ctx.spend(frame, unit, resource=HEALING_FLURRY)
                flurry.monk_mercy_used = True
        else:
            monk.spend(ctx, frame, unit, focus=1)
        ctx.state.used_this_turn.append(marker)
        frame.monk_harm = True


def attack_extras(ctx, frame, unit, target, element, multiplier):
    if frame.monk_harm:
        amount = sum(ctx.roll(frame, monk.die(unit), HARM) for _ in range(multiplier))
        yield "necrotic", max(0, amount + monk.modifier(unit, "wis"))
    marker = f"{EPITOME}:{unit.id}"
    if (
        ctx.state.current is unit
        and monk.subclass(unit, "elements", 17)
        and has(unit, ATTUNEMENT)
        and marker not in ctx.state.used_this_turn
        and ctx.journal
        and ask(ctx, frame, unit, EPITOME, target, "extra-damage")
    ):
        ctx.state.used_this_turn.append(marker)
        yield element, sum(
            ctx.roll(frame, monk.die(unit), EPITOME) for _ in range(multiplier)
        )


def after_hit(ctx, frame, unit, target, element):
    from .paladin import immune

    if not target.hp or not ctx.journal:
        return
    if (
        frame.monk_harm
        and monk.level(unit) >= 6
        and ask(ctx, frame, unit, HARM, target, "poison")
    ):
        buff(ctx, frame, target, "condition.poisoned", until_next_source_end=True)
    if element in monk.ELEMENTS and has(unit, ATTUNEMENT):
        if choice := ask(
            ctx,
            frame,
            unit,
            ELEMENT_STRIKE,
            target,
            "movement",
            target_ids=["pull", "push"],
        ):
            if not save(ctx, frame, target, "str", monk.dc(unit)):
                monk.shift(ctx, frame, unit, target, 10, pull=choice == "pull")
    if frame.monk_flurry and monk.subclass(unit, "open-hand", 3):
        choice = frame.monk_technique or ask(
            ctx,
            frame,
            unit,
            TECHNIQUE,
            target,
            "hit",
            target_ids=["addle", "push", "topple"],
        )
        if choice == "addle":
            buff(ctx, frame, target, ADDLE)
            target.buff[-1].expires_on_owner_turn_start = True
        elif choice == "push" and not save(ctx, frame, target, "str", monk.dc(unit)):
            monk.shift(ctx, frame, unit, target, 15)
        elif (
            choice == "topple"
            and not immune(ctx.state, target, "prone")
            and not save(ctx, frame, target, "dex", monk.dc(unit))
        ):
            target.prone = True
            ctx.emit("prone", frame, target=target.id)


def start_subclass_turn(ctx, frame, unit):
    if monk.subclass(unit, "elements", 3):
        effect = next(
            (effect for effect in unit.buff if effect.definition_id == ATTUNEMENT), None
        )
        if (
            not effect
            and unit.resources.get(monk.FOCUS)
            and ask(ctx, frame, unit, ATTUNEMENT, unit, "start-turn")
        ):
            monk.spend(ctx, frame, unit, focus=1)
            buff(ctx, frame, unit, ATTUNEMENT, seconds=600)
            effect = unit.buff[-1]
        if effect and monk.level(unit) >= 17:
            choice = ask(
                ctx,
                frame,
                unit,
                EPITOME,
                unit,
                "resistance",
                target_ids=sorted(monk.ELEMENTS),
            )
            effect.option = choice if choice else effect.option or "acid"
    if zone := shadow_zone(ctx.state, unit):
        choices = {
            f"{cell.location.x},{cell.location.y}": cell.location
            for cell in ctx.state.cells
            if at_distance(ctx.state, unit.location, cell.location, unit.altitude) <= 60
        }
        if choices and (
            choice := ask(
                ctx, frame, unit, MOVE_DARKNESS, unit, "start-turn", target_ids=choices
            )
        ):
            zone.center = choices[choice]
            zone.effect.option = None
            ctx.emit(
                "zone",
                frame,
                definition_id=zone.effect.definition_id,
                point=zone.center.model_dump(),
            )


def end_subclass_turn(ctx, frame, unit):
    from .effects import trigger_zones

    effect = next((row for row in unit.buff if row.definition_id == CLOAK_EFFECT), None)
    if effect and not open_cell(ctx.state, unit.location, unit, unit.altitude):
        free = (
            cell.location
            for cell in ctx.state.cells
            if open_cell(ctx.state, cell.location, unit, unit.altitude)
        )
        landing = min(
            free,
            key=lambda point: (
                str(point.key()) != effect.option,
                at_distance(
                    ctx.state, unit.location, point, unit.altitude, unit.altitude
                ),
            ),
            default=None,
        )
        if landing is not None:
            previous = unit.location, unit.altitude
            unit.location = landing
            ctx.emit(
                "forced_move", frame, target=unit.id, location=landing.model_dump()
            )
            trigger_zones(ctx, frame, unit, previous=previous)
    clear_matching(
        ctx,
        frame,
        unit,
        lambda e: e.definition_id in {DESTRUCTIVE, SHADOW_ADVANTAGE}
        or e.definition_id == CLOAK_EFFECT
        and not in_shadow(ctx.state, unit),
    )


def after_move(ctx, frame, unit, previous, previous_altitude):
    from .effects import trigger_zones

    cloak = next(
        (effect for effect in unit.buff if effect.definition_id == CLOAK_EFFECT), None
    )
    if cloak and open_cell(ctx.state, previous, unit, previous_altitude):
        cloak.option = str(previous.key())
    if has(unit, monk.WIND_ACTIVE):
        effect = next(e for e in unit.buff if e.definition_id == monk.WIND_ACTIVE)
        ally = ctx.state.creatures.get(effect.option)
        if (
            ally
            and ally.hp
            and not ally.banished
            and at_distance(
                ctx.state, previous, ally.location, previous_altitude, ally.altitude
            )
            <= 5
            and open_cell(ctx.state, previous, ally, previous_altitude)
        ):
            old = ally.location, ally.altitude
            ally.location, ally.altitude = previous, previous_altitude
            ctx.emit(
                "forced_move", frame, target=ally.id, location=previous.model_dump()
            )
            trigger_zones(ctx, frame, ally, previous=old)
    if has(unit, DESTRUCTIVE) and has(unit, ATTUNEMENT) and ctx.journal:
        for target in list(ctx.state.creatures.values()):
            key = f"{DESTRUCTIVE}:{unit.id}:{target.id}"
            if (
                target is not unit
                and target.hp
                and not target.banished
                and key not in ctx.state.used_this_turn
                and monk.distance(ctx, unit, target) <= 5
                and at_distance(
                    ctx.state,
                    previous,
                    target.location,
                    previous_altitude,
                    target.altitude,
                )
                > 5
                and (
                    element := ask(
                        ctx,
                        frame,
                        unit,
                        DESTRUCTIVE,
                        target,
                        "enter-reach",
                        target_ids=sorted(monk.ELEMENTS),
                    )
                )
            ):
                ctx.state.used_this_turn.append(key)
                ctx.damage(
                    frame,
                    target,
                    ctx.roll(frame, monk.die(unit), DESTRUCTIVE),
                    damage_type=element,
                )


SUBCLASS_ACTIONS = tuple(
    Action(key, "feature:" + source, check, effect, CastFrame)
    for key, source, check, effect in (
        (BURST, "warrior-of-the-elements-6-elemental-burst", check_burst, burst),
        (HEALING, "warrior-of-mercy-3-hand-of-healing", check_heal, healing),
        (
            ULTIMATE,
            "warrior-of-mercy-17-hand-of-ultimate-mercy",
            check_ultimate,
            ultimate,
        ),
        (DARKNESS, "warrior-of-shadow-3-darkness", check_darkness, darkness),
        (
            SHADOW_STEP,
            "warrior-of-shadow-6-shadow-step",
            check_shadow_step,
            shadow_step,
        ),
        (CLOAK, "warrior-of-shadow-17-cloak-of-shadows", check_cloak, cloak),
        (
            WHOLENESS,
            "warrior-of-the-open-hand-6-wholeness-of-body",
            check_wholeness,
            wholeness,
        ),
        (FLEET, "warrior-of-the-open-hand-11-fleet-step", check_fleet, fleet),
        (
            PALM_RELEASE,
            "warrior-of-the-open-hand-17-quivering-palm",
            check_palm,
            release,
        ),
        (
            PALM_DISMISS,
            "warrior-of-the-open-hand-17-quivering-palm",
            check_dismiss,
            dismiss,
        ),
    )
)
SUBCLASS_BUFFS = tuple(
    Buff(key, "feature:" + source)
    for key, source in (
        (ATTUNEMENT, "warrior-of-the-elements-3-elemental-attunement"),
        (DESTRUCTIVE, "warrior-of-the-elements-17-elemental-epitome"),
        (SHADOW_ADVANTAGE, "warrior-of-shadow-6-shadow-step"),
        (CLOAK_EFFECT, "warrior-of-shadow-17-cloak-of-shadows"),
        (ADDLE, "warrior-of-the-open-hand-3-open-hand-technique"),
        (PALM, "warrior-of-the-open-hand-17-quivering-palm"),
    )
)
