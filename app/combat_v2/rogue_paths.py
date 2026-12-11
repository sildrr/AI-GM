"""Combat rules for Assassin, Thief, Arcane Trickster and Soulknife."""

from . import rogue
from .actions import (
    attack,
    attack_targets,
    checked_weapons,
    object_options,
    skill_check,
)
from .d20 import ask
from .effects import buff, clear_matching, disabled, has, save
from .geometry import at_distance, cell_at, open_cell, sees_creature, separated, visible
from .registry import Action, Buff
from .state import AttackFrame, BattleObject, CastFrame, Weapon
from .weapon_mastery import proficiency_bonus

ASSASSINATE = "rogue.assassin.assassinate"
DEATH_STRIKE = "rogue.assassin.death_strike"
FAST = "rogue.thief.fast_hands"
JUMP = "rogue.thief.jump"
HAND = "rogue.arcane_trickster.mage_hand"
HAND_MOVE = HAND + ".move"
HAND_USE = HAND + ".use"
VERSATILE = "rogue.arcane_trickster.versatile_trickster"
SPELL_THIEF = "rogue.arcane_trickster.spell_thief"
DICE = "rogue.soulknife.psionic_energy"
KNACK = "rogue.soulknife.psi_bolstered_knack"
BLADE = "rogue.soulknife.psychic_blade"
BLADE_THROW = BLADE + ".thrown"
BLADE_BONUS = BLADE + ".bonus"
HOMING = "rogue.soulknife.homing_strikes"
TELEPORT = "rogue.soulknife.psychic_teleportation"
VEIL = "rogue.soulknife.psychic_veil"
VEILED = VEIL + ".effect"
END_VEIL = VEIL + ".end"
REND = "rogue.soulknife.rend_mind"
RESET = "rogue.soulknife.restore_power"


def assassinate_advantage(ctx, unit, target):
    state = ctx.state
    if not rogue.subclass(unit, "assassin", 3) or state.round != 1:
        return False
    if state.opening_started:
        return target.id not in state.opening_started
    return target.id in state.order and state.order.index(target.id) > state.turn_index


def death_multiplier(ctx, frame, unit, target):
    if (
        frame.rogue_sneak
        and rogue.subclass(unit, "assassin", 17)
        and ctx.state.round == 1
    ):
        if not save(ctx, frame, target, "con", rogue.dc(unit)):
            ctx.emit("death_strike", frame, target=target.id, multiplier=2)
            return 2
    return 1


def assassination_damage(ctx, frame, unit):
    return (
        rogue.level(unit)
        if frame.rogue_sneak
        and rogue.subclass(unit, "assassin", 3)
        and ctx.state.round == 1
        else 0
    )


def next_opening(ctx, active, eligible):
    state = ctx.state
    if state.opening_bonus:
        state.opening_extra_done.append(active.id)
        state.opening_bonus = False
    elif active.id not in state.opening_done:
        state.opening_done.append(active.id)

    events = sorted(
        (
            (state.creatures[key].initiative - 10 * bonus, index, bonus, key)
            for index, key in enumerate(state.order)
            for bonus in range(
                2 if rogue.subclass(state.creatures[key], "thief", 17) else 1
            )
        ),
        key=lambda row: (-row[0], row[2], row[1]),
    )
    for _, index, bonus, key in events:
        taken = state.opening_extra_done if bonus else state.opening_done
        if key in taken:
            continue
        state.turn_index = index
        if eligible():
            state.opening_bonus = bool(bonus)
            return True
        taken.append(key)
    state.turn_index = len(state.order) - 1
    return False


def navigating(unit):
    return rogue.subclass(unit, "thief", 3)


def check_jump(ctx, unit, frame):
    from .paladin import jump_cost

    rogue.check(ctx, unit, 3, group="thief")
    if not unit.movement:
        raise ValueError("没有剩余移动力可用于跳跃")
    if frame:
        jump_cost(ctx, unit, frame, bonus=0, ability="dex")


def jump(ctx, frame):
    from .actions import MOVE
    from .paladin import jump_cost
    from .state import MoveFrame, PendingAction

    unit = ctx.state.creatures[frame.actor_id]
    if frame.effect_index:
        ctx.finish()
        return
    cost = jump_cost(ctx, unit, frame, bonus=0, ability="dex")
    frame.effect_index = 1
    ctx.state.pending = PendingAction(
        action_id=MOVE,
        parent=ctx.state.pending,
        frame=MoveFrame(
            id=f"{frame.id}:jump", actor_id=unit.id, path=[frame.point], jump_cost=cost
        ),
    )


