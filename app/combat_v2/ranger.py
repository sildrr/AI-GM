"""The Ranger and the three subclasses that modify the Ranger's own actions."""

from .actions import actor_for, check_turn, combat_weapons, legal_attack_target, nearby
from .d20 import ask
from .effects import buff, disabled, has, save
from .geometry import (
    at_distance,
    brightness,
    magical_darkness,
    open_cell,
    revealed_invisible,
    sees_creature,
    visible,
)
from .registry import Action, Buff
from .state import AttackFrame, CastFrame, DamageDie

FAVORED = "ranger.favored_enemy"
TIRELESS = "ranger.tireless"
VEIL = "ranger.natures_veil"
VEILED = VEIL + ".effect"
DREAD = "ranger.gloom_stalker.dreadful_strike"
LEAP = "ranger.gloom_stalker.ambushers_leap"
FLURRY = "ranger.gloom_stalker.stalkers_flurry"
SHADOW = "ranger.gloom_stalker.shadowy_dodge"
DREADFUL = "ranger.fey_wanderer.dreadful_strikes"
TWIST = "ranger.fey_wanderer.beguiling_twist"
TWIST_FEAR = TWIST + ".frightened"
MASS_FEAR = FLURRY + ".frightened"
FEY_FREE = "ranger.fey_wanderer.fey_reinforcements"
STEP_FREE = "ranger.fey_wanderer.misty_wanderer"
COLOSSUS = "ranger.hunter.colossus_slayer"
HORDE = "ranger.hunter.horde_breaker"
KNOWLEDGE = "ranger.hunter.hunters_lore"
SPLASH = "ranger.hunter.superior_hunters_prey"
DEFENSE = "ranger.hunter.superior_hunters_defense"
RESIST = DEFENSE + ".resistance"

RANGER_CLASS_SPELLS = frozenset(
    {
        "conjure-barrage",
        "conjure-volley",
        "hail-of-thorns",
        "lightning-arrow",
        "summon-fey",
        "swift-quiver",
    }
)
DRUID_CANTRIPS = frozenset(
    {
        "druidcraft",
        "elementalism",
        "guidance",
        "mending",
        "message",
        "poison-spray",
        "produce-flame",
        "resistance",
        "shillelagh",
        "spare-the-dying",
        "starry-wisp",
        "thorn-whip",
        "thunderclap",
    }
)

SPELLS = {
    "fey-wanderer": {
        3: "charm-person",
        5: "misty-step",
        9: "summon-fey",
        13: "dimension-door",
        17: "seeming",
    },
    "gloom-stalker": {
        3: "disguise-self",
        5: "rope-trick",
        9: "fear",
        13: "greater-invisibility",
        17: "seeming",
    },
}


def level(unit):
    return unit.classes.get("ranger", 0)


def subclass(unit, branch, minimum=3):
    return unit.ranger_subclass == branch and level(unit) >= minimum


def wisdom(unit):
    return (unit.ability_scores.get("wis", 10) - 10) // 2


def pools(branch, rank, modifier):
    yield FAVORED, "宿敌·猎人印记", 2 + sum(
        rank >= threshold for threshold in (5, 9, 13, 17)
    ), 0
    count = max(1, modifier)
    if rank >= 10:
        yield TIRELESS, "不知疲倦", count, 0
    if rank >= 14:
        yield VEIL, "自然面纱", count, 0
    if branch == "gloom-stalker" and rank >= 3:
        yield DREAD, "恐惧打击", count, 0
    if branch == "fey-wanderer" and rank >= 11:
        yield FEY_FREE, "精宸所与·妖精召唤术", 1, 0
    if branch == "fey-wanderer" and rank >= 15:
        yield STEP_FREE, "雾行漫游·迷踪步", count, 0


def payments(unit, spell):
    from .spells.level_01.mark import MARK

    pool = {
        MARK: FAVORED,
        "spell.summon-fey": FEY_FREE,
        "spell.misty-step": STEP_FREE,
    }.get(spell)
    eligible = (
        spell == MARK
        and level(unit) > 0
        or spell == "spell.summon-fey"
        and subclass(unit, "fey-wanderer", 11)
        or spell == "spell.misty-step"
        and subclass(unit, "fey-wanderer", 15)
    )
    return {pool} if eligible and unit.resources.get(pool) else set()


