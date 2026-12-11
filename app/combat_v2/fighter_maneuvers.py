"""Battle Master maneuvers, using combat v2's shared attack and movement rules."""

from functools import partial

from app.battle_master_catalog import MANEUVERS as CORE_MANEUVERS
from . import fighter
from .actions import actor_for, check_turn, combat_weapons, legal_attack_target, nearby
from .d20 import ask
from .effects import (
    buff,
    clear_matching,
    disabled,
    has,
    movement_budget,
    save,
    speed,
    trigger_zones,
)
from .geometry import sees_creature, separated
from .registry import Action, Buff
from .state import AttackFrame, BattleObject, CastFrame
from .weapon_mastery import damage_type, proficiency_bonus

from .fighter_expansion_maneuvers import BATTLE_SHOUT, NAMES as EXPANSION_MANEUVERS

MANEUVERS = {**CORE_MANEUVERS, **EXPANSION_MANEUVERS}
SUPERIORITY = "fighter.superiority"
KNOW = "fighter.battle_master.know_your_enemy"
RESET = KNOW + ".reset"
RELENTLESS = "fighter.battle_master.relentless"
HIT_WINDOW = "fighter.battle_master.hit_maneuver"
GOAD = "fighter.battle_master.goaded"
FEAR = "fighter.battle_master.frightened"
DISTRACT = "fighter.battle_master.distracted"
EVASIVE = "fighter.battle_master.evasive_ac"
SWAP_AC = "fighter.battle_master.bait_and_switch_ac"
PREPARED = "fighter.battle_master.prepared"
PICK_UP = "core.pick_up_weapon"


def rule(key):
    return f"fighter.battle_master.{key}"


def known(unit, key):
    return fighter.subclass(unit, "battle-master") and key in unit.fighter_maneuvers


def affordable(ctx, unit):
    return unit.resources.get(SUPERIORITY, 0) or (
        fighter.level(unit) >= 15
        and f"{RELENTLESS}:{unit.id}" not in ctx.state.used_this_turn
    )


def pay(ctx, frame, unit, key):
    rank = fighter.level(unit)
    if rank >= 15 and f"{RELENTLESS}:{unit.id}" not in ctx.state.used_this_turn:
        if not unit.resources.get(SUPERIORITY) or (
            ctx.journal and ask(ctx, frame, unit, RELENTLESS, unit, key)
        ):
            ctx.state.used_this_turn.append(f"{RELENTLESS}:{unit.id}")
            return 8
    ctx.spend(frame, unit, resource=SUPERIORITY)
    return 12 if rank >= 18 else 10 if rank >= 10 else 8


def maneuver_dc(unit):
    return (
        8
        + proficiency_bonus(unit)
        + fighter.modifier(unit, unit.fighter_maneuver_ability)
    )


def check_bonus(ctx, frame, unit, purpose, skill=None):
    choices = (
        ("ambush",)
        if purpose == "initiative" or skill == "stealth"
        else (
            ("commanding_presence",)
            if skill in {"intimidation", "performance", "persuasion"}
            else (
                ("tactical_assessment",)
                if skill in {"investigation", "history", "insight"}
                else ()
            )
        )
    )
    for key in choices:
        if (
            known(unit, key)
            and not disabled(unit)
            and affordable(ctx, unit)
            and ctx.journal
            and ask(ctx, frame, unit, rule(key), unit, purpose)
        ):
            return ctx.roll(frame, pay(ctx, frame, unit, key), rule(key))
    return 0


def precision(ctx, frame, actor, target):
    key = "precision_attack"
    if (
        not frame.hit
        and not frame.fighter_maneuver
        and known(actor, key)
        and affordable(ctx, actor)
        and ctx.journal
        and ask(ctx, frame, actor, rule(key), target, "missed-attack")
    ):
        frame.fighter_maneuver = key
        frame.total += ctx.roll(frame, pay(ctx, frame, actor, key), rule(key))
        ctx.adjudicate(frame)
        ctx.emit(
            "attack_rejudged",
            frame,
            rule_id=rule(key),
            hit=frame.hit,
            total=frame.total,
        )


