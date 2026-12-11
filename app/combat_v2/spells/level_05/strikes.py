"""Weapon-triggered banishment and the sequential strikes of Steel Wind Strike."""

from ...actions import actor_for
from ...casting import Spell, targets
from ...effects import buff, disabled, drop_concentration, has, save
from ...geometry import at_distance, cell_at, open_cell, visible
from ...metamagic import SpellTraits
from ...registry import Buff
from ...rogue_paths import theft
from ...spell_attacks import attack_cast, spell_strike
from ...state import Weapon
from ..level_02.step import teleport

BANISHING = "spell.banishing-smite"
BANISHED = BANISHING + ".banished"
STEEL = "spell.steel-wind-strike"
TRIGGERED_RANKS = {BANISHING: 5}


def banishing_before(ctx, frame, actor, target, weapon, multiplier):
    if (
        frame.spell_weapon
        or weapon.mode != "melee"
        or weapon.kind not in {"weapon", "unarmed"}
    ):
        return None, []
    result = attack_cast(ctx, frame, actor, target, BANISHING, 5)
    if not result or result[1]:
        return None, []
    cast = result[0]
    drop_concentration(ctx, cast, actor)
    theft(ctx, cast, (target,))
    if target.id in cast.rogue_spell_protected:
        return None, []
    return cast, [
        (
            "force",
            sum(ctx.roll(cast, 10, "banishing_smite") for _ in range(5 * multiplier)),
        )
    ]


def banishing_after(ctx, caster, target, cast):
    if not cast or not 0 < target.hp <= 50 or target.banished or disabled(caster):
        return
    if not save(ctx, cast, target, "cha", caster.spell_dc, spell=True):
        drop_concentration(ctx, cast, target)
        buff(ctx, cast, target, BANISHED, seconds=60, concentration=True)
        if has(target, BANISHED):
            caster.concentration = cast.id
            target.banished = True
            ctx.emit("banished", cast, target=target.id)


def landing_allowed(ctx, caster, units, point):
    state = ctx.state
    return (
        cell_at(state, point)
        and open_cell(state, point, caster)
        and visible(state, caster, point)
        and any(
            at_distance(state, point, unit.location, 0, unit.altitude) <= 5
            for unit in units
        )
    )


def steel_targets(ctx, frame):
    caster = actor_for(ctx, frame)
    units = targets(ctx, frame, 30, maximum=5)
    if any(not unit.hp or unit is caster for unit in units):
        raise ValueError("钢风斩需要其他存活目标")
    if frame.point and not landing_allowed(ctx, caster, units, frame.point):
        raise ValueError("传送落点须为任一目标 5 尺内可见的空格")
    return units


def next_strike(ctx, frame):
    caster = actor_for(ctx, frame)
    if disabled(caster):
        return False
    while frame.effect_index < len(frame.targets):
        index = frame.effect_index
        frame.effect_index += 1
        unit = ctx.state.creatures[frame.targets[index]]
        if not unit.hp or unit.banished or unit.id in frame.rogue_spell_protected:
            continue
        weapon = Weapon(
            id=f"{STEEL}:{index}",
            kind="spell",
            reach=30,
            attack_bonus=caster.spell_attack,
            damage_sides=10,
            damage_dice=6,
            damage_type="force",
        )
        spell_strike(ctx, frame, unit, weapon, spell_id=STEEL)
        return True
    units = [ctx.state.creatures[key] for key in frame.targets]
    if frame.point and landing_allowed(ctx, caster, units, frame.point):
        teleport(ctx, frame, caster, frame.point)
    return False


def steel(ctx, frame):
    return not next_strike(ctx, frame)


ACTIONS = (
    Spell(
        STEEL,
        5,
        steel_targets,
        steel,
        verbal=False,
        traits=SpellTraits(attack=True, damage=frozenset({"force"})),
    ).action(),
)
BUFFS = (Buff(BANISHED, "spell:banishing-smite"),)