def misty_passenger(ctx, frame, unit, *, validate=True):
    if not frame.secondary_target_id and not frame.companion_point:
        return None
    passenger = ctx.state.creatures.get(frame.secondary_target_id)
    if not validate:
        return passenger
    if (
        not subclass(unit, "fey-wanderer", 15)
        or not passenger
        or passenger is unit
        or not ctx.state.allied(passenger, unit)
        or disabled(passenger)
        or not nearby(ctx, unit, passenger)
        or not sees_creature(ctx.state, unit, passenger)
        or not frame.point
        or not frame.companion_point
        or frame.companion_point == frame.point
        or not open_cell(ctx.state, frame.companion_point)
        or at_distance(ctx.state, frame.point, frame.companion_point) > 5
    ):
        raise ValueError("请选择 5 尺内可见的友方和目的地旁的空格")
    return passenger


def check_power(unit, ctx, rank, key, budget):
    check_turn(ctx, unit)
    if level(unit) < rank or not unit.resources.get(key) or not getattr(unit, budget):
        raise ValueError("游侠能力当前不可用")


def check_tireless(ctx, unit, frame):
    check_power(unit, ctx, 10, TIRELESS, "actions")


def tireless(ctx, frame):
    unit = actor_for(ctx, frame)
    ctx.spend(frame, unit, action="actions", resource=TIRELESS)
    ctx.grant_temp_hp(frame, unit, max(1, ctx.roll(frame, 8, TIRELESS) + wisdom(unit)))
    ctx.finish()


def check_veil(ctx, unit, frame):
    check_power(unit, ctx, 14, VEIL, "bonus_actions")


def veil(ctx, frame):
    unit = actor_for(ctx, frame)
    ctx.spend(frame, unit, action="bonus_actions", resource=VEIL)
    buff(ctx, frame, unit, VEILED, until_next_source_end=True)
    ctx.finish()


def speed_bonus(unit):
    return (10 if level(unit) >= 6 and not unit.heavy_armor else 0) + (
        10 if has(unit, LEAP) else 0
    )


def roving(unit):
    return level(unit) >= 6 and not unit.heavy_armor


def ambushers_leap(ctx, frame, unit):
    if (
        ctx.state.round == 1
        and subclass(unit, "gloom-stalker")
        and not unit.ranger_leapt
    ):
        unit.ranger_leapt = True
        buff(ctx, frame, unit, LEAP, seconds=6)


def umbral_hidden(state, observer, target):
    if (
        not subclass(target, "gloom-stalker")
        or brightness(state, target.location, target.altitude) != "dark"
    ):
        return False
    if magical_darkness(state, target.location, target.altitude):
        return False
    from .warlock import DEVIL, invoked

    feet = at_distance(
        state, observer.location, target.location, observer.altitude, target.altitude
    )
    if feet <= 120 and (observer.magic_darkvision or invoked(observer, DEVIL)):
        return False
    return not revealed_invisible(state, observer, target)


def seen_mark_advantage(actor, target):
    from .spells.level_01.mark import mark_effect

    return level(actor) >= 17 and mark_effect(actor, target) is not None


def used(ctx, key, owner):
    return f"{key}:{owner.id}" in ctx.state.used_this_turn


def use_once(ctx, key, owner):
    ctx.state.used_this_turn.append(f"{key}:{owner.id}")


def was_attacked(ctx, owner, target):
    return used(ctx, "ranger.attacked:" + target.id, owner)


def record_attack(ctx, frame, owner, target):
    if subclass(owner, "hunter") and owner.ranger_prey == "horde-breaker":
        use_once(ctx, "ranger.attacked:" + target.id, owner)
    if (
        not subclass(target, "gloom-stalker", 15)
        or not target.reactions
        or disabled(target)
    ):
        return False
    if ctx.journal and ask(ctx, frame, target, SHADOW, owner, "defend"):
        ctx.spend(frame, target, action="reactions")
        frame.ranger_shadow_dodge = True
        return True
    return False


def defense_disadvantage(ctx, frame, actor, target):
    return subclass(target, "hunter", 7) and (
        target.ranger_defense == "escape-the-horde"
        and frame.opportunity
        or target.ranger_defense == "multiattack-defense"
        and used(ctx, "ranger.hit:" + actor.id, target)
    )


def hunter_resist(ctx, frame, target, parts):
    if (
        not subclass(target, "hunter", 15)
        or disabled(target)
        or not target.reactions
        or not ctx.journal
    ):
        return
    from .druid_traits import resistance

    choices = [
        key
        for key, value in parts.items()
        if value > 0
        and key != "untyped"
        and not resistance(ctx.state, target, key)
        and key not in target.damage_immunities
    ]
    if choices and (
        choice := ask(ctx, frame, target, DEFENSE, target, "damage", target_ids=choices)
    ):
        ctx.spend(frame, target, action="reactions")
        buff(
            ctx,
            frame.model_copy(update={"actor_id": target.id}),
            target,
            RESIST,
            option=choice,
        )


