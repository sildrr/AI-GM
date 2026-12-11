"""Combat mechanics granted by 2024 feats."""

from .d20 import ask
from .registry import Action, Buff
from .state import ActionFrame, AttackFrame, CastFrame, MoveFrame, UtilityFrame
from .weapon_mastery import proficiency_bonus

LUCKY = "feat.lucky"
GUARDED_MIND = "feat.mage-slayer.guarded-mind"
PROWESS = "feat.boon-of-combat-prowess"
PARRY = "feat.defensive-duelist.parry"
SAVAGE = "feat.savage-attacker"
GRAPPLER = "feat.grappler"
TAVERN_PUSH = "feat.tavern-brawler.push"
SLASHER_SLOW = "feat.slasher.slow"
SLASHER_CRITICAL = "feat.slasher.critical"
CRUSHER_MOVE = "feat.crusher.move"
CRUSHER_CRITICAL = "feat.crusher.critical"
PIERCER = "feat.piercer"
FORTITUDE = "feat.boon-of-fortitude"
OFFENSE = "feat.boon-of-irresistible-offense"
RECOVERY = "feat.boon-of-recovery"
RECOVERY_DICE = RECOVERY + ".dice"
SHIELD_BASH = "feat.shield-master.bash"
HEW = "feat.great-weapon-master.hew"
SENTINEL = "feat.sentinel.guardian"
NIGHT_SPIRIT = "feat.boon-of-the-night-spirit.invisible"
CHARGER = "feat.charger"
FATE = "feat.boon-of-fate"
REACTIVE_SPELLS = {"spell." + key for key in (
    "chill-touch", "fire-bolt", "eldritch-blast", "guidance", "mind-sliver",
    "poison-spray", "ray-of-frost", "sacred-flame", "shocking-grasp",
    "thorn-whip", "toll-the-dead", "vicious-mockery", "command",
    "dissonant-whispers", "guiding-bolt", "inflict-wounds", "magic-missile",
    "ray-of-sickness", "blindness-deafness", "hold-person", "scorching-ray",
    "hold-monster", "disintegrate", "finger-of-death",
)}
PHYSICAL_DAMAGE = {"bludgeoning", "piercing", "slashing"}


def has_feat(unit, key):
    return f"feat:{key}" in unit.feature


def crossbow_expert(unit, weapon):
    from .weapon_mastery import base_id

    return has_feat(unit, "crossbow-expert") and base_id(weapon) in {
        "hand-crossbow", "heavy-crossbow", "light-crossbow",
    }


def sharpshooter(unit, weapon):
    from .weapon_mastery import weapon_data

    return (
        has_feat(unit, "sharpshooter") and weapon.mode == "ranged"
        and "ranged" in weapon_data(weapon).get("properties", ())
    )


def ignores_cover(unit, weapon):
    return (
        weapon.mode == "ranged" and weapon.kind == "weapon"
        and has_feat(unit, "sharpshooter")
        or weapon.kind == "spell" and has_feat(unit, "spell-sniper")
    )


def ranged_engaged(ctx, origin, actor, weapon):
    from .actions import nearby
    from .effects import disabled
    from .geometry import sees_creature

    return (
        weapon.mode == "ranged"
        and not (
            sharpshooter(actor, weapon) or crossbow_expert(actor, weapon)
            or weapon.kind == "spell" and has_feat(actor, "spell-sniper")
        )
        and any(
            not ctx.state.allied(actor, enemy) and not disabled(enemy)
            and nearby(ctx, origin, enemy) and sees_creature(ctx.state, enemy, origin)
            for enemy in ctx.state.creatures.values()
        )
    )


