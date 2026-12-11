"""The 2024 Cleric's combat actions and domain traits."""

from .d20 import ask
from .effects import buff, clear_matching, disabled, has, save
from .geometry import at_distance, open_cell, sees_creature, separated, visible
from .registry import Action, Buff, Rule
from .state import AttackFrame, CastFrame, DamageDie, Effect, Zone

CHANNEL = "cleric.channel_divinity"
SPARK = "cleric.divine_spark"
TURN = "cleric.turn_undead"
TURNED = TURN + ".turned"
SEAR = "cleric.sear_undead"
STRIKE = "cleric.divine_strike"
POTENT = "cleric.potent_spellcasting"
INTERVENTION = "cleric.divine_intervention"
WISH = "cleric.greater_divine_intervention"
PRESERVE = "cleric.life.preserve_life"
DAWN = "cleric.light.radiance_of_the_dawn"
FLARE = "cleric.light.warding_flare"
CORONA = "cleric.light.corona_of_light"
CORONA_END = CORONA + ".dismiss"
CORONA_EFFECT = CORONA + ".aura"
PRIEST = "cleric.war.war_priest"
GUIDED = "cleric.war.guided_strike"
WAR_GOD = "cleric.war.war_gods_blessing"
TRICKSTER = "cleric.trickery.blessing_of_the_trickster"
TRICKSTER_EFFECT = TRICKSTER + ".effect"
DUPLICITY = "cleric.trickery.invoke_duplicity"
DUPLICITY_MOVE = DUPLICITY + ".move"
DUPLICITY_END = DUPLICITY + ".dismiss"
DUPLICITY_EFFECT = DUPLICITY + ".illusion"

DOMAINS = {
    "life": {
        3: "aid bless cure-wounds lesser-restoration",
        5: "mass-healing-word revivify",
        7: "aura-of-life death-ward",
        9: "greater-restoration mass-cure-wounds",
    },
    "light": {
        3: "burning-hands faerie-fire scorching-ray see-invisibility",
        5: "daylight fireball",
        7: "arcane-eye wall-of-fire",
        9: "flame-strike scrying",
    },
    "war": {
        3: "guiding-bolt magic-weapon shield-of-faith spiritual-weapon",
        5: "crusader-s-mantle spirit-guardians",
        7: "fire-shield freedom-of-movement",
        9: "hold-monster steel-wind-strike",
    },
    "trickery": {
        3: "charm-person disguise-self invisibility pass-without-trace",
        5: "hypnotic-pattern nondetection",
        7: "confusion dimension-door",
        9: "dominate-person modify-memory",
    },
}
CLERIC_CANTRIPS = frozenset(
    "guidance light mending resistance sacred-flame spare-the-dying thaumaturgy toll-the-dead word-of-radiance".split()
)
CORONA_SPELLS = frozenset(
    "burning-hands fireball sacred-flame word-of-radiance flame-strike guiding-bolt scorching-ray spirit-guardians wall-of-fire fire-bolt".split()
)


def domain_key(value):
    if value:
        value = value.removesuffix("-domain").removeprefix("domain-of-")
    return value if value in DOMAINS else None


def level(unit):
    return unit.classes.get("cleric", 0)


def wisdom(unit):
    return (unit.ability_scores.get("wis", 10) - 10) // 2


def domain(unit, name, minimum):
    return level(unit) >= minimum and domain_key(unit.cleric_domain) == name


def pools(subclass, rank, wis):
    if rank >= 2:
        yield CHANNEL, "引导神力", 4 if rank >= 18 else 3 if rank >= 6 else 2, 1
    uses = max(1, wis)
    if domain_key(subclass) == "light" and rank >= 3:
        yield FLARE, "守御闪光", uses, uses if rank >= 6 else 0
        if rank >= 17:
            yield CORONA, "光冕", uses, 0
    if domain_key(subclass) == "war" and rank >= 3:
        yield PRIEST, "战争祭司", uses, uses