def mark_die(owner):
    return 10 if level(owner) >= 20 else 6


def damage_dice(ctx, frame, actor, target, weapon):
    from .spells.level_01.mark import mark_effect

    owner = actor
    if actor.ranger_beast:
        owner = ctx.state.creatures[actor.summoner]
    if mark_effect(owner, target) and (
        owner is actor
        or level(owner) >= 11
        and not used(ctx, "ranger.beast_mark", actor)
    ):
        if owner is not actor:
            use_once(ctx, "ranger.beast_mark", actor)
        frame.typed_damage.append(DamageDie(damage_type="force", sides=mark_die(owner)))
    if frame.spell_weapon or weapon.kind == "unarmed":
        return
    if subclass(actor, "fey-wanderer"):
        key = f"{DREADFUL}:{target.id}"
        if not used(ctx, key, actor):
            use_once(ctx, key, actor)
            frame.typed_damage.append(
                DamageDie(damage_type="psychic", sides=6 if level(actor) >= 11 else 4)
            )
    if (
        subclass(actor, "hunter")
        and actor.ranger_prey == "colossus-slayer"
        and target.hp < target.max_hp
        and not used(ctx, COLOSSUS, actor)
    ):
        use_once(ctx, COLOSSUS, actor)
        frame.extra_damage.append(8)
    if (
        subclass(actor, "gloom-stalker")
        and actor.resources.get(DREAD)
        and not used(ctx, DREAD, actor)
        and ctx.journal
    ):
        if ask(ctx, frame, actor, DREAD, target, "hit"):
            ctx.spend(frame, actor, resource=DREAD)
            use_once(ctx, DREAD, actor)
            frame.ranger_dreadful_strike = True
            sides = 8 if level(actor) >= 11 else 6
            frame.typed_damage.extend(
                DamageDie(damage_type="psychic", sides=sides) for _ in range(2)
            )


def followup_targets(ctx, actor, target, weapon, *, fresh=False):
    return [
        unit.id
        for unit in ctx.state.creatures.values()
        if unit.id not in {actor.id, target.id}
        and nearby(ctx, target, unit)
        and legal_attack_target(ctx.state, actor, unit, weapon)
        and (not fresh or not was_attacked(ctx, actor, unit))
    ]


def queue_attack(ctx, parent, actor, target_id, weapon_id, *, element=None, generated_ammunition=False):
    ctx.state.reaction_attacks.append(
        AttackFrame(
            id=f"{parent.id}:strike:{len(ctx.state.reaction_attacks)}",
            actor_id=actor.id,
            target_id=target_id,
            weapon_id=weapon_id,
            weapon_use=getattr(parent, "weapon_use", None),
            two_handed=getattr(parent, "two_handed", None),
            generated_ammunition=generated_ammunition,
            free_strike=True,
            damage_choice=element,
        )
    )


def on_hit(ctx, frame, actor, target, dealt):
    from .spells.level_01.mark import mark_effect

    if subclass(target, "hunter", 7):
        use_once(ctx, "ranger.hit:" + actor.id, target)
    if (
        dealt
        and subclass(actor, "hunter", 11)
        and mark_effect(actor, target)
        and not used(ctx, SPLASH, actor)
        and ctx.journal
    ):
        choices = [
            unit.id
            for unit in ctx.state.creatures.values()
            if unit.id not in {actor.id, target.id}
            and unit.hp
            and nearby(ctx, target, unit, 30)
            and sees_creature(ctx.state, actor, unit)
        ]
        if choices and (
            choice := ask(
                ctx, frame, actor, SPLASH, target, "splash", target_ids=choices
            )
        ):
            use_once(ctx, SPLASH, actor)
            ctx.damage(
                frame,
                ctx.state.creatures[choice],
                ctx.roll(frame, mark_die(actor), SPLASH),
                damage_type="force",
            )


def apply_mass_fear(ctx, frame, owner, target):
    from .paladin import immune

    if not target.hp or immune(ctx.state, target, "frightened"):
        return
    if not save(ctx, frame, target, "wis", owner.spell_dc, condition="frightened"):
        buff(ctx, frame, target, MASS_FEAR)