def swap_initiative(ctx):
    from .effects import disabled

    state = ctx.state
    eligible = [
        state.creatures[key] for key in state.order
        if not state.creatures[key].ranger_beast and not disabled(state.creatures[key])
    ]
    for owner in eligible:
        if not has_feat(owner, "alert"):
            continue
        choices = [
            ally.id for ally in eligible if ally is not owner and state.allied(owner, ally)
        ]
        if not choices:
            continue
        frame = ActionFrame(id=f"{state.id}:alert:{owner.id}", actor_id=owner.id)
        choice = ask(ctx, frame, owner, "feat.alert.swap", owner, "initiative", target_ids=choices)
        if not choice:
            continue
        ally = state.creatures[choice]
        if state.controller_for(owner) != state.controller_for(ally) and not ask(
            ctx, frame, ally, "feat.alert.consent", owner, "initiative"
        ):
            continue
        ally.initiative, owner.initiative = owner.initiative, ally.initiative
        ctx.emit("initiative_swapped", frame, target=ally.id, total=owner.initiative,
                 target_total=ally.initiative)


def check_bonus(ctx, unit, feat):
    from .actions import check_turn
    from .paladin import allowed_budget

    check_turn(ctx, unit)
    if not has_feat(unit, feat) or not unit.bonus_actions:
        raise ValueError("需要对应专长与附赠动作")
    allowed_budget(ctx, unit, "bonus_actions")


def luck(ctx, frame, owner, subject, purpose, option):
    if ctx.journal and has_feat(owner, "lucky") and owner.resources.get(LUCKY, 0) and ask(
        ctx, frame, owner, LUCKY, subject, purpose, option=option
    ):
        ctx.spend(frame, owner, resource=LUCKY)
        return True
    return False


def guarded_mind(ctx, frame, unit, ability):
    if (
        ability in {"int", "wis", "cha"}
        and has_feat(unit, "mage-slayer")
        and unit.resources.get(GUARDED_MIND, 0)
        and ctx.journal
        and ask(ctx, frame, unit, GUARDED_MIND, unit, f"save:{ability}")
    ):
        ctx.spend(frame, unit, resource=GUARDED_MIND)
        return True
    return False


def fate(ctx, frame, subject, purpose, total):
    from .actions import nearby
    from .effects import disabled

    if not ctx.journal:
        return total
    for key in ctx.state.order:
        owner = ctx.state.creatures[key]
        if (
            not owner.resources.get(FATE, 0) or not has_feat(owner, "boon-of-fate")
            or disabled(owner) or not nearby(ctx, owner, subject, 60)
        ):
            continue
        choice = ask(ctx, frame, owner, FATE, subject, purpose,
                     option=str(total), target_ids=("add", "subtract"))
        if choice:
            ctx.spend(frame, owner, resource=FATE)
            rolled = ctx.roll(frame, 4, "fate") + ctx.roll(frame, 4, "fate")
            total += rolled if choice == "add" else -rolled
    return total


def combat_prowess(ctx, frame, actor, target):
    if (
        not frame.hit
        and has_feat(actor, "boon-of-combat-prowess")
        and not actor.combat_prowess_used
        and ctx.journal
        and ask(ctx, frame, actor, PROWESS, target, "attack")
    ):
        actor.combat_prowess_used = True
        frame.hit = True


def melee_parry(ctx, frame, target, weapon):
    from .actions import combat_weapons
    from .effects import disabled, has

    if weapon.mode != "melee":
        return
    if (
        frame.hit and not has(target, PARRY)
        and has_feat(target, "defensive-duelist")
        and target.reactions and not disabled(target)
        and any(item.finesse for item in combat_weapons(target).values())
        and ctx.journal and ask(ctx, frame, target, PARRY, target, "attack")
    ):
        ctx.spend(frame, target, action="reactions")
        ctx.refresh_self_buff(frame, target, PARRY)
    if has(target, PARRY):
        frame.attack_ac_bonus += proficiency_bonus(target)
        ctx.adjudicate(frame)


