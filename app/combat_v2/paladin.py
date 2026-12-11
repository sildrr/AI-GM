"""Executable 2024 Paladin features and the four oaths."""

from .d20 import ask
from .domination import CHARM_EFFECTS
from .effects import buff, clear_matching, disabled, has as has_buff, save
from .geometry import at_distance, cell_at, open_cell, sees_creature, separated
from .registry import Action, Buff, Rule
from .state import (
    ActionFrame,
    AttackFrame,
    CastFrame,
    DamageDie,
    PendingAction,
)
from .weapon_mastery import proficiency_bonus

LAY_HANDS = "paladin.lay_on_hands"
CHANNEL = "paladin.channel_divinity"
SENSE = "paladin.divine_sense"
ABJURE = "paladin.abjure_foes"
WRATH = "paladin.ancients.natures_wrath"
SENTINEL = "paladin.ancients.undying_sentinel"
ELDER = "paladin.ancients.elder_champion"
SACRED = "paladin.devotion.sacred_weapon"
NIMBUS = "paladin.devotion.holy_nimbus"
SMITE_WARD = "paladin.devotion.smite_of_protection"
INSPIRING = "paladin.glory.inspiring_smite"
ATHLETE = "paladin.glory.peerless_athlete"
DEFENSE = "paladin.glory.glorious_defense"
LEGEND = "paladin.glory.living_legend"
VOW = "paladin.vengeance.vow_of_enmity"
RELENTLESS = "paladin.vengeance.relentless_avenger"
REVENGE = "paladin.vengeance.soul_of_vengeance"
ANGEL = "paladin.vengeance.avenging_angel"
SMITE = "spell.divine-smite"
FREE_SMITE = "paladin.paladins_smite"
FREE_STEED = "paladin.faithful_steed"
RESET = "paladin.restore_capstone"
DISMISS = "paladin.dismiss_feature"
SWIFT = "paladin.glory.swift"
STOP = RELENTLESS + ".stopped"
PROTECTED = "fighting-style.protection.effect"
ANGEL_FEAR = ANGEL + ".frightened"
RESTRAINED = "condition.restrained"
FEAR = "condition.frightened"
CAPSTONES = {"ancients": ELDER, "devotion": NIMBUS, "glory": LEGEND, "vengeance": ANGEL}
OATH_SPELLS = {
    "ancients": {
        3: "ensnaring-strike speak-with-animals",
        5: "misty-step moonbeam",
        9: "plant-growth protection-from-energy",
        13: "ice-storm stoneskin",
        17: "commune-with-nature tree-stride",
    },
    "devotion": {
        3: "protection-from-evil-and-good shield-of-faith",
        5: "aid zone-of-truth",
        9: "beacon-of-hope dispel-magic",
        13: "freedom-of-movement guardian-of-faith",
        17: "commune flame-strike",
    },
    "glory": {
        3: "guiding-bolt heroism",
        5: "enhance-ability magic-weapon",
        9: "haste protection-from-energy",
        13: "compulsion freedom-of-movement",
        17: "legend-lore yolande-s-regal-presence",
    },
    "vengeance": {
        3: "bane hunter-s-mark",
        5: "hold-person misty-step",
        9: "haste protection-from-energy",
        13: "banishment dimension-door",
        17: "hold-monster scrying",
    },
}
CURES = {
    "poisoned": {"condition.poisoned"},
    "blinded": {"spell.color-spray.blinded", "condition.blinded"},
    "charmed": {"condition.charmed", "spell.summon-fey.step.charmed"} | CHARM_EFFECTS,
    "deafened": {"condition.deafened"},
    "frightened": {FEAR, ABJURE + ".effect", ANGEL_FEAR, "cleric.turn_undead.turned"},
    "paralyzed": {"condition.paralyzed"},
    "stunned": {"condition.stunned"},
}


ACTIVE_FEATURES = {SENSE, ABJURE, WRATH, SACRED, VOW, ATHLETE, *CAPSTONES.values()}


def buff_id(key):
    return key + ".effect" if key in ACTIVE_FEATURES else key


def has(unit, key):
    return has_buff(unit, buff_id(key))


def oath_key(value):
    name = (value or "").removeprefix("oath-of-").removeprefix("the-")
    return name if name in OATH_SPELLS else None


def level(unit):
    return unit.classes.get("paladin", 0)


def charisma(unit):
    return (unit.ability_scores.get("cha", 10) - 10) // 2


def oath(unit, name, rank):
    return level(unit) >= rank and oath_key(unit.paladin_oath) == name


def pools(subclass, rank, cha):
    yield LAY_HANDS, "圣疗", rank * 5, 0
    if rank >= 2:
        yield FREE_SMITE, "圣武斩 · 免费施法", 1, 0
    if rank >= 3:
        yield CHANNEL, "引导神力", 3 if rank >= 11 else 2, 1
    if rank >= 5:
        yield FREE_STEED, "信实坐骑 · 免费施法", 1, 0
    name = oath_key(subclass)
    if rank >= 15 and name == "ancients":
        yield SENTINEL, "不灭哨卫", 1, 0
    if rank >= 15 and name == "glory":
        yield DEFENSE, "辉煌防御", max(1, cha), 0
    if rank >= 20 and name:
        yield CAPSTONES[name], {
            "ancients": "上古斗士",
            "devotion": "至圣光轮",
            "glory": "现世传说",
            "vengeance": "复仇天使",
        }[name], 1, 0


