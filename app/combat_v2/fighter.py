"""Fighter action economy, Champion and Eldritch Knight."""

from .actions import actor_for, check_turn, movement_routes
from .d20 import ask
from .effects import buff, clear_matching, disabled, speed
from .geometry import at_distance
from .healing_features import SECOND_WIND
from .registry import Action, Buff
from .state import CastFrame

SURGE = "fighter.action_surge"
MIND = "fighter.tactical_mind"
SHIFT = "fighter.tactical_shift"
INDOMITABLE = "fighter.indomitable"
STUDIED = "fighter.studied_attacks"
CRITICAL = "fighter.champion.improved_critical"
ATHLETE = "fighter.champion.remarkable_athlete"
HEROIC = "fighter.champion.heroic_inspiration"
WAR_MAGIC = "fighter.eldritch_knight.war_magic"
STRIKE = "fighter.eldritch_knight.eldritch_strike"
CHARGE = "fighter.eldritch_knight.arcane_charge"
BOND = "fighter.eldritch_knight.summon_bonded_weapon"
TACTICAL_MASTERIES = {"sap", "push", "slow"}


def level(unit):
    return unit.classes.get("fighter", 0)


def subclass(unit, branch, rank=3):
    return unit.fighter_subclass == branch and level(unit) >= rank


def modifier(unit, ability):
    return (unit.ability_scores.get(ability, 10) - 10) // 2


def attack_count(unit):
    rank = level(unit)
    return 1 + sum(rank >= threshold for threshold in (5, 11, 20))


def use_attack(ctx, frame, unit, count=1):
    if unit.fighter_attacks < count:
        if unit.fighter_attacks or not unit.actions or attack_count(unit) < count:
            raise ValueError("当前攻击动作的剩余攻击次数不足")
        ctx.spend(frame, unit, action="actions")
        unit.fighter_attacks = attack_count(unit)
        unit.fighter_war_magic = False
    unit.fighter_attacks -= count


def war_magic_cost(unit, spell):
    rank = spell.rank
    if (
        subclass(unit, "eldritch-knight", 7 if rank == 0 else 18)
        and not spell.bonus
        and not spell.long_cast
        and spell.id in unit.fighter_spells
        and rank <= 2
    ):
        count = 1 if rank == 0 else 2
        if unit.fighter_attacks:
            if not unit.fighter_war_magic and unit.fighter_attacks >= count:
                return count
        elif unit.actions and attack_count(unit) >= count:
            return count
    return 0


def magic_actions(unit):
    return max(0, unit.actions - unit.fighter_surge_actions)


def check_surge(ctx, unit, frame):
    from .spells.level_02.step import misty_points

    check_turn(ctx, unit)
    if level(unit) < 2 or not unit.resources.get(SURGE) or surge_used(ctx, unit):
        raise ValueError("动作如潮本回合不可用")
    if (
        frame
        and frame.point
        and (
            not subclass(unit, "eldritch-knight", 15)
            or frame.point not in misty_points(ctx, unit)
        )
    ):
        raise ValueError("奥能冲锋需要选择 30 尺内可见空格")


def surge_used(ctx, unit):
    return f"{SURGE}:{unit.id}" in ctx.state.used_this_turn


def surge(ctx, frame):
    unit = actor_for(ctx, frame)
    ctx.spend(frame, unit, resource=SURGE)
    unit.actions += 1
    unit.fighter_surge_actions += 1
    unit.fighter_charge_ready = subclass(unit, "eldritch-knight", 15)
    ctx.state.used_this_turn.append(f"{SURGE}:{unit.id}")
    ctx.emit("action_surge", frame, owner=unit.id, actions=unit.actions)
    if frame.point:
        charge(ctx, frame)
    else:
        ctx.finish()


def check_charge(ctx, unit, frame):
    from .spells.level_02.step import misty_points

    check_turn(ctx, unit)
    if not subclass(unit, "eldritch-knight", 15) or not unit.fighter_charge_ready:
        raise ValueError("本回合没有可用的奥能冲锋")
    if frame and (
        frame.point not in misty_points(ctx, unit) or unit.fighter_surge_actions
    ):
        raise ValueError("先用动作如潮的额外动作，或在发动时指定传送")


def charge(ctx, frame):
    from .spells.level_02.step import teleport

    unit = actor_for(ctx, frame)
    unit.fighter_charge_ready = False
    teleport(ctx, frame, unit, frame.point)
    ctx.finish()


def free_move(ctx, frame, unit, distance, key, *, provoke_except=None):
    from .paladin import fear_sources

    if not ctx.journal or disabled(unit):
        return
    sources = fear_sources(ctx.state, unit)

    def allowed(a, b):
        return all(
            at_distance(ctx.state, b, source.location, unit.altitude, source.altitude)
            >= at_distance(
                ctx.state, a, source.location, unit.altitude, source.altitude
            )
            for source in sources
        )

    routes = {
        f"{x},{y}": path
        for (x, y), (_, path) in movement_routes(
            ctx.state, unit, distance, can_step=allowed
        ).items()
    }
    if routes and (
        choice := ask(ctx, frame, unit, key, unit, "destination", target_ids=routes)
    ):
        from .state import MoveFrame

        ctx.state.reaction_moves.append(
            MoveFrame(
                id=f"{frame.id}:{key}",
                actor_id=unit.id,
                path=routes[choice],
                free_movement=distance,
                ignored_opportunity=(
                    [provoke_except] if provoke_except else list(ctx.state.order)
                ),
            )
        )