def weapon_damage(ctx, frame, actor, target, weapon, dice, minimum):
    def roll_group():
        rolls = [ctx.roll(frame, sides, "damage") for sides in dice]
        if weapon.kind == "unarmed" and has_feat(actor, "tavern-brawler") and ctx.journal:
            for index, value in enumerate(rolls):
                if value == 1 and ask(ctx, frame, actor, "feat.tavern-brawler.reroll", target, "damage"):
                    rolls[index] = ctx.roll(frame, dice[index], "tavern-brawler-reroll")
        return rolls

    rolls = roll_group()
    key = f"{SAVAGE}:{actor.id}"
    if (
        dice and weapon.kind == "weapon" and has_feat(actor, "savage-attacker")
        and key not in ctx.state.used_this_turn and ctx.journal
        and ask(ctx, frame, actor, SAVAGE, target, "damage", option=str(sum(rolls)))
    ):
        ctx.state.used_this_turn.append(key)
        second = roll_group()
        choice = ask(ctx, frame, actor, SAVAGE + ".choose", target, "damage",
                     option=f"{sum(rolls)},{sum(second)}", target_ids=("first", "second"))
        if choice == "second":
            rolls = second
    if weapon.damage_type == "piercing":
        rolls = piercer_dice(ctx, frame, actor, target, dice, rolls)
    return sum(max(minimum, roll) for roll in rolls)


def piercer_dice(ctx, frame, actor, target, dice, rolls):
    key = f"{PIERCER}:{actor.id}"
    if rolls and has_feat(actor, "piercer") and ctx.journal and key not in ctx.state.used_this_turn:
        choice = ask(
            ctx, frame, actor, PIERCER, target, "damage",
            option=",".join(map(str, rolls)), target_ids=[str(i) for i in range(len(rolls))],
        )
        if choice:
            ctx.state.used_this_turn.append(key)
            index = int(choice)
            rolls[index] = ctx.roll(frame, dice[index], "piercer")
    return rolls


def skip_resistance(source, kind, *, spell=False):
    return bool(source and (
        kind in PHYSICAL_DAMAGE and has_feat(source, "boon-of-irresistible-offense")
        or kind == "poison" and has_feat(source, "poisoner")
        or spell and kind in source.elemental_adept
    ))


def redirect_energy(ctx, frame, owner, parts):
    from .actions import nearby
    from .effects import disabled, save
    from .geometry import sees_creature
    from .monk import modifier
    from .paladin import allowed_budget

    types = [kind for kind in owner.energy_resistance if parts.get(kind, 0)]
    if not types or not owner.reactions or disabled(owner) or not ctx.journal:
        return
    try:
        allowed_budget(ctx, owner, "reactions")
    except ValueError:
        return
    choices = {
        unit.id: unit for unit in ctx.state.creatures.values()
        if unit is not owner and unit.hp and nearby(ctx, owner, unit, 60)
        and sees_creature(ctx.state, owner, unit)
    }
    rule = "feat.boon-of-energy-resistance.redirect"
    if not choices:
        return
    choice = ask(ctx, frame, owner, rule, owner, "damage", target_ids=choices)
    if not choice:
        return
    victim = choices[choice]
    kind = types[0] if len(types) == 1 else ask(
        ctx, frame, owner, rule, victim, "damage", target_ids=types,
    )
    if not kind:
        return
    reaction = ActionFrame(id=f"{frame.id}:energy:{owner.id}", actor_id=owner.id)
    ctx.spend(reaction, owner, action="reactions")
    con = modifier(owner, "con")
    if not save(ctx, reaction, victim, "dex", 8 + con + proficiency_bonus(owner)):
        amount = sum(ctx.roll(reaction, 12, rule) for _ in range(2)) + con
        ctx.damage(reaction, victim, max(0, amount), damage_type=kind)


def fortitude_healing(ctx, frame, target, healed):
    from .monk import modifier

    extra = min(max(0, modifier(target, "con")), target.max_hp - target.hp - healed)
    if (
        extra > 0 and has_feat(target, "boon-of-fortitude") and FORTITUDE not in target.used_until_turn_start
        and ctx.journal and ask(ctx, frame, target, FORTITUDE, target, "healing", option=str(extra))
    ):
        target.used_until_turn_start.append(FORTITUDE)
        return healed + extra
    return healed


