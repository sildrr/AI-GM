"""Common combat actions: attacks, movement and tactical interactions."""

from app.battlefield import hex_steps, neighbors

from .effects import (
    BLINDED,
    CLOUD,
    POISONED,
    GREASE,
    blessing_bonus,
    disabled,
    dash_budget,
    effective_speed,
    has,
    movement_budget,
    speed,
    trigger_zones,
)
from .geometry import (
    at_distance,
    brightness,
    cell_at,
    open_cell,
    separated,
    sees_creature,
    visible,
)
from .registry import Action, Decision
from .feats import combat_prowess, crossbow_expert, has_feat, melee_parry, unarmed_hit, weapon_damage
from .feats import CRUSHER_CRITICAL, SLASHER_CRITICAL
from .feats import OFFENSE, attack_action, end_night_spirit, hew, ignores_cover, ranged_engaged, sharpshooter, shield_bash
from .feats import charger_hit, poison_hit, record_charge_step, sentinel_guardian
from .weapon_mastery import (
    ability_modifier,
    attack_modifiers,
    cleave_target,
    damage_type,
    is_light,
    mastery_for,
    resolve_mastery,
)
from .state import (
    AttackFrame,
    CastFrame,
    Creature,
    Effect,
    Hidden,
    MoveFrame,
    PendingAction,
    Position,
    UtilityFrame,
)

ATTACK = "core.attack"
LIGHT_ATTACK = "core.light_attack"
MOVE = "core.move"
OPPORTUNITY = "core.opportunity_attack"
DISENGAGE = "core.disengage"
DODGE = "core.dodge"
HIDE = "core.hide"
SEARCH = "core.search_hidden"
HELP = "core.help"
UTILIZE = "core.utilize"
EVASION = "core.dodge.effect"
ATTACK_HELP = "core.help.attack"
SKILL_HELP = "core.help.skill"


# Action budgets


def check_turn(ctx, actor):
    if ctx.state.pending:
        raise ValueError("Resolve the pending decision first")
    owner = ctx.state.current
    same_turn = actor is owner or (actor.ranger_beast and actor.summoner == owner.id)
    if not same_turn or disabled(actor):
        raise ValueError("The actor cannot act now")


def check_flexible_action_budget(actor, frame):
    if frame is not None and frame.use_haste:
        if not actor.haste_action:
            raise ValueError("No haste action remaining")
    elif not (actor.actions or actor.haste_action):
        raise ValueError("No action remaining")


def spend_flexible_action(ctx, actor, frame):
    check_flexible_action_budget(actor, frame)
    if frame.use_haste or not actor.actions:
        from .paladin import allowed_budget

        allowed_budget(ctx, actor, "actions", spend=True)
        actor.haste_action -= 1
        ctx.emit("spent", frame, owner=actor.id, resource="haste_action", amount=1)
        if not isinstance(frame, AttackFrame):
            end_night_spirit(ctx, frame, actor)
    else:
        ctx.spend(frame, actor, action="actions")


def plain_action(ctx, actor, frame):
    check_turn(ctx, actor)
    if not actor.actions:
        raise ValueError("No normal action remaining")


def check_untargeted(ctx, actor, frame, *, flexible=False):
    if flexible:
        check_turn(ctx, actor)
        check_flexible_action_budget(actor, frame)
    else:
        plain_action(ctx, actor, frame)
    if frame and (frame.target_id or frame.skill or frame.interaction):
        raise ValueError("This action does not accept a target or option")


def actor_for(ctx, frame):
    return ctx.state.creatures[frame.actor_id]


def nearby(ctx, actor, target, feet=5):
    return (
        at_distance(
            ctx.state,
            actor.location,
            target.location,
            actor.altitude,
            getattr(target, "altitude", 0),
        )
        <= feet
    )


# Attack


def legal_attack_target(state, actor, target, weapon, *, allow_allies=False):
    from .geometry import invisible
    from .barbarian_paths import weapon_reach
    from .bard_colleges import charmed_by
    from .paladin import immune
    from .ranger import umbral_hidden
    from .spells.level_01.areas import fog_obscures
    from .spells.level_05.zones import blinded as storm_blinded
    from .spells.level_09.prismatic import blocks_attack

    return (
        (not charmed_by(state, actor, target.id) or immune(state, actor, "charmed"))
        and target is not actor
        and not blocks_attack(state,actor,target,weapon)
        and (allow_allies or not state.allied(target, actor))
        and target.hp > 0
        and not target.banished
        and at_distance(
            state, actor.location, target.location, actor.altitude, target.altitude
        )
        <= weapon_reach(state, actor, weapon)
        and (
            sees_creature(state, actor, target)
            or (
                (invisible(target) or umbral_hidden(state, actor, target))
                and target.hidden is None
                and visible(state, actor, target.location, target.altitude)
            )
            or (
                (
                    has(actor, BLINDED)
                    or storm_blinded(state, actor)
                    or fog_obscures(state, actor, target.location, target.altitude)
                )
                and (not target.hidden or actor.id not in target.hidden.from_ids)
                and not separated(state, actor.location, target.location)
            )
        )
    )


def attack_targets(ctx, actor, frame, weapons):
    from .rogue import check_strikes

    if frame:
        check_strikes(actor, frame)
    else:
        from .equipment import attack_variants

        weapons = (
            variant for weapon in weapons for _, _, variant in attack_variants(actor, weapon)
        )
    targets = (
        (ctx.state.creatures.get(frame.target_id),)
        if frame
        else ctx.state.creatures.values()
    )
    if not any(
        target is not None and legal_attack_target(ctx.state, actor, target, weapon)
        for weapon in weapons
        for target in targets
    ):
        raise ValueError("No legal target within reach")
    if frame:
        weapon = attack_weapon(actor, frame)
        rule = mastery_for(ctx, actor, weapon, frame.mastery, frame.mastery_override)
        if frame.cleave_target_id and (
            rule is None
            or rule.id != "weapon.mastery.cleave"
            or not cleave_target(
                ctx,
                actor,
                ctx.state.creatures[frame.target_id],
                frame.cleave_target_id,
                weapon,
            )
        ):
            raise ValueError("Cleave requires a different target within both reaches")


def combat_weapons(actor, *, include_stowed=False):
    from .monk import level, unarmed_weapon, weapon_for
    from .bard_colleges import dancing, dance_weapon
    from .barbarian import level as barbarian_level, unarmed_weapon as barbarian_unarmed

    from .spells.level_01.command import DROPPED
    from .spells.level_03.effects import FEAR_PANIC
    from .rogue_paths import blades

    from .spells.level_02.weapon import enchanted_weapon
    from .spells.level_03.weapons import INFUSED, infused_weapon

    weapons = (
        {key: value for key, value in actor.weapons.items() if value.kind != "weapon"}
        if has(actor, DROPPED)
        or any(effect.option == FEAR_PANIC for effect in actor.buff)
        else actor.weapons
    )
    if actor.fighter_unavailable_weapons:
        weapons = {
            key: value
            for key, value in weapons.items()
            if key not in actor.fighter_unavailable_weapons
        }
    if actor.hand_weapons is not None and not include_stowed:
        from .equipment import held_weapons

        held = held_weapons(actor)
        weapons = {
            key: value for key, value in weapons.items()
            if not value.instance_id or key in held
        }
    if has(actor, "spell.magic-weapon.effect"):
        weapons = {key: enchanted_weapon(actor, w) for key, w in weapons.items()}
    if has(actor, INFUSED):
        weapons = {key: infused_weapon(actor, item) for key, item in weapons.items()}
    if available := blades(actor):
        weapons = {**weapons, **available}
    if not level(actor) or actor.form:
        if dancing(actor):
            return {**weapons, "unarmed": dance_weapon(actor)}
        if barbarian_level(actor) and not actor.form and "unarmed" not in weapons:
            return {**weapons, "unarmed": barbarian_unarmed(actor)}
        if not actor.form and "unarmed" not in weapons and (
            has_feat(actor, "grappler") or has_feat(actor, "tavern-brawler")
        ):
            return {**weapons, "unarmed": unarmed_weapon(actor)}
        return weapons
    return {
        **{key: weapon_for(actor, weapon) for key, weapon in weapons.items()},
        "unarmed": unarmed_weapon(actor),
    }


def checked_weapons(actor, frame):
    if actor.familiar and not actor.ranger_beast:
        raise ValueError("This creature cannot attack")
    weapons = combat_weapons(actor, include_stowed=True)
    if frame is None:
        return weapons
    if actor.ranger_beast and frame.damage_choice is not None:
        raise ValueError("野兽的特殊伤害类型由游侠命令选择")
    if frame.weapon_id not in weapons:
        raise ValueError("Weapon is not equipped")
    if (
        frame.weapon_id == "unarmed"
        and frame.damage_choice
        and actor.classes.get("monk")
    ):
        from .monk import valid_damage_type

        if not valid_damage_type(actor, frame.damage_choice):
            raise ValueError("当前不能选择该徒手伤害类型")
    from .equipment import ammunition, weapon_use

    weapon = weapon_use(actor, weapons[frame.weapon_id], frame.weapon_use, frame.two_handed)
    ammunition(actor, weapon)
    return {frame.weapon_id: weapon}


def check_attack(ctx, actor: Creature, frame: AttackFrame | None):
    check_turn(ctx, actor)
    from .spells.level_03.conditions import slow_attack_limited

    if slow_attack_limited(actor, ctx.state.used_this_turn):
        raise ValueError("缓慢术限制攻击动作只发动一次攻击")
    weapons = checked_weapons(actor, frame)
    if (
        not actor.summon_attacks
        and not actor.paladin_attacks
        and not actor.monk_attacks
        and not actor.barbarian_attacks
        and not actor.bard_attacks
        and not actor.ranger_attacks
        and not actor.fighter_attacks
        and not actor.actions
        and not (frame and frame.use_haste)
    ):
        if actor.pact_attacks and actor.pact_weapon in weapons:
            weapons = {actor.pact_weapon: weapons[actor.pact_weapon]}
        else:
            check_flexible_action_budget(actor, frame)
    attack_targets(ctx, actor, frame, weapons.values())