def check_action(ctx, unit, minimum, *, school=None, resource=None, budget="actions"):
    from .actions import check_turn

    check_turn(ctx, unit)
    if level(unit) < minimum or school and not domain(unit, school, minimum):
        raise ValueError("牧师等级或领域不符合要求")
    if (
        budget
        and not getattr(unit, budget)
        or resource
        and not unit.resources.get(resource, 0)
    ):
        raise ValueError("动作或牧师资源不足")


def near(ctx, first, second, feet):
    return (
        at_distance(
            ctx.state, first.location, second.location, first.altitude, second.altitude
        )
        <= feet
    )


def selected(
    ctx, frame, *, limit=30, count=None, undead=False, sight=False, willing=False
):
    unit = ctx.state.creatures[frame.actor_id]
    if (
        not frame.targets
        or count
        and len(frame.targets) != count
        or len(set(frame.targets)) != len(frame.targets)
    ):
        raise ValueError("选择正确数量的不同生物")
    result = []
    for key in frame.targets:
        target = ctx.state.creatures.get(key)
        if (
            not target
            or target.dead
            or target.banished
            or target is unit
            and undead
            or undead
            and target.creature_type != "undead"
            or not near(ctx, unit, target, limit)
            or willing
            and not ctx.state.allied(target, unit)
            or sight
            and not sees_creature(ctx.state, unit, target)
            or separated(ctx.state, unit.location, target.location)
        ):
            raise ValueError("目标超出范围、遭到遮挡或类型不符合要求")
        result.append(target)
    return result


def check_spark(ctx, unit, frame):
    check_action(ctx, unit, 2, resource=CHANNEL)
    if frame and (
        selected(ctx, frame, count=1, sight=True)[0] is unit
        or frame.option not in {"heal", "radiant", "necrotic"}
    ):
        raise ValueError("请选择另一名生物及火花效果")