def recover_from_zero(ctx, frame, target):
    if (
        has_feat(target, "boon-of-recovery") and target.resources.get(RECOVERY, 0)
        and ctx.journal and ask(ctx, frame, target, RECOVERY, target, "heal")
    ):
        ctx.spend(frame, target, resource=RECOVERY)
        target.hp = 1
        ctx.heal(frame, target, target.max_hp // 2)
        return True
    return False


def check_recovery(ctx, unit, frame):
    check_bonus(ctx, unit, "boon-of-recovery")
    count = (frame.dice_count or 1) if frame else 1
    if count > unit.resources.get(RECOVERY_DICE, 0):
        raise ValueError("强力恢复的剩余治疗骰不足")
    if frame and (frame.targets or frame.point):
        raise ValueError("强力恢复只能治疗自身")


def recovery(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    count = frame.dice_count or 1
    ctx.spend(frame, unit, action="bonus_actions", resource=RECOVERY_DICE, resource_amount=count)
    ctx.heal(frame, unit, sum(ctx.roll(frame, 10, "healing") for _ in range(count)))
    ctx.finish()


def night_spirit_resists(state, unit, kind):
    from .geometry import brightness

    return (
        has_feat(unit, "boon-of-the-night-spirit")
        and kind not in {"psychic", "radiant", "untyped"}
        and brightness(state, unit.location, unit.altitude) != "bright"
    )


def check_night_spirit(ctx, unit, frame):
    from .geometry import brightness

    check_bonus(ctx, unit, "boon-of-the-night-spirit")
    if brightness(ctx.state, unit.location, unit.altitude) == "bright":
        raise ValueError("需要处于微光或黑暗中")
    if frame and (frame.target_id or frame.skill or frame.interaction):
        raise ValueError("融身入影只作用于自身")


def night_spirit(ctx, frame):
    from .effects import buff

    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, action="bonus_actions")
    buff(ctx, frame, unit, NIGHT_SPIRIT)
    ctx.finish()


def end_night_spirit(ctx, frame, unit):
    from .effects import clear_matching, has

    if has(unit, NIGHT_SPIRIT):
        clear_matching(ctx, frame, unit, lambda effect: effect.definition_id == NIGHT_SPIRIT)


def attack_action(ctx, frame, actor):
    return (
        ctx.state.current is actor and not frame.reaction and not frame.free_strike
        and frame.extra_attack is None and frame.spell_weapon is None
    )


def dimensional_step(ctx, frame, unit):
    from .effects import disabled
    from .sorcerer_surge import teleport_destinations
    from .spells.level_02.step import teleport

    if not ctx.journal or disabled(unit):
        return
    points = teleport_destinations(ctx, unit, 30)
    rule = "feat.boon-of-dimensional-travel.step"
    if points and (choice := ask(
        ctx, frame, unit, rule, unit, "teleport", target_ids=points,
    )):
        teleport(ctx, frame, unit, points[choice])


def record_charge_step(unit, old, new, old_altitude, altitude, *, jump):
    from app.battlefield import axial

    if not has_feat(unit, "charger"):
        return
    if jump or old_altitude != altitude or old == new:
        unit.charge_origin = None
        return
    before = axial(old.model_dump())
    after = axial(new.model_dump())
    if unit.charge_origin is not None:
        origin = axial(unit.charge_origin.model_dump())
        old_delta = (before[0] - origin[0], before[1] - origin[1])
        delta = (after[0] - before[0], after[1] - before[1])
        if old_delta[0] * delta[1] == old_delta[1] * delta[0] and (
            old_delta[0] * delta[0] + old_delta[1] * delta[1] > 0
        ):
            return
    unit.charge_origin = old


def charger_hit(ctx, frame, actor, target, weapon, multiplier):
    from app.battlefield import axial, hex_steps

    origin = actor.charge_origin
    actor.charge_origin = None
    key = f"{CHARGER}:{actor.id}"
    if not (
        origin and ctx.journal and attack_action(ctx, frame, actor)
        and weapon.mode == "melee" and key not in ctx.state.used_this_turn
    ):
        return 0
    start, end, goal = (point.model_dump() for point in (origin, actor.location, target.location))
    start_hex, end_hex, goal_hex = map(axial, (start, end, goal))
    run_x, run_y = end_hex[0] - start_hex[0], end_hex[1] - start_hex[1]
    aim_x, aim_y = goal_hex[0] - end_hex[0], goal_hex[1] - end_hex[1]
    if (
        hex_steps(start, end) < 2 or run_x * aim_y != run_y * aim_x
        or run_x * aim_x + run_y * aim_y <= 0
    ):
        return 0
    choices = ["damage"]
    if target.size <= actor.size + 1:
        choices.append("push")
    choice = ask(ctx, frame, actor, CHARGER, target, "attack", target_ids=choices)
    if choice:
        ctx.state.used_this_turn.append(key)
        frame.charger_push = choice == "push"
    return sum(ctx.roll(frame, 8, "charger") for _ in range(multiplier)) if choice == "damage" else 0


def hew(ctx, frame, actor, target, weapon):
    from .actions import legal_attack_target
    from .effects import disabled
    from .paladin import allowed_budget

    if not (
        ctx.journal and has_feat(actor, "great-weapon-master")
        and ctx.state.current is actor and actor.bonus_actions and not disabled(actor)
        and weapon.mode == "melee" and weapon.kind == "weapon"
        and frame.spell_weapon is None and frame.hit
        and (frame.critical or frame.dropped_target)
    ):
        return
    try:
        allowed_budget(ctx, actor, "bonus_actions")
    except ValueError:
        return
    choices = [
        candidate.id for candidate in ctx.state.creatures.values()
        if legal_attack_target(ctx.state, actor, candidate, weapon)
    ]
    if choices and (choice := ask(ctx, frame, actor, HEW, target, "attack", target_ids=choices)):
        ctx.spend(frame, actor, action="bonus_actions")
        ctx.state.reaction_attacks.append(AttackFrame(
            id=f"{frame.id}:hew", actor_id=actor.id, target_id=choice,
            weapon_id=frame.weapon_id, weapon_use=frame.weapon_use,
            two_handed=frame.two_handed, free_strike=True,
        ))


def shield_bash(ctx, frame, actor, target, weapon):
    from .actions import nearby
    from .effects import save
    from .monk import modifier
    from .paladin import immune
    from .weapon_mastery import push_target

    key = f"{SHIELD_BASH}:{actor.id}"
    if not (
        has_feat(actor, "shield-master") and actor.shield_worn and target.hp
        and weapon.mode == "melee" and weapon.kind == "weapon"
        and attack_action(ctx, frame, actor) and nearby(ctx, actor, target)
        and key not in ctx.state.used_this_turn and ctx.journal
    ):
        return
    choices = ["push"]
    if not target.prone and not immune(ctx.state, target, "prone"):
        choices.append("prone")
    choice = ask(ctx, frame, actor, SHIELD_BASH, target, "attack", target_ids=choices)
    if choice:
        ctx.state.used_this_turn.append(key)
        dc = 8 + proficiency_bonus(actor) + modifier(actor, "str")
        if not save(ctx, frame, target, "str", dc):
            if choice == "push":
                push_target(ctx, frame, actor, target, 5)
            else:
                target.prone = True
                ctx.emit("prone", frame, target=target.id)


def shield_interpose(ctx, frame, unit):
    from .effects import disabled
    from .paladin import allowed_budget

    if not (
        ctx.journal and has_feat(unit, "shield-master") and unit.shield_worn
        and unit.reactions and not disabled(unit)
    ):
        return False
    try:
        allowed_budget(ctx, unit, "reactions")
    except ValueError:
        return False
    if ask(ctx, frame, unit, "feat.shield-master.interpose", unit, "save:dex"):
        ctx.spend(frame, unit, action="reactions")
        return True
    return False


def sentinel_guardian(ctx, frame, trigger, victim=None):
    from .actions import combat_weapons, legal_attack_target, nearby
    from .effects import disabled, has
    from .equipment import attack_variants
    from .geometry import sees_creature
    from .paladin import allowed_budget
    from .spells.cantrips.effects import NO_OPPORTUNITY

    if not ctx.journal or not trigger.hp:
        return
    for key in ctx.state.order:
        guard = ctx.state.creatures[key]
        if (
            guard is trigger or guard is victim or not has_feat(guard, "sentinel")
            or not guard.reactions or disabled(guard) or has(guard, NO_OPPORTUNITY)
            or ctx.state.allied(guard, trigger) or not nearby(ctx, guard, trigger)
            or not sees_creature(ctx.state, guard, trigger)
        ):
            continue
        try:
            allowed_budget(ctx, guard, "reactions")
        except ValueError:
            continue
        choices = {}
        for weapon in combat_weapons(guard).values():
            for mode, grip, variant in attack_variants(guard, weapon):
                if mode == "melee" and legal_attack_target(ctx.state, guard, trigger, variant):
                    choices.setdefault(weapon.id, grip)
        if not choices:
            continue
        choice = ask(ctx, frame, guard, SENTINEL, trigger, "attack", target_ids=choices)
        if choice:
            ctx.state.reaction_attacks.append(AttackFrame(
                id=f"{frame.id}:sentinel:{guard.id}", actor_id=guard.id, target_id=trigger.id,
                weapon_id=choice, weapon_use="melee", two_handed=choices[choice],
                reaction=True, opportunity=True,
            ))


def unarmed_hit(ctx, frame, actor, target, weapon):
    from .equipment import held_weapons
    from .monk import grappled_targets, launch
    from .state import MonkStrike
    from .weapon_mastery import push_target

    if (
        weapon.kind != "unarmed" or frame.free_strike or frame.reaction
        or frame.spell_weapon is not None or frame.extra_attack is not None
        or ctx.state.current is not actor or not target.hp or not ctx.journal
    ):
        return
    key = f"{GRAPPLER}:{actor.id}"
    occupied = len(held_weapons(actor)) + int(actor.shield_worn)
    if (
        has_feat(actor, "grappler") and key not in ctx.state.used_this_turn
        and occupied < 2 and target.size <= actor.size + 1
        and target not in grappled_targets(ctx.state, actor)
        and ask(ctx, frame, actor, GRAPPLER, target, "grapple")
    ):
        ctx.state.used_this_turn.append(key)
        launch(ctx, frame, actor, target, MonkStrike(target=target.id, mode="grapple"))
    key = f"{TAVERN_PUSH}:{actor.id}"
    if (
        has_feat(actor, "tavern-brawler") and key not in ctx.state.used_this_turn
        and ask(ctx, frame, actor, TAVERN_PUSH, target, "push")
    ):
        ctx.state.used_this_turn.append(key)
        push_target(ctx, frame, actor, target, 5)


def typed_hit(ctx, frame, actor, target, parts):
    from app.battlefield import neighbors

    from .actions import forced_move
    from .effects import buff, movement_budget
    from .geometry import cell_at, open_cell, separated
    from .state import Position

    if not target.hp:
        return
    if parts.get("slashing", 0) > 0 and has_feat(actor, "slasher"):
        key = f"{SLASHER_SLOW}:{actor.id}"
        if key not in ctx.state.used_this_turn and ctx.journal and ask(
            ctx, frame, actor, SLASHER_SLOW, target, "attack"
        ):
            ctx.state.used_this_turn.append(key)
            buff(ctx, frame, target, SLASHER_SLOW, until_next_source_start=True)
            target.movement = min(target.movement, movement_budget(target))
        if frame.critical:
            buff(ctx, frame, target, SLASHER_CRITICAL, until_next_source_start=True)
    if parts.get("bludgeoning", 0) <= 0 or not has_feat(actor, "crusher"):
        return
    if frame.critical:
        buff(ctx, frame, target, CRUSHER_CRITICAL, until_next_source_start=True)
    key = f"{CRUSHER_MOVE}:{actor.id}"
    if target.size > actor.size + 1 or key in ctx.state.used_this_turn or not ctx.journal:
        return
    origin = cell_at(ctx.state, target.location)
    choices = {}
    for raw in neighbors(target.location.model_dump()):
        point = Position.model_validate(raw)
        cell = cell_at(ctx.state, point)
        if (
            cell and cell.height == origin.height
            and open_cell(ctx.state, point, target, target.altitude)
            and not separated(ctx.state, target.location, point, movement=True)
        ):
            choices[f"{point.x},{point.y}"] = point
    if choices and (choice := ask(
        ctx, frame, actor, CRUSHER_MOVE, target, "push", target_ids=choices
    )):
        ctx.state.used_this_turn.append(key)
        forced_move(ctx, frame, target, [choices[choice]])


def check_durable(ctx, unit, frame):
    check_bonus(ctx, unit, "durable")
    if not unit.hit_dice:
        raise ValueError("没有剩余生命骰")


def durable(ctx, frame):
    from .warlock import spend_hit_dice

    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, action="bonus_actions")
    spend_hit_dice(ctx, frame, unit, 1)
    ctx.heal(frame, unit, ctx.roll(frame, unit.hit_die, "hit-die"))
    ctx.finish()


