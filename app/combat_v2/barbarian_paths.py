"""Combat behavior for the four 2024 Barbarian paths."""

from . import barbarian
from .actions import combat_weapons, legal_attack_target
from .d20 import ask
from .effects import buff, clear_matching, disabled, has, movement_budget, save
from .geometry import at_distance, open_cell, sees_creature, separated, visible
from .registry import Action, Buff
from .state import AttackFrame, CastFrame
from .weapon_mastery import weapon_data

FRENZY = "barbarian.berserker.frenzy"
RETALIATE = "barbarian.berserker.retaliation"
INTIMIDATE = "barbarian.berserker.intimidating_presence"
INTIMIDATED = INTIMIDATE + ".effect"
EAGLE = "barbarian.wild_heart.eagle_dash"
LIFE_FORCE = "barbarian.world_tree.life_giving_force"
BRANCHES = "barbarian.world_tree.branches"
STOPPED = BRANCHES + ".stopped"
ROOTS = "barbarian.world_tree.battering_roots"
TRAVEL = "barbarian.world_tree.travel"
DIVINE_FURY = "barbarian.zealot.divine_fury"
HEALING = "barbarian.zealot.warrior_of_the_gods"
FANATICAL = "barbarian.zealot.fanatical_focus"
ZEALOUS = "barbarian.zealot.zealous_presence"
ZEALOUS_EFFECT = ZEALOUS + ".effect"
GODS = "barbarian.zealot.rage_of_the_gods"
GODS_FORM = GODS + ".effect"
REVIVIFY = GODS + ".revivification"
RESET = "barbarian.restore_path_feature"
WILD = {"bear", "eagle", "wolf"}
POWERS = {"falcon", "lion", "ram"}
GODS_RESIST = {"necrotic", "psychic", "radiant"}


def distance(ctx, source, target):
    return at_distance(
        ctx.state, source.location, target.location, source.altitude, target.altitude
    )


def animal(unit, style):
    effect = barbarian.active(unit)
    return bool(
        effect and not unit.heavy_armor and style in {effect.option, effect.path_power}
    )


def aspect(unit, style):
    return barbarian.subclass(unit, "wild-heart", 6) and unit.barbarian_aspect == style


def rage_immunity(unit, condition):
    return (
        condition in {"charmed", "frightened"}
        and barbarian.subclass(unit, "berserker", 6)
        and barbarian.raging(unit)
    )


def resistance(unit, kind):
    return (
        barbarian.raging(unit)
        and (
            kind in barbarian.PHYSICAL
            or animal(unit, "bear")
            and kind not in {"force", "psychic", "necrotic", "radiant"}
        )
        or has(unit, GODS_FORM)
        and kind in GODS_RESIST
    )


def flies(unit):
    return (
        animal(unit, "falcon") and not unit.armor_worn or has(unit, GODS_FORM)
    ) and unit.hp


def validate_rage_options(ctx, unit, frame):
    if barbarian.subclass(unit, "wild-heart", 3):
        if frame.option not in WILD or frame.path_power not in (
            POWERS if barbarian.level(unit) >= 14 else {None}
        ):
            raise ValueError("请选择兽性狂暴和已解锁的兽力威能")
    elif frame.option or frame.path_power:
        raise ValueError("该道途没有动物选项")
    if frame.payment and (
        frame.payment != GODS
        or not barbarian.subclass(unit, "zealot", 14)
        or not unit.resources.get(GODS)
    ):
        raise ValueError("神之狂暴不可用")
    if frame.point or frame.travel_allies or frame.long_travel:
        if not barbarian.subclass(unit, "world-tree", 14):
            raise ValueError("世界树之奇旅未解锁")
        validate_travel(ctx, unit, frame)


def start_rage_options(ctx, frame, unit, effect):
    from .monk import cleanse

    effect.path_power = frame.path_power
    if barbarian.subclass(unit, "berserker", 6):
        for condition in ("charmed", "frightened"):
            cleanse(ctx, frame, unit, condition)
        clear_matching(ctx, frame, unit, lambda e: e.definition_id == INTIMIDATED)
    if animal(unit, "eagle"):
        eagle_dash(ctx, frame, unit)
    if barbarian.subclass(unit, "world-tree", 3):
        ctx.grant_temp_hp(frame, unit, barbarian.level(unit))
        if frame.point:
            travel(ctx, frame, unit)
    if frame.payment == GODS:
        ctx.spend(frame, unit, resource=GODS)
        buff(ctx, frame, unit, GODS_FORM, seconds=60)


