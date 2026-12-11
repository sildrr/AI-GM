"""Optional Battle Master maneuvers from D&D: World of Warcraft."""

from functools import partial

from . import fighter
from .actions import actor_for, combat_weapons, nearby
from .spells.level_02.areas import cuts_sound, silenced
from .d20 import ask
from .effects import buff, clear_matching, disabled, save, trigger_zones
from .geometry import at_distance, cell_at, open_cell, sees_creature, separated
from .registry import Action, Buff
from .state import CastFrame

NAMES = {
    "battle_shout": ("战斗怒吼", "Battle Shout", "active"),
    "demoralizing_shout": ("挫志怒吼", "Demoralizing Shout", "active"),
    "heroic_leap": ("英勇飞跃", "Heroic Leap", "active"),
    "mortal_strike": ("致死打击", "Mortal Strike", "hit"),
    "warding_maneuver": ("守护战技", "Warding Maneuver", "reaction"),
}
BATTLE_SHOUT = "fighter.battle_master.battle_shout.damage"
DEMORALIZED = "fighter.battle_master.demoralizing_shout.damage"
MORTAL = "fighter.battle_master.mortal_strike.no_heal"
WARDING = "fighter.battle_master.warding_maneuver"


def source(key):
    return "feature:wow-option-" + key.replace("_", "-")


def check_leap(ctx, unit, frame):
    point = frame.point
    if (
        not point
        or point == unit.location
        or unit.altitude
        or unit.prone
        or not cell_at(ctx.state, point)
        or not open_cell(ctx.state, point, unit)
        or separated(ctx.state, unit.location, point, movement=True)
        or at_distance(ctx.state, unit.location, point)
        > unit.ability_scores.get("str", 10)
    ):
        raise ValueError("英勇飞跃需要力量值尺数内的可达空格")


def check_active(ctx, unit, frame, *, key):
    from .fighter_maneuvers import check_active as check_maneuver

    check_maneuver(ctx, unit, frame, key=key)
    if key == "heroic_leap":
        if frame:
            check_leap(ctx, unit, frame)
    elif silenced(ctx.state, unit):
        raise ValueError("沉默区域内无法发动怒吼")


def shout(ctx, frame, unit, key, sides):
    cheering = key == "battle_shout"
    for target in ctx.state.creatures.values():
        if (
            target is unit
            or not target.hp
            or target.banished
            or ctx.state.allied(target, unit) != cheering
            or not nearby(ctx, unit, target, 30)
            or cuts_sound(ctx.state, unit, target)
        ):
            continue
        buff(
            ctx,
            frame,
            target,
            BATTLE_SHOUT if cheering else DEMORALIZED,
            dc=sides,
            until_next_source_end=not cheering,
        )


def leap(ctx, frame, unit, key, sides):
    from .fighter_maneuvers import maneuver_dc

    previous = unit.location
    unit.location = frame.point
    ctx.emit("maneuver_leap", frame, owner=unit.id, point=frame.point.model_dump())
    trigger_zones(ctx, frame, unit, previous=(previous, unit.altitude))
    amount = ctx.roll(frame, sides, key)
    for creature in ctx.state.creatures.values():
        if (
            creature is not unit
            and creature.hp
            and not creature.banished
            and nearby(ctx, unit, creature)
        ):
            resisted = save(ctx, frame, creature, "str", maneuver_dc(unit))
            ctx.damage(
                frame,
                creature,
                amount // 2 if resisted else amount,
                damage_type="bludgeoning",
            )


def apply_active(ctx, frame, *, key):
    from .fighter_maneuvers import pay

    unit = actor_for(ctx, frame)
    ctx.spend(frame, unit, action="bonus_actions")
    sides = pay(ctx, frame, unit, key)
    if key == "heroic_leap":
        leap(ctx, frame, unit, key, sides)
    else:
        shout(ctx, frame, unit, key, sides)
    ctx.finish()


def consume(ctx, frame, unit, key, predicate=lambda row: True):
    effects = [e for e in unit.buff if e.definition_id == key and predicate(e)]
    if not effects:
        return None
    clear_matching(ctx, frame, unit, lambda row: row in effects)
    return max(e.dc for e in effects)


def shouted_damage(ctx, frame, unit, weapon):
    if weapon.mode == "melee" and (sides := consume(ctx, frame, unit, BATTLE_SHOUT)):
        frame.extra_damage.append(sides)


def demoralized_damage(ctx, frame, source_unit, target, parts):
    from .state import AttackFrame

    if (
        not source_unit
        or not isinstance(frame, AttackFrame)
        or not frame.hit
        or frame.target_id != target.id
    ):
        return
    weapon = frame.spell_weapon or combat_weapons(source_unit).get(frame.weapon_id)
    if not weapon or weapon.mode != "melee" or not any(parts.values()):
        return
    if sides := consume(
        ctx, frame, source_unit, DEMORALIZED, lambda e: e.source_id != target.id
    ):
        remaining = ctx.roll(frame, sides, DEMORALIZED)
        for kind, amount in parts.items():
            reduced = min(max(0, amount), remaining)
            parts[kind] -= reduced
            remaining -= reduced
            if remaining == 0:
                break


def warding(ctx, frame, target):
    from .fighter_maneuvers import affordable, known, pay

    if not frame.hit or not ctx.journal:
        return
    for owner in ctx.state.creatures.values():
        if (
            not known(owner, "warding_maneuver")
            or not affordable(ctx, owner)
            or not owner.reactions
            or disabled(owner)
            or not nearby(ctx, owner, target)
            or not sees_creature(ctx.state, owner, target)
            or not (
                owner.shield_worn
                or any(
                    w.mode == "melee" and w.kind == "weapon"
                    for w in combat_weapons(owner).values()
                )
            )
            or owner.id == frame.actor_id
            and frame.fighter_maneuver
        ):
            continue
        if ask(ctx, frame, owner, WARDING, target, "hit"):
            ctx.spend(frame, owner, action="reactions")
            frame.attack_ac_bonus += ctx.roll(
                frame, pay(ctx, frame, owner, "warding_maneuver"), WARDING
            )
            frame.fighter_warded = True
            if owner.id == frame.actor_id:
                frame.fighter_maneuver = "warding_maneuver"
            ctx.adjudicate(frame)
            return


def mortal_strike(ctx, frame, target):
    buff(ctx, frame, target, MORTAL, until_next_source_end=True)


EXPANSION_ACTIONS = tuple(
    Action(
        "fighter.battle_master." + key,
        source(key),
        partial(check_active, key=key),
        partial(apply_active, key=key),
        CastFrame,
    )
    for key, (_, _, timing) in NAMES.items()
    if timing == "active"
)
EXPANSION_BUFFS = (
    Buff(BATTLE_SHOUT, source("battle_shout")),
    Buff(DEMORALIZED, source("demoralizing_shout")),
    Buff(MORTAL, source("mortal_strike")),
)