def hand_id(unit):
    return f"arcane-hand:{unit.id}"


def hand(ctx, unit):
    return ctx.state.objects.get(hand_id(unit))


def check_hand_position(ctx, unit, frame):
    rogue.check(ctx, unit, 3, group="arcane-trickster", budget="bonus_actions")
    from .spells.level_02.areas import blocks_verbal
    from .druid_traits import can_cast

    if not can_cast(unit, "spell.mage-hand") or blocks_verbal(ctx.state, unit):
        raise ValueError("当前不能施展法师之手")
    if frame and (
        not frame.point
        or not cell_at(ctx.state, frame.point)
        or not visible(ctx.state, unit, frame.point)
        or at_distance(ctx.state, unit.location, frame.point, unit.altitude) > 30
    ):
        raise ValueError("法师之手需要30尺内的可见位置")


def create_hand(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, action="bonus_actions")
    key = hand_id(unit)
    ctx.state.objects[key] = BattleObject(
        id=key,
        name="法师之手",
        location=frame.point,
        size=0,
        magical=True,
        expires_round=ctx.state.round + 10,
    )
    ctx.emit(
        "mage_hand", frame, owner=unit.id, target=key, point=frame.point.model_dump()
    )
    ctx.finish()


def check_move_hand(ctx, unit, frame):
    rogue.check(ctx, unit, 3, group="arcane-trickster", budget="bonus_actions")
    existing = hand(ctx, unit)
    if (
        not existing
        or frame
        and (
            not frame.point
            or not cell_at(ctx.state, frame.point)
            or not visible(ctx.state, unit, frame.point)
            or at_distance(ctx.state, unit.location, frame.point, unit.altitude) > 30
            or at_distance(ctx.state, existing.location, frame.point) > 30
        )
    ):
        raise ValueError("法师之手不能移动到该位置")


def move_hand(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, action="bonus_actions")
    obj = hand(ctx, unit)
    obj.location = frame.point
    ctx.emit(
        "mage_hand", frame, owner=unit.id, target=obj.id, point=frame.point.model_dump()
    )
    ctx.finish()


def interaction_options(ctx, unit, obj, *, remote=False):
    origin = unit
    if remote:
        magic = hand(ctx, unit)
        if (
            not magic
            or at_distance(ctx.state, unit.location, magic.location, unit.altitude) > 30
        ):
            return {}
        origin = unit.model_copy(update={"location": magic.location, "altitude": 0})
    choices = object_options(ctx, origin, obj)
    if (
        not unit.rogue_thieves_tools
        or obj.carried_by is not None
        or obj.hp == 0
        or obj.condition == "destroyed"
    ):
        return choices
    if not any(
        at_distance(ctx.state, origin.location, point, origin.altitude) <= 5
        and not separated(ctx.state, origin.location, point, exclude_object=obj.id)
        for point in obj.footprint
    ):
        return choices
    if obj.kind in {"door", "container"} and obj.condition == "locked":
        choices["unlock"] = "closed"
    for key, record in obj.interactions.items():
        if key in {"unlock", "disarm"} and record.from_state == obj.condition:
            choices[key] = record.to_state
    return choices


def check_interaction(ctx, unit, frame, *, remote=False):
    rogue.check(
        ctx,
        unit,
        3,
        group="arcane-trickster" if remote else "thief",
        budget="bonus_actions",
    )
    for obj in ctx.state.objects.values():
        choices = interaction_options(ctx, unit, obj, remote=remote)
        if choices and (
            not frame or frame.targets == [obj.id] and frame.option in choices
        ):
            return
    raise ValueError("没有可触及且符合工具要求的物件操作")


def check_remote_interaction(ctx, unit, frame):
    check_interaction(ctx, unit, frame, remote=True)


def interaction(ctx, frame, *, remote=False):
    unit = ctx.state.creatures[frame.actor_id]
    obj = ctx.state.objects[frame.targets[0]]
    option = frame.option
    condition = interaction_options(ctx, unit, obj, remote=remote)[option]
    ctx.spend(frame, unit, action="bonus_actions")
    if option in {"unlock", "disarm"}:
        dc = obj.interaction_dc
        if (
            skill_check(
                ctx, frame, unit, "sleight-of-hand", dc, tool=unit.rogue_thieves_tools
            )
            < dc
        ):
            ctx.finish()
            return
    old = obj.condition
    obj.condition = condition
    ctx.emit(
        "object_interaction",
        frame,
        target=obj.id,
        interaction=option,
        previous=old,
        condition=condition,
    )
    ctx.finish()