def tactical_mind(ctx, frame, unit, total, dc):
    if (
        total < dc
        and level(unit) >= 2
        and unit.resources.get(SECOND_WIND)
        and ctx.journal
        and ask(ctx, frame, unit, MIND, unit, "failed-check")
    ):
        total += ctx.roll(frame, 10, MIND)
        if total >= dc:
            ctx.spend(frame, unit, resource=SECOND_WIND)
    return total


def indomitable(ctx, frame, unit, ability):
    if (
        level(unit) >= 9
        and unit.resources.get(INDOMITABLE)
        and ctx.journal
        and ask(ctx, frame, unit, INDOMITABLE, unit, f"save:{ability}")
    ):
        ctx.spend(frame, unit, resource=INDOMITABLE)
        return level(unit)
    return 0


def critical_threshold(unit, weapon):
    if weapon.kind in {"weapon", "unarmed"} and (
        subclass(unit, "champion") or CRITICAL in unit.feature
    ):
        return 18 if level(unit) >= 15 else 19
    return 20


def heroic_reroll(ctx, frame, unit, sides, value, purpose):
    if not unit.heroic_inspiration or not ctx.journal:
        return value
    if ask(ctx, frame, unit, HEROIC, unit, purpose, option=str(value)):
        unit.heroic_inspiration = False
        return ctx.roll(frame, sides, "heroic-inspiration")
    return value


def start_turn(ctx, frame, unit):
    if subclass(unit, "champion", 10) and not unit.dead:
        if not unit.heroic_inspiration:
            ctx.emit("heroic_inspiration", frame, owner=unit.id)
        unit.heroic_inspiration = True
    if subclass(unit, "champion", 18) and 0 < unit.hp <= unit.max_hp // 2:
        ctx.heal(frame, unit, max(0, 5 + modifier(unit, "con")))


def consume_mark(ctx, frame, owner, target, key):
    if not any(e.definition_id == key and e.source_id == owner.id for e in target.buff):
        return False
    clear_matching(
        ctx, frame, target, lambda e: e.definition_id == key and e.source_id == owner.id
    )
    return True


def weapon_hit(ctx, frame, actor, target, weapon):
    if (
        not frame.spell_weapon
        and weapon.kind == "weapon"
        and subclass(actor, "eldritch-knight", 10)
        and target.hp
    ):
        buff(ctx, frame, target, STRIKE, until_next_source_end=True)


def after_attack(ctx, frame, actor, target, weapon):
    if not frame.hit and level(actor) >= 13 and target.hp:
        buff(ctx, frame, target, STUDIED, until_next_source_end=True)
    if (
        frame.hit
        and frame.critical
        and subclass(actor, "champion")
        and not frame.spell_weapon
    ):
        free_move(ctx, frame, actor, speed(actor) // 2, ATHLETE)


def check_bond(ctx, unit, frame):
    from .equipment import can_take_weapon

    check_turn(ctx, unit)
    options = {
        key
        for key in unit.fighter_bonds
        if key in unit.weapons and key in unit.fighter_unavailable_weapons
        and can_take_weapon(unit, unit.weapons[key])
    }
    if (
        not subclass(unit, "eldritch-knight")
        or not unit.bonus_actions
        or not options
        or frame
        and frame.option not in options
    ):
        raise ValueError("没有可召回的联结武器")


def summon_bond(ctx, frame):
    unit = actor_for(ctx, frame)
    ctx.spend(frame, unit, action="bonus_actions")
    restore_weapon(ctx, frame, unit, frame.option)
    ctx.emit("bonded_weapon_summoned", frame, owner=unit.id, weapon=frame.option)
    ctx.finish()


def restore_weapon(ctx, frame, unit, weapon):
    from .equipment import take_weapon

    unit.fighter_unavailable_weapons.remove(weapon)
    take_weapon(unit, unit.weapons[weapon])
    dropped = next(
        (
            obj.id
            for obj in ctx.state.objects.values()
            if obj.weapon_owner == unit.id and obj.weapon_key == weapon
        ),
        None,
    )
    if dropped:
        del ctx.state.objects[dropped]


def sheet_counters(rank, branch):
    yield SECOND_WIND, "fighter.second_wind"
    if rank >= 2:
        yield SURGE, "fighter.action_surge"
    if rank >= 9:
        yield INDOMITABLE, "fighter.indomitable"
    if rank >= 3 and branch == "battle-master":
        from .fighter_maneuvers import KNOW, SUPERIORITY

        yield SUPERIORITY, "battle.superiority"
        if rank >= 7:
            yield KNOW, "battle.knowledge"
    if rank >= 3 and branch == "psi-warrior":
        from .fighter_psi import BULWARK_POOL, ENERGY, LEAP_POOL, MASTER_POOL, MOVE_POOL

        yield ENERGY, ENERGY
        yield MOVE_POOL, MOVE_POOL
        if rank >= 7:
            yield LEAP_POOL, LEAP_POOL
        if rank >= 15:
            yield BULWARK_POOL, BULWARK_POOL
        if rank >= 18:
            yield MASTER_POOL, MASTER_POOL


FIGHTER_ACTIONS = (
    Action(SURGE, "feature:fighter-2-action-surge", check_surge, surge, CastFrame),
    Action(
        CHARGE,
        "feature:eldritch-knight-15-arcane-charge",
        check_charge,
        charge,
        CastFrame,
    ),
    Action(
        BOND, "feature:eldritch-knight-3-war-bond", check_bond, summon_bond, CastFrame
    ),
)
FIGHTER_BUFFS = (
    Buff(STUDIED, "feature:fighter-13-studied-attacks"),
    Buff(STRIKE, "feature:eldritch-knight-10-eldritch-strike"),
)