def check_escape(ctx, unit, frame):
    check_bonus(ctx, unit, "boon-of-speed")
    if frame and (frame.target_id or frame.skill or frame.interaction):
        raise ValueError("撤离不接受目标")


def escape(ctx, frame):
    from .actions import disengage
    from .effects import clear_matching, movement_budget
    from .monk import GRAPPLE
    from .spells.level_04.vine import GRAPPLE as VINE_GRAPPLE
    from .spells.level_05.hand import HELD

    unit = ctx.state.creatures[frame.actor_id]
    clear_matching(ctx, frame, unit, lambda effect: effect.definition_id in {
        GRAPPLE, VINE_GRAPPLE, HELD,
    })
    unit.movement = movement_budget(unit)
    disengage(ctx, frame, budget="bonus_actions")


def check_athlete_jump(ctx, unit, frame):
    from .actions import check_turn
    from .effects import speed
    from .paladin import allowed_budget, jump_cost

    check_turn(ctx, unit)
    allowed_budget(ctx, unit, "move")
    if not has_feat(unit, "athlete") or unit.prone or unit.altitude or not speed(unit) or not unit.movement:
        raise ValueError("需要运动员专长和可用移动力")
    if frame:
        jump_cost(ctx, unit, frame, bonus=0)


def athlete_jump(ctx, frame):
    from .actions import MOVE
    from .paladin import jump_cost
    from .state import PendingAction

    unit = ctx.state.creatures[frame.actor_id]
    cost = jump_cost(ctx, unit, frame, bonus=0)
    ctx.state.pending = PendingAction(
        action_id=MOVE,
        frame=MoveFrame(id=f"{frame.id}:jump", actor_id=unit.id, path=[frame.point], jump_cost=cost),
        parent=ctx.state.pending.parent,
    )