def end_rage(ctx, frame, effect):
    for unit in ctx.state.creatures.values():
        if unit.temp_hp_source == effect.instance_id:
            unit.temp_hp = 0
            unit.temp_hp_source = None
            ctx.emit("temp_hp", frame, target=unit.id, amount=0)


def eagle_dash(ctx, frame, unit):
    unit.dashes += 1
    unit.movement = movement_budget(unit)
    marker = f"disengage:{unit.id}"
    if marker not in ctx.state.used_this_turn:
        ctx.state.used_this_turn.append(marker)
    ctx.emit("dash", frame, actor=unit.id, movement=unit.movement)


def check_eagle(ctx, unit, frame):
    barbarian.check(ctx, unit, 3, group="wild-heart", budget="bonus_actions")
    if not animal(unit, "eagle"):
        raise ValueError("需要鹰之兽性狂暴")


def use_eagle(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, action="bonus_actions")
    eagle_dash(ctx, frame, unit)
    ctx.finish()


def animal_attack_modes(ctx, unit, target):
    advantage = disadvantage = False
    for source in ctx.state.creatures.values():
        if not barbarian.raging(source) or disabled(source):
            continue
        if (
            source is not unit
            and ctx.state.allied(source, unit)
            and not ctx.state.allied(source, target)
            and animal(source, "wolf")
            and distance(ctx, source, target) <= 5
        ):
            advantage = True
        if (
            not ctx.state.allied(source, unit)
            and not animal(target, "lion")
            and animal(source, "lion")
            and distance(ctx, source, unit) <= 5
        ):
            disadvantage = True
    return advantage, disadvantage


def animal_hit(ctx, frame, unit, target, weapon):
    from .paladin import immune

    if (
        animal(unit, "ram")
        and weapon.mode == "melee"
        and target.size <= 3
        and not target.prone
        and not immune(ctx.state, target, "prone")
        and ctx.journal
        and ask(ctx, frame, unit, barbarian.RAGE + ".ram", target, "hit")
    ):
        target.prone = True
        ctx.emit("prone", frame, target=target.id)


def roots_weapon(unit, weapon):
    return (
        barbarian.subclass(unit, "world-tree", 10)
        and weapon.kind == "weapon"
        and weapon.mode == "melee"
        and {"heavy", "versatile"}.intersection(
            weapon_data(weapon).get("properties", ())
        )
    )


def weapon_reach(state, unit, weapon):
    return weapon.reach + (
        10 if state.current is unit and roots_weapon(unit, weapon) else 0
    )


def roots_mastery(ctx, frame, unit, target, weapon, dealt):
    from .weapon_mastery import mastery_for

    if (
        ctx.state.current is unit
        and roots_weapon(unit, weapon)
        and ctx.journal
        and (
            choice := ask(
                ctx, frame, unit, ROOTS, target, "on-hit", target_ids=["push", "topple"]
            )
        )
    ):
        extra = ctx.registry.masteries[f"weapon.mastery.{choice}"]
        if extra is not mastery_for(ctx, unit, weapon, frame.mastery):
            extra.handler(ctx, frame, unit, target, weapon, dealt)
            ctx.emit("mastery", frame, target=target.id, mastery=extra.id)


def check_targets(ctx, unit, frame, limit):
    if not 1 <= len(frame.targets) <= limit or len(frame.targets) != len(
        set(frame.targets)
    ):
        raise ValueError("请选择数量合法的不同目标")
    targets = [ctx.state.creatures.get(key) for key in frame.targets]
    return targets


def check_presence(ctx, unit, frame):
    barbarian.check(ctx, unit, 14, group="berserker", budget="bonus_actions")
    if not unit.resources.get(INTIMIDATE):
        raise ValueError("威慑之姿次数不足")
    if frame and any(
        target is None
        or target is unit
        or not target.hp
        or target.banished
        or distance(ctx, unit, target) > 30
        or separated(ctx.state, unit.location, target.location)
        for target in check_targets(ctx, unit, frame, len(ctx.state.creatures))
    ):
        raise ValueError("威慑之姿需要30尺光环范围内的目标")