def after_attack(ctx, frame, actor, target, weapon):
    if not ctx.journal:
        return
    if frame.ranger_shadow_dodge and target.hp:
        from .spells.level_02.step import misty_points, teleport

        choices = {f"{p.x},{p.y}": p for p in misty_points(ctx, target)}
        if choices and (
            choice := ask(
                ctx, frame, target, SHADOW, actor, "teleport", target_ids=choices
            )
        ):
            teleport(
                ctx,
                frame.model_copy(update={"actor_id": target.id}),
                target,
                choices[choice],
            )
    if frame.spell_weapon or weapon.kind == "unarmed":
        return
    if frame.ranger_dreadful_strike and subclass(actor, "gloom-stalker", 11):
        choices = followup_targets(ctx, actor, target, weapon)
        options = ["fear", *choices]
        choice = ask(ctx, frame, actor, FLURRY, target, "flurry", target_ids=options)
        if choice == "fear":
            for unit in list(ctx.state.creatures.values()):
                if nearby(ctx, target, unit, 10) or unit is target:
                    apply_mass_fear(ctx, frame, actor, unit)
        elif choice:
            queue_attack(ctx, frame, actor, choice, frame.weapon_id)
    if (
        subclass(actor, "hunter")
        and actor.ranger_prey == "horde-breaker"
        and ctx.state.current is actor
        and not used(ctx, HORDE, actor)
    ):
        choices = followup_targets(ctx, actor, target, weapon, fresh=True)
        if choices and (
            choice := ask(
                ctx, frame, actor, HORDE, target, "second-target", target_ids=choices
            )
        ):
            use_once(ctx, HORDE, actor)
            queue_attack(ctx, frame, actor, choice, frame.weapon_id)


def twist_save(ctx, frame, unit, condition):
    from .paladin import immune
    from .bard_colleges import CHARMED

    if (
        not ctx.journal
        or condition not in {"charmed", "frightened"}
        or frame.id.endswith(":twist")
    ):
        return
    for owner in ctx.state.creatures.values():
        if (
            not subclass(owner, "fey-wanderer", 7)
            or disabled(owner)
            or not owner.reactions
        ):
            continue
        if owner is not unit and (
            not nearby(ctx, owner, unit, 120)
            or not sees_creature(ctx.state, owner, unit)
        ):
            continue
        choices = [
            other.id
            for other in ctx.state.creatures.values()
            if other is not unit
            and other.hp
            and nearby(ctx, owner, other, 120)
            and sees_creature(ctx.state, owner, other)
        ]
        if not choices:
            continue
        target_id = ask(ctx, frame, owner, TWIST, unit, "target", target_ids=choices)
        if not target_id:
            continue
        target = ctx.state.creatures[target_id]
        choice = ask(
            ctx,
            frame,
            owner,
            TWIST,
            target,
            "condition",
            target_ids=("charmed", "frightened"),
        )
        if not choice:
            continue
        ctx.spend(frame, owner, action="reactions")
        redirected = CastFrame(id=f"{frame.id}:{owner.id}:twist", actor_id=owner.id)
        if not immune(ctx.state, target, choice) and not save(
            ctx, redirected, target, "wis", owner.spell_dc, condition=choice
        ):
            buff(
                ctx,
                redirected,
                target,
                CHARMED if choice == "charmed" else TWIST_FEAR,
                seconds=60,
                dc=owner.spell_dc,
                option=TWIST,
            )


def start_turn(ctx, frame, unit):
    from .effects import clear_matching

    if subclass(unit, "gloom-stalker", 11):
        for other in ctx.state.creatures.values():
            clear_matching(
                ctx,
                frame,
                other,
                lambda effect: effect.definition_id == MASS_FEAR
                and effect.source_id == unit.id,
            )
    ambushers_leap(ctx, frame, unit)


RANGER_ACTIONS = (
    Action(TIRELESS, "feature:ranger-10-tireless", check_tireless, tireless, CastFrame),
    Action(VEIL, "feature:ranger-14-natures-veil", check_veil, veil, CastFrame),
)
RANGER_BUFFS = (
    Buff(VEILED, "feature:ranger-14-natures-veil"),
    Buff(LEAP, "feature:gloom-stalker-3-dread-ambusher"),
    Buff(MASS_FEAR, "feature:gloom-stalker-11-stalkers-flurry"),
    Buff(TWIST_FEAR, "feature:fey-wanderer-7-beguiling-twist"),
    Buff(RESIST, "feature:hunter-15-superior-hunters-defense"),
)
