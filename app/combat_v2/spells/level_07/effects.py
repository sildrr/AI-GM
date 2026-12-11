"""Level 7 spell effects."""

from __future__ import annotations

from ...casting import Spell, allocated_targets, targets
from ...effects import buff, save
from ...geometry import open_cell
from ...metamagic import damage_roll
from ...registry import Buff
from ...state import Creature, Weapon

ZOMBIFY = "spell.finger-of-death.zombify"


def finger_of_death(ctx, frame):
    owner = ctx.state.creatures[frame.actor_id]
    target = targets(ctx, frame, 60)[0]
    damage = 30 + damage_roll(ctx, frame, [8] * 7, "damage")
    if save(ctx, frame, target, "con", owner.spell_dc, spell=True):
        damage //= 2
    ctx.damage(frame, target, damage, damage_type="necrotic", spell=True)
    if (
        target.creature_type == "humanoid"
        and not target.hp
        and (target.dead or target.side != "party")
    ):
        buff(ctx, frame, target, ZOMBIFY)
        target.buff[-1].expires_round = ctx.state.round + 1


def raise_zombie(ctx, frame, source, corpse):
    if corpse.hp:
        return
    from ...geometry import distance

    free = [
        tile.location for tile in ctx.state.cells if open_cell(ctx.state, tile.location)
    ]
    if not free:
        return
    location = min(
        free,
        key=lambda tile: (distance(ctx.state, corpse.location, tile), tile.y, tile.x),
    )
    unit = Creature(
        id=f"{frame.id}:zombie:{corpse.id}",
        name=f"丧尸（{corpse.name}）",
        controller=source.controller,
        side=source.side,
        location=location,
        hp=15,
        max_hp=15,
        ac=8,
        speed=20,
        darkvision=60,
        creature_type="undead",
        damage_immunities=["poison"],
        condition_immunities=["poisoned"],
        summoner=source.id,
        summon_cast=frame.id,
        initiative=source.initiative,
        weapons={
            "slam": Weapon(
                id="slam",
                attack_bonus=3,
                damage_sides=6,
                damage_bonus=1,
                damage_type="bludgeoning",
            )
        },
    )
    ctx.state.creatures[unit.id] = unit
    ctx.state.order.insert(ctx.state.order.index(source.id) + 1, unit.id)
    ctx.emit("summon", frame, target=unit.id, hp=unit.hp)


def fortify_targets(ctx, frame):
    return allocated_targets(ctx, frame, maximum=6, total=120, exact=True)


def fortify(ctx, frame):
    from ...rogue_paths import spell_blocked

    for unit in fortify_targets(ctx, frame):
        if not spell_blocked(ctx, frame, unit):
            ctx.grant_temp_hp(frame, unit, frame.allocations[unit.id])


ACTIONS = (
    Spell("spell.power-word-fortify", 7, fortify_targets, fortify).action(),
    Spell(
        "spell.finger-of-death", 7, lambda c, f: targets(c, f, 60), finger_of_death
    ).action(),
)

BUFFS = (Buff(ZOMBIFY, "spell:finger-of-death"),)


DIVINE = "spell.divine-word"
REGEN = "spell.regenerate"
REGEN_EFFECT = REGEN + ".effect"


def divine_targets(ctx, frame):
    return targets(
        ctx, frame, 30, maximum=len(ctx.state.creatures), requires_sight=False
    )


def divine_word(ctx, frame):
    from ...effects import BLINDED, drop_concentration
    from ...paladin import immune
    from ...rogue_paths import spell_blocked

    caster = ctx.state.creatures[frame.actor_id]
    for target in divine_targets(ctx, frame):
        if spell_blocked(ctx, frame, target) or save(
            ctx, frame, target, "cha", caster.spell_dc, spell=True
        ):
            continue
        if target.hp <= 20:
            target.hp = target.temp_hp = 0
            target.dead, target.stable = True, False
            target.died_round = ctx.state.round
            drop_concentration(ctx, frame, target)
            ctx.emit("death", frame, target=target.id)
            continue
        if target.creature_type in {"celestial", "elemental", "fey", "fiend"}:
            drop_concentration(ctx, frame, target)
            target.banished = True
            ctx.emit("banished", frame, target=target.id)
            continue
        seconds = 3600 if target.hp <= 30 else 600 if target.hp <= 40 else 60
        conditions = [("deafened", "condition.deafened")]
        if target.hp <= 40:
            conditions.append(("blinded", BLINDED))
        if target.hp <= 30:
            conditions.append(("stunned", "condition.stunned"))
        for condition, key in conditions if target.hp <= 50 else ():
            if not immune(ctx.state, target, condition):
                buff(ctx, frame, target, key, seconds=seconds)
                if condition == "stunned":
                    drop_concentration(ctx, frame, target)


def regen_target(ctx, frame):
    from ...geometry import separated
    from ...spell_casting_time import check_long_cast

    unit = targets(ctx, frame, 5, requires_sight=False)[0]
    caster = ctx.state.creatures[frame.actor_id]
    if unit.dead or separated(ctx.state, caster.location, unit.location):
        raise ValueError("再生术需要可触及的存活目标")
    check_long_cast(ctx, frame, REGEN)
    return unit


def regenerate(ctx, frame):
    from ...spell_casting_time import complete_cast

    target = regen_target(ctx, frame)
    if complete_cast(ctx, frame, REGEN, 10):
        ctx.heal(frame, target, 15 + damage_roll(ctx, frame, [8] * 4, "regenerate"))
        buff(ctx, frame, target, REGEN_EFFECT, seconds=3600)


def regeneration(ctx, frame, unit):
    from ...effects import has
    from ...metamagic import continuing_effect

    if has(unit, REGEN_EFFECT):
        effect = next(e for e in unit.buff if e.definition_id == REGEN_EFFECT)
        ctx.heal(continuing_effect(frame, effect), unit, 1)


ACTIONS += (
    Spell(DIVINE, 7, divine_targets, divine_word, bonus=True).action(),
    Spell(REGEN, 7, regen_target, regenerate, long_cast=True, heals=True).action(),
)
BUFFS += (Buff(REGEN_EFFECT, "spell:regenerate"),)