def spark(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    target = selected(ctx, frame, count=1, sight=True)[0]
    ctx.spend(frame, unit, action="actions", resource=CHANNEL)
    count = 1 + sum(level(unit) >= rank for rank in (7, 13, 18))
    healing = frame.option == "heal"
    amount = max(
        0,
        wisdom(unit)
        + sum(
            ctx.roll(frame, 8, SPARK, maximized=healing and domain(unit, "life", 17))
            for _ in range(count)
        ),
    )
    if healing:
        ctx.heal(frame, target, amount)
    else:
        if save(ctx, frame, target, "con", unit.spell_dc):
            amount //= 2
        ctx.damage(frame, target, amount, damage_type=frame.option)
    ctx.finish()


def check_turn_undead(ctx, unit, frame):
    check_action(ctx, unit, 2, resource=CHANNEL)
    if frame:
        selected(ctx, frame, undead=True)
        if frame.option not in (None, "sear") or (
            frame.option == "sear" and level(unit) < 5
        ):
            raise ValueError("五级后可在驱散时选择灼净亡灵")
        if any(not ctx.state.creatures[key].hp for key in frame.targets):
            raise ValueError("驱散亡灵只影响仍在行动的亡灵")


def turn_undead(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, action="actions", resource=CHANNEL)
    damage = None
    for target in selected(ctx, frame, undead=True):
        if not save(ctx, frame, target, "wis", unit.spell_dc, condition="frightened"):
            if level(unit) >= 5 and frame.option == "sear":
                if damage is None:
                    damage = sum(
                        ctx.roll(frame, 8, SEAR) for _ in range(max(1, wisdom(unit)))
                    )
                ctx.damage(frame, target, damage, damage_type="radiant")
            if target.hp:
                buff(ctx, frame, target, TURNED, seconds=60)
                from .effects import drop_concentration

                drop_concentration(ctx, frame, target)
    ctx.finish()


def turn_sources(unit):
    return {e.source_id for e in unit.buff if e.definition_id == TURNED}


def turn_fades(ctx, frame, unit, *, injured=False):
    if injured:
        clear_matching(ctx, frame, unit, lambda effect: effect.definition_id == TURNED)
    if disabled(unit):
        for target in ctx.state.creatures.values():
            clear_matching(
                ctx,
                frame,
                target,
                lambda effect: effect.definition_id == TURNED
                and effect.source_id == unit.id,
            )


def check_preserve(ctx, unit, frame):
    check_action(ctx, unit, 3, school="life", resource=CHANNEL)
    if frame:
        chosen = selected(ctx, frame)
        if set(frame.allocations) != set(frame.targets) or sum(
            frame.allocations.values()
        ) > 5 * level(unit):
            raise ValueError("治疗分配必须逐个对应目标，且不得超过总量")
        for target in chosen:
            amount = frame.allocations[target.id]
            if not 0 < amount <= target.max_hp // 2 - target.hp:
                raise ValueError("维持生命只能把浴血目标治疗到一半生命值")


def preserve(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, action="actions", resource=CHANNEL)
    for key, amount in frame.allocations.items():
        ctx.heal(frame, ctx.state.creatures[key], amount)
    ctx.finish()


def check_dawn(ctx, unit, frame):
    check_action(ctx, unit, 3, school="light", resource=CHANNEL)
    if frame and frame.targets:
        selected(ctx, frame)


def dawn(ctx, frame):
    from .spells.level_02.areas import MAGICAL_DARKNESS
    from .spells.level_03.fey import FEY_DARKNESS
    from .effects import drop_concentration, has_concentration_effect

    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, action="actions", resource=CHANNEL)
    for zone in list(ctx.state.zones):
        if zone.effect.definition_id not in {MAGICAL_DARKNESS, FEY_DARKNESS}:
            continue
        obj = ctx.state.objects.get(zone.effect.option)
        center = obj.location if obj else zone.center
        reach = 45 if zone.effect.definition_id == MAGICAL_DARKNESS else 30
        if (
            center
            and at_distance(ctx.state, unit.location, center, unit.altitude) <= reach
        ):
            ctx.state.zones.remove(zone)
            source = ctx.state.creatures.get(zone.effect.source_id)
            if (
                source
                and source.concentration == zone.effect.concentration_id
                and not has_concentration_effect(ctx.state, source.concentration)
            ):
                drop_concentration(ctx, frame, source)
            ctx.emit(
                "magical_darkness_dispelled", frame, target=zone.effect.instance_id
            )
    amount = (
        level(unit) + sum(ctx.roll(frame, 10, DAWN) for _ in range(2))
        if frame.targets
        else 0
    )
    from .spells.level_05.control import save_damage

    for target in selected(ctx, frame) if frame.targets else ():
        if target is not unit and target.hp:
            passed = save(
                ctx,
                frame,
                target,
                "con",
                unit.spell_dc,
                disadvantage=corona_penalty(ctx, frame, target, unit, dawn=True),
                magical=True,
            )
            ctx.damage(
                frame,
                target,
                save_damage(ctx, target, passed, amount),
                damage_type="radiant",
            )
    ctx.finish()


def warding_flare(ctx, frame, attacker, disadvantage):
    if not ctx.journal:
        return False
    for unit in ctx.state.creatures.values():
        if (
            domain(unit, "light", 3)
            and (not disadvantage or level(unit) >= 6)
            and unit.reactions
            and unit.resources.get(FLARE, 0)
            and not disabled(unit)
            and near(ctx, unit, attacker, 30)
            and sees_creature(ctx.state, unit, attacker)
            and ask(ctx, frame, unit, FLARE, attacker, "before-attack")
        ):
            ctx.spend(frame, unit, action="reactions", resource=FLARE)
            target = ctx.state.creatures[frame.target_id]
            if domain(unit, "light", 6) and ask(
                ctx, frame, unit, FLARE + ".temp_hp", target, "temp-hp"
            ):
                hp = wisdom(unit) + sum(ctx.roll(frame, 6, FLARE) for _ in range(2))
                ctx.grant_temp_hp(frame, target, max(0, hp))
            return True
    return False


def check_corona(ctx, unit, frame):
    check_action(ctx, unit, 17, school="light", resource=CORONA)


