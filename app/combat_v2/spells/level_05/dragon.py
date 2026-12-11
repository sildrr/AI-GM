"""Level 5 spell dragon."""

from __future__ import annotations

from ..level_05.control import save_damage
from ...actions import check_turn
from ...casting import Spell, point_target
from ...effects import save
from ...registry import Action
from ...sorcerer import DRAGON, subclass
from ...state import CastFrame, Creature, Weapon

BREATH = DRAGON + ".breath"
DRAGON_TYPES = frozenset({"acid", "cold", "fire", "lightning", "poison"})


def dragon_target(ctx, frame):
    if (
        frame.targets
        or not frame.option
        or frame.option.removeprefix("companion:") not in DRAGON_TYPES
    ):
        raise ValueError("龙类召唤术需选择五种元素之一")
    unit = ctx.state.creatures[frame.actor_id]
    if frame.option.startswith("companion:") and not subclass(unit, "draconic", 18):
        raise ValueError("只有龙伴特性可选免专注召唤")
    point_target(ctx, frame, 60, free=True)


def dragon(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    kind = frame.option.removeprefix("companion:")
    maximum = 50 + 10 * (frame.slot - 5)
    spirit = Creature(
        id=f"{frame.id}:dragon",
        name="龙类灵魄",
        side=unit.side,
        controller=unit.controller,
        location=frame.point,
        hp=maximum,
        max_hp=maximum,
        ac=14 + frame.slot,
        size=3,
        creature_type="dragon",
        speed=30,
        natural_flight=60,
        swim_speed=30,
        darkvision=60,
        blindsight=30,
        spell_dc=unit.spell_dc,
        damage_resistances=sorted(DRAGON_TYPES),
        summoner=unit.id,
        summon_cast=frame.id,
        summon_rank=frame.slot,
        summon_spell=DRAGON,
        summon_option=kind,
        summon_expires_round=(
            ctx.state.round + 10 if frame.option.startswith("companion:") else None
        ),
        weapons={
            "rend": Weapon(
                id="rend",
                reach=10,
                attack_bonus=unit.spell_attack,
                damage_sides=6,
                damage_bonus=4 + frame.slot,
                damage_type="piercing",
            )
        },
    )
    state = ctx.state
    state.creatures[spirit.id] = spirit
    state.order.insert(state.order.index(unit.id) + 1, spirit.id)
    state.turn_index = state.order.index(unit.id)
    spirit.initiative = unit.initiative
    ctx.emit(
        "summon", frame, target=spirit.id, hp=spirit.hp, initiative=spirit.initiative
    )


def dragon_resists(state, unit, kind):
    return any(
        spirit.hp
        and spirit.summon_spell == DRAGON
        and spirit.summoner == unit.id
        and spirit.summon_option == kind
        for spirit in state.creatures.values()
    )


def breath_zone(ctx, frame):
    from ...area_spells import make_area

    return make_area(ctx, frame, "cone", 30)


def check_breath(ctx, unit, frame):
    check_turn(ctx, unit)
    if (
        unit.summon_spell != DRAGON
        or f"dragon_breath:{unit.id}" in ctx.state.used_this_turn
        or (
            not unit.actions
            and f"summon_attack:{unit.id}" not in ctx.state.used_this_turn
        )
    ):
        raise ValueError("龙类灵魄本回合不能吐息")
    if frame:
        breath_zone(ctx, frame)


def breath(ctx, frame):
    from ...area_spells import area_creatures

    unit = ctx.state.creatures[frame.actor_id]
    marker = f"summon_attack:{unit.id}"
    if marker not in ctx.state.used_this_turn:
        ctx.spend(frame, unit, action="actions")
        ctx.state.used_this_turn.append(marker)
        unit.summon_attacks = unit.summon_rank // 2
    ctx.state.used_this_turn.append(f"dragon_breath:{unit.id}")
    amount = sum(ctx.roll(frame, 6, "dragon_breath") for _ in range(2))
    from ...bard_colleges import evasion_users

    affected = area_creatures(ctx.state, breath_zone(ctx, frame))
    dancers = evasion_users(ctx, frame, affected)
    for target in affected:
        passed = save(ctx, frame, target, "dex", unit.spell_dc)
        damage = (
            (0 if passed else amount // 2)
            if target.id in dancers
            else save_damage(ctx, target, passed, amount, dex=True, frame=frame)
        )
        ctx.damage(
            frame,
            target,
            damage,
            damage_type=unit.summon_option,
        )
    ctx.finish()


ACTIONS = (
    Spell(DRAGON, 5, dragon_target, dragon, concentration=True).action(),
    Action(BREATH, "spell:summon-dragon", check_breath, breath, CastFrame),
)