def attack_modes(ctx, frame, actor, target, weapon):
    advantage, disadvantage = False, any(
        effect.definition_id == GOAD and effect.source_id != target.id
        for effect in actor.buff
    )
    if effect := next(
        (
            e
            for e in target.buff
            if e.definition_id == DISTRACT and e.source_id != actor.id
        ),
        None,
    ):
        target.buff.remove(effect)
        advantage = True
    if not frame.fighter_maneuver:
        for row in list(actor.buff):
            if row.definition_id != PREPARED:
                continue
            key = row.skill
            if key == "feinting_attack" and row.option == target.id:
                advantage = True
            elif (
                key == "lunging_attack"
                and not frame.spell_weapon
                and weapon.mode == "melee"
                and actor.fighter_moved_straight
                and not frame.free_strike
                and not frame.reaction
                and not frame.extra_attack
                and ctx.state.current is actor
            ):
                pass
            else:
                continue
            frame.fighter_maneuver, frame.fighter_maneuver_die = key, row.dc
            actor.buff.remove(row)
            break
    actor.fighter_moved_straight = False
    return advantage, disadvantage


def hit_maneuver(ctx, frame, actor, target, weapon):
    if (
        not frame.fighter_maneuver
        and fighter.subclass(actor, "battle-master")
        and affordable(ctx, actor)
        and ctx.journal
    ):
        choices = [
            key
            for key, (_, _, timing) in MANEUVERS.items()
            if timing == "hit"
            and known(actor, key)
            and (
                key not in {"pushing_attack", "trip_attack", "sweeping_attack"}
                or not frame.spell_weapon
            )
            and (key != "sweeping_attack" or weapon.mode == "melee")
            and (key != "disarming_attack" or equipped(target))
        ]
        if choices and (
            key := ask(ctx, frame, actor, HIT_WINDOW, target, "hit", target_ids=choices)
        ):
            frame.fighter_maneuver = key
            frame.fighter_maneuver_die = pay(ctx, frame, actor, key)
    if frame.fighter_maneuver_die and frame.fighter_maneuver != "sweeping_attack":
        frame.extra_damage.append(frame.fighter_maneuver_die)


def equipped(unit):
    return [key for key, w in combat_weapons(unit).items() if w.kind == "weapon"]


def after_hit(ctx, frame, actor, target, weapon):
    key = frame.fighter_maneuver
    if not key or not target.hp and key != "sweeping_attack":
        return
    if key in {
        "goading_attack",
        "menacing_attack",
        "trip_attack",
        "pushing_attack",
        "disarming_attack",
    }:
        from .paladin import immune

        if key in {"trip_attack", "pushing_attack"} and target.size > 3:
            return
        mental = key in {"menacing_attack", "goading_attack"}
        if key == "menacing_attack" and immune(ctx.state, target, "frightened"):
            return
        dc = maneuver_dc(actor)
        if save(
            ctx,
            frame,
            target,
            "wis" if mental else "str",
            dc,
            condition="frightened" if key == "menacing_attack" else None,
        ):
            return
        if key == "goading_attack":
            buff(ctx, frame, target, GOAD, until_next_source_end=True)
        elif key == "menacing_attack":
            buff(ctx, frame, target, FEAR, until_next_source_end=True)
        elif key == "trip_attack":
            target.prone = True
            ctx.emit("prone", frame, target=target.id)
        elif key == "pushing_attack":
            from .weapon_mastery import push

            push(
                ctx,
                frame.model_copy(update={"push_distance": 15}),
                actor,
                target,
                weapon,
                0,
            )
        else:
            choices = [
                item
                for item in equipped(target)
                if disabled(target) or item not in target.fighter_bonds
            ]
            if choices and (
                item := ask(
                    ctx, frame, actor, rule(key), target, "weapon", target_ids=choices
                )
            ):
                drop_weapon(ctx, frame, target, item)
    elif key == "distracting_strike":
        buff(ctx, frame, target, DISTRACT)
    elif key == "mortal_strike":
        from .fighter_expansion_maneuvers import mortal_strike

        mortal_strike(ctx, frame, target)
    elif key == "maneuvering_attack":
        allies = [
            u.id
            for u in ctx.state.creatures.values()
            if u is not actor
            and ctx.state.allied(u, actor)
            and u.reactions
            and not disabled(u)
            and (
                sees_creature(ctx.state, u, actor)
                or not separated(ctx.state, u.location, actor.location)
            )
        ]
        if allies and (
            choice := ask(
                ctx, frame, actor, rule(key), target, "ally", target_ids=allies
            )
        ):
            ally = ctx.state.creatures[choice]
            if ask(ctx, frame, ally, rule(key), target, "reaction-move"):
                ctx.spend(frame, ally, action="reactions")
                fighter.free_move(
                    ctx,
                    frame,
                    ally,
                    speed(ally) // 2,
                    rule(key),
                    provoke_except=target.id,
                )
    elif key == "sweeping_attack":
        candidates = [
            u.id
            for u in ctx.state.creatures.values()
            if u is not target
            and nearby(ctx, target, u)
            and legal_attack_target(ctx.state, actor, u, weapon)
        ]
        if candidates and (
            choice := ask(
                ctx,
                frame,
                actor,
                rule(key),
                target,
                "secondary-target",
                target_ids=candidates,
            )
        ):
            other = ctx.state.creatures[choice]
            if frame.critical or frame.total >= ctx.armor_class(other):
                ctx.damage(
                    frame,
                    other,
                    ctx.roll(frame, frame.fighter_maneuver_die, rule(key)),
                    damage_type=damage_type(weapon),
                )