def corona(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, action="actions", resource=CORONA)
    buff(ctx, frame, unit, CORONA_EFFECT, seconds=60)
    ctx.finish()


def check_corona_end(ctx, unit, frame):
    check_action(ctx, unit, 17, school="light", budget=None)
    if not has(unit, CORONA_EFFECT):
        raise ValueError("光冕未开启")


def corona_end(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    clear_matching(ctx, frame, unit, lambda e: e.definition_id == CORONA_EFFECT)
    ctx.finish()


def corona_penalty(ctx, frame, target, caster, *, dawn=False):
    spell_id = getattr(frame, "spell_id", None)
    elemental = (spell_id or "").removeprefix("spell.") in CORONA_SPELLS
    if spell_id == "spell.spirit-guardians" and frame.option == "necrotic":
        elemental = False
    return (
        not ctx.state.allied(target, caster)
        and has(caster, CORONA_EFFECT)
        and near(ctx, caster, target, 60)
        and not separated(ctx.state, caster.location, target.location)
        and (dawn or elemental)
    )


def check_priest(ctx, unit, frame):
    from .actions import attack_targets, checked_weapons

    check_action(ctx, unit, 3, school="war", budget="bonus_actions", resource=PRIEST)
    weapons = {
        key: w
        for key, w in checked_weapons(unit, frame).items()
        if w.kind in {"weapon", "unarmed"}
    }
    if frame and frame.weapon_id not in weapons:
        raise ValueError("战争祭司要求武器或徒手打击")
    attack_targets(ctx, unit, frame, weapons.values())


def priest(ctx, frame):
    from .actions import attack

    frame.extra_attack = "war_priest"
    attack(ctx, frame)


def guided_eligible(ctx, frame, owner):
    return (
        domain(owner, "war", 3)
        and not disabled(owner)
        and owner.resources.get(CHANNEL, 0)
        and not frame.hit
        and frame.natural != 1
        and (
            owner.id == frame.actor_id
            or owner.reactions
            and near(ctx, owner, ctx.state.creatures[frame.actor_id], 30)
        )
    )


def guided(ctx, frame, owner):
    ctx.spend(
        frame,
        owner,
        resource=CHANNEL,
        action="reactions" if frame.actor_id != owner.id else None,
    )
    frame.total += 10
    ctx.adjudicate(frame)
    ctx.emit("attack_rejudged", frame, rule_id=GUIDED, hit=frame.hit, total=frame.total)


def divine_strike(ctx, frame, unit, weapon):
    key = f"{STRIKE}:{unit.id}"
    if (
        not ctx.journal
        or level(unit) < 7
        or unit.cleric_blessing != STRIKE
        or ctx.state.current is not unit
        or key in ctx.state.used_this_turn
        or weapon.kind != "weapon"
        or getattr(frame, "spell_id", None)
    ):
        return
    target = ctx.state.creatures[frame.target_id]
    element = ask(
        ctx, frame, unit, STRIKE, target, "hit", target_ids=("radiant", "necrotic")
    )
    if element:
        ctx.state.used_this_turn.append(key)
        frame.typed_damage.extend(
            [DamageDie(damage_type=element, sides=8)] * (2 if level(unit) >= 14 else 1)
        )


def potent_damage(ctx, frame, source, target, spell_id, amount):
    if (
        level(source) < 7
        or source.cleric_blessing != POTENT
        or spell_id.removeprefix("spell.") not in CLERIC_CANTRIPS
    ):
        return amount
    return max(0, amount + wisdom(source))


def potent_temp_hp(ctx, frame, source, spell_id):
    if (
        not ctx.journal
        or level(source) < 14
        or source.cleric_blessing != POTENT
        or spell_id.removeprefix("spell.") not in CLERIC_CANTRIPS
    ):
        return
    key = f"{POTENT}:{frame.id}"
    if key in ctx.state.used_this_turn:
        return
    ctx.state.used_this_turn.append(key)
    choices = [
        unit.id
        for unit in ctx.state.creatures.values()
        if unit.hp and not unit.banished and near(ctx, source, unit, 60)
    ]
    if choices:
        choice = ask(ctx, frame, source, POTENT, source, "temp-hp", target_ids=choices)
        if choice:
            ctx.grant_temp_hp(
                frame, ctx.state.creatures[choice], max(0, 2 * wisdom(source))
            )


def check_trickster(ctx, unit, frame):
    check_action(ctx, unit, 3, school="trickery")
    if frame:
        selected(ctx, frame, count=1, willing=True)


def trickster(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, action="actions")
    for target in ctx.state.creatures.values():
        clear_matching(
            ctx,
            frame,
            target,
            lambda e: e.definition_id == TRICKSTER_EFFECT and e.source_id == unit.id,
        )
    buff(ctx, frame, selected(ctx, frame, count=1, willing=True)[0], TRICKSTER_EFFECT)
    ctx.finish()


def duplicate(state, source):
    return next(
        (
            z
            for z in state.zones
            if z.effect.definition_id == DUPLICITY_EFFECT
            and z.effect.source_id == source.id
        ),
        None,
    )


def duplicate_site(ctx, unit, frame, zone):
    origin = zone.center if zone else unit.location
    point = frame.point
    if (
        not point
        or not open_cell(ctx.state, point)
        or not visible(ctx.state, unit, point)
        or at_distance(ctx.state, origin, point, 0 if zone else unit.altitude) > 30
        or at_distance(ctx.state, unit.location, point, unit.altitude) > 120
    ):
        raise ValueError("请选择移动范围内且可见的空格")
    if (
        frame.option not in (None, "swap")
        or frame.option == "swap"
        and not domain(unit, "trickery", 6)
    ):
        raise ValueError("六级后才可用诡诈换位")


def check_duplicate(ctx, unit, frame, *, moving=False):
    check_action(
        ctx,
        unit,
        3,
        school="trickery",
        budget="bonus_actions",
        resource=None if moving else CHANNEL,
    )
    zone = duplicate(ctx.state, unit)
    if moving and zone is None:
        raise ValueError("没有可以移动的幻象")
    if frame:
        duplicate_site(ctx, unit, frame, zone if moving else None)


def vanish_duplicate(ctx, frame, unit):
    zone = duplicate(ctx.state, unit)
    if zone is None:
        return
    ctx.state.zones.remove(zone)
    ctx.emit("duplicate_dismissed", frame, target=unit.id)
    if domain(unit, "trickery", 17):
        choices = [
            target.id
            for target in ctx.state.creatures.values()
            if not target.dead
            and not target.banished
            and (
                target is unit
                or at_distance(
                    ctx.state, zone.center, target.location, 0, target.altitude
                )
                <= 5
            )
        ]
        choice = (
            ask(ctx, frame, unit, DUPLICITY + ".heal", unit, "heal", target_ids=choices)
            if ctx.journal and choices
            else None
        )
        if choice:
            ctx.heal(frame, ctx.state.creatures[choice], level(unit))


def use_duplicate(ctx, frame, *, moving=False):
    from .spells.level_02.step import teleport

    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, action="bonus_actions", resource=None if moving else CHANNEL)
    if moving:
        zone = duplicate(ctx.state, unit)
        zone.center = frame.point
    else:
        vanish_duplicate(ctx, frame, unit)
        zone = Zone(
            effect=Effect(
                instance_id=frame.id,
                definition_id=DUPLICITY_EFFECT,
                source_id=unit.id,
                expires_round=ctx.state.round + 10,
            ),
            cells=[],
            center=frame.point,
        )
        ctx.state.zones.append(zone)
    if frame.option == "swap":
        origin = unit.location
        teleport(ctx, frame, unit, zone.center)
        zone.center = origin
    ctx.emit("duplicate", frame, target=unit.id, point=zone.center.model_dump())
    ctx.finish()


