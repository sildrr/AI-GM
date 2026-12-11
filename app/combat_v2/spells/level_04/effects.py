"""Level 4 spell effects."""

from __future__ import annotations

from ... import wizard
from ...casting import Spell, point_target, targets
from ...effects import buff, clear_matching, save
from ...geometry import at_distance
from ...metamagic import damage_roll
from ...registry import Buff
from ...state import Creature, Weapon
from ...warlock import level
from ...warlock_patrons import patron

WARD = "spell.death-ward.effect"


def ward(ctx, frame):
    target = targets(ctx, frame, 5, requires_sight=False)[0]
    buff(ctx, frame, target, WARD, seconds=28800)


def death_ward(ctx, frame, target):
    if not any(row.definition_id == WARD for row in target.buff):
        return False
    instance = next(row.instance_id for row in target.buff if row.definition_id == WARD)
    clear_matching(ctx, frame, target, lambda effect: effect.instance_id == instance)
    ctx.emit("death_prevented", frame, target=target.id, rule_id=WARD)
    return True


ABERRATION = "spell.summon-aberration"


def aberrant_target(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    if frame.targets or frame.option not in {
        "beholderkin",
        "slaad",
        "mind-flayer",
        "thrall:beholderkin",
        "thrall:slaad",
        "thrall:mind-flayer",
    }:
        raise ValueError("Choose an aberrant form")
    if independent_summon(frame) and not patron(unit, "great-old-one", 14):
        raise ValueError("Create Thrall is unavailable")
    point_target(ctx, frame, 90, free=True)


def independent_summon(frame):
    return frame.option is not None and frame.option.startswith("thrall:")


def summon_aberration(ctx, frame):
    owner = ctx.state.creatures[frame.actor_id]
    state, rank = ctx.state, frame.slot
    form = frame.option.removeprefix("thrall:")
    hp = 40 + 10 * (rank - 4)
    unit = Creature(
        id=f"{frame.id}:aberration",
        name={"beholderkin": "眼魔裔", "slaad": "史拉蟾", "mind-flayer": "夺心魔灵魄"}[
            form
        ],
        controller=owner.controller,
        side=owner.side,
        location=frame.point,
        hp=hp,
        max_hp=hp,
        temp_hp=(
            max(0, level(owner) + (owner.ability_scores.get("cha", 10) - 10) // 2)
            if independent_summon(frame)
            else 0
        ),
        ac=11 + rank,
        speed=30,
        natural_flight=30 if form == "beholderkin" else 0,
        darkvision=60,
        spell_dc=owner.spell_dc,
        damage_immunities=["psychic"],
        creature_type="aberration",
        summoner=owner.id,
        summon_spell=ABERRATION,
        summon_cast=frame.id,
        summon_rank=rank,
        summon_option=form,
        summon_expires_round=state.round + 10 if independent_summon(frame) else None,
        weapons={
            "aberrant-strike": Weapon(
                id="aberrant-strike",
                mode="ranged" if form == "beholderkin" else "melee",
                reach=150 if form == "beholderkin" else 5,
                attack_bonus=owner.spell_attack,
                damage_sides=10 if form == "slaad" else 8,
                damage_bonus=3 + rank,
                damage_type="slashing" if form == "slaad" else "psychic",
            )
        },
    )
    state.creatures[unit.id] = unit
    state.order.insert(state.order.index(owner.id) + 1, unit.id)
    state.turn_index = state.order.index(owner.id)
    unit.initiative = owner.initiative
    ctx.emit("summon", frame, target=unit.id, hp=unit.hp, initiative=unit.initiative)


def start_aberration_turn(ctx, frame, unit):
    from ...effects import disabled

    if unit.summon_spell != ABERRATION or not unit.hp:
        return
    if unit.summon_option == "slaad":
        ctx.heal(frame, unit, 5)
    elif unit.summon_option == "mind-flayer" and not disabled(unit):
        for target in list(ctx.state.creatures.values()):
            if (
                target is not unit
                and target.id != unit.summoner
                and target.hp
                and not target.banished
                and at_distance(
                    ctx.state,
                    unit.location,
                    target.location,
                    unit.altitude,
                    target.altitude,
                )
                <= 5
                and not save(ctx, frame, target, "wis", unit.spell_dc)
            ):
                amount = sum(ctx.roll(frame, 6, "whispering-aura") for _ in range(2))
                ctx.damage(frame, target, amount, damage_type="psychic")


def blight(ctx, frame):
    owner = ctx.state.creatures[frame.actor_id]
    target = targets(ctx, frame, 30)[0]
    damage = damage_roll(ctx, frame, [8] * (frame.slot + 4), "damage")
    if target.creature_type != "plant" and save(
        ctx, frame, target, "con", owner.spell_dc, spell=True
    ):
        damage //= 2
    ctx.damage(frame, target, damage, damage_type="necrotic", spell=True)


def cast_greater_invisible(ctx, frame):
    for unit in targets(ctx, frame, 5, willing=True, requires_sight=False):
        buff(ctx, frame, unit, wizard.GREATER_INVISIBLE, seconds=60, concentration=True)


ACTIONS = (
    Spell(
        "spell.death-ward",
        4,
        lambda c, f: targets(c, f, 5, requires_sight=False),
        ward,
    ).action(),
    Spell(
        ABERRATION, 4, aberrant_target, summon_aberration, concentration=True
    ).action(),
    Spell("spell.blight", 4, lambda c, f: targets(c, f, 30), blight).action(),
    Spell(
        "spell.greater-invisibility",
        4,
        lambda c, f: targets(c, f, 5, willing=True, requires_sight=False),
        cast_greater_invisible,
        concentration=True,
    ).action(),
)

BUFFS = (Buff(WARD, "spell:death-ward"),)