def melee_choices(ctx, actor, target):
    from .equipment import attack_variants

    return [
        w.id
        for w in combat_weapons(actor).values()
        if w.mode == "melee" and any(use == "melee" for use, _, _ in attack_variants(actor, w))
        and legal_attack_target(ctx.state, actor, target, w)
    ]


def queue(ctx, parent, actor, target, weapon, *, maneuver=None, sides=None):
    ctx.state.reaction_attacks.append(
        AttackFrame(
            id=f"{parent.id}:{maneuver or 'command'}:{actor.id}",
            actor_id=actor.id,
            target_id=target.id,
            weapon_id=weapon,
            free_strike=True,
            fighter_maneuver=maneuver,
            fighter_maneuver_die=sides,
        )
    )


def riposte(ctx, frame, attacker, defender, weapon):
    key = "riposte"
    if (
        frame.hit
        or frame.fighter_maneuver == key
        or weapon.mode != "melee"
        or not known(defender, key)
        or disabled(defender)
        or not defender.reactions
        or not affordable(ctx, defender)
        or not ctx.journal
    ):
        return
    choices = melee_choices(ctx, defender, attacker)
    if choices and (
        choice := ask(
            ctx, frame, defender, rule(key), attacker, "melee-miss", target_ids=choices
        )
    ):
        ctx.spend(frame, defender, action="reactions")
        queue(
            ctx,
            frame,
            defender,
            attacker,
            choice,
            maneuver=key,
            sides=pay(ctx, frame, defender, key),
        )


def parry(ctx, frame, unit, source, amount):
    key = "parry"
    if (
        not amount
        or not isinstance(frame, AttackFrame)
        or frame.target_id != unit.id
        or not source
        or not frame.hit
        or not known(unit, key)
        or not unit.reactions
        or disabled(unit)
        or not affordable(ctx, unit)
        or not ctx.journal
    ):
        return amount
    weapon = frame.spell_weapon or combat_weapons(source).get(frame.weapon_id)
    if (
        weapon
        and weapon.mode == "melee"
        and (
            ability := ask(
                ctx,
                frame,
                unit,
                rule(key),
                source,
                "melee-damage",
                target_ids=("str", "dex"),
            )
        )
    ):
        ctx.spend(frame, unit, action="reactions")
        amount -= max(
            0,
            ctx.roll(frame, pay(ctx, frame, unit, key), rule(key))
            + fighter.modifier(unit, ability),
        )
    return max(0, amount)


def selected_target(ctx, unit, frame, key):
    if not frame:
        return
    if len(frame.targets) != 1:
        raise ValueError("请选择一个目标")
    target = ctx.state.creatures.get(frame.targets[0])
    if not target or disabled(target) or target is unit:
        raise ValueError("战技目标不可用")
    if key in {"bait_and_switch", "feinting_attack"} and not nearby(ctx, unit, target):
        raise ValueError("战技目标必须在 5 尺内")
    if key in {"rally", "commanders_strike"} and not ctx.state.allied(target, unit):
        raise ValueError("请选择一名队友")
    if key == "rally" and (
        not nearby(ctx, unit, target, 30)
        or separated(ctx.state, unit.location, target.location)
    ):
        raise ValueError("重整旗鼓需要 30 尺内可交流的队友")
    if key == "bait_and_switch":
        if frame.option not in {None, "self", "ally"}:
            raise ValueError("请选择由自己或队友获得 AC 加值")
        from .geometry import cell_at

        if (
            unit.altitude != target.altitude
            or separated(ctx.state, unit.location, target.location, movement=True)
            or cell_at(ctx.state, unit.location).height
            != cell_at(ctx.state, target.location).height
        ):
            raise ValueError("两格之间不能换位")
    if key == "commanders_strike":
        enemy = ctx.state.creatures.get(frame.secondary_target_id)
        if (
            not enemy
            or not target.reactions
            or not command_weapons(ctx, target, enemy)
            or (
                not sees_creature(ctx.state, target, unit)
                and separated(ctx.state, target.location, unit.location)
            )
        ):
            raise ValueError("请选择队友可用反应攻击的目标")
    return target