def presence(ctx, frame):
    from .paladin import immune

    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, action="bonus_actions", resource=INTIMIDATE)
    for key in frame.targets:
        target = ctx.state.creatures[key]
        if not immune(ctx.state, target, "frightened") and not save(
            ctx, frame, target, "wis", barbarian.dc(unit), condition="frightened"
        ):
            buff(ctx, frame, target, INTIMIDATED, seconds=60, dc=barbarian.dc(unit))
    ctx.finish()


def end_turn(ctx, frame, unit):
    for effect in list(unit.buff):
        if effect.definition_id == STOPPED:
            clear_matching(ctx, frame, unit, lambda row: row is effect)
        elif effect.definition_id == INTIMIDATED and unit.hp and not unit.banished:
            source_frame = CastFrame(
                id=f"{frame.id}:fear:{effect.source_id}", actor_id=effect.source_id
            )
            if save(ctx, source_frame, unit, "wis", effect.dc, condition="frightened"):
                clear_matching(ctx, frame, unit, lambda row: row is effect)


def after_damage(ctx, frame, unit, source, amount):
    if (
        not amount
        or not source
        or source is unit
        or disabled(unit)
        or not unit.reactions
        or not barbarian.subclass(unit, "berserker", 10)
        or distance(ctx, unit, source) > 5
        or not ctx.journal
    ):
        return
    weapons = [
        key
        for key, weapon in combat_weapons(unit).items()
        if weapon.mode == "melee"
        and legal_attack_target(ctx.state, unit, source, weapon)
    ]
    if weapons and (
        choice := ask(ctx, frame, unit, RETALIATE, source, "damage", target_ids=weapons)
    ):
        ctx.spend(frame, unit, action="reactions")
        ctx.state.reaction_attacks.append(
            AttackFrame(
                id=f"{frame.id}:retaliation:{unit.id}",
                actor_id=unit.id,
                target_id=source.id,
                weapon_id=choice,
                free_strike=True,
                reaction=True,
            )
        )


def valid_landing(ctx, source, mover, point, feet):
    return (
        open_cell(ctx.state, point, mover)
        and at_distance(ctx.state, source.location, point, source.altitude) <= feet
        and visible(ctx.state, source, point)
    )


def validate_travel(ctx, unit, frame):
    if frame.long_travel and getattr(barbarian.active(unit), "travel_spent", False):
        raise ValueError("每次狂暴只能进行一次远距奇旅")
    if (
        frame.point is None
        or frame.point == unit.location
        or not valid_landing(
            ctx, unit, unit, frame.point, 150 if frame.long_travel else 60
        )
        or frame.travel_allies
        and not frame.long_travel
        or len(frame.travel_allies) > 6
    ):
        raise ValueError("世界树之奇旅的目的地、距离或同行人数不合法")
    used = {frame.point.key()}
    for key, point in frame.travel_allies.items():
        ally = ctx.state.creatures.get(key)
        if (
            not ally
            or ally is unit
            or not ctx.state.allied(ally, unit)
            or not ally.hp
            or ally.banished
            or distance(ctx, unit, ally) > 10
            or not open_cell(ctx.state, point, ally)
            or at_distance(ctx.state, frame.point, point) > 10
            or point.key() in used
        ):
            raise ValueError("同行生物或其目的地不符合世界树之奇旅")
        used.add(point.key())


def travel(ctx, frame, unit):
    from .spells.level_02.step import teleport

    if frame.long_travel:
        barbarian.active(unit).travel_spent = True
    teleport(ctx, frame, unit, frame.point)
    for key, point in frame.travel_allies.items():
        teleport(ctx, frame, ctx.state.creatures[key], point)


def check_travel(ctx, unit, frame):
    barbarian.check(ctx, unit, 14, group="world-tree", budget="bonus_actions")
    if not barbarian.raging(unit):
        raise ValueError("世界树之奇旅需要狂暴")
    if frame:
        validate_travel(ctx, unit, frame)