def light_attack_cost(ctx, actor, weapon_id, weapon, mastery, override=None):
    starters = [
        nick_allowed
        for source_id, nick_allowed in actor.light_starters.items()
        if source_id != weapon_id
    ]
    if not is_light(weapon) or not starters:
        return None
    rule = mastery_for(ctx, actor, weapon, mastery, override)
    if rule and rule.id == "weapon.mastery.nick" and any(starters):
        return "nick"
    return "bonus_actions" if actor.bonus_actions else None


def check_light_attack(ctx, actor, frame):
    check_turn(ctx, actor)
    if f"light:{actor.id}" in ctx.state.used_this_turn:
        raise ValueError("Light extra attack was already used this turn")
    available = [
        weapon
        for key, weapon in checked_weapons(actor, frame).items()
        if light_attack_cost(
            ctx,
            actor,
            key,
            weapon,
            frame.mastery if frame else None,
            frame.mastery_override if frame else None,
        )
    ]
    if not available:
        raise ValueError(
            "Light attack requires a different Light weapon and an eligible budget"
        )
    attack_targets(ctx, actor, frame, available)


def light_attack(ctx, frame):
    frame.extra_attack = "light"
    attack(ctx, frame)


def check_dual_wielder(ctx, actor, frame):
    from .feats import check_bonus
    from .weapon_mastery import weapon_data

    check_bonus(ctx, actor, "dual-wielder")
    weapons = [
        weapon for key, weapon in checked_weapons(actor, frame).items()
        if weapon.kind == "weapon" and weapon.mode == "melee"
        and "two-handed" not in weapon_data(weapon).get("properties", ())
        and weapon.hands == 1 and any(source != key for source in actor.light_starters)
    ]
    attack_targets(ctx, actor, frame, weapons)


def dual_wielder(ctx, frame):
    frame.extra_attack = "dual_wielder"
    attack(ctx, frame)


def polearm_weapon(weapon):
    from .weapon_mastery import base_id, weapon_data

    properties = set(weapon_data(weapon).get("properties", ()))
    return weapon.mode == "melee" and weapon.kind == "weapon" and (
        base_id(weapon) in {"quarterstaff", "spear"} or {"heavy", "reach"} <= properties
    )


def check_polearm(ctx, actor, frame):
    from .feats import check_bonus

    check_bonus(ctx, actor, "polearm-master")
    weapons = [
        weapon for key, weapon in checked_weapons(actor, frame).items()
        if key in actor.polearm_starters and polearm_weapon(weapon)
    ]
    attack_targets(ctx, actor, frame, weapons)


def polearm_strike(ctx, frame):
    frame.extra_attack = "polearm"
    attack(ctx, frame)


def polearm_entry(ctx, frame, mover, old, old_altitude):
    from .d20 import ask
    from .equipment import attack_variants
    from .paladin import allowed_budget

    if not ctx.journal or disabled(mover):
        return False
    offered = False
    for reactor in ctx.state.creatures.values():
        if (
            not has_feat(reactor, "polearm-master") or disabled(reactor)
            or not reactor.reactions or ctx.state.allied(reactor, mover)
        ):
            continue
        try:
            allowed_budget(ctx, reactor, "reactions")
        except ValueError:
            continue
        before = at_distance(ctx.state, reactor.location, old, reactor.altitude, old_altitude)
        choices = {}
        for weapon in combat_weapons(reactor).values():
            for mode, grip, variant in attack_variants(reactor, weapon):
                if mode == "melee" and polearm_weapon(variant) and before > variant.reach and legal_attack_target(ctx.state, reactor, mover, variant):
                    choices.setdefault(weapon.id, grip)
        if choices and (choice := ask(
            ctx, frame, reactor, "feat.polearm-master.reaction", mover, "attack", target_ids=choices,
        )):
            ctx.state.reaction_attacks.append(AttackFrame(
                id=f"{frame.id}:polearm:{frame.index}:{reactor.id}",
                actor_id=reactor.id, target_id=mover.id, weapon_id=choice,
                weapon_use="melee", two_handed=choices[choice], reaction=True,
            ))
            offered = True
    return offered


def forced_move(ctx, frame, target, path):
    for index, position in enumerate(path):
        if not open_cell(
            ctx.state, position, target, target.altitude, transit=index + 1 < len(path)
        ):
            break
        previous = target.location
        if ctx.state.terrain and separated(
            ctx.state, previous, position, movement=True,
            first_altitude=target.altitude, second_altitude=target.altitude,
        ):
            break
        target.location = position
        ctx.emit("forced_move", frame, target=target.id, location=position.model_dump())
        trigger_zones(
            ctx, frame, target, previous=(previous, target.altitude), traversed=True
        )
        if not target.hp:
            break


def attack_weapon(actor, frame):
    from .equipment import weapon_use

    if frame.spell_weapon:
        return frame.spell_weapon
    weapon = combat_weapons(actor, include_stowed=True).get(frame.weapon_id)
    if weapon is None:
        raise ValueError("攻击所用武器已不可用")
    return weapon_use(actor, weapon, frame.weapon_use, frame.two_handed)