TARGETED = {"bait_and_switch", "feinting_attack", "rally", "commanders_strike"}


def command_weapons(ctx, ally, enemy):
    from .equipment import ammunition, weapon_use

    options = []
    for weapon in combat_weapons(ally).values():
        try:
            used = weapon_use(ally, weapon)
            ammunition(ally, used)
        except ValueError:
            continue
        if legal_attack_target(ctx.state, ally, enemy, used):
            options.append(weapon.id)
    return options


def check_active(ctx, unit, frame, *, key):
    check_turn(ctx, unit)
    if not known(unit, key) or not affordable(ctx, unit):
        raise ValueError("此战技不可用")
    if key == "commanders_strike":
        if not (unit.actions or unit.fighter_attacks):
            raise ValueError("指挥官奇袭需要替换一次攻击")
    elif key == "bait_and_switch":
        if unit.movement < 5 or speed(unit) == 0:
            raise ValueError("换位诈术需要 5 尺移动力")
    elif not unit.bonus_actions:
        raise ValueError("需要附赠动作")
    if key in TARGETED:
        selected_target(ctx, unit, frame, key)


def apply_active(ctx, frame, *, key):
    unit = actor_for(ctx, frame)
    target = selected_target(ctx, unit, frame, key) if key in TARGETED else None
    if key == "bait_and_switch" and not ask(
        ctx, frame, target, rule(key), unit, "swap-consent"
    ):
        ctx.finish()
        return
    if key == "commanders_strike":
        enemy = ctx.state.creatures[frame.secondary_target_id]
        weapon = ask(
            ctx,
            frame,
            target,
            rule(key),
            enemy,
            "reaction-attack",
            target_ids=command_weapons(ctx, target, enemy),
        )
        if not weapon:
            ctx.finish()
            return
        fighter.use_attack(ctx, frame, unit)
        ctx.spend(frame, target, action="reactions")
        queue(
            ctx,
            frame,
            target,
            enemy,
            weapon,
            maneuver=key,
            sides=pay(ctx, frame, unit, key),
        )
        ctx.finish()
        return
    if key != "bait_and_switch":
        ctx.spend(frame, unit, action="bonus_actions")
    sides = pay(ctx, frame, unit, key)
    if key == "rally":
        ctx.grant_temp_hp(
            frame, target, ctx.roll(frame, sides, rule(key)) + fighter.level(unit) // 2
        )
    elif key == "bait_and_switch":
        unit.movement_spent += 5
        unit.movement -= 5
        origin, destination = unit.location, target.location
        unit.location, target.location = destination, origin
        ctx.emit("maneuver_swap", frame, owner=unit.id, target=target.id)
        trigger_zones(ctx, frame, unit, previous=(origin, unit.altitude))
        trigger_zones(ctx, frame, target, previous=(destination, target.altitude))
        buff(
            ctx,
            frame,
            target if frame.option == "ally" else unit,
            SWAP_AC,
            dc=ctx.roll(frame, sides, rule(key)),
        )
    elif key == "evasive_footwork":
        ctx.state.used_this_turn.append(f"disengage:{unit.id}")
        buff(ctx, frame, unit, EVASIVE, dc=ctx.roll(frame, sides, rule(key)))
    else:
        if key == "lunging_attack":
            unit.dashes += 1
            unit.movement = movement_budget(unit)
        unit.buff[:] = [
            e for e in unit.buff if not (e.definition_id == PREPARED and e.skill == key)
        ]
        buff(ctx, frame, unit, PREPARED, dc=sides, option=target.id if target else None)
        unit.buff[-1].skill = key
    ctx.finish()


def check_know(ctx, unit, frame, *, reset=False):
    check_turn(ctx, unit)
    if not fighter.subclass(unit, "battle-master", 7):
        raise ValueError("料敌机先尚未解锁")
    if reset:
        if unit.resources.get(KNOW) or not unit.resources.get(SUPERIORITY):
            raise ValueError("当前不能重置料敌机先")
    elif not unit.resources.get(KNOW) or not unit.bonus_actions:
        raise ValueError("料敌机先当前不可用")
    elif frame:
        from .casting import targets

        if targets(ctx, frame, 30)[0] is unit:
            raise ValueError("请选择另一名生物")