def remote_interaction(ctx, frame):
    interaction(ctx, frame, remote=True)


def versatile_trip(ctx, frame, unit, primary):
    if not rogue.subclass(unit, "arcane-trickster", 13) or not ctx.journal:
        return
    obj = hand(ctx, unit)
    if (
        not obj
        or at_distance(ctx.state, unit.location, obj.location, unit.altitude) > 30
    ):
        return
    choices = {
        target.id: target
        for target in ctx.state.creatures.values()
        if target not in (unit, primary)
        and target.hp
        and not target.banished
        and target.size <= 3
        and at_distance(ctx.state, obj.location, target.location, 0, target.altitude)
        <= 5
    }
    if choices and (
        key := ask(
            ctx, frame, unit, VERSATILE, primary, "second-trip", target_ids=choices
        )
    ):
        rogue.trip(ctx, frame, unit, choices[key])


def mark_ambush(ctx, frame, unit):
    from .geometry import invisible

    if rogue.subclass(unit, "arcane-trickster", 9):
        if invisible(unit):
            frame.rogue_ambush = [
                target.id
                for target in ctx.state.creatures.values()
                if target is not unit
            ]
        elif unit.hidden:
            frame.rogue_ambush = unit.hidden.from_ids.copy()


def protect_zone(ctx, frame, zone):
    from .effects import zone_contains

    theft(
        ctx,
        frame,
        (
            unit
            for unit in ctx.state.creatures.values()
            if zone_contains(ctx.state, zone, unit.location, unit.altitude)
        ),
    )
    for key in frame.rogue_spell_protected:
        if key not in zone.protected:
            zone.protected.append(key)


def refresh_hand(ctx, frame, unit):
    obj = hand(ctx, unit)
    if obj and (
        unit.dead
        or unit.banished
        or at_distance(ctx.state, unit.location, obj.location, unit.altitude) > 30
    ):
        ctx.state.objects.pop(obj.id)
        ctx.emit("object_expired", frame, target=obj.id, name=obj.name)


def theft(ctx, frame, victims):
    if not ctx.journal or not frame.spell_id:
        return
    caster = ctx.state.creatures[frame.actor_id]
    entry = ctx.registry.actions.get(frame.spell_id)
    spell = getattr(entry.handler, "__self__", None) if entry else None
    if spell is None:
        from .spells.catalog import TRIGGERED_SPELL_RANKS

        rank = TRIGGERED_SPELL_RANKS.get(frame.spell_id)
        if rank is None:
            return
    else:
        rank = spell.rank
    for unit in victims:
        if (
            unit is None
            or unit is caster
            or disabled(unit)
            or not unit.reactions
            or unit.id in frame.rogue_theft_offered
            or not rogue.subclass(unit, "arcane-trickster", 17)
            or not unit.resources.get(SPELL_THIEF)
        ):
            continue
        frame.rogue_theft_offered.append(unit.id)
        if not ask(
            ctx, frame, unit, SPELL_THIEF, caster, "targeted", option=frame.spell_id
        ):
            continue
        ctx.spend(frame, unit, action="reactions", resource=SPELL_THIEF)
        counter = CastFrame(id=f"{frame.id}:theft:{unit.id}", actor_id=unit.id)
        if save(ctx, counter, caster, "int", unit.spell_dc):
            continue
        frame.rogue_spell_protected.append(unit.id)
        if (
            0
            < rank
            <= max(
                (int(value) for value in (unit.spell_slot_maxima or unit.spell_slots)),
                default=0,
            )
        ):
            if frame.spell_id not in unit.rogue_stolen_spells:
                unit.rogue_stolen_spells.append(frame.spell_id)
            if frame.spell_id not in caster.rogue_blocked_spells:
                caster.rogue_blocked_spells.append(frame.spell_id)
            ctx.emit(
                "spell_stolen",
                frame,
                target=caster.id,
                owner=unit.id,
                spell=frame.spell_id,
            )
        else:
            ctx.emit("spell_negated", frame, target=unit.id, spell=frame.spell_id)


def affected_cast(ctx, frame):
    from .metamagic import active_cast

    return active_cast(ctx, frame)


def spell_blocked(ctx, frame, target):
    if not getattr(frame, "spell_id", None):
        return False
    from .spells.level_06.globe import blocked
    from .spells.level_08.protection import blocks as antimagic
    from .spells.level_09.prismatic import obstructs_spell

    if antimagic(ctx, frame, target) or blocked(ctx, frame, target) or obstructs_spell(ctx,frame,target):
        return True
    return bool(
        (cast := affected_cast(ctx, frame)) and target.id in cast.rogue_spell_protected
    )