def attack(ctx, frame: AttackFrame):
    if frame.stage == "complete":
        from .paladin import retaliate
        from .ranger import after_attack
        from .fighter import after_attack as fighter_finished
        from .fighter_maneuvers import riposte

        actor = actor_for(ctx, frame)
        target = ctx.state.creatures[frame.target_id]
        try:
            weapon = attack_weapon(actor, frame)
        except ValueError:
            weapon = actor.weapons.get(frame.weapon_id)
        from .spells.level_01.attacks import resolved_attack

        if weapon:
            from .spells.level_02.attacks import (
                resolved_attack as second_level_resolved,
            )

            resolved_attack(ctx, frame, actor, target, weapon)
            second_level_resolved(ctx, frame, target)
        if frame.spell_fizzled:
            ctx.finish()
            return
        if weapon and not frame.ranger_finished:
            after_attack(ctx, frame, actor, target, weapon)
            frame.ranger_finished = True
        if weapon and not frame.fighter_finished:
            from .spells.level_06.summons import after_attack as fiend_finished

            fiend_finished(ctx, frame, actor, target, weapon)
            fighter_finished(ctx, frame, actor, target, weapon)
            riposte(ctx, frame, actor, target, weapon)
            frame.fighter_finished = True
        if weapon and frame.spell_weapon is None and weapon.instance_id and (
            frame.weapon_use == "thrown" or weapon.thrown
        ) and not frame.thrown_released:
            from .fighter_maneuvers import drop_weapon

            drop_weapon(ctx, frame, actor, weapon.id, location=target.location)
            frame.thrown_released = True
        if not retaliate(ctx, frame):
            if weapon:
                hew(ctx, frame, actor, target, weapon)
            if frame.hit:
                sentinel_guardian(ctx, frame, actor, target)
            ctx.finish()
        return
    actor = ctx.state.creatures[frame.actor_id]
    target = ctx.state.creatures[frame.target_id]
    from .warlock import pact_attack_count, pact_weapon

    weapon = attack_weapon(actor, frame)
    if not frame.spell_weapon:
        weapon = pact_weapon(actor, weapon, frame)

    from .spells.cantrips.effects import enchanted_weapon

    weapon = enchanted_weapon(actor, frame, weapon)
    if frame.extra_attack == "polearm":
        weapon = weapon.model_copy(update={
            "damage_dice": 1, "damage_sides": 4, "damage_type": "bludgeoning",
        })
    if frame.stage == "build":
        actions_before = actor.actions
        haste_before = actor.haste_action
        light_payment = None
        from .rogue_paths import mark_blade, spell_blocked
        from .spells.level_03.conditions import record_slow_attack, slow_attack_limited

        if not frame.reaction and not frame.spell_weapon and not frame.free_strike:
            if slow_attack_limited(actor, ctx.state.used_this_turn):
                raise ValueError("缓慢术限制本回合只能攻击一次")
            record_slow_attack(ctx, actor)

        if spell_blocked(ctx, frame, target):
            ctx.finish()
            return
        if frame.rogue_bonus_blade:
            weapon = weapon.model_copy(update={"damage_sides": 4})
        mark_blade(ctx, frame, actor, weapon)
        if frame.free_strike:
            pass
        elif frame.reaction:
            ctx.spend(frame, actor, action="reactions")
        elif frame.extra_attack == "war_priest":
            from .cleric import PRIEST

            ctx.spend(frame, actor, action="bonus_actions", resource=PRIEST)
        elif frame.extra_attack in {"dual_wielder", "polearm"}:
            ctx.spend(frame, actor, action="bonus_actions")
        elif frame.extra_attack == "light":
            light_payment = light_attack_cost(
                ctx,
                actor,
                frame.weapon_id,
                weapon,
                frame.mastery,
                frame.mastery_override,
            )
            if light_payment == "nick":
                ctx.emit("nick", frame, actor=actor.id)
            else:
                ctx.spend(frame, actor, action="bonus_actions")
            ctx.state.used_this_turn.append(f"light:{actor.id}")
        elif not frame.spell_weapon and frame.extra_attack is None:
            nick_allowed = not frame.use_haste and bool(
                actor.actions or actor.fighter_attacks
            )
            if (
                actor.classes.get("fighter", 0)
                and not frame.use_haste
                and (actor.actions or actor.fighter_attacks)
            ):
                from .fighter import use_attack

                use_attack(ctx, frame, actor)
            elif actor.summon_attacks and not frame.use_haste:
                actor.summon_attacks -= 1
            elif actor.barbarian_attacks and not frame.use_haste:
                actor.barbarian_attacks -= 1
            elif actor.bard_attacks and not frame.use_haste:
                actor.bard_attacks -= 1
            elif actor.monk_attacks and not frame.use_haste:
                actor.monk_attacks -= 1
            elif actor.ranger_attacks and not frame.use_haste:
                actor.ranger_attacks -= 1
            elif actor.paladin_attacks and not frame.use_haste:
                actor.paladin_attacks -= 1
            elif (
                actor.pact_attacks
                and not frame.use_haste
                and actor.pact_weapon == frame.weapon_id
            ):
                actor.pact_attacks -= 1
            else:
                spend_flexible_action(ctx, actor, frame)
                from .bard import subclass as bard_college

                if nick_allowed and bard_college(actor, "valor", 6):
                    actor.bard_attacks = 1
                    actor.bard_used_cantrip = False
                elif nick_allowed and actor.classes.get("barbarian", 0) >= 5:
                    actor.barbarian_attacks = 1
                elif nick_allowed and actor.classes.get("monk", 0) >= 5:
                    actor.monk_attacks = 1
                elif nick_allowed and actor.classes.get("ranger", 0) >= 5:
                    actor.ranger_attacks = 1
                elif nick_allowed and actor.classes.get("paladin", 0) >= 5:
                    actor.paladin_attacks = 1
                if nick_allowed and actor.pact_weapon == frame.weapon_id:
                    actor.pact_attacks = pact_attack_count(actor) - 1
                if actor.summon_rank and not frame.use_haste:
                    actor.summon_attacks = actor.summon_rank // 2 - 1
                    ctx.state.used_this_turn.append(f"summon_attack:{actor.id}")
            if is_light(weapon):
                actor.light_starters[frame.weapon_id] = (
                    nick_allowed or actor.light_starters.get(frame.weapon_id, False)
                )
            if (
                (actor.actions < actions_before or actor.haste_action < haste_before)
                and has_feat(actor, "boon-of-dimensional-travel")
            ):
                frame.dimensional_travel = True
            if has_feat(actor, "polearm-master") and polearm_weapon(weapon):
                if frame.weapon_id not in actor.polearm_starters:
                    actor.polearm_starters.append(frame.weapon_id)
        from .fighter import critical_threshold
        from .equipment import pay_for_weapon_use

        if frame.spell_weapon is None:
            pay_for_weapon_use(ctx, frame, actor, weapon, actions_before, light_payment)
            frame.critical_min = min(
                frame.critical_min, critical_threshold(actor, weapon)
            )
        ctx.hooks(frame, "attack.build")
        frame.stage = "roll"
    if frame.rogue_bonus_blade:
        weapon = weapon.model_copy(update={"damage_sides": 4})
    if frame.stage == "roll":
        from .spells.level_01.effects import end_sanctuary, redirect_attack
        from .rogue_paths import spell_blocked

        end_sanctuary(ctx, frame, actor)
        target = redirect_attack(ctx, frame, actor, target, weapon)
        if (
            target is None
            or spell_blocked(ctx, frame, target)
        ):
            end_night_spirit(ctx, frame, actor)
            frame.spell_fizzled = True
            frame.stage = "complete"
            attack(ctx, frame)
            return
        frame.target_id = target.id
        from .d20 import test
        from .rogue import KNOCKED, consume_aim, suppress_advantage
        from .rogue_paths import assassinate_advantage
        from .druid_traits import GUIDED, MOON_ADVANTAGE
        from .effects import clear_matching
        from .forms import pack_advantage
        from .spells.level_03.fey import FEY_FUMING

        moonlight = has(actor, MOON_ADVANTAGE) and ctx.state.current is actor
        guided = has(target, GUIDED)
        fuming = has(actor, FEY_FUMING)
        if fuming:
            clear_matching(
                ctx, frame, actor, lambda row: row.definition_id == FEY_FUMING
            )
        if moonlight:
            clear_matching(
                ctx, frame, actor, lambda row: row.definition_id == MOON_ADVANTAGE
            )
        if guided:
            clear_matching(ctx, frame, target, lambda row: row.definition_id == GUIDED)

        helped = attack_help(ctx, frame, actor, target)
        vex, sap = attack_modifiers(ctx, frame, actor, target)

        from .warlock_patrons import link_modifiers

        perceptual_origin = ctx.state.creatures.get(frame.attack_origin_id, actor)
        close_attack = (
            at_distance(
                ctx.state,
                frame.attack_origin_point or perceptual_origin.location,
                target.location,
                perceptual_origin.altitude,
                target.altitude,
            )
            <= 5
        )
        frame.ignores_cover = ignores_cover(actor, weapon)
        from .cleric import duplicate_advantage, warding_flare
        from .spells.level_01.effects import FAERIE
        from .paladin import attack_modifiers as paladin_modifiers
        from .paladin import protection, weapon_style
        from .sorcerer import innate_attack
        from .monk import consume_advantage

        from .barbarian import attack_modes, sustain, sundering_bonus, validate_brutal

        sustain(ctx, actor, target)
        barbarian_advantage, barbarian_disadvantage = attack_modes(
            ctx, frame, actor, target, weapon
        )
        monk_advantage = consume_advantage(ctx, frame, actor, target, weapon)
        aim = consume_aim(ctx, frame, actor)

        style_attack = (
            weapon_style(actor, weapon)[0] if frame.spell_weapon is None else 0
        )

        oath_advantage, oath_disadvantage, sacred_bonus = paladin_modifiers(
            ctx, frame, actor, target, weapon
        )

        from . import fighter, fighter_maneuvers, ranger

        martial_advantage, martial_disadvantage = fighter_maneuvers.attack_modes(
            ctx, frame, actor, target, weapon
        )
        studied = fighter.consume_mark(ctx, frame, actor, target, fighter.STUDIED)

        shadow_dodge = ranger.record_attack(ctx, frame, actor, target)
        pact_advantage, pact_disadvantage = link_modifiers(actor, target)
        from .spells.level_02.conditions import attack_penalty as enfeeblement
        from .spells.level_02.illusions import blurred_against
        from .spells.level_02.weapon import SHINES
        from .monk import grappled_targets

        frame.advantage = (
            has(target, "condition.paralyzed")
            or has(target, CRUSHER_CRITICAL)
            or has(target, SHINES)
            or duplicate_advantage(ctx, actor, target)
            or (
                has(target, FAERIE)
                and sees_creature(ctx.state, perceptual_origin, target)
            )
            or pact_advantage
            or oath_advantage
            or innate_attack(ctx, frame, actor)
            or barbarian_advantage
            or martial_advantage
            or studied
            or aim
            or has(target, KNOCKED)
            or has(target, "spell.sleep.unconscious")
            or has(target, "spell.eyebite.asleep")
            or has(target, "condition.petrified")
            or assassinate_advantage(ctx, actor, target)
            or ranger.seen_mark_advantage(actor, target)
            or monk_advantage
            or has_feat(actor, "grappler") and target in grappled_targets(ctx.state, actor)
            or has(target, "condition.stunned")
            or helped
            or moonlight
            or fuming
            or guided
            or vex
            or not sees_creature(ctx.state, target, actor)
            or pack_advantage(ctx.state, actor, target, weapon)
            or (target.prone and close_attack)
        )
        from .spells.cantrips.effects import consume_mockery

        weakened = enfeeblement(ctx, frame, actor, weapon)
        from .spells.level_03.conditions import cursed_attack
        from .spells.level_04.vine import GRAPPLE as VINE_GRAPPLE
        from .spells.level_05.hand import HELD as HAND_GRAPPLE

        from .spells.level_08.protection import holy_disadvantage

        frame.disadvantage = (
            holy_disadvantage(ctx.state,actor,target)
            or has(actor, SLASHER_CRITICAL)
            or consume_mockery(ctx, frame, actor)
            or weakened
            or cursed_attack(actor, target)
            or blurred_against(ctx.state, perceptual_origin, target)
            or barbarian_disadvantage
            or martial_disadvantage
            or shadow_dodge
            or ranger.defense_disadvantage(ctx, frame, actor, target)
            or weapon.normal_reach is not None and not sharpshooter(actor, weapon) and at_distance(
                ctx.state, actor.location, target.location, actor.altitude, target.altitude
            ) > weapon.normal_reach
            or ranged_engaged(ctx, perceptual_origin, actor, weapon)
            or pact_disadvantage
            or oath_disadvantage
            or frame.opportunity and has_feat(target, "speedy")
            or sap
            or has(actor, POISONED)
            or has(actor, VINE_GRAPPLE)
            or has(actor, HAND_GRAPPLE)
            or any(
                effect.definition_id == "monk.unarmed.grapple"
                and effect.source_id != target.id
                for effect in actor.buff
            )
            or not sees_creature(ctx.state, perceptual_origin, target)
            or actor.prone
            or (dodging(target) and sees_creature(ctx.state, target, actor))
            or (target.prone and not close_attack)
        )
        frame.disadvantage = protection(ctx, frame, actor, target) or frame.disadvantage
        frame.disadvantage = (
            warding_flare(ctx, frame, actor, frame.disadvantage) or frame.disadvantage
        )
        if suppress_advantage(target):
            frame.advantage = False
        validate_brutal(ctx, frame, actor, weapon)
        sunder = sundering_bonus(ctx, frame, actor, target)
        frame.natural, omen = test(
            ctx,
            frame,
            actor,
            "attack",
            advantage=frame.advantage,
            disadvantage=frame.disadvantage,
            suppress_advantage=suppress_advantage(target),
        )
        if frame.spell_weapon is None and not frame.free_strike:
            end_night_spirit(ctx, frame, actor)
        from .spells.cantrips.effects import attack_penalty
        from .spells.level_01.effects import bane_penalty

        frame.total = (
            frame.natural
            + omen
            + weapon.attack_bonus
            + sacred_bonus
            + sunder
            + style_attack
            + blessing_bonus(ctx, frame, actor, "attack")
            - attack_penalty(ctx, frame, target)
            - bane_penalty(ctx, frame, actor)
        )
        from .wizard import INVISIBLE
        from .warlock_patrons import DISAPPEAR

        clear_matching(
            ctx,
            frame,
            actor,
            lambda effect: effect.definition_id in {INVISIBLE, DISAPPEAR},
        )
        frame.rogue_hidden = (
            actor.hidden.model_copy(deep=True)
            if actor.hidden and frame.cunning_strikes
            else None
        )
        if not has_feat(actor, "skulker"):
            reveal(ctx, frame, actor, "attack")
        ctx.adjudicate(frame)
        from .bard import attack_cut

        attack_cut(ctx, frame, actor, target)
        ctx.emit(
            "initial_hit" if frame.hit else "initial_miss", frame, total=frame.total
        )
        frame.stage = "hit" if frame.hit else "miss"
    if frame.stage == "miss":
        from .fighter_maneuvers import precision

        precision(ctx, frame, actor, target)
        if ctx.hooks(frame, "attack.initial_miss"):
            return
        frame.stage = "hit" if frame.hit else "final"
    if frame.stage == "hit":
        if ctx.hooks(frame, "attack.initial_hit"):
            return
        frame.stage = "final"
    if frame.stage == "final":
        if not frame.hit and frame.spell_id:
            from .metamagic import modify_miss

            modify_miss(ctx, frame, actor, target)
        if not frame.hit:
            from .paladin import legend_accuracy

            legend_accuracy(ctx, frame, actor)
        from .bard import improve_attack, valor_defense
        from .bard_colleges import majestic_guard
        from .spells.level_02.illusions import redirect

        from .rogue import stroke
        from .rogue_paths import homing

        homing(ctx, frame, actor, target, weapon)
        improve_attack(ctx, frame, actor, target)
        if not frame.hit and stroke(ctx, frame, actor, "attack"):
            frame.total += 20 - frame.natural
            frame.natural = 20
            ctx.adjudicate(frame)
        from .fighter_expansion_maneuvers import warding

        valor_defense(ctx, frame, actor, target)
        warding(ctx, frame, target)
        majestic_guard(ctx, frame, actor, target)
        from .feats import fate

        adjusted = fate(ctx, frame, actor, "attack", frame.total)
        if adjusted != frame.total:
            frame.total = adjusted
            ctx.adjudicate(frame)
        melee_parry(ctx, frame, target, weapon)
        combat_prowess(ctx, frame, actor, target)
        if redirect(ctx, frame, actor, target):
            frame.hit = frame.critical = False
            frame.stage = "complete"
            attack(ctx, frame)
            return
        frame.stage = "resolve"
    if frame.stage == "resolve":
        if frame.hit and has_feat(actor, "skulker"):
            reveal(ctx, frame, actor, "attack")
        if frame.hit and frame.opportunity and has_feat(actor, "sentinel"):
            target.sentinel_stopped = True
            target.movement = 0
        ctx.emit(
            "final_hit" if frame.hit else "final_miss",
            frame,
            total=frame.total,
            critical=frame.critical,
            natural=frame.natural,
            # For the battle map's attack animation; not read by any rule.
            target=frame.target_id,
            weapon_use=frame.weapon_use,
        )
        from .spells.level_03.effects import lightning_arrow

        if lightning_arrow(ctx, frame, actor, target, weapon):
            frame.stage = "complete"
            attack(ctx, frame)
            return
        if not frame.hit:
            actor.charge_origin = None
            from .wizard import potent_cantrip
            from .casting import spell_damage

            if frame.spell_id and potent_cantrip(actor, frame.spell_id) and target.hp:
                amount = weapon.damage_bonus + spell_damage(
                    ctx, frame, [weapon.damage_sides] * weapon.damage_dice, "damage"
                )
                ctx.damage(
                    frame,
                    target,
                    max(0, amount // 2),
                    damage_type=damage_type(weapon),
                    spell=True,
                )
            resolve_mastery(ctx, frame, actor, target, weapon, "miss")
            frame.stage = "complete"
            attack(ctx, frame)
            return
        from .spells.level_08.protection import after_hit as holy_hit

        holy_hit(ctx,frame,actor,target,weapon)
        frame.stage = "damage"
    if frame.stage == "damage":
        if ctx.hooks(frame, "attack.final_hit"):
            return
        from .warlock import REPEL, invoked, offer_lifedrinker
        from .spells.level_01.hex import hex_dice
        from .warlock_patrons import exile

        from .cleric import divine_strike
        from .paladin import radiant_strike

        from .monk import before_hit, valid_damage_type
        from .monk_subclasses import after_hit, attack_extras

        if frame.spell_weapon is None:
            before_hit(ctx, frame, actor, target, weapon)
        radiant_strike(frame, actor, weapon)
        offer_lifedrinker(ctx, frame, actor)
        divine_strike(ctx, frame, actor, weapon)
        if extra := hex_dice(ctx, frame, actor, target):
            from .state import DamageDie

            frame.typed_damage.append(DamageDie(damage_type=extra[0], sides=extra[1]))
        from .ranger import damage_dice
        from .ranger_companion import charge, strike_element

        from .fighter_maneuvers import hit_maneuver

        from .fighter_expansion_maneuvers import shouted_damage

        from .spells.level_01.effects import FAVORED

        if (
            frame.spell_weapon is None
            and weapon.kind == "weapon"
            and has(actor, FAVORED)
        ):
            from .state import DamageDie

            frame.typed_damage.append(DamageDie(damage_type="radiant", sides=4))
        hit_maneuver(ctx, frame, actor, target, weapon)
        shouted_damage(ctx, frame, actor, weapon)
        damage_dice(ctx, frame, actor, target, weapon)
        charge(ctx, frame, actor, target)
        multiplier = 2 if frame.critical else 1
        dice = [weapon.damage_sides] * weapon.damage_dice
        piercing = damage_type(weapon) == "piercing" and has_feat(actor, "piercer")
        bonus = weapon.damage_bonus
        from .weapon_mastery import proficiency_bonus, weapon_data

        if (
            has_feat(actor, "great-weapon-master") and attack_action(ctx, frame, actor)
            and "heavy" in weapon_data(weapon).get("properties", ())
        ):
            bonus += proficiency_bonus(actor)
        if frame.extra_attack == "cleave" or (
            frame.extra_attack in {"light", "dual_wielder"}
            and "two-weapon-fighting" not in actor.fighting_styles
            and (frame.extra_attack != "light" or not crossbow_expert(actor, weapon))
        ):
            bonus -= max(0, ability_modifier(actor, weapon))
        from .casting import spell_damage

        from .spells.level_01.attacks import ORB, orb_damage

        if frame.spell_id == "spell.sorcerous-burst":
            amount = 0
        elif frame.spell_id == ORB:
            amount = bonus + orb_damage(ctx, frame, dice * multiplier)
            amount += spell_damage(
                ctx, frame, frame.extra_damage * multiplier, "damage", empower=False
            )
        elif frame.spell_weapon is None and (
            actor.fighting_styles or has_feat(actor, "savage-attacker") or piercing
            or weapon.kind == "unarmed" and has_feat(actor, "tavern-brawler")
        ):
            from .paladin import weapon_style

            _, extra_bonus, minimum = weapon_style(actor, weapon)
            amount = (
                bonus
                + extra_bonus
                + weapon_damage(ctx, frame, actor, target, weapon, dice * multiplier, minimum)
            )
            amount += spell_damage(
                ctx, frame, frame.extra_damage * multiplier, "damage", empower=False
            )
        else:
            amount = bonus + spell_damage(
                ctx, frame, (dice + frame.extra_damage) * multiplier, "damage",
                damage_kind=damage_type(weapon),
            )
        from .druid_traits import GUIDED, circle
        from .effects import buff

        from .spells.cantrips.attacks import BURST, roll_burst

        if frame.spell_id == BURST:
            amount = roll_burst(
                ctx, frame, weapon.damage_dice * multiplier, actor.spell_modifier
            )
        element = strike_element(actor, frame, damage_type(weapon))
        if piercing and element == "piercing" and frame.critical and dice:
            amount += ctx.roll(frame, weapon.damage_sides, "piercer-critical")
        if frame.natural == 20 and actor.offense_ability and has_feat(actor, "boon-of-irresistible-offense"):
            from .d20 import ask

            if ctx.journal and ask(ctx, frame, actor, OFFENSE, target, "damage"):
                amount += actor.ability_scores.get(actor.offense_ability, 10)
        from .paladin import sacred

        if (
            frame.spell_weapon is None
            and frame.damage_choice == "radiant"
            and sacred(actor, weapon.id)
        ):
            element = "radiant"
        if (
            actor.form
            and not frame.spell_weapon
            and circle(actor, "moon", 6)
            and frame.damage_choice == "radiant"
        ):
            element = "radiant"
        extras = [
            (
                die.damage_type,
                spell_damage(ctx, frame, [die.sides] * multiplier, "damage", damage_kind=die.damage_type),
            )
            for die in [*weapon.bonus_damage, *frame.typed_damage]
        ] + [
            part
            for rule in ctx.registry.attack_damage.values()
            if (part := rule.modifier(ctx, frame, actor, weapon, multiplier))
            is not None
        ]
        from .barbarian import attack_damage
        from .barbarian_paths import divine_fury

        amount += attack_damage(ctx, frame, actor, weapon, multiplier)
        amount += charger_hit(ctx, frame, actor, target, weapon, multiplier)
        extras.extend(divine_fury(ctx, frame, actor, target, weapon, multiplier))
        from .spells.level_04.auras import hit_damage as aura_hit_damage

        extras.extend(aura_hit_damage(ctx, frame, actor, target, weapon, multiplier))
        from .spells.level_03.support import mantle_dice

        if frame.spell_weapon is None and mantle_dice(ctx.state, actor):
            radiant = sum(
                ctx.roll(frame, 4, "crusader_mantle") for _ in range(multiplier)
            )
            extras.append(("radiant", radiant))
        if weapon.kind == "unarmed" and actor.classes.get("monk"):
            if frame.damage_choice and valid_damage_type(actor, frame.damage_choice):
                element = frame.damage_choice
            extras.extend(attack_extras(ctx, frame, actor, target, element, multiplier))
        from .bard import valor_damage

        amount += valor_damage(ctx, frame, actor, target)
        smite = sum(
            ctx.roll(frame, 8, "divine-smite")
            for _ in range(frame.smite_dice * multiplier)
        )
        from .rogue import after_hit as rogue_after_hit
        from .rogue_paths import assassination_damage, death_multiplier

        amount += assassination_damage(ctx, frame, actor)
        factor = death_multiplier(ctx, frame, actor, target)
        from .spells.level_01.attacks import (
            on_spell_hit,
            smite_after_damage,
            smite_before_damage,
        )
        from .spells.level_01.effects import (
            FROST_ARMOR,
            armor_retaliation,
            current_effect,
        )
        from .spells.level_04.protection import SHIELD_EFFECT, retaliation

        frost_armor = (
            current_effect(target, FROST_ARMOR)
            if weapon.mode == "melee" and target.temp_hp
            else None
        )
        fire_shield = current_effect(target, SHIELD_EFFECT) if weapon.mode == "melee" else None
        smite_cast, additional = smite_before_damage(
            ctx, frame, actor, target, weapon, multiplier
        )
        from .spells.level_02.weapon import shining_after, shining_before
        from .spells.level_03.weapons import blinding_after, blinding_before, vampiric_heal
        from .spells.level_04.control import staggering_after, staggering_before

        shining, radiant = shining_before(ctx, frame, actor, target, weapon, multiplier)
        blinding, blinding_damage = blinding_before(ctx, frame, actor, target, weapon, multiplier)
        staggering, staggering_damage = staggering_before(ctx, frame, actor, target, weapon, multiplier)
        from .spells.level_05.strikes import banishing_before, banishing_after
        from .spells.level_06.summons import fey_hit
        from .spells.level_05.celestial import after_hit as celestial_hit

        banishing, banishing_damage = banishing_before(ctx, frame, actor, target, weapon, multiplier)
        target_hp_before = target.hp
        dealt = ctx.damage(
            frame,
            target,
            max(0, amount) * factor,
            damage_type=element,
            extra=[(kind, value * factor) for kind, value in extras],
            spell_bonus=([("radiant", smite * factor)] if smite else [])
            + additional
            + radiant
            + blinding_damage
            + staggering_damage
            + banishing_damage,
            spell=frame.spell_id is not None,
        )
        frame.dropped_target = bool(target_hp_before and not target.hp)
        poison_hit(ctx, frame, actor, target, weapon, dealt)
        if frame.charger_push and target.hp:
            from .weapon_mastery import push_target

            push_target(ctx, frame, actor, target, 10)
        unarmed_hit(ctx, frame, actor, target, weapon)
        shield_bash(ctx, frame, actor, target, weapon)
        armor_retaliation(
            ctx, frame, actor, target, frost_armor.dc if frost_armor else 0
        )
        retaliation(ctx, frame, actor, target, fire_shield)
        from .spells.level_04.spirits import heated_hit
        from .spells.level_04.insects import after_hit as insect_hit

        heated_hit(ctx, frame, target, actor, weapon)
        insect_hit(ctx, frame, actor, target, weapon)
        smite_after_damage(ctx, frame, actor, target, weapon, smite_cast)
        shining_after(ctx, actor, target, shining)
        blinding_after(ctx, actor, target, blinding)
        staggering_after(ctx, actor, target, staggering)
        banishing_after(ctx, actor, target, banishing)
        fey_hit(ctx, frame, actor, target)
        celestial_hit(ctx, frame, actor, target, weapon)
        vampiric_heal(ctx, frame, actor, dealt)
        on_spell_hit(ctx, frame, actor, target)
        from .spells.cantrips.effects import on_hit as cantrip_hit

        cantrip_hit(ctx, frame, actor, target)
        from .ranger import on_hit as ranger_hit
        from .ranger_companion import after_hit as beast_hit

        ranger_hit(ctx, frame, actor, target, dealt)
        beast_hit(ctx, frame, actor, target)
        from .spells.level_03.undead import after_hit as undead_hit

        undead_hit(ctx, frame, actor, target)
        from .fighter import weapon_hit
        from .fighter_maneuvers import after_hit as maneuver_hit
        from .fighter_psi import strike as psionic_strike

        weapon_hit(ctx, frame, actor, target, weapon)
        maneuver_hit(ctx, frame, actor, target, weapon)
        psionic_strike(ctx, frame, actor, target, weapon, dealt)
        from .spells.level_01.weapon import weapon_hit_spell

        weapon_hit_spell(ctx, frame, actor, target, weapon)
        rogue_after_hit(ctx, frame, actor, target, weapon)
        from .barbarian import on_hit as barbarian_on_hit

        if frame.spell_weapon is None:
            barbarian_on_hit(ctx, frame, actor, target, weapon, dealt)
        if weapon.kind == "unarmed" and actor.classes.get("monk"):
            after_hit(ctx, frame, actor, target, element)
        if frame.spell_id == "spell.guiding-bolt" and target.hp:
            buff(ctx, frame, target, GUIDED, until_next_source_end=True)
        if frame.spell_id == "spell.chill-touch" and target.hp:
            from .spells.cantrips.attacks import NO_HEAL

            buff(ctx, frame, target, NO_HEAL, until_next_source_end=True)
        if (
            actor.summon_option == "slaad"
            and actor.summon_spell == "spell.summon-aberration"
            and target.hp
        ):
            from .spells.cantrips.attacks import NO_HEAL

            buff(ctx, frame, target, NO_HEAL)
            target.buff[-1].expires_round = ctx.state.round + 1
        if weapon.topple_medium and target.hp and target.size <= 2:
            target.prone = True
            ctx.emit("prone", frame, target=target.id)
        if frame.forced_path and target.hp:
            forced_move(ctx, frame, target, frame.forced_path)
        from .spells.level_04.vine import VINE, on_hit as vine_hit

        if frame.spell_id == VINE:
            vine_hit(ctx, frame, actor, target)
        if (
            frame.spell_id
            and invoked(actor, REPEL, frame.spell_id)
            and target.hp
            and frame.push_distance
        ):
            from .d20 import ask
            from .weapon_mastery import push

            choice = (
                ask(ctx, frame, actor, REPEL, target, "push", target_ids=("5", "10"))
                if target.size <= 3 and ctx.journal
                else None
            )
            if choice:
                frame.push_distance = int(choice)
                push(
                    ctx,
                    frame,
                    ctx.state.creatures.get(frame.attack_origin_id, actor),
                    target,
                    weapon,
                    dealt,
                )
        from .paladin import (
            CHANNEL as PALADIN_CHANNEL,
            inspiring_smite,
            oath,
            relentless,
        )

        if (
            frame.smite_cast
            and oath(actor, "glory", 3)
            and actor.resources.get(PALADIN_CHANNEL)
            and ctx.journal
        ):
            inspiring_smite(ctx, frame, actor)
        relentless(ctx, frame, actor, target)
        exile(ctx, frame, actor, target)
        pending = ctx.state.pending
        frame.stage = "complete"
        resolve_mastery(ctx, frame, actor, target, weapon, "hit", dealt=dealt)
        if ctx.state.pending is pending and pending.window is None:
            attack(ctx, frame)


# Movement, Dash, standing and opportunity attacks


def can_fly(actor):
    from .effects import flight_speed

    return flight_speed(actor)


def step_cost(
    state, actor, origin, destination, altitude, *, transit=False, origin_altitude=None
):
    old = cell_at(state, origin)
    new = cell_at(state, destination)
    if old is None or new is None:
        raise ValueError("Path leaves the map")
    old_alt = actor.altitude if origin_altitude is None else origin_altitude
    from .spells.level_08.compulsion import check_step as check_attraction

    check_attraction(state,actor,origin,destination,altitude)
    steps = hex_steps(origin.model_dump(), destination.model_dump())
    if steps > 1 or (steps == 0 and altitude == old_alt):
        raise ValueError("Every step must be adjacent or change altitude")
    flying = can_fly(actor) and (altitude > 0 or old_alt > 0)
    from .monk import acrobatic, dragging_cost
    from .barbarian_paths import aspect
    from .rogue_paths import navigating
    from .ranger import roving
    from .monk_subclasses import CLOAK_EFFECT

    if not flying and (
        altitude
        or abs(old.height - new.height) > 5
        and not state.terrain
        and not (
            acrobatic(actor)
            or aspect(actor, "panther")
            or navigating(actor)
            or roving(actor)
            or actor.climb_speed
            or has_feat(actor, "athlete")
        )
    ):
        raise ValueError("Terrain requires flight")
    if flying and actor.prone:
        raise ValueError("A prone creature must stand before flying")
    if state.terrain:
        from app.battlefield import region

        if not flying and old.height != new.height:
            pair = {region(state.terrain, p.model_dump())["id"] for p in (origin, destination)}
            if not any(set(edge["regions"]) == pair for edge in state.terrain["transitions"]):
                raise ValueError("不同高度区域之间缺少楼梯")
        if separated(state, origin, destination, movement=True,
                     first_altitude=old_alt, second_altitude=altitude):
            raise ValueError("路径穿过障碍")
    if not open_cell(state, destination, actor, altitude=altitude, transit=transit):
        raise ValueError("Path is blocked")
    from math import ceil

    vertical = ceil(abs(new.height + altitude - old.height - old_alt))
    base = steps * 5 + vertical if state.terrain and not flying else max(steps * 5, vertical)
    from .spells.level_02.terrain import terrain_difficult
    from .cloud_zones import plague_obscures
    from .spells.level_03.hazards import difficult as hazard_difficult, in_dark
    from .spells.level_04.areas import HAIL
    from .spells.level_04.auras import difficult as aura_difficult
    from .spells.level_04.freedom import EFFECT as FREEDOM
    from .spells.level_04.tentacles import TERRAIN as TENTACLES
    from .spells.level_05.hand import difficult as hand_difficult
    from .spells.level_06.freezing import frozen
    from .spells.level_06.walls import terrain_multiplier

    from .spells.level_08.terrain import difficult as earthquake_difficult, water_terrain

    difficult = (
        earthquake_difficult(state,destination,altitude)
        or terrain_difficult(state, destination, altitude)
        or not altitude and hand_difficult(state, actor, destination)
        or plague_obscures(state, destination, altitude)
        or aura_difficult(state, actor, destination, altitude)
        or hazard_difficult(state, destination, altitude)
        or new.surface == "difficult"
        or any(
            zone.effect.definition_id in {GREASE, "spell.entangle.terrain", HAIL, TENTACLES}
            and destination in zone.cells
            for zone in state.zones
        )
    )
    if transit and has(actor, CLOAK_EFFECT):
        difficult |= any(
            other is not actor
            and other.hp
            and not other.banished
            and other.location == destination
            and other.altitude == altitude
            for other in state.creatures.values()
        )
    from .druid_traits import circle

    from .sorcerer import flesh_has

    swimming = (
        (new.surface == "water" and not frozen(state,destination) or water_terrain(state,destination,altitude))
        and not flying
        and not (
            actor.swim_speed
            or has(actor, FREEDOM)
            or roving(actor)
            or acrobatic(actor)
            or aspect(actor, "salmon")
            or circle(actor, "sea", 6)
            or flesh_has(actor, "swim")
            or has(actor, "monk.elements.attunement")
            and actor.classes.get("monk", 0) >= 11
        )
    )
    wall_cost = terrain_multiplier(state, origin, destination, altitude, old_alt)
    if wall_cost == 2:
        difficult = True
    return base * (
        (4 if wall_cost == 4 else 1)
        + (
            not has(actor, FREEDOM)
            and (
                difficult and not flying and not (actor.dashes and has_feat(actor, "speedy"))
                or flying and in_dark(state, destination, altitude)
            )
        )
        + swimming
        + actor.prone
        + dragging_cost(state, actor)
    )


def movement_routes(state, actor, limit, *, can_step=None, avoid_hazards=False, altitude=None):
    """Cheapest legal route to each landing at the chosen altitude."""
    from heapq import heappop, heappush

    hazards = set()
    if avoid_hazards:
        hazards.update(
            cell.key()
            for zone in state.zones
            if zone.effect.definition_id
            in {CLOUD, GREASE, "spell.spirit-guardians.zone"}
            for cell in zone.cells
        )
        hazards.update(
            point.key()
            for obj in state.objects.values()
            if obj.burning
            for point in obj.footprint
        )
    start = actor.location
    altitude = actor.altitude if altitude is None else altitude
    frontier = [(0, start.y, start.x)]
    costs = {start.key(): 0}
    routes = {start.key(): []}
    landings = {}
    while frontier:
        cost, y, x = heappop(frontier)
        here = Position(x=x, y=y)
        if cost != costs[here.key()]:
            continue
        path = routes[here.key()]
        if not path and altitude != actor.altitude:
            try:
                vertical = step_cost(state, actor, start, start, altitude)
            except ValueError:
                pass
            else:
                if vertical <= limit:
                    landings[start.key()] = (vertical, [start])
        if path and open_cell(state, here, actor, altitude):
            landings[here.key()] = (cost, path)
        for raw in neighbors(here.model_dump()):
            point = Position.model_validate(raw)
            if point.key() in hazards:
                continue
            try:
                total = cost + step_cost(
                    state, actor, here, point, altitude, transit=True,
                    origin_altitude=altitude if path else actor.altitude,
                )
            except ValueError:
                continue
            if total > limit or total >= costs.get(point.key(), float("inf")):
                continue
            if can_step is not None and not can_step(here, point):
                continue
            costs[point.key()] = total
            routes[point.key()] = [*path, point]
            heappush(frontier, (total, point.y, point.x))
    return landings


def step_budget(state, actor, destination, old_altitude, altitude):
    from .paladin import walking_speed

    from .effects import flesh_swim_speed
    from .ranger import roving

    if old_altitude or altitude:
        mode_speed = can_fly(actor)
    elif cell_at(state, destination).surface == "water":
        mode_speed = max(
            walking_speed(actor), flesh_swim_speed(actor), actor.swim_speed
        )
    elif roving(actor) or actor.climb_speed:
        mode_speed = max(walking_speed(actor), actor.climb_speed)
    else:
        mode_speed = walking_speed(actor)
    return dash_budget(actor, effective_speed(actor, mode_speed))


def check_dash(ctx, actor, frame):

    check_turn(ctx, actor)
    check_flexible_action_budget(actor, frame)
    if frame and (frame.path or frame.altitude is not None):
        raise ValueError("Dash does not accept a route")


def dash(ctx, frame, *, budget=None):

    actor = ctx.state.creatures[frame.actor_id]
    if budget:
        ctx.spend(frame, actor, action=budget)
    else:
        spend_flexible_action(ctx, actor, frame)
    actor.dashes += 1
    actor.movement = movement_budget(actor)
    ctx.emit("dash", frame, actor=actor.id, movement=actor.movement)
    ctx.finish()


def check_stand(ctx, actor, frame):
    from .paladin import allowed_budget

    check_turn(ctx, actor)
    allowed_budget(ctx, actor, "move")
    cost = 5 if has_feat(actor, "athlete") else (speed(actor) + 1) // 2
    if not actor.prone or actor.movement < cost or not speed(actor):
        raise ValueError("Cannot stand")
    if frame and (frame.path or frame.altitude is not None):
        raise ValueError("Standing does not accept a route")


def stand(ctx, frame):
    actor = ctx.state.creatures[frame.actor_id]
    cost = 5 if has_feat(actor, "athlete") else (speed(actor) + 1) // 2
    actor.prone = False
    actor.movement_spent += cost
    actor.movement -= cost
    ctx.emit("stood_up", frame, target=actor.id, cost=cost)
    ctx.finish()


def check_move(ctx, actor, frame):
    from .paladin import allowed_budget, fear_sources

    check_turn(ctx, actor)
    allowed_budget(ctx, actor, "move")
    from .spells.level_08.terrain import requires_swim

    requires_swim(ctx,actor)
    if not actor.movement:
        raise ValueError("No movement remaining")
    if frame is None:
        paths = [
            [Position.model_validate(p)] for p in neighbors(actor.location.model_dump())
        ]
        if can_fly(actor) and not actor.prone:
            paths.append([actor.location])
        for path in paths:
            try:
                check_move(
                    ctx,
                    actor,
                    MoveFrame(
                        id="preview",
                        actor_id=actor.id,
                        path=path,
                        altitude=(
                            actor.altitude + 5 if path[0] == actor.location else None
                        ),
                    ),
                )
                return
            except ValueError:
                continue
        raise ValueError("No legal movement")
    if not 1 <= len(frame.path) <= 60:
        raise ValueError("Supply one to sixty path steps")
    if frame.altitude and not can_fly(actor):
        raise ValueError("Creature cannot fly")
    altitude = actor.altitude if frame.altitude is None else frame.altitude
    origin, origin_altitude, cost = actor.location, actor.altitude, 0
    for index, position in enumerate(frame.path):
        if any(
            at_distance(ctx.state, position, source.location, altitude, source.altitude)
            < at_distance(
                ctx.state, origin, source.location, origin_altitude, source.altitude
            )
            for source in fear_sources(ctx.state, actor)
            if cell_at(ctx.state, position)
        ):
            raise ValueError("恐慌时不能主动接近恐惧来源")
        cost += step_cost(
            ctx.state,
            actor,
            origin,
            position,
            altitude,
            transit=index < len(frame.path) - 1,
            origin_altitude=origin_altitude,
        )
        if actor.movement_spent + cost > step_budget(
            ctx.state, actor, position, origin_altitude, altitude
        ):
            raise ValueError("Insufficient movement for this mode")
        origin, origin_altitude = position, altitude
    if cost > actor.movement:
        raise ValueError("Insufficient movement")


def move(ctx, frame):

    state = ctx.state
    actor = state.creatures[frame.actor_id]
    from .cleric import turn_sources
    from .monk import drag_grappled
    from .barbarian import STAGGER
    from .monk_subclasses import ADDLE, after_move
    from .spells.cantrips.effects import NO_OPPORTUNITY
    from .paladin import allowed_budget, apply_swift
    from .spells.level_04.spirits import LETHARGY as STONE_LETHARGY

    while frame.index < len(frame.path) and (
        (actor.hp and not actor.banished and bool(turn_sources(actor)))
        if frame.turned
        else not disabled(actor)
    ):
        destination = frame.path[frame.index]
        altitude = actor.altitude if frame.altitude is None else frame.altitude
        try:
            cost = frame.jump_cost or step_cost(
                state,
                actor,
                actor.location,
                destination,
                altitude,
                transit=frame.index < len(frame.path) - 1,
            )
        except ValueError:
            break
        if (
            (altitude and not can_fly(actor))
            or (not frame.turned and not speed(actor))
            or cost
            > (actor.movement if frame.free_movement is None else frame.free_movement)
            or frame.free_movement is None
            and actor.movement_spent + cost
            > step_budget(state, actor, destination, actor.altitude, altitude)
        ):
            break
        for key in state.order:
            enemy = state.creatures[key]
            if (
                f"disengage:{actor.id}" in state.used_this_turn
                or actor.flyby
                and (not actor.ranger_beast or actor.altitude or altitude)
                or state.allied(enemy, actor)
                or key in frame.offered
                or key in frame.ignored_opportunity
                or disabled(enemy)
                or not enemy.reactions
                or enemy.familiar
                and not enemy.ranger_beast
                or has(enemy, NO_OPPORTUNITY)
                or has(enemy, ADDLE)
                or has(enemy, STAGGER)
                or has(enemy, STONE_LETHARGY)
                or not sees_creature(state, enemy, actor)
            ):
                continue
            before = at_distance(
                state, enemy.location, actor.location, enemy.altitude, actor.altitude
            )
            after = at_distance(
                state, enemy.location, destination, enemy.altitude, altitude
            )
            from .rogue_paths import psychic_weapon
            from .equipment import attack_variants

            weapons = [
                weapon.id
                for weapon in combat_weapons(enemy).values()
                if weapon.mode == "melee" and before <= weapon.reach < after
                and any(mode == "melee" for mode, _, _ in attack_variants(enemy, weapon))
            ]
            if weapons:
                frame.offered.append(key)
                frame.weapon_id = weapons[0]
                choices = (
                    weapons
                    if len(weapons) > 1
                    and any(psychic_weapon(item) for item in weapons)
                    else ()
                )
                ctx.offer(
                    frame,
                    enemy,
                    OPPORTUNITY,
                    f"{frame.index}:{key}",
                    target_ids=choices,
                )
                return
        allowed_budget(ctx, actor, "move", spend=True)
        old = actor.location
        old_altitude = actor.altitude
        actor.location, actor.altitude = destination, altitude
        if frame.free_movement is None:
            from .spells.level_07.conjurations import record_move

            record_move(ctx,actor)
        from .ranger_companion import record_step

        record_step(ctx, actor, old, destination)
        if frame.free_movement is None:
            actor.movement -= cost
            actor.movement_spent += cost
            record_charge_step(actor, old, destination, old_altitude, altitude, jump=frame.jump_cost)
            if old != destination and not (old_altitude or altitude or frame.jump_cost):
                actor.walked_this_turn += 5
            if actor.fighter_subclass == "battle-master":
                from .geometry import distance

                actor.fighter_moved_straight = distance(state, old, destination) == 5
        else:
            frame.free_movement -= cost
        frame.index += 1
        frame.offered.clear()
        ctx.emit(
            "move",
            frame,
            actor=actor.id,
            origin=old.model_dump(),
            origin_altitude=old_altitude,
            location=destination.model_dump(),
            altitude=altitude,
            cost=cost,
        )
        trigger_zones(ctx, frame, actor, previous=(old, old_altitude), traversed=True)
        drag_grappled(ctx, frame, actor, old, old_altitude)
        after_move(ctx, frame, actor, old, old_altitude)
        apply_swift(ctx, frame, actor)
        refresh_conditions(ctx, frame)
        if polearm_entry(ctx, frame, actor, old, old_altitude):
            strike = ctx.state.reaction_attacks.pop(0)
            ctx.state.pending = PendingAction(action_id=ATTACK, frame=strike, parent=ctx.state.pending)
            return
    if frame.compulsion_effect_id:
        from .spells.level_04.behavior import finish_compelled_move

        finish_compelled_move(ctx, frame, actor)
    if frame.confused_movement:
        actor.movement = 0
    ctx.finish()


def opportunity_attack(ctx, frame, reactor):
    from .casting import Spell
    from .d20 import ask
    from .paladin import allowed_budget

    if has_feat(reactor, "war-caster") and ctx.journal:
        from .feats import REACTIVE_SPELLS

        choices = {}
        for spell_id in sorted(REACTIVE_SPELLS & set(reactor.feature)):
            entry = ctx.registry.actions.get(spell_id)
            spell = getattr(entry.handler, "__self__", None) if entry else None
            if not isinstance(spell, Spell) or spell.bonus or spell.long_cast:
                continue
            for slot in range(spell.rank, 10) if spell.rank else (0,):
                cast = CastFrame(
                    id=f"{frame.id}:war-caster:{reactor.id}", actor_id=reactor.id,
                    spell_id=spell.id, targets=[frame.actor_id], slot=slot, war_caster=True,
                )
                try:
                    allowed_budget(ctx, reactor, "reactions")
                    spell.check(ctx, reactor, cast)
                except ValueError:
                    continue
                choices[f"{spell.id}/{slot}"] = cast
        if choices and (choice := ask(
            ctx, frame, reactor, "feat.war-caster.cast",
            ctx.state.creatures[frame.actor_id], "attack", target_ids=choices,
        )):
            cast = choices[choice]
            ctx.state.pending = PendingAction(
                action_id=cast.spell_id, frame=cast, parent=ctx.state.pending,
            )
            return
    attack = AttackFrame(
        id=f"{frame.id}:opportunity:{frame.index}:{reactor.id}",
        actor_id=reactor.id,
        target_id=frame.actor_id,
        weapon_id=ctx.chosen_target_id or frame.weapon_id,
        reaction=True,
        opportunity=True,
        damage_choice="radiant" if ctx.radiant else None,
        lunar_bonus=ctx.lunar_bonus,
    )
    ctx.state.pending = PendingAction(
        action_id="core.attack", frame=attack, parent=ctx.state.pending
    )


# Disengage and Dodge


def check_disengage(ctx, actor, frame):
    check_untargeted(ctx, actor, frame, flexible=True)


def disengage(ctx, frame, *, budget=None):
    actor = actor_for(ctx, frame)
    if budget:
        ctx.spend(frame, actor, action=budget)
    else:
        spend_flexible_action(ctx, actor, frame)
    key = f"disengage:{actor.id}"
    if key not in ctx.state.used_this_turn:
        ctx.state.used_this_turn.append(key)
    ctx.emit("disengage", frame, actor=actor.id)
    sentinel_guardian(ctx, frame, actor)
    ctx.finish()


def check_dodge(ctx, actor, frame):
    check_untargeted(ctx, actor, frame)
    if not speed(actor):
        raise ValueError("Dodge requires positive speed")


def dodge(ctx, frame):
    actor = actor_for(ctx, frame)
    ctx.spend(frame, actor, action="actions")
    ctx.refresh_self_buff(frame, actor, EVASION)
    ctx.finish()


def dodging(unit):
    return has(unit, EVASION) and speed(unit) > 0


# Hide and finding hidden creatures


def enemies(state, actor):
    return [
        state.creatures[key]
        for key in state.order
        if not state.allied(state.creatures[key], actor)
        and not disabled(state.creatures[key])
    ]


def check_hide(ctx, actor, frame, *, budget=None):
    if budget:
        check_turn(ctx, actor)
        if (
            not getattr(actor, budget)
            or frame
            and (frame.target_id or frame.skill or frame.interaction)
        ):
            raise ValueError("躲藏需要可用动作且不接受目标")
    else:
        check_untargeted(ctx, actor, frame, flexible=True)
    observers = enemies(ctx.state, actor)
    sheltered = brightness(ctx.state, actor.location) == "dark" or any(
        separated(ctx.state, observer.location, actor.location)
        for observer in observers
    )
    if not sheltered or any(
        visible(ctx.state, observer, actor.location, actor.altitude)
        for observer in observers
    ):
        raise ValueError("Hide requires breaking all enemy sight lines")


def hide(ctx, frame, *, budget=None):
    actor = actor_for(ctx, frame)
    if budget:
        ctx.spend(frame, actor, action=budget)
    else:
        spend_flexible_action(ctx, actor, frame)
    total = skill_check(ctx, frame, actor, "stealth", 15)
    if total >= 15:
        actor.hidden = Hidden(
            dc=total, from_ids=[observer.id for observer in enemies(ctx.state, actor)]
        )
        ctx.emit("hidden", frame, actor=actor.id)
    ctx.finish()


def reveal(ctx, frame, unit, reason, observer=None):
    if unit.hidden is None:
        return
    if observer is None:
        unit.hidden = None
    elif observer in unit.hidden.from_ids:
        unit.hidden.from_ids.remove(observer)
        if not unit.hidden.from_ids:
            unit.hidden = None
    else:
        return
    ctx.emit("revealed", frame, actor=unit.id, reason=reason, observer=observer)


def refresh_conditions(ctx, frame):
    from .druid import refresh_druid_effects
    from .spells.level_08.protection import refresh as refresh_antimagic

    refresh_antimagic(ctx.state)
    refresh_druid_effects(ctx, frame)
    from .spells.level_05.hand import refresh as refresh_hand_spell

    refresh_hand_spell(ctx, frame)
    from .cleric import turn_fades, vanish_duplicate, war_spell_expiry
    from .spells.level_03.guardians import refresh_guardian_speed
    from .paladin import keep_auras
    from .monk import clear_grapples, DEFENSE
    from .barbarian import refresh as barbarian_refresh
    from .monk_subclasses import ATTUNEMENT, CLOAK_EFFECT
    from .bard_colleges import UNBROKEN
    from .rogue_paths import refresh_hand
    from .fighter_psi import expire_bulwarks
    from .spells.cantrips.effects import refresh_weapon
    from .spells.level_01.attacks import refresh_links
    from .effects import clear_matching

    refresh_links(ctx, frame)
    for unit in tuple(ctx.state.creatures.values()):
        keep_auras(ctx, frame, unit)
        barbarian_refresh(ctx, frame, unit)
        refresh_hand(ctx, frame, unit)
        refresh_weapon(ctx, frame, unit)
        clear_grapples(ctx, frame, unit)
        if disabled(unit):
            expire_bulwarks(ctx, frame, unit)
            clear_matching(
                ctx,
                frame,
                unit,
                lambda effect: effect.definition_id
                in {DEFENSE, ATTUNEMENT, CLOAK_EFFECT, UNBROKEN},
            )
            turn_fades(ctx, frame, unit)
            vanish_duplicate(ctx, frame, unit)
            war_spell_expiry(ctx, frame, unit)
        if has(unit, EVASION) and not dodging(unit):
            unit.buff[:] = [
                effect for effect in unit.buff if effect.definition_id != EVASION
            ]
        if unit.hidden is None:
            continue
        for key in list(unit.hidden.from_ids):
            observer = ctx.state.creatures.get(key)
            if observer is None:
                reveal(ctx, frame, unit, "observer_left", key)
                continue
            if not disabled(observer) and visible(
                ctx.state, observer, unit.location, unit.altitude
            ):
                from .geometry import invisible, revealed_invisible

                if invisible(unit) and not revealed_invisible(
                    ctx.state, observer, unit
                ):
                    continue
                reveal(ctx, frame, unit, "seen", key)
    refresh_guardian_speed(ctx)


def search_targets(ctx, actor):
    return [
        unit
        for unit in enemies(ctx.state, actor)
        if unit.hidden
        and actor.id in unit.hidden.from_ids
        and nearby(ctx, actor, unit, 30)
    ]


def check_search(ctx, actor, frame, *, budget="actions"):
    if budget == "actions":
        plain_action(ctx, actor, frame)
    if not any(
        frame is None or frame.target_id == unit.id
        for unit in search_targets(ctx, actor)
    ):
        raise ValueError("No hidden enemy within search range")


def search(ctx, frame, *, budget="actions"):
    actor = actor_for(ctx, frame)
    target = ctx.state.creatures[frame.target_id]
    ctx.spend(frame, actor, action=budget)
    if (
        skill_check(ctx, frame, actor, "perception", target.hidden.dc, quarry=target)
        >= target.hidden.dc
    ):
        reveal(ctx, frame, target, "searched", actor.id)
    ctx.finish()


# Help and ability checks


def help_targets(ctx, actor, skill):
    return [
        unit
        for unit in ctx.state.creatures.values()
        if unit.id != actor.id
        and not disabled(unit)
        and ctx.state.allied(unit, actor) == bool(skill)
        and nearby(ctx, actor, unit)
        and (skill or sees_creature(ctx.state, actor, unit))
    ]


def check_help(ctx, actor, frame):
    plain_action(ctx, actor, frame)
    if frame is None:
        if help_targets(ctx, actor, None) or any(
            skill in actor.skills and help_targets(ctx, actor, skill)
            for skill in ("stealth", "perception")
        ):
            return
    elif (not frame.skill or frame.skill in actor.skills) and any(
        frame.target_id == unit.id for unit in help_targets(ctx, actor, frame.skill)
    ):
        return
    raise ValueError("Help needs an eligible nearby creature and skill proficiency")


def help_action(ctx, frame):
    actor = actor_for(ctx, frame)
    target = ctx.state.creatures[frame.target_id]
    key = SKILL_HELP if frame.skill else ATTACK_HELP
    ctx.spend(frame, actor, action="actions")
    target.buff[:] = [
        effect
        for effect in target.buff
        if (effect.definition_id, effect.source_id, effect.skill)
        != (key, actor.id, frame.skill)
    ]
    target.buff.append(
        Effect(
            instance_id=frame.id,
            definition_id=key,
            source_id=actor.id,
            skill=frame.skill,
            expires_round=ctx.state.round + 1,
        )
    )
    ctx.emit("help", frame, source=actor.id, target=target.id, skill=frame.skill)
    ctx.finish()


def consume_help(ctx, frame, holder, key, eligible):
    aids = [
        effect
        for effect in holder.buff
        if effect.definition_id == key and eligible(effect)
    ]
    if not aids:
        return False
    holder.buff[:] = [effect for effect in holder.buff if effect not in aids]
    ctx.emit(
        "help_used",
        frame,
        target=holder.id,
        sources=[effect.source_id for effect in aids],
    )
    return True


def attack_help(ctx, frame, actor, target):
    return consume_help(
        ctx,
        frame,
        target,
        ATTACK_HELP,
        lambda effect: effect.source_id != actor.id
        and ctx.state.allied(ctx.state.creatures[effect.source_id], actor),
    )


def skill_check(ctx, frame, actor, skill, dc, *, tool=False, quarry=None):
    from .spells.level_01.hex import hex_disadvantage
    from .spells.level_02.terrain import web_obscures
    from .cloud_zones import plague_obscures
    from .warlock_patrons import dark_luck

    from .paladin import ATHLETE, LEGEND, buff_id, frightened
    from .sorcerer_surge import PERCEPTION
    from app.dnd_catalog import SKILLS

    from .barbarian import check_total, modifier, raging, skill_ability

    from .spells.level_01.mark import mark_effect
    from .ranger import subclass as ranger_subclass, wisdom
    from . import fighter, fighter_maneuvers
    from .rogue import reliable, stroke
    from .rogue_paths import knack
    from .weapon_mastery import proficiency_bonus

    original = SKILLS[skill][0]
    ability = skill_ability(ctx, frame, actor, skill, original)
    bonus = (
        actor.skills.get(skill, modifier(actor, original))
        + modifier(actor, ability)
        - modifier(actor, original)
    )
    if original == "cha" and ranger_subclass(actor, "fey-wanderer"):
        bonus += max(1, wisdom(actor))
    if tool and skill not in actor.skill_proficiencies:
        bonus = max(bonus, modifier(actor, ability) + proficiency_bonus(actor))
    from .cleric import TRICKSTER_EFFECT

    advantage = consume_help(
        ctx, frame, actor, SKILL_HELP, lambda effect: effect.skill == skill
    ) or (skill == "stealth" and has(actor, TRICKSTER_EFFECT))
    from .d20 import test
    from .druid_traits import constellation

    roll, omen = test(
        ctx,
        frame,
        actor,
        f"check:{skill}",
        advantage=advantage
        or skill == "athletics"
        and ability == "str"
        and fighter.subclass(actor, "champion")
        or quarry is not None
        and skill in {"perception", "survival"}
        and mark_effect(actor, quarry)
        or ability == "str"
        and raging(actor)
        or skill == "perception"
        and has(actor, PERCEPTION)
        or has(actor, buff_id(ATHLETE))
        and skill in {"athletics", "acrobatics"}
        or has(actor, buff_id(LEGEND))
        and ability == "cha",
        minimum=max(
            10 if ability in {"int", "wis"} and constellation(actor) == "dragon" else 1,
            (
                10
                if tool and actor.classes.get("rogue", 0) >= 7
                else reliable(actor, skill)
            ),
        ),
        disadvantage=has(actor, POISONED)
        or ability == "str"
        and has(actor, "spell.ray-of-enfeeblement.effect")
        or hex_disadvantage(actor, ability)
        or frightened(ctx.state, actor)
        or skill == "perception"
        and quarry is not None
        and (
            web_obscures(ctx.state, quarry.location, quarry.altitude)
            or plague_obscures(ctx.state, quarry.location, quarry.altitude)
        ),
    )
    total = roll + bonus + omen
    total += fighter_maneuvers.check_bonus(ctx, frame, actor, f"check:{skill}", skill)
    from .bard import cutting, improve_failure, jack_bonus

    total += jack_bonus(actor, skill, bonus, modifier(actor, ability))
    total += dark_luck(ctx, frame, actor, f"check:{skill}", total, dc)
    total = check_total(actor, ability, total)
    if total >= dc:
        total -= cutting(ctx, frame, actor, f"check:{skill}", total)
    total = improve_failure(ctx, frame, actor, "check", total, dc)
    total = knack(ctx, frame, actor, skill, total, dc, proficient=tool)
    total = fighter.tactical_mind(ctx, frame, actor, total, dc)
    if total < dc and stroke(ctx, frame, actor, f"check:{skill}"):
        total += 20 - roll
    from .feats import fate

    total = fate(ctx, frame, actor, f"check:{skill}", total)
    ctx.emit(
        "check",
        frame,
        target=actor.id,
        skill=skill,
        total=total,
        dc=dc,
        success=total >= dc,
    )
    return total


# Object interactions


def object_options(ctx, actor, obj):
    from app.battlefield import interaction_distance
    from .geometry import map_wall

    if wall := map_wall(ctx.state, obj):
        if (obj.condition in {"open", "closed"} and not actor.altitude
            and interaction_distance(ctx.state.terrain, actor.location.model_dump(), wall) <= 5):
            return {"close": "closed"} if obj.condition == "open" else {"open": "open"}
        return {}
    if (
        obj.carried_by is not None
        or obj.condition in {"locked", "destroyed"}
        or obj.hp == 0
        or not any(
            at_distance(ctx.state, actor.location, point, actor.altitude) <= 5
            and not separated(ctx.state, actor.location, point, exclude_object=obj.id)
            for point in obj.footprint
        )
    ):
        return {}
    options = {
        key: transition.to_state
        for key, transition in obj.interactions.items()
        if transition.from_state == obj.condition
    }
    if obj.kind in {"door", "container"} and obj.condition in {"open", "closed"}:
        options.setdefault(
            "close" if obj.condition == "open" else "open",
            "closed" if obj.condition == "open" else "open",
        )
    if (
        "closed" in options.values()
        and (obj.blocks_movement or obj.supports_ground)
        and any(
            unit.location in obj.footprint and unit.altitude <= obj.height
            for unit in ctx.state.creatures.values()
            if unit.hp
        )
    ):
        options = {
            key: condition
            for key, condition in options.items()
            if condition != "closed"
        }
    return options


def check_utilize(ctx, actor, frame):
    check_turn(ctx, actor)
    check_flexible_action_budget(actor, frame)
    for obj in ctx.state.objects.values():
        options = object_options(ctx, actor, obj)
        if (frame is None and options) or (
            frame is not None
            and frame.target_id == obj.id
            and frame.interaction in options
        ):
            return
    raise ValueError("Object interaction unavailable")


def utilize(ctx, frame):
    actor = actor_for(ctx, frame)
    obj = ctx.state.objects[frame.target_id]
    new_state = object_options(ctx, actor, obj)[frame.interaction]
    spend_flexible_action(ctx, actor, frame)
    previous = obj.condition
    obj.condition = new_state
    ctx.emit(
        "object_interaction",
        frame,
        target=obj.id,
        interaction=frame.interaction,
        previous=previous,
        condition=new_state,
    )
    ctx.finish()


def check_stabilize(ctx, actor, frame):
    check_turn(ctx, actor)
    from .paladin import allowed_budget

    allowed_budget(ctx, actor, "actions")
    choices = [unit for unit in ctx.state.creatures.values()
               if ctx.state.allied(actor, unit) and unit.hp == 0 and not unit.dead
               and not unit.stable and not unit.banished and nearby(ctx, actor, unit)
               and not separated(ctx.state,actor.location,unit.location)]
    if not actor.actions or not choices or frame and (
        len(frame.targets) != 1 or frame.targets[0] not in {u.id for u in choices}
    ):
        raise ValueError("选择触及范围内的濒死队友，使用一个动作做 DC 10 医药检定")


def stabilize(ctx, frame):
    actor = actor_for(ctx, frame)
    target = ctx.state.creatures[frame.targets[0]]
    ctx.spend(frame, actor, action="actions")
    if skill_check(ctx, frame, actor, "medicine", 10) >= 10:
        target.stable = True
        target.death_failures = target.death_successes = 0
        ctx.emit("stabilized", frame, target=target.id)
    ctx.finish()


# Registry entries

CORE_ACTIONS = (
    Action("core.stabilize", "action:help", check_stabilize, stabilize, CastFrame),
    Action(ATTACK, "action:attack", check_attack, attack, allows_haste=True),
    Action(LIGHT_ATTACK, "action:attack", check_light_attack, light_attack),
    Action("feat.dual-wielder.attack", "feat:dual-wielder", check_dual_wielder, dual_wielder),
    Action("feat.polearm-master.attack", "feat:polearm-master", check_polearm, polearm_strike),
    Action("core.dash", "action:dash", check_dash, dash, MoveFrame, allows_haste=True),
    Action(MOVE, "action:move", check_move, move, MoveFrame),
    Action("core.stand", "action:move", check_stand, stand, MoveFrame),
    Action(
        DISENGAGE,
        "action:disengage",
        check_disengage,
        disengage,
        UtilityFrame,
        allows_haste=True,
    ),
    Action(DODGE, "action:dodge", check_dodge, dodge, UtilityFrame),
    Action(HIDE, "action:hide", check_hide, hide, UtilityFrame, allows_haste=True),
    Action(HELP, "action:help", check_help, help_action, UtilityFrame),
    Action(
        UTILIZE,
        "action:utilize",
        check_utilize,
        utilize,
        UtilityFrame,
        allows_haste=True,
    ),
    Action(SEARCH, "action:search", check_search, search, UtilityFrame),
)

OPPORTUNITY_DECISION = Decision(
    OPPORTUNITY, "action:opportunity-attack", opportunity_attack
)
