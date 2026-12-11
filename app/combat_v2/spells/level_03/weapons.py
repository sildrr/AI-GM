"""Elemental Weapon, Vampiric Touch, and Blinding Smite."""

from ...actions import actor_for, check_turn
from ...casting import Spell, targets
from ...effects import BLINDED, buff, clear_matching, has, save
from ...geometry import separated
from ...metamagic import SpellTraits, continuing_effect
from ...paladin import immune
from ...registry import Action, Buff
from ...spell_attacks import attack_cast, spell_strike
from ...state import CastFrame, DamageDie, Weapon
from .support import ELEMENTS

ELEMENTAL = "spell.elemental-weapon"
INFUSED = ELEMENTAL + ".effect"
VAMPIRIC = "spell.vampiric-touch"
DRAINING = VAMPIRIC + ".effect"
DRAIN = VAMPIRIC + ".drain"
BLINDING = "spell.blinding-smite"
TRIGGERED_RANKS = {BLINDING: 3}


def elemental_target(ctx, frame):
    from ..level_02.weapon import ENCHANTED

    if frame.option not in ELEMENTS or not frame.secondary_target_id:
        raise ValueError("请用 option 选择伤害类型，用 secondary_target_id 选择武器")
    holder = targets(ctx, frame, 5, requires_sight=False)[0] if frame.targets else actor_for(ctx, frame)
    if separated(ctx.state, actor_for(ctx, frame).location, holder.location):
        raise ValueError("武器被地形阻挡")
    key = frame.secondary_target_id
    weapon = holder.weapons.get(key)
    if (
        not weapon
        or weapon.kind != "weapon"
        or weapon.magical
        or key in holder.fighter_unavailable_weapons
        or any(
            effect.definition_id in {ENCHANTED, INFUSED} and effect.option == key
            for effect in holder.buff
        )
    ):
        raise ValueError("请选择触及范围内的非魔法武器")
    return holder


def elemental(ctx, frame):
    holder = elemental_target(ctx, frame)
    count = 1 if frame.slot < 5 else 2 if frame.slot < 7 else 3
    buff(ctx, frame, holder, INFUSED, seconds=3600, concentration=True, option=frame.secondary_target_id, dc=count)
    for effect in holder.buff:
        if effect.definition_id == INFUSED and effect.source_id == frame.actor_id:
            effect.skill = frame.option


def infused_weapon(unit, weapon):
    effect = next((e for e in unit.buff if e.definition_id == INFUSED and e.option == weapon.id), None)
    if not effect:
        return weapon
    return weapon.model_copy(update={
        "magical": True, "attack_bonus": weapon.attack_bonus + effect.dc,
        "bonus_damage": [*weapon.bonus_damage, *[DamageDie(sides=4, damage_type=effect.skill) for _ in range(effect.dc)]],
    })


def touch_target(ctx, frame):
    unit = targets(ctx, frame, 5, requires_sight=False)[0]
    caster = actor_for(ctx, frame)
    if unit is caster or not unit.hp or separated(ctx.state, caster.location, unit.location):
        raise ValueError("吸血鬼之触需要触及范围内的生物")
    return unit


def strike(ctx, frame, target):
    caster = actor_for(ctx, frame)
    weapon = Weapon(id=VAMPIRIC, kind="spell", damage_type="necrotic",
                    attack_bonus=caster.spell_attack, damage_dice=frame.slot, damage_sides=6)
    spell_strike(ctx, frame, target, weapon, spell_id=VAMPIRIC)


def vampiric(ctx, frame):
    caster = actor_for(ctx, frame)
    target = touch_target(ctx, frame)
    buff(ctx, frame, caster, DRAINING, seconds=60, concentration=True)
    strike(ctx, frame, target)
    return False


def vampiric_heal(ctx, frame, caster, damage):
    if frame.spell_id == VAMPIRIC and caster.hp and damage >= 2:
        ctx.heal(frame, caster, damage // 2)


def check_drain(ctx, unit, frame):
    check_turn(ctx, unit)
    if unit.actions <= unit.fighter_surge_actions or not has(unit, DRAINING):
        raise ValueError("需要维持吸血鬼之触并使用一个魔法动作")
    if frame:
        touch_target(ctx, frame)


def drain(ctx, frame):
    if frame.stage == "complete":
        ctx.finish()
        return
    unit = actor_for(ctx, frame)
    ctx.spend(frame, unit, action="actions", magic=True)
    frame.slot = next(e.spell_rank for e in unit.buff if e.definition_id == DRAINING)
    frame.spell_id = VAMPIRIC
    strike(ctx, frame, touch_target(ctx, frame))


def blinding_before(ctx, frame, actor, target, weapon, multiplier):
    from ...rogue_paths import theft

    if frame.spell_weapon or weapon.mode != "melee" or weapon.kind not in {"weapon", "unarmed"}:
        return None, []
    result = attack_cast(ctx, frame, actor, target, BLINDING, 3)
    if not result or result[1]:
        return None, []
    cast = result[0]
    theft(ctx, cast, (target,))
    if target.id in cast.rogue_spell_protected:
        return None, []
    return cast, [("radiant", sum(ctx.roll(cast, 8, "blinding_smite") for _ in range(cast.slot * multiplier)))]


def blinding_after(ctx, caster, target, cast):
    if cast and target.hp and not immune(ctx.state, target, "blinded"):
        buff(ctx, cast, target, BLINDED, seconds=60, dc=caster.spell_dc)


def end_turn(ctx, frame, unit):
    for effect in list(unit.buff):
        if effect.spell_id == BLINDING and unit.hp and save(
            ctx, continuing_effect(frame, effect), unit, "con", effect.dc,
            condition="blinded", spell=True,
        ):
            clear_matching(ctx, frame, unit, lambda e: e.instance_id == effect.instance_id)


ACTIONS = (
    Spell(ELEMENTAL, 3, elemental_target, elemental, concentration=True,
          traits=SpellTraits(range_kind="touch", duration=3600)).action(),
    Spell(VAMPIRIC, 3, touch_target, vampiric, concentration=True,
          traits=SpellTraits(range_kind="self", damage=frozenset({"necrotic"}), attack=True, duration=60)).action(),
    Action(DRAIN, "spell:vampiric-touch", check_drain, drain, CastFrame),
)
BUFFS = (Buff(INFUSED, "spell:elemental-weapon"), Buff(DRAINING, "spell:vampiric-touch"))