def know_enemy(ctx, frame):
    unit = actor_for(ctx, frame)
    ctx.spend(frame, unit, action="bonus_actions", resource=KNOW)
    target = ctx.state.creatures[frame.targets[0]]
    ctx.emit(
        "know_your_enemy",
        frame,
        owner=unit.id,
        target=target.id,
        resistances=target.damage_resistances.copy(),
        immunities=target.damage_immunities.copy(),
        vulnerabilities=target.damage_vulnerabilities.copy(),
    )
    ctx.finish()


def reset_know(ctx, frame):
    unit = actor_for(ctx, frame)
    ctx.spend(frame, unit, resource=SUPERIORITY)
    unit.resources[KNOW] = 1
    ctx.finish()


def ac_bonus(unit, key):
    return max((e.dc or 0 for e in unit.buff if e.definition_id == key), default=0)


def start_turn(ctx, frame, unit):
    if not fighter.subclass(unit, "battle-master"):
        return
    for other in ctx.state.creatures.values():
        clear_matching(
            ctx,
            frame,
            other,
            lambda e: e.source_id == unit.id
            and e.definition_id in {SWAP_AC, EVASIVE, DISTRACT, BATTLE_SHOUT},
        )


def end_turn(ctx, frame, unit):
    clear_matching(ctx, frame, unit, lambda e: e.definition_id == PREPARED)


def drop_weapon(ctx, frame, unit, weapon, *, location=None):
    from .equipment import release_weapon
    from .weapon_mastery import weapon_data

    obj = BattleObject(
        id=f"{unit.id}:dropped:{weapon}",
        name=weapon_data(unit.weapons[weapon]).get("name", weapon),
        location=location or unit.location,
        size=0,
        height=0,
        weapon_owner=unit.id,
        weapon_key=weapon,
    )
    ctx.state.objects[obj.id] = obj
    unit.fighter_unavailable_weapons.append(weapon)
    release_weapon(unit, weapon)
    ctx.emit("weapon_dropped", frame, target=unit.id, weapon=weapon, object_id=obj.id)


def pickup_options(ctx, actor):
    from .equipment import can_take_weapon
    from .geometry import at_distance

    return {
        obj.id: obj
        for obj in ctx.state.objects.values()
        if obj.weapon_owner == actor.id
        and obj.weapon_key in actor.weapons
        and obj.weapon_key in actor.fighter_unavailable_weapons
        and can_take_weapon(actor, actor.weapons[obj.weapon_key])
        and not obj.carried_by
        and obj.condition != "destroyed"
        and at_distance(ctx.state, actor.location, obj.location, actor.altitude) <= 5
        and not separated(ctx.state, actor.location, obj.location)
    }


def check_pickup(ctx, actor, frame):
    from .equipment import check_interaction

    check_turn(ctx, actor)
    options = pickup_options(ctx, actor)
    if (
        not options
        or frame
        and (len(frame.targets) != 1 or frame.targets[0] not in options)
    ):
        raise ValueError("没有可拾回的掉落武器")
    check_interaction(ctx, actor)


def pickup(ctx, frame):
    from .equipment import spend_interaction

    actor = actor_for(ctx, frame)
    obj = pickup_options(ctx, actor)[frame.targets[0]]
    spend_interaction(ctx, frame, actor)
    fighter.restore_weapon(ctx, frame, actor, obj.weapon_key)
    ctx.emit("weapon_recovered", frame, owner=actor.id, weapon=obj.weapon_key)
    ctx.finish()


MANEUVER_ACTIONS = (
    Action(PICK_UP, "action:utilize", check_pickup, pickup, CastFrame),
    *(
        Action(
            rule(key),
            "feature:wiki-option-" + key.replace("_", "-"),
            partial(check_active, key=key),
            partial(apply_active, key=key),
            CastFrame,
        )
        for key, (_, _, timing) in CORE_MANEUVERS.items()
        if timing == "active"
    ),
    Action(
        KNOW,
        "feature:battle-master-7-know-your-enemy",
        check_know,
        know_enemy,
        CastFrame,
    ),
    Action(
        RESET,
        "feature:battle-master-7-know-your-enemy",
        partial(check_know, reset=True),
        reset_know,
        CastFrame,
    ),
)
MANEUVER_BUFFS = (
    *(
        Buff(key, "feature:battle-master-3-combat-superiority")
        for key in (GOAD, FEAR, DISTRACT, PREPARED)
    ),
    Buff(
        EVASIVE, "feature:wiki-option-evasive-footwork", partial(ac_bonus, key=EVASIVE)
    ),
    Buff(
        SWAP_AC, "feature:wiki-option-bait-and-switch", partial(ac_bonus, key=SWAP_AC)
    ),
)
