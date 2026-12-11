"""Shared creature templates and placement for spirit summons."""

from __future__ import annotations

from . import wizard
from .casting import point_target
from .effects import trigger_zones
from .state import Creature, Weapon
from .wizard import PHANTASMAL

SUMMON_BEAST = "spell.summon-beast"
SUMMON_FEY = "spell.summon-fey"
SUMMONS = {
    SUMMON_BEAST: (2, {"air", "land", "water"}),
    SUMMON_FEY: (3, {"fuming", "mirthful", "tricksy"}),
}


def summon_option(frame):
    return (frame.option or "").removeprefix("phantasmal:")


def is_phantasmal(frame):
    return bool(frame.payment and frame.payment.startswith(PHANTASMAL)) or (
        frame.option or ""
    ).startswith("phantasmal:")


def summon_target(ctx, frame, spell_id):
    caster = ctx.state.creatures[frame.actor_id]
    if frame.targets or summon_option(frame) not in SUMMONS[spell_id][1]:
        raise ValueError("Choose a valid kind of spirit")
    if is_phantasmal(frame) and not wizard.school(caster, "illusionist", 6):
        raise ValueError("Phantasmal Creatures is unavailable")
    point_target(ctx, frame, 150 if is_phantasmal(frame) else 90, free=True)


def summon_spirit(ctx, frame):
    caster = ctx.state.creatures[frame.actor_id]
    rank = frame.slot
    beast = frame.spell_id == SUMMON_BEAST
    option = summon_option(frame)
    if beast:
        maximum = (20 if option == "air" else 30) + 5 * (rank - 2)
        speed = 30
        weapon = Weapon(
            id="rend",
            attack_bonus=caster.spell_attack,
            damage_sides=8,
            damage_bonus=4 + rank,
            damage_type="piercing",
            pack_tactics=option != "air",
        )
    else:
        maximum = 30 + 10 * (rank - 3)
        speed = 30
        weapon = Weapon(
            id="fey-blade",
            attack_bonus=caster.spell_attack,
            damage_dice=2,
            damage_sides=6,
            damage_bonus=3 + rank,
            damage_type="force",
        )
    hp = (
        maximum // 2
        if frame.payment and frame.payment.startswith(PHANTASMAL)
        else maximum
    )
    unit = Creature(
        id=f"{frame.id}:spirit",
        name="野兽灵魄" if beast else "妖精灵魄",
        controller=caster.controller,
        side=caster.side,
        location=frame.point,
        hp=hp,
        max_hp=hp,
        ac=(11 if beast else 12) + rank,
        speed=speed,
        movement=speed,
        natural_flight=(60 if option == "air" else 0) if beast else 30,
        flyby=beast and option == "air",
        swim_speed=30 if beast and option == "water" else 0,
        condition_immunities=[] if beast else ["charmed"],
        size=1,
        darkvision=60,
        creature_type="beast" if beast else "fey",
        ability_scores=(
            {"str": 18, "dex": 11, "con": 16, "int": 4, "wis": 14, "cha": 5}
            if beast
            else {"str": 13, "dex": 16, "con": 14, "int": 14, "wis": 11, "cha": 16}
        ),
        initiative=caster.initiative,
        summoner=caster.id,
        summon_spell=frame.spell_id,
        summon_illusory=is_phantasmal(frame),
        summon_cast=frame.id,
        summon_rank=rank,
        summon_option=option,
        summon_expires_round=ctx.state.round + 10 if frame.independent_summon else None,
        spell_dc=caster.spell_dc,
        weapons={weapon.id: weapon},
    )
    install_spirit(ctx, frame, caster, unit)


def install_spirit(ctx, frame, caster, unit):
    current = ctx.state.current.id
    ctx.state.creatures[unit.id] = unit
    ctx.state.order.insert(ctx.state.order.index(caster.id) + 1, unit.id)
    ctx.state.turn_index = ctx.state.order.index(current)
    ctx.emit("summon", frame, target=unit.id, phantasmal=unit.summon_illusory, hp=unit.hp)
    trigger_zones(ctx, frame, unit)