def check_use(ctx, unit, rank, *, subclass=None, budget=None, resource=None):
    from .actions import check_turn

    check_turn(ctx, unit)
    if level(unit) < rank or subclass and not oath(unit, subclass, rank):
        raise ValueError("圣武士职业等级或誓言不足")
    if (
        budget
        and not getattr(unit, budget)
        or resource
        and not unit.resources.get(resource, 0)
    ):
        raise ValueError("圣武士行动资源不足")


def near(state, first, second, reach):
    return (
        at_distance(
            state, first.location, second.location, first.altitude, second.altitude
        )
        <= reach
    )


def touch(ctx, unit, frame):
    target = (
        ctx.state.creatures.get(frame.targets[0]) if len(frame.targets) == 1 else None
    )
    if (
        not target
        or not near(ctx.state, unit, target, 5)
        or target.dead
        or target.banished
        or separated(ctx.state, unit.location, target.location)
    ):
        raise ValueError("请选择触及范围内的生物")
    return target


def cures_for(unit, frame, target):
    keys = set(frame.option.split(",")) if frame.option else set()
    if any(
        key not in CURES or (key != "poisoned" and level(unit) < 14) for key in keys
    ):
        raise ValueError("未解锁指定状态的复原")
    effects = [
        effect
        for effect in target.buff
        if any(effect.definition_id in CURES[key] for key in keys)
    ]
    if any(
        not any(effect.definition_id in CURES[key] for effect in effects)
        for key in keys
    ):
        raise ValueError("目标没有指定的状态")
    return effects


def check_lay(ctx, unit, frame):
    check_use(ctx, unit, 1, budget="bonus_actions", resource=LAY_HANDS)
    if frame:
        target = touch(ctx, unit, frame)
        cost = (frame.dice_count or 0) + 5 * len(cures_for(unit, frame, target))
        if (
            not 0 < cost <= unit.resources[LAY_HANDS]
            or (frame.dice_count or 0) > target.max_hp - target.hp
        ):
            raise ValueError("请选择可用的圣疗点数")