def check_observant(ctx, unit, frame):
    from .actions import check_search

    check_bonus(ctx, unit, "observant")
    check_search(ctx, unit, frame, budget="bonus_actions")


def observant(ctx, frame):
    from .actions import search

    search(ctx, frame, budget="bonus_actions")


def telekinetic_targets(ctx, unit):
    from .actions import nearby
    from .geometry import sees_creature

    return [
        target for target in ctx.state.creatures.values()
        if target is not unit and not target.dead and not target.banished
        and nearby(ctx, unit, target, 30) and sees_creature(ctx.state, unit, target)
    ]


def check_telekinetic(ctx, unit, frame):
    check_bonus(ctx, unit, "telekinetic")
    eligible = telekinetic_targets(ctx, unit)
    if not unit.telekinetic_ability or not eligible:
        raise ValueError("需要所选专长属性及 30 尺内可见目标")
    if frame and (
        len(frame.targets) != 1 or frame.targets[0] not in {target.id for target in eligible}
        or frame.option not in {"push", "pull"}
    ):
        raise ValueError("请选择一个目标和推拉方向")


def telekinetic(ctx, frame):
    from .effects import save
    from .monk import modifier, shift
    from .weapon_mastery import push_target

    unit = ctx.state.creatures[frame.actor_id]
    target = ctx.state.creatures[frame.targets[0]]
    ctx.spend(frame, unit, action="bonus_actions")
    dc = 8 + proficiency_bonus(unit) + modifier(unit, unit.telekinetic_ability)
    if not save(ctx, frame, target, "str", dc):
        if frame.option == "pull":
            shift(ctx, frame, unit, target, 5, pull=True)
        else:
            push_target(ctx, frame, unit, target, 5)
    ctx.finish()