def use_travel(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, action="bonus_actions")
    travel(ctx, frame, unit)
    ctx.finish()


def branches(ctx, frame, owner, target):
    from .spells.level_02.step import teleport

    candidates = [
        cell.location
        for cell in ctx.state.cells
        if open_cell(ctx.state, cell.location, target)
        and cell.location != target.location
        and visible(ctx.state, owner, cell.location)
    ]
    if not candidates:
        return

    def landing_distance(point):
        return at_distance(ctx.state, owner.location, point, owner.altitude)

    nearest = min(landing_distance(point) for point in candidates)
    options = {
        f"{point.x},{point.y}": point
        for point in candidates
        if landing_distance(point) <= max(5, nearest)
    }
    if choice := ask(
        ctx, frame, owner, BRANCHES, target, "start-turn", target_ids=options
    ):
        ctx.spend(frame, owner, action="reactions")
        source_frame = CastFrame(
            id=f"{frame.id}:branches:{owner.id}", actor_id=owner.id
        )
        if not save(ctx, source_frame, target, "str", barbarian.dc(owner)):
            teleport(ctx, source_frame, target, options[choice])
            if target.hp and ask(ctx, frame, owner, STOPPED, target, "speed-zero"):
                buff(ctx, source_frame, target, STOPPED)


def start_turn(ctx, frame, unit):
    if not unit.hp or unit.banished or not ctx.journal:
        return
    effect = barbarian.active(unit)
    if effect and not disabled(unit) and barbarian.subclass(unit, "world-tree", 3):
        choices = [
            target.id
            for target in ctx.state.creatures.values()
            if target is not unit
            and target.hp
            and not target.banished
            and distance(ctx, unit, target) <= 10
        ]
        if choices and (
            key := ask(
                ctx, frame, unit, LIFE_FORCE, unit, "start-turn", target_ids=choices
            )
        ):
            amount = sum(
                ctx.roll(frame, 6, LIFE_FORCE)
                for _ in range(barbarian.damage_bonus(unit))
            )
            ctx.grant_temp_hp(
                frame, ctx.state.creatures[key], amount, source=effect.instance_id
            )
    for owner in ctx.state.creatures.values():
        if (
            owner is not unit
            and owner.reactions
            and not disabled(owner)
            and barbarian.raging(owner)
            and barbarian.subclass(owner, "world-tree", 6)
            and distance(ctx, owner, unit) <= 30
            and sees_creature(ctx.state, owner, unit)
        ):
            branches(ctx, frame, owner, unit)


def divine_fury(ctx, frame, unit, target, weapon, multiplier):
    key = f"{DIVINE_FURY}:{unit.id}"
    if (
        not barbarian.subclass(unit, "zealot", 3)
        or not barbarian.raging(unit)
        or ctx.state.current is not unit
        or weapon.kind not in {"weapon", "unarmed"}
        or key in ctx.state.used_this_turn
    ):
        return []
    ctx.state.used_this_turn.append(key)
    kind = (
        ask(
            ctx,
            frame,
            unit,
            DIVINE_FURY,
            target,
            "first-hit",
            target_ids=["radiant", "necrotic"],
        )
        if ctx.journal
        else None
    ) or "radiant"
    return [
        (
            kind,
            barbarian.level(unit) // 2
            + sum(ctx.roll(frame, 6, DIVINE_FURY) for _ in range(multiplier)),
        )
    ]


def check_heal(ctx, unit, frame):
    barbarian.check(ctx, unit, 3, group="zealot", budget="bonus_actions")
    left = unit.resources.get(HEALING, 0)
    if not left or frame and (not frame.dice_count or frame.dice_count > left):
        raise ValueError("请选择可用神之勇者骰数")