def lay_on_hands(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    target = touch(ctx, unit, frame)
    effects = cures_for(unit, frame, target)
    heal = frame.dice_count or 0
    ctx.spend(
        frame,
        unit,
        action="bonus_actions",
        resource=LAY_HANDS,
        resource_amount=heal + 5 * len(effects),
    )
    clear_matching(ctx, frame, target, lambda effect: effect in effects)
    if heal:
        ctx.heal(frame, target, heal)
    ctx.finish()


def pick_targets(ctx, unit, frame, reach, maximum):
    if not 1 <= len(frame.targets) <= maximum or len(set(frame.targets)) != len(
        frame.targets
    ):
        raise ValueError("请选择有效数量的不同目标")
    result = []
    for key in frame.targets:
        target = ctx.state.creatures.get(key)
        if (
            target is None
            or target is unit
            or not target.hp
            or not near(ctx.state, unit, target, reach)
            or not sees_creature(ctx.state, unit, target)
        ):
            raise ValueError("目标超出范围或不可见")
        result.append(target)
    return result


def check_abjure(ctx, unit, frame):
    check_use(ctx, unit, 9, budget="actions", resource=CHANNEL)
    if frame:
        pick_targets(ctx, unit, frame, 60, max(1, charisma(unit)))


def abjure(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, action="actions", resource=CHANNEL)
    frame.paladin_channel_save = True
    for target in pick_targets(ctx, unit, frame, 60, max(1, charisma(unit))):
        if not immune(ctx.state, target, "frightened") and not save(
            ctx, frame, target, "wis", unit.spell_dc, condition="frightened"
        ):
            buff(ctx, frame, target, buff_id(ABJURE), seconds=60)
    ctx.finish()


def check_wrath(ctx, unit, frame):
    check_use(ctx, unit, 3, subclass="ancients", budget="actions", resource=CHANNEL)
    if frame:
        pick_targets(ctx, unit, frame, 15, len(ctx.state.creatures))


def wrath(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, action="actions", resource=CHANNEL)
    frame.paladin_channel_save = True
    for target in pick_targets(ctx, unit, frame, 15, len(ctx.state.creatures)):
        if not immune(ctx.state, target, "restrained") and not save(
            ctx, frame, target, "str", unit.spell_dc
        ):
            buff(ctx, frame, target, buff_id(WRATH), seconds=60, dc=unit.spell_dc)
    ctx.finish()


def check_sense(ctx, unit, frame):
    check_use(ctx, unit, 3, budget="bonus_actions", resource=CHANNEL)


def sense(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, action="bonus_actions", resource=CHANNEL)
    unit.sense_previous = None
    buff(ctx, frame, unit, buff_id(SENSE))
    sense_positions(ctx, frame, unit)
    ctx.finish()


def sense_positions(ctx, frame, unit):
    if not has(unit, SENSE) or disabled(unit):
        return
    targets = [
        dict(
            id=other.id,
            creature_type=other.creature_type,
            location=other.location.model_dump(),
        )
        for other in ctx.state.creatures.values()
        if other is not unit
        and other.hp
        and not other.banished
        and other.creature_type in {"celestial", "fiend", "undead"}
        and near(ctx.state, unit, other, 60)
    ]
    if unit.sense_previous != targets:
        ctx.emit("divine_sense", frame, owner=unit.id, subjects=targets)
        unit.sense_previous = targets


def aura_radius(unit):
    return 30 if level(unit) >= 18 else 10


def in_aura(state, source, target):
    return (
        level(source) >= 6
        and not disabled(source)
        and not target.banished
        and near(state, source, target, aura_radius(source))
        and not separated(state, source.location, target.location)
    )


def sources(state, target, *, original_allies=False):
    return [
        unit
        for unit in state.creatures.values()
        if in_aura(state, unit, target)
        and (unit.side == target.side if original_allies else state.allied(unit, target))
    ]


def save_bonus(ctx, frame, target):
    choices = sources(ctx.state, target)
    if not choices:
        return 0
    best = max(choices, key=lambda u: charisma(u))
    if (
        len(choices) > 1
        and ctx.journal
        and len({max(1, charisma(u)) for u in choices}) > 1
    ):
        chosen = ask(
            ctx,
            frame,
            target,
            "paladin.aura_of_protection",
            target,
            "saving-throw",
            target_ids=[u.id for u in choices],
        )
        if chosen:
            best = ctx.state.creatures[chosen]
    return max(1, charisma(best))


def immune(state, unit, condition, *, original_allies=False):
    if (
        condition in unit.condition_immunities
        or condition in {"charmed", "frightened"}
        and has_buff(unit, "spell.calm-emotions.immune")
        or condition == "frightened"
        and has_buff(unit, "spell.heroism.effect")
    ):
        return True
    from .barbarian_paths import rage_immunity

    if rage_immunity(unit, condition):
        return True
    if condition not in {"charmed", "frightened"}:
        return False
    return any(
        level(owner) >= 10 if condition == "frightened" else oath(owner, "devotion", 7)
        for owner in sources(state, unit, original_allies=original_allies)
    )


def ancients_resistance(state, unit, kind):
    return kind in {"necrotic", "psychic", "radiant"} and any(
        oath(source, "ancients", 7) for source in sources(state, unit)
    )


def fear_sources(state, target):
    from .barbarian_paths import INTIMIDATED
    from .bard_colleges import FEAR as BEGUILING_FEAR
    from .ranger import MASS_FEAR, TWIST_FEAR
    from .fighter_maneuvers import FEAR as MARTIAL_FEAR
    from .spells.level_03.undead import FEAR as UNDEAD_FEAR
    from .spells.level_06.control import PANIC
    from .spells.level_09.effects import TERROR
    from .spells.level_08.protection import suppressed
    from .spells.level_08.compulsion import AVOID, influenced
    from .spells.level_06.summons import fey_fear_sources

    if immune(state, target, "frightened"):
        return ()
    return tuple(
        state.creatures[e.source_id]
        for e in target.buff
        if e.definition_id
        in {
            FEAR,
            buff_id(ABJURE),
            ANGEL_FEAR,
            INTIMIDATED,
            BEGUILING_FEAR,
            MARTIAL_FEAR,
            "spell.wrathful-smite.frightened",
            MASS_FEAR,
            TWIST_FEAR,
            UNDEAD_FEAR,
            PANIC,
            TERROR,        }
        and e.source_id in state.creatures and not suppressed(target,e)
    ) + tuple(state.creatures[z.effect.option] if z.effect.option in state.creatures else
              state.creatures[e.source_id].model_copy(update={"location": anchor[0],"altitude": anchor[1], "hidden":None})
              for z,e,anchor in influenced(state,target) if e.definition_id==AVOID) + tuple(fey_fear_sources(state, target))


def frightened(state, unit):
    return not has_buff(unit, "spell.calm-emotions.immune") and any(
        sees_creature(state, unit, source) for source in fear_sources(state, unit)
    )


def restrained(unit):
    from .spells.level_04.tentacles import BOUND
    from .spells.level_05.zones import BOUND as ELEMENTAL_BOUND
    from .spells.level_06.control import HARDENING
    from .spells.level_06.freezing import TRAPPED

    return (
        has(unit, WRATH)
        or has(unit, RESTRAINED)
        or has(unit, "spell.telekinesis.restrained")
        or has(unit, "spell.entangle.restrained")
        or has(unit, "spell.web.restrained")
        or has(unit, BOUND)
        or has(unit, ELEMENTAL_BOUND)
        or has(unit, HARDENING)
        or has(unit, TRAPPED)
        or has(unit,"prismatic.indigo.restrained")
        or has(unit,"spell.earthquake.buried")
        or has(unit,"spell.earthquake.fallen")
    )


def allowed_budget(ctx, unit, action, *, spend=False):
    from .rogue import allowed_budget as cunning_budget
    from .spells.level_03.hazards import SICK
    from .spells.level_03.conditions import slow_budget
    from .spells.level_04.behavior import CONFUSED

    if action in {"bonus_actions", "reactions"} and has(unit, CONFUSED):
        raise ValueError("困惑术期间无法执行附赠动作或反应")
    if action in {"actions", "bonus_actions"} and has_buff(unit, SICK):
        raise ValueError("臭云术中毒期间无法执行动作或附赠动作")
    slow_budget(ctx, unit, action, spend=spend)
    cunning_budget(ctx, unit, action, spend)
    if (
        action not in {"actions", "bonus_actions", "move"}
        or ctx.state.current is not unit
        or not has(unit, ABJURE)
        or immune(ctx.state, unit, "frightened")
    ):
        return
    used = f"abjure:{unit.id}:"
    if any(
        key.startswith(used) and key != used + action
        for key in ctx.state.used_this_turn
    ):
        raise ValueError("弃绝众敌限制本回合只能移动、用动作或用附赠动作之一")
    if used + action in ctx.state.used_this_turn and action != "move":
        raise ValueError("弃绝众敌限制同回合只用一次动作或附赠动作")
    if spend and used + action not in ctx.state.used_this_turn:
        ctx.state.used_this_turn.append(used + action)


def expired_at_turn_end(ctx, frame, active):
    for unit in ctx.state.creatures.values():
        clear_matching(ctx, frame, unit, lambda e: e.definition_id == STOP)
    for effect in list(active.buff):
        if effect.definition_id != buff_id(WRATH) or not active.hp:
            continue
        owner = ctx.state.creatures[effect.source_id]
        check = ActionFrame(id=frame.id, actor_id=owner.id, paladin_channel_save=True)
        if save(ctx, check, active, "str", effect.dc):
            clear_matching(
                ctx, frame, active, lambda e: e.instance_id == effect.instance_id
            )


def check_channel_attack(ctx, unit, frame, *, key):
    from .actions import attack_weapon
    from .actions import check_attack

    check_use(
        ctx,
        unit,
        3,
        subclass="devotion" if key == SACRED else "vengeance",
        budget="actions",
        resource=CHANNEL,
    )
    check_attack(ctx, unit, frame)
    if not frame:
        return
    if key == SACRED:
        weapon = attack_weapon(unit, frame)
        if weapon.mode != "melee" or weapon.kind != "weapon":
            raise ValueError("神圣武器需要持握近战武器")
    if key == VOW:
        target = ctx.state.creatures.get(frame.secondary_target_id or frame.target_id)
        if (
            not target
            or not target.hp
            or not near(ctx.state, unit, target, 30)
            or not sees_creature(ctx.state, unit, target)
        ):
            raise ValueError("请选择30尺内可见的誓言目标")


def channel_attack(ctx, frame, *, key):
    from .actions import attack

    unit = ctx.state.creatures[frame.actor_id]
    if frame.stage == "build":
        ctx.spend(frame, unit, resource=CHANNEL)
        if key == SACRED:
            buff(ctx, frame, unit, buff_id(SACRED), option=frame.weapon_id)
        else:
            target = frame.secondary_target_id or frame.target_id
            clear_matching(ctx, frame, unit, lambda e: e.definition_id == buff_id(VOW))
            buff(ctx, frame, unit, buff_id(VOW), seconds=60, option=target)
    attack(ctx, frame)


def vow_effect(unit):
    return next((e for e in unit.buff if e.definition_id == buff_id(VOW)), None)


def sacred(unit, weapon_id=None):
    return any(
        e.definition_id == buff_id(SACRED)
        and (e.option == weapon_id if weapon_id else e.option in unit.weapons)
        for e in unit.buff
    )


def weapon_style(unit, weapon):
    from .weapon_mastery import weapon_data
    from .equipment import held_weapons

    props = weapon_data(weapon).get("properties", [])
    styles = unit.fighting_styles
    attack = 2 if "archery" in styles and "ranged" in props else 0
    damage = (
        2
        if (
            "dueling" in styles
            and weapon.kind == "weapon"
            and weapon.mode == "melee"
            and weapon.hands == 1
            and not (held_weapons(unit) - {weapon.id})
        )
        else 0
    )
    if (
        "thrown-weapon-fighting" in styles
        and weapon.mode == "ranged"
        and (weapon.thrown or "thrown" in props)
    ):
        damage += 2
    floor = (
        3
        if "great-weapon-fighting" in styles
        and weapon.mode == "melee"
        and weapon.hands == 2
        else 1
    )
    return attack, damage, floor


def protection(ctx, frame, attacker, target):
    from .state import Effect

    for effect in target.buff:
        if effect.definition_id == PROTECTED:
            owner = ctx.state.creatures.get(effect.source_id)
            if (
                owner
                and owner.shield_worn
                and not disabled(owner)
                and near(ctx.state, owner, target, 5)
            ):
                return True
    if not ctx.journal:
        return False
    for owner in ctx.state.creatures.values():
        if (
            "protection" in owner.fighting_styles
            and owner.shield_worn
            and owner is not target
            and owner.reactions
            and not disabled(owner)
            and near(ctx.state, owner, target, 5)
            and sees_creature(ctx.state, owner, attacker)
            and ask(ctx, frame, owner, "fighting-style.protection", target, "protect")
        ):
            ctx.spend(frame, owner, action="reactions")
            until = ctx.state.round + int(
                ctx.state.order.index(owner.id) <= ctx.state.turn_index
            )
            target.buff.append(
                Effect(
                    instance_id=f"{frame.id}:{owner.id}:protection",
                    definition_id=PROTECTED,
                    source_id=owner.id,
                    expires_round=until,
                )
            )
            return True
    return False


def interception(ctx, frame, attacker, target, amount):
    from .equipment import held_weapons

    if not ctx.journal or not amount or not isinstance(frame, AttackFrame):
        return amount
    for owner in ctx.state.creatures.values():
        if (
            "interception" in owner.fighting_styles
            and (
                owner.shield_worn
                or bool(held_weapons(owner))
            )
            and owner is not target
            and owner.reactions
            and not disabled(owner)
            and near(ctx.state, owner, target, 5)
            and sees_creature(ctx.state, owner, attacker)
            and ask(
                ctx,
                frame,
                owner,
                "fighting-style.interception",
                target,
                "reduce-damage",
            )
        ):
            ctx.spend(frame, owner, action="reactions")
            return max(
                0,
                amount - ctx.roll(frame, 10, "interception") - proficiency_bonus(owner),
            )
    return amount


def attack_modifiers(ctx, frame, attacker, target, weapon):
    vow = vow_effect(attacker)
    advantage = (
        (vow is not None and vow.option == target.id)
        or restrained(target)
        or any(e.definition_id == ANGEL_FEAR for e in target.buff)
        and not immune(ctx.state, target, "frightened")
    )
    disadvantage = restrained(attacker) or frightened(ctx.state, attacker)
    bonus = (
        max(1, charisma(attacker))
        if frame.spell_weapon is None and sacred(attacker, weapon.id)
        else 0
    )
    return advantage, disadvantage, bonus


def trail(ctx, frame, owner, distance):
    if not ctx.journal or not distance:
        return
    from .actions import forced_move, movement_routes

    routes = movement_routes(ctx.state, owner, distance)
    choices = {f"{x},{y}": path for (x, y), (_, path) in routes.items()}
    choice = (
        ask(
            ctx,
            frame,
            owner,
            RELENTLESS + ".move",
            owner,
            "reposition",
            target_ids=choices,
        )
        if choices
        else None
    )
    if choice:
        forced_move(ctx, frame, owner, choices[choice])


def relentless(ctx, frame, owner, target):
    if (
        oath(owner, "vengeance", 7)
        and frame.reaction
        and frame.opportunity
        and target.hp
        and ctx.journal
        and ask(ctx, frame, owner, RELENTLESS, target, "hit")
    ):
        from .effects import speed

        buff(ctx, frame, target, STOP)
        trail(ctx, frame, owner, speed(owner) // 2)


def damage_done(ctx, frame, target, amount, fell):
    if amount:
        clear_matching(
            ctx,
            frame,
            target,
            lambda e: e.definition_id in {buff_id(ABJURE), ANGEL_FEAR},
        )
    if not fell or not ctx.journal:
        return
    for owner in ctx.state.creatures.values():
        vow = vow_effect(owner)
        if not vow or vow.option != target.id or disabled(owner):
            continue
        choices = [
            other.id
            for other in ctx.state.creatures.values()
            if other.hp
            and other is not owner
            and other is not target
            and near(ctx.state, owner, other, 30)
            and sees_creature(ctx.state, owner, other)
        ]
        choice = (
            ask(
                ctx,
                frame,
                owner,
                VOW + ".transfer",
                target,
                "transfer",
                target_ids=choices,
            )
            if choices
            else None
        )
        if choice:
            vow.option = choice


def sentinel(ctx, frame, unit):
    if (
        oath(unit, "ancients", 15)
        and unit.resources.get(SENTINEL)
        and ctx.journal
        and ask(ctx, frame, unit, SENTINEL, unit, "prevent-zero-hp")
    ):
        ctx.spend(frame, unit, resource=SENTINEL)
        unit.hp = 1
        ctx.heal(frame, unit, level(unit) * 3)
        return True
    return False


def radiant_strike(frame, unit, weapon):
    if (
        frame.spell_weapon is None
        and weapon.mode == "melee"
        and weapon.kind in {"weapon", "unarmed"}
    ):
        if level(unit) >= 11:
            frame.typed_damage.append(DamageDie(damage_type="radiant", sides=8))


def inspiring_smite(ctx, frame, unit):
    if not ask(ctx, frame, unit, INSPIRING, unit, "after-divine-smite"):
        return
    ctx.spend(frame, unit, resource=CHANNEL)
    amount = level(unit) + sum(ctx.roll(frame, 8, INSPIRING) for _ in range(2))
    choices = [
        target
        for target in ctx.state.creatures.values()
        if not target.dead and not target.banished and near(ctx.state, unit, target, 30)
    ]
    for target in choices:
        value = ask(
            ctx,
            frame,
            unit,
            INSPIRING + ".allocate",
            target,
            "temp-hp",
            target_ids=[str(n) for n in range(1, amount + 1)],
        )
        if value:
            ctx.grant_temp_hp(frame, target, int(value))
            amount -= int(value)
        if not amount:
            break


def check_athlete(ctx, unit, frame):
    check_use(ctx, unit, 3, subclass="glory", budget="bonus_actions", resource=CHANNEL)


def athlete(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, action="bonus_actions", resource=CHANNEL)
    buff(ctx, frame, unit, buff_id(ATHLETE))
    ctx.finish()


def jump_cost(ctx, unit, frame, *, multiplier=1, bonus=10, ability="str"):
    point = frame.point
    if not point or point == unit.location or unit.altitude or unit.prone:
        raise ValueError("请选择不同的着陆位置")
    origin, target = cell_at(ctx.state, unit.location), cell_at(ctx.state, point)
    if (
        not target
        or not open_cell(ctx.state, point, unit)
        or separated(ctx.state, unit.location, point)
    ):
        raise ValueError("着陆格不可达")
    height = max(0, target.height - origin.height)
    strength = unit.ability_scores.get(ability, 10)
    edge = at_distance(
        ctx.state, unit.location, point, 0, origin.height - target.height
    )
    from .feats import has_feat

    running = (
        unit.walked_this_turn >= 5 if has_feat(unit, "athlete")
        else unit.movement_spent >= 10
    )
    long_limit = strength if running else strength // 2
    high_limit = max(0, 3 + (strength - 10) // 2)
    if not running:
        high_limit //= 2
    cost = -int(-(edge + height) // 1)
    if (
        edge > long_limit * multiplier + bonus
        or height > high_limit * multiplier + bonus
        or cost > unit.movement
    ):
        raise ValueError("绝伦健将的跳跃距离或移动力不足")
    return cost


def check_jump(ctx, unit, frame):
    check_use(ctx, unit, 3, subclass="glory")
    if not has(unit, ATHLETE) or not unit.movement:
        raise ValueError("需要绝伦健将和可用移动力")
    if frame:
        jump_cost(ctx, unit, frame)


def athlete_jump(ctx, frame):
    from .actions import MOVE
    from .state import MoveFrame

    unit = ctx.state.creatures[frame.actor_id]
    if frame.effect_index:
        ctx.finish()
        return
    cost = jump_cost(ctx, unit, frame)
    # Use the movement pipeline so leaving reach still opens an opportunity window.
    parent = ctx.state.pending
    frame.effect_index = 1
    ctx.state.pending = PendingAction(
        action_id=MOVE,
        parent=parent,
        frame=MoveFrame(
            id=f"{frame.id}:jump", actor_id=unit.id, path=[frame.point], jump_cost=cost
        ),
    )


def capstone_check(ctx, unit, frame):
    key = CAPSTONES.get(oath_key(unit.paladin_oath))
    check_use(ctx, unit, 20, budget="bonus_actions", resource=key)
    if not key or has(unit, key):
        raise ValueError("当前无可开启的誓言化身")


def capstone(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    key = CAPSTONES[oath_key(unit.paladin_oath)]
    ctx.spend(frame, unit, action="bonus_actions", resource=key)
    buff(ctx, frame, unit, buff_id(key), seconds=60 if key == ELDER else None)
    ctx.finish()


def check_reset(ctx, unit, frame):
    key = CAPSTONES.get(oath_key(unit.paladin_oath))
    check_use(ctx, unit, 20)
    if not key or unit.resources.get(key) or not unit.spell_slots.get("5"):
        raise ValueError("需要可用的五环法术位和已消耗的化身次数")


def reset(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    key = CAPSTONES[oath_key(unit.paladin_oath)]
    ctx.spend(frame, unit, slot="5")
    unit.resources[key] = 1
    ctx.emit("restored_capstone", frame, owner=unit.id, resource=key)
    ctx.finish()


def check_dismiss(ctx, unit, frame):
    check_use(ctx, unit, 3)
    keys = {SACRED, *CAPSTONES.values()}
    if not any(
        e.definition_id in {buff_id(key) for key in keys}
        and (
            not frame
            or frame.option is None
            or buff_id(frame.option) == e.definition_id
        )
        for e in unit.buff
    ):
        raise ValueError("没有该项持续效果")


def dismiss(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    keys = {SACRED, *CAPSTONES.values()}
    clear_matching(
        ctx,
        frame,
        unit,
        lambda e: e.definition_id in {buff_id(key) for key in keys}
        and (frame.option is None or buff_id(frame.option) == e.definition_id),
    )
    ctx.finish()


def walking_speed(unit):
    from .feats import has_feat
    from .monk import speed_bonus
    from .barbarian import speed_bonus as barbarian_speed
    from .monk_subclasses import DESTRUCTIVE
    from .ranger import speed_bonus as ranger_speed

    return (
        unit.speed
        + 10 * has_feat(unit, "speedy")
        + 30 * has_feat(unit, "boon-of-speed")
        + 10 * int(has_buff(unit, "spell.longstrider.effect"))
        + ranger_speed(unit)
        + 10 * (int(oath(unit, "glory", 7)) + int(has(unit, SWIFT)))
        + speed_bonus(unit)
        + barbarian_speed(unit)
        + (20 if has(unit, DESTRUCTIVE) else 0)
    )


def apply_swift(ctx, frame, unit):
    if ctx.state.current is not unit or not unit.hp:
        return
    if any(
        owner is not unit and oath(owner, "glory", 7)
        for owner in sources(ctx.state, unit)
    ):
        key = f"{SWIFT}:{unit.id}"
        if key not in ctx.state.used_this_turn:
            ctx.state.used_this_turn.append(key)
            current = ActionFrame(id=frame.id, actor_id=unit.id)
            buff(ctx, current, unit, SWIFT, until_next_source_end=True)


def keep_auras(ctx, frame, unit):
    clear_matching(
        ctx,
        frame,
        unit,
        lambda e: e.definition_id == PROTECTED
        and not near(ctx.state, ctx.state.creatures[e.source_id], unit, 5),
    )
    if any(
        e.definition_id == buff_id(SACRED) and e.option not in unit.weapons
        for e in unit.buff
    ):
        clear_matching(
            ctx,
            frame,
            unit,
            lambda e: e.definition_id == buff_id(SACRED)
            and e.option not in unit.weapons,
        )
    if disabled(unit):
        clear_matching(ctx, frame, unit, lambda e: e.definition_id == buff_id(SENSE))
    elif has(unit, SENSE):
        sense_positions(ctx, frame, unit)


def aura_start(ctx, frame, unit):
    if has(unit, ELDER) and unit.hp and not disabled(unit):
        ctx.heal(frame, unit, 10)
    apply_swift(ctx, frame, unit)
    sense_positions(ctx, frame, unit)
    for source in ctx.state.creatures.values():
        if (
            ctx.state.allied(source, unit)
            or not unit.hp
            or not in_aura(ctx.state, source, unit)
        ):
            continue
        instance = ActionFrame(id=f"{frame.id}:{source.id}", actor_id=source.id)
        if has(source, NIMBUS):
            ctx.damage(
                instance,
                unit,
                max(0, charisma(source) + proficiency_bonus(source)),
                damage_type="radiant",
            )
        if (
            has(source, ANGEL)
            and not immune(ctx.state, unit, "frightened")
            and not save(
                ctx, instance, unit, "wis", source.spell_dc, condition="frightened"
            )
        ):
            buff(ctx, instance, unit, ANGEL_FEAR, seconds=60)


def aura_lighting(ctx_state, position, altitude):
    for unit in ctx_state.creatures.values():
        if (
            unit.banished
            or not unit.hp
            or separated(ctx_state, unit.location, position)
        ):
            continue
        distance = at_distance(
            ctx_state, unit.location, position, unit.altitude, altitude
        )
        if has(unit, NIMBUS) and not disabled(unit) and distance <= aura_radius(unit):
            yield 2
        elif sacred(unit):
            yield 2 if distance <= 20 else 1 if distance <= 40 else 0


def aura_save_adjustment(ctx, frame, unit, *, spell):
    source = ctx.state.creatures.get(frame.actor_id)
    radiant = (
        has(unit, NIMBUS)
        and not disabled(unit)
        and source
        and source is not unit
        and source.creature_type in {"undead", "fiend"}
    )
    elder = (
        source
        and not ctx.state.allied(source, unit)
        and has(source, ELDER)
        and in_aura(ctx.state, source, unit)
        and (spell or getattr(frame, "paladin_channel_save", False))
    )
    return bool(radiant), bool(elder)


def half_cover(ctx, target):
    from .fighter_psi import half_cover as psi_cover

    return max(
        psi_cover(ctx.state, target),
        2 if any(has(unit, SMITE_WARD) for unit in sources(ctx.state, target)) else 0,
    )


def legend_accuracy(ctx, frame, owner):
    if (
        not ctx.journal
        or not has(owner, LEGEND)
        or ctx.state.current is not owner
        or frame.spell_weapon is not None
        or owner.weapons[frame.weapon_id].kind != "weapon"
        or f"{LEGEND}:{owner.id}" in ctx.state.used_this_turn
    ):
        return
    target = ctx.state.creatures[frame.target_id]
    if ask(ctx, frame, owner, LEGEND + ".hit", target, "convert-miss"):
        ctx.state.used_this_turn.append(f"{LEGEND}:{owner.id}")
        frame.hit = True


def legend_reroll(ctx, frame, unit, ability):
    if (
        has(unit, LEGEND)
        and unit.reactions
        and not disabled(unit)
        and ctx.journal
        and ask(ctx, frame, unit, LEGEND + ".save", unit, f"save:{ability}")
    ):
        ctx.spend(frame, unit, action="reactions")
        return True
    return False


def glorious_eligible(ctx, frame, owner):
    target = ctx.state.creatures[frame.target_id]
    return (
        oath(owner, "glory", 15)
        and frame.hit
        and owner.resources.get(DEFENSE)
        and owner.reactions
        and not disabled(owner)
        and (
            owner is target
            or near(ctx.state, owner, target, 10)
            and sees_creature(ctx.state, owner, target)
        )
    )


def glorious_defense(ctx, frame, owner):
    ctx.spend(frame, owner, action="reactions", resource=DEFENSE)
    frame.attack_ac_bonus += max(1, charisma(owner))
    ctx.adjudicate(frame)
    if not frame.hit:
        frame.defense_owner = owner.id
    ctx.emit(
        "attack_rejudged", frame, rule_id=DEFENSE, total=frame.total, hit=frame.hit
    )


def retaliate(ctx, frame):
    if not ctx.journal:
        return False
    from .actions import legal_attack_target

    attacker = ctx.state.creatures[frame.actor_id]
    if not attacker.hp or attacker.banished:
        return False
    for owner in ctx.state.creatures.values():
        if owner is attacker or disabled(owner) or owner.id in frame.retaliated:
            continue
        glorious = frame.defense_owner == owner.id and not frame.hit
        vow = vow_effect(owner)
        vengeance = (
            oath(owner, "vengeance", 15)
            and owner.reactions
            and vow
            and vow.option == attacker.id
        )
        if not glorious and not vengeance:
            continue
        from .actions import combat_weapons
        from .equipment import attack_variants

        weapons = [
            weapon.id
            for weapon in combat_weapons(owner).values()
            if weapon.kind == "weapon"
            and weapon.mode == "melee"
            and any(use == "melee" for use, _, _ in attack_variants(owner, weapon))
            and legal_attack_target(ctx.state, owner, attacker, weapon)
        ]
        if not weapons:
            continue
        key = DEFENSE + ".counter" if glorious else REVENGE
        selected = ask(
            ctx, frame, owner, key, attacker, "after-attack", target_ids=weapons
        )
        frame.retaliated.append(owner.id)
        if selected:
            ctx.state.pending = PendingAction(
                action_id="core.attack",
                parent=ctx.state.pending,
                frame=AttackFrame(
                    id=f"{frame.id}:{key}:{owner.id}",
                    actor_id=owner.id,
                    target_id=attacker.id,
                    weapon_id=selected,
                    reaction=not glorious,
                    free_strike=bool(glorious),
                ),
            )
            return True
    return False


PALADIN_ACTIONS = (
    Action(
        LAY_HANDS, "feature:paladin-1-lay-on-hands", check_lay, lay_on_hands, CastFrame
    ),
    Action(SENSE, "feature:paladin-3-divine-sense", check_sense, sense, CastFrame),
    Action(ABJURE, "feature:paladin-9-abjure-foes", check_abjure, abjure, CastFrame),
    Action(
        WRATH,
        "feature:oath-of-the-ancients-3-nature-s-wrath",
        check_wrath,
        wrath,
        CastFrame,
    ),
    Action(
        SACRED,
        "feature:oath-of-devotion-3-sacred-weapon",
        lambda c, u, f: check_channel_attack(c, u, f, key=SACRED),
        lambda c, f: channel_attack(c, f, key=SACRED),
    ),
    Action(
        VOW,
        "feature:oath-of-vengeance-3-vow-of-enmity",
        lambda c, u, f: check_channel_attack(c, u, f, key=VOW),
        lambda c, f: channel_attack(c, f, key=VOW),
    ),
    Action(
        ATHLETE,
        "feature:oath-of-glory-3-peerless-athlete",
        check_athlete,
        athlete,
        CastFrame,
    ),
    Action(
        ATHLETE + ".jump",
        "feature:oath-of-glory-3-peerless-athlete",
        check_jump,
        athlete_jump,
        CastFrame,
    ),
    *(
        Action(
            key,
            "feature:" + key,
            lambda c, u, f, k=key: check_capstone_id(c, u, f, k),
            capstone,
            CastFrame,
        )
        for key in CAPSTONES.values()
    ),
    Action(RESET, "feature:paladin-20-oath-capstone", check_reset, reset, CastFrame),
    Action(DISMISS, "feature:paladin-oath", check_dismiss, dismiss, CastFrame),
)


def check_capstone_id(ctx, unit, frame, key):
    if CAPSTONES.get(oath_key(unit.paladin_oath)) != key:
        raise ValueError("未获得该圣誓化身")
    capstone_check(ctx, unit, frame)


PALADIN_RULES = (
    Rule(
        DEFENSE,
        "feature:oath-of-glory-15-glorious-defense",
        "optional",
        "attack.initial_hit",
        glorious_defense,
        glorious_eligible,
        priority=95,
        innate=True,
    ),
)
PALADIN_BUFFS = tuple(
    Buff(buff_id(key), key)
    for key in (
        SENSE,
        ABJURE,
        WRATH,
        STOP,
        SACRED,
        VOW,
        SMITE_WARD,
        ATHLETE,
        SWIFT,
        ANGEL_FEAR,
        *CAPSTONES.values(),
    )
)

PALADIN_BUFFS += (Buff(PROTECTED, "feat:protection"),)