def poison_weapons(unit):
    from .actions import combat_weapons

    return {key: weapon for key, weapon in combat_weapons(unit).items() if weapon.kind == "weapon"}


def poison_targets(unit):
    return [*poison_weapons(unit), *(
        key for key, item in unit.items.items()
        if item.effect == "ammunition" and item.quantity
    )]


def check_poison(ctx, unit, frame):
    from .equipment import owned_item

    check_bonus(ctx, unit, "poisoner")
    targets = poison_targets(unit)
    if not unit.poison_ability or not targets:
        raise ValueError("需要毒师的属性选择以及可涂毒的武器或弹药")
    if frame:
        owned_item(unit, frame.item_id, "feat-poison")
        if frame.option not in targets or frame.targets or frame.point:
            raise ValueError("请选择要涂毒的武器或弹药")
    elif not any(item.effect == "feat-poison" and item.quantity for item in unit.items.values()):
        raise ValueError("没有可用毒药")


def coat_poison(ctx, frame):
    from .equipment import consume, owned_item

    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, action="bonus_actions")
    consume(ctx, frame, unit, owned_item(unit, frame.item_id, "feat-poison"))
    coatings = unit.poisoned_weapons if frame.option in unit.weapons else unit.poisoned_ammunition
    coatings[frame.option] = ctx.state.round + 10
    ctx.finish()