def psychic_weapon(key):
    return key in {BLADE, BLADE_THROW}


def blades(unit):
    if not rogue.subclass(unit, "soulknife", 3) or unit.form:
        return {}
    ability = max(("dex", "str"), key=lambda key: unit.ability_scores.get(key, 10))
    mod = (unit.ability_scores.get(ability, 10) - 10) // 2
    return {
        key: Weapon(
            id=key,
            mode=mode,
            reach=reach,
            normal_reach=60 if mode == "ranged" else None,
            finesse=True,
            attack_ability=ability,
            attack_bonus=mod + proficiency_bonus(unit),
            damage_sides=6,
            damage_bonus=mod,
            damage_type="psychic",
            magical=True,
        )
        for key, mode, reach in ((BLADE, "melee", 5), (BLADE_THROW, "ranged", 120))
    }


def psychic_die(unit):
    return 6 + 2 * sum(rogue.level(unit) >= rank for rank in (5, 11, 17))


def mark_blade(ctx, frame, unit, weapon):
    if (
        psychic_weapon(weapon.id)
        and ctx.state.current is unit
        and not frame.reaction
        and not frame.free_strike
    ):
        key = f"{BLADE}:{unit.id}"
        if key not in ctx.state.used_this_turn:
            ctx.state.used_this_turn.append(key)


def check_bonus_blade(ctx, unit, frame):
    rogue.check(ctx, unit, 3, group="soulknife", budget="bonus_actions")
    if unit.shield_worn or f"{BLADE}:{unit.id}" not in ctx.state.used_this_turn:
        raise ValueError("附赠心灵之刃需要本回合先用心灵之刃攻击和空闲手")
    weapons = [
        weapon
        for weapon in checked_weapons(unit, frame).values()
        if psychic_weapon(weapon.id)
    ]
    attack_targets(ctx, unit, frame, weapons)


def bonus_blade(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    if frame.stage == "build":
        ctx.spend(frame, unit, action="bonus_actions")
        frame.free_strike = True
        frame.rogue_bonus_blade = True
    attack(ctx, frame)


def homing(ctx, frame, unit, target, weapon):
    if (
        not frame.hit
        and frame.natural != 1
        and psychic_weapon(weapon.id)
        and rogue.subclass(unit, "soulknife", 9)
        and unit.resources.get(DICE)
        and ctx.journal
        and ask(ctx, frame, unit, HOMING, target, "miss")
    ):
        frame.total += ctx.roll(frame, psychic_die(unit), HOMING)
        ctx.adjudicate(frame)
        if frame.hit:
            ctx.spend(frame, unit, resource=DICE)


def knack(ctx, frame, unit, skill, total, dc, *, proficient=False):
    if (
        total < dc
        and (proficient or skill in unit.skill_proficiencies)
        and rogue.subclass(unit, "soulknife", 3)
        and unit.resources.get(DICE)
        and ctx.journal
        and ask(ctx, frame, unit, KNACK, unit, skill)
    ):
        total += ctx.roll(frame, psychic_die(unit), KNACK)
        if total >= dc:
            ctx.spend(frame, unit, resource=DICE)
    return total


def check_teleport(ctx, unit, frame):
    rogue.check(ctx, unit, 9, group="soulknife", budget="bonus_actions")
    if not unit.resources.get(DICE):
        raise ValueError("心灵传送需要一枚灵能骰")


def teleport(ctx, frame):
    from .spells.level_02.step import teleport as travel

    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, action="bonus_actions", resource=DICE)
    reach = 10 * ctx.roll(frame, psychic_die(unit), TELEPORT)
    choices = {
        f"{point.x},{point.y}": point
        for cell in ctx.state.cells
        if (point := cell.location) != unit.location
        and at_distance(ctx.state, unit.location, point, unit.altitude) <= reach
        and open_cell(ctx.state, point, unit)
        and visible(ctx.state, unit, point)
    }
    if (
        choices
        and ctx.journal
        and (
            key := ask(
                ctx,
                frame,
                unit,
                TELEPORT,
                unit,
                "destination",
                option=str(reach),
                target_ids=choices,
            )
        )
    ):
        travel(ctx, frame, unit, choices[key])
    ctx.finish()


def check_veil(ctx, unit, frame):
    rogue.check(ctx, unit, 13, group="soulknife", budget="actions")
    if not unit.resources.get(VEIL) or has(unit, VEILED):
        raise ValueError("灵能面纱已激活或次数不足")


def veil(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, action="actions", resource=VEIL)
    buff(ctx, frame, unit, VEILED, seconds=3600)
    ctx.finish()