def check_dismiss(ctx, unit, frame):
    check_action(ctx, unit, 3, school="trickery", budget=None)
    if not duplicate(ctx.state, unit):
        raise ValueError("没有需要解除的幻象")


def dismiss(ctx, frame):
    vanish_duplicate(ctx, frame, ctx.state.creatures[frame.actor_id])
    ctx.finish()


def duplicate_advantage(ctx, attacker, target):
    for unit in ctx.state.creatures.values():
        zone = duplicate(ctx.state, unit)
        if (
            not zone
            or not ctx.state.allied(attacker, unit)
            or at_distance(ctx.state, zone.center, target.location, 0, target.altitude)
            > 5
        ):
            continue
        if (
            domain(unit, "trickery", 17)
            or attacker is unit
            and near(ctx, unit, target, 5)
            and visible(ctx.state, target, zone.center)
        ):
            return True
    return False


def duplicate_origin(ctx, frame, caster):
    zone = duplicate(ctx.state, caster)
    if zone is None or frame.through_gaze:
        raise ValueError("没有可用的诡术分身施法起点")
    return caster.model_copy(update={"location": zone.center, "altitude": 0})


CLERIC_ACTIONS = (
    Action(SPARK, "feature:cleric-2-divine-spark", check_spark, spark, CastFrame),
    Action(
        TURN, "feature:cleric-2-turn-undead", check_turn_undead, turn_undead, CastFrame
    ),
    Action(
        PRESERVE,
        "feature:life-domain-3-preserve-life",
        check_preserve,
        preserve,
        CastFrame,
    ),
    Action(
        DAWN, "feature:light-domain-3-radiance-of-the-dawn", check_dawn, dawn, CastFrame
    ),
    Action(
        CORONA,
        "feature:light-domain-17-corona-of-light",
        check_corona,
        corona,
        CastFrame,
    ),
    Action(
        CORONA_END,
        "feature:light-domain-17-corona-of-light",
        check_corona_end,
        corona_end,
        CastFrame,
    ),
    Action(
        PRIEST, "feature:war-domain-3-war-priest", check_priest, priest, AttackFrame
    ),
    Action(
        TRICKSTER,
        "feature:trickery-domain-3-blessing-of-the-trickster",
        check_trickster,
        trickster,
        CastFrame,
    ),
    Action(
        DUPLICITY,
        "feature:trickery-domain-3-invoke-duplicity",
        check_duplicate,
        use_duplicate,
        CastFrame,
    ),
    Action(
        DUPLICITY_MOVE,
        "feature:trickery-domain-3-invoke-duplicity",
        lambda c, u, f: check_duplicate(c, u, f, moving=True),
        lambda c, f: use_duplicate(c, f, moving=True),
        CastFrame,
    ),
    Action(
        DUPLICITY_END,
        "feature:trickery-domain-3-invoke-duplicity",
        check_dismiss,
        dismiss,
        CastFrame,
    ),
)
CLERIC_RULES = (
    Rule(
        GUIDED,
        "feature:war-domain-3-guided-strike",
        "optional",
        "attack.initial_miss",
        guided,
        guided_eligible,
        innate=True,
    ),
)
CLERIC_BUFFS = tuple(
    Buff(key, source)
    for key, source in (
        (TURNED, "feature:cleric-2-turn-undead"),
        (CORONA_EFFECT, "feature:light-domain-17-corona-of-light"),
        (TRICKSTER_EFFECT, "feature:trickery-domain-3-blessing-of-the-trickster"),
        (DUPLICITY_EFFECT, "feature:trickery-domain-3-invoke-duplicity"),
    )
)