def poison_hit(ctx, frame, actor, target, weapon, dealt):
    from .effects import POISONED, buff, save
    from .monk import modifier

    if not dealt or weapon.kind != "weapon" or not actor.poison_ability:
        return
    expires = max(frame.poisoned_projectile_until, actor.poisoned_weapons.pop(weapon.id, 0))
    if ctx.state.round >= expires or not target.hp:
        return
    dc = 8 + proficiency_bonus(actor) + modifier(actor, actor.poison_ability)
    if not save(ctx, frame, target, "con", dc, condition="poisoned"):
        source = ActionFrame(id=f"{frame.id}:poison", actor_id=actor.id)
        amount = sum(ctx.roll(source, 8, "poisoner") for _ in range(2))
        ctx.damage(source, target, amount, damage_type="poison")
        if target.hp:
            buff(ctx, source, target, POISONED, until_next_source_end=True)


FEAT_ACTIONS = (
    Action("feat.poisoner.coat", "feat:poisoner", check_poison, coat_poison, CastFrame),
    Action("feat.boon-of-the-night-spirit", "feat:boon-of-the-night-spirit", check_night_spirit, night_spirit, UtilityFrame),
    Action(RECOVERY_DICE, "feat:boon-of-recovery", check_recovery, recovery, CastFrame),
    Action("feat.durable.heal", "feat:durable", check_durable, durable, UtilityFrame),
    Action("feat.boon-of-speed.disengage", "feat:boon-of-speed", check_escape, escape, UtilityFrame),
    Action("feat.athlete.jump", "feat:athlete", check_athlete_jump, athlete_jump, CastFrame),
    Action("feat.observant.search", "feat:observant", check_observant, observant, UtilityFrame),
    Action("feat.telekinetic.shove", "feat:telekinetic", check_telekinetic, telekinetic, CastFrame),
)

FEAT_BUFFS = (
    Buff(NIGHT_SPIRIT, "feat:boon-of-the-night-spirit"),
    Buff(PARRY, "feat:defensive-duelist"),
    Buff(SLASHER_SLOW, "feat:slasher"),
    Buff(SLASHER_CRITICAL, "feat:slasher"),
    Buff(CRUSHER_CRITICAL, "feat:crusher"),
)