def check_end_veil(ctx, unit, frame):
    rogue.check(ctx, unit, 13, group="soulknife")
    if not has(unit, VEILED):
        raise ValueError("尚无灵能面纱")


def clear_veil(ctx, frame, unit):
    if unit and has(unit, VEILED):
        clear_matching(ctx, frame, unit, lambda row: row.definition_id == VEILED)


def end_veil(ctx, frame):
    clear_veil(ctx, frame, ctx.state.creatures[frame.actor_id])
    ctx.finish()


def rend(ctx, frame, unit, target, weapon):
    if (
        psychic_weapon(weapon.id)
        and frame.rogue_sneak_dice
        and rogue.subclass(unit, "soulknife", 17)
        and target.hp
        and unit.resources.get(REND)
        and ctx.journal
        and ask(ctx, frame, unit, REND, target, "sneak-hit")
    ):
        from .paladin import immune
        from .effects import drop_concentration

        ctx.spend(frame, unit, resource=REND)
        if not immune(ctx.state, target, "stunned") and not save(
            ctx, frame, target, "wis", rogue.dc(unit), condition="stunned"
        ):
            buff(
                ctx,
                frame,
                target,
                "condition.stunned",
                seconds=60,
                dc=rogue.dc(unit),
                option=REND,
            )
            drop_concentration(ctx, frame, target)


def reset_options(unit):
    left = unit.resources.get(DICE, 0)
    return (
        {VEIL: 1}
        if rogue.level(unit) >= 13 and left >= 1 and not unit.resources.get(VEIL)
        else {}
    ) | (
        {REND: 3}
        if rogue.level(unit) >= 17 and left >= 3 and not unit.resources.get(REND)
        else {}
    )


def check_reset(ctx, unit, frame):
    rogue.check(ctx, unit, 13, group="soulknife")
    choices = reset_options(unit)
    if not choices or frame and frame.option not in choices:
        raise ValueError("没有可用灵能骰恢复的能力")


def reset(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(
        frame, unit, resource=DICE, resource_amount=reset_options(unit)[frame.option]
    )
    unit.resources[frame.option] = 1
    ctx.emit(
        "recovered_resource", frame, owner=unit.id, resource=frame.option, remaining=1
    )
    ctx.finish()


def arcane_slots(rank):
    if rank < 3:
        return {}
    counts = (
        2 if rank == 3 else 3 if rank < 7 else 4,
        0 if rank < 7 else 2 if rank < 10 else 3,
        0 if rank < 13 else 2 if rank < 16 else 3,
        int(rank >= 19),
    )
    return {
        str(index): {"max": count, "remaining": count}
        for index, count in enumerate(counts, 1)
        if count
    }


def pools(key, rank):
    if key == "arcane-trickster" and rank >= 17:
        yield SPELL_THIEF, "法术窃贼", 1, 0
    if key == "soulknife" and rank >= 13:
        yield VEIL, "灵能面纱", 1, 0
        if rank >= 17:
            yield REND, "撕裂心智", 1, 0


PATH_ACTIONS = tuple(
    Action(key, "feature:" + source, check, handler, record)
    for key, source, check, handler, record in (
        (FAST, "thief-3-fast-hands", check_interaction, interaction, CastFrame),
        (JUMP, "thief-3-second-story-work", check_jump, jump, CastFrame),
        (
            HAND,
            "arcane-trickster-3-mage-hand-legerdemain",
            check_hand_position,
            create_hand,
            CastFrame,
        ),
        (
            HAND_MOVE,
            "arcane-trickster-3-mage-hand-legerdemain",
            check_move_hand,
            move_hand,
            CastFrame,
        ),
        (
            HAND_USE,
            "arcane-trickster-3-mage-hand-legerdemain",
            check_remote_interaction,
            remote_interaction,
            CastFrame,
        ),
        (
            BLADE_BONUS,
            "soulknife-3-psychic-blades",
            check_bonus_blade,
            bonus_blade,
            AttackFrame,
        ),
        (
            TELEPORT,
            "soulknife-9-psychic-teleportation",
            check_teleport,
            teleport,
            CastFrame,
        ),
        (VEIL, "soulknife-13-psychic-veil", check_veil, veil, CastFrame),
        (END_VEIL, "soulknife-13-psychic-veil", check_end_veil, end_veil, CastFrame),
        (RESET, "soulknife-3-psionic-power", check_reset, reset, CastFrame),
    )
)
PATH_BUFFS = (Buff(VEILED, "feature:soulknife-13-psychic-veil"),)