def retreat(ctx, frame, unit):
    from .actions import MOVE, movement_routes, step_budget
    from .effects import effective_speed
    from .state import MoveFrame, PendingAction

    sources = [ctx.state.creatures[key] for key in turn_sources(unit)]
    if not sources or not unit.hp or unit.banished:
        return False
    stride = effective_speed(
        unit, max(unit.speed, unit.natural_flight if unit.altitude else 0)
    )
    if not stride:
        return False

    def clearance(point):
        return min(
            at_distance(
                ctx.state, point, source.location, unit.altitude, source.altitude
            )
            for source in sources
        )

    limit = min(
        stride,
        step_budget(ctx.state, unit, unit.location, unit.altitude, unit.altitude),
    )
    routes = movement_routes(
        ctx.state,
        unit,
        limit,
        can_step=lambda here, point: clearance(point) > clearance(here),
    )
    if not routes:
        return False
    _, path = max(
        routes.values(),
        key=lambda route: (
            clearance(route[1][-1]),
            -route[0],
            -route[1][-1].y,
            -route[1][-1].x,
        ),
    )
    point = path[-1]
    unit.movement = stride
    ctx.state.pending = PendingAction(
        action_id=MOVE,
        frame=MoveFrame(
            id=f"{frame.id}:turned",
            actor_id=unit.id,
            path=path,
            turned=True,
        ),
    )
    ctx.emit("turned_retreat", frame, target=unit.id, point=point.model_dump())
    return True