def heal(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(
        frame,
        unit,
        action="bonus_actions",
        resource=HEALING,
        resource_amount=frame.dice_count,
    )
    ctx.heal(
        frame, unit, sum(ctx.roll(frame, 12, HEALING) for _ in range(frame.dice_count))
    )
    ctx.finish()


def fanatical(ctx, frame, unit, ability):
    effect = barbarian.active(unit)
    if (
        effect
        and not effect.fanatical_spent
        and barbarian.subclass(unit, "zealot", 6)
        and ctx.journal
        and ask(ctx, frame, unit, FANATICAL, unit, f"save:{ability}")
    ):
        effect.fanatical_spent = True
        return barbarian.damage_bonus(unit)
    return 0


def check_zealous(ctx, unit, frame):
    barbarian.check(ctx, unit, 10, group="zealot", budget="bonus_actions")
    if not unit.resources.get(ZEALOUS):
        raise ValueError("狂热威仪的次数不足")
    if frame and any(
        target is None
        or not target.hp
        or target.banished
        or distance(ctx, unit, target) > 60
        for target in check_targets(ctx, unit, frame, 10)
    ):
        raise ValueError("狂热威仪需要60尺内至多十名生物")


def zealous(ctx, frame):
    from .weapon_mastery import effect_mark

    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, action="bonus_actions", resource=ZEALOUS)
    for key in frame.targets:
        effect_mark(ctx, frame, ctx.state.creatures[key], ZEALOUS_EFFECT)
    ctx.finish()


def reset_options(unit):
    return (
        [INTIMIDATE]
        if barbarian.subclass(unit, "berserker", 14)
        and not unit.resources.get(INTIMIDATE)
        else []
    ) + (
        [ZEALOUS]
        if barbarian.subclass(unit, "zealot", 10) and not unit.resources.get(ZEALOUS)
        else []
    )


def check_reset(ctx, unit, frame):
    barbarian.check(ctx, unit, 10)
    choices = reset_options(unit)
    if (
        not unit.resources.get(barbarian.RAGE)
        or not choices
        or frame
        and frame.option not in choices
    ):
        raise ValueError("没有可用狂暴次数恢复的已用道途能力")


def reset(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, resource=barbarian.RAGE)
    unit.resources[frame.option] = 1
    ctx.emit(
        "recovered_resource", frame, owner=unit.id, resource=frame.option, remaining=1
    )
    ctx.finish()


def revivification(ctx, frame, target):
    if not ctx.journal:
        return False
    for owner in ctx.state.creatures.values():
        able = owner if owner is not target else owner.model_copy(update={"hp": 1})
        if (
            has(owner, GODS_FORM)
            and not disabled(able)
            and owner.reactions
            and owner.resources.get(barbarian.RAGE)
            and distance(ctx, owner, target) <= 30
            and ask(ctx, frame, owner, REVIVIFY, target, "drop-to-zero")
        ):
            ctx.spend(frame, owner, action="reactions", resource=barbarian.RAGE)
            target.hp = min(target.max_hp, barbarian.level(owner))
            target.stable = False
            target.death_successes = target.death_failures = 0
            ctx.emit(
                "death_prevented",
                frame,
                target=target.id,
                owner=owner.id,
                rule_id=REVIVIFY,
                hp=target.hp,
            )
            return True
    return False


PATH_ACTIONS = tuple(
    Action(key, "feature:" + source, check, handler, CastFrame)
    for key, source, check, handler in (
        (EAGLE, "path-of-the-wild-heart-3-rage-of-the-wilds", check_eagle, use_eagle),
        (
            INTIMIDATE,
            "path-of-the-berserker-14-intimidating-presence",
            check_presence,
            presence,
        ),
        (
            TRAVEL,
            "path-of-the-world-tree-14-travel-along-the-tree",
            check_travel,
            use_travel,
        ),
        (HEALING, "path-of-the-zealot-3-warrior-of-the-gods", check_heal, heal),
        (ZEALOUS, "path-of-the-zealot-10-zealous-presence", check_zealous, zealous),
        (RESET, "barbarian-1-rage", check_reset, reset),
    )
)
PATH_BUFFS = tuple(
    Buff(key, "feature:" + source)
    for key, source in (
        (INTIMIDATED, "path-of-the-berserker-14-intimidating-presence"),
        (STOPPED, "path-of-the-world-tree-6-branches-of-the-tree"),
        (ZEALOUS_EFFECT, "path-of-the-zealot-10-zealous-presence"),
        (GODS_FORM, "path-of-the-zealot-14-rage-of-the-gods"),
    )
)