def healing_value(ctx, frame, unit, count, sides, *, maximize=False):
    amount = max(
        0,
        sum(
            ctx.roll(frame, sides, "healing", maximized=maximize or domain(unit, "life", 17))
            for _ in range(count)
        )
        + unit.spell_modifier,
    )
    if frame.slot and not frame.payment and domain(unit, "life", 3):
        amount += frame.slot + 2
    return amount


def heal_spell_targets(ctx, frame, unit, targets, count, sides):
    from .spells.level_03.support import HOPEFUL

    amounts = {}
    for maximize in dict.fromkeys(has(target, HOPEFUL) for target in targets):
        amounts[maximize] = healing_value(ctx, frame, unit, count, sides, maximize=maximize)
    healed_other = False
    for target in targets:
        before = target.hp
        ctx.heal(frame, target, amounts[has(target, HOPEFUL)])
        healed_other |= target is not unit and target.hp > before
    if healed_other and frame.slot and not frame.payment and domain(unit, "life", 6):
        ctx.heal(frame, unit, frame.slot + 2)


def cleric_payments(unit, spell, rank, *, long_cast=False):
    key = spell.removeprefix("spell.")
    allowed = set()
    if (
        domain(unit, "war", 6)
        and unit.resources.get(CHANNEL)
        and key in {"shield-of-faith", "spiritual-weapon"}
    ):
        allowed.add(WAR_GOD)
    if level(unit) < 10 or not unit.resources.get(INTERVENTION) or rank < 1:
        return allowed
    from app.character_loadout import spells

    row = spells().get(key, {})
    if rank <= 5 and (
        ("cleric" in row.get("classes", [])) or key in CLERIC_COMBAT_SPELLS
    ):
        allowed.add(INTERVENTION)
    if (
        level(unit) >= 20
        and rank <= 8
        and not long_cast
        and not unit.cleric_wish_lockout
    ):
        allowed.add(WISH)
    return allowed


CLERIC_COMBAT_SPELLS = frozenset(
    "aid bless cure-wounds death-ward guiding-bolt heal healing-word mass-healing-word mass-cure-wounds spiritual-weapon spirit-guardians lesser-restoration inflict-wounds revivify shield-of-faith".split()
)


def pay_divine(ctx, frame, unit):
    if frame.payment == WAR_GOD:
        ctx.spend(frame, unit, resource=CHANNEL)
        return True
    if frame.payment == WISH:
        ctx.spend(frame, unit, resource=INTERVENTION)
        unit.cleric_wish_lockout = sum(ctx.roll(frame, 4, WISH) for _ in range(2))
        return True
    return False


def war_spell_expiry(ctx, frame, unit):
    if disabled(unit):
        for target in ctx.state.creatures.values():
            clear_matching(
                ctx,
                frame,
                target,
                lambda e: e.option == WAR_GOD and e.source_id == unit.id,
            )
        ctx.state.zones[:] = [
            z
            for z in ctx.state.zones
            if not (z.effect.option == WAR_GOD and z.effect.source_id == unit.id)
        ]
