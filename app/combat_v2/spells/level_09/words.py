"""Level 9 spell words."""

from __future__ import annotations

from ...casting import Spell, allocated_targets, targets
from ...d20 import ask
from ...geometry import sees_creature
from ...metamagic import damage_roll

HEAL = "spell.power-word-heal"
KILL = "spell.power-word-kill"


def words_targets(ctx, frame):
    from ...bard import level
    from ...geometry import at_distance

    caster = ctx.state.creatures[frame.actor_id]
    if len(frame.targets) == 1:
        return targets(ctx, frame, 60)
    if (
        len(frame.targets) != 2
        or level(caster) < 20
        or frame.targets[0] == frame.targets[1]
    ):
        raise ValueError("只有创生圣言可以指定两个不同目标")
    primary = targets(
        ctx, frame.model_copy(update={"targets": [frame.targets[0]]}), 60
    )[0]
    secondary = ctx.state.creatures.get(frame.targets[1])
    if (
        not secondary
        or secondary.banished
        or not sees_creature(ctx.state, caster, secondary)
        or (
            at_distance(
                ctx.state,
                primary.location,
                secondary.location,
                primary.altitude,
                secondary.altitude,
            )
            > 10
        )
    ):
        raise ValueError("第二目标须可见且在第一目标10尺内")
    return [primary, secondary]


def power_heal(ctx, frame):
    from ...monk import cleanse

    for target in words_targets(ctx, frame):
        if target.dead:
            continue
        ctx.heal(frame, target, target.max_hp)
        for condition in ("charmed", "frightened", "paralyzed", "poisoned", "stunned"):
            cleanse(ctx, frame, target, condition)
        if (
            target.prone
            and target.reactions
            and ctx.journal
            and ask(ctx, frame, target, HEAL, target, "stand")
        ):
            ctx.spend(frame, target, action="reactions")
            target.prone = False
            ctx.emit("stood_up", frame, target=target.id, cost=0)


def word_kill_targets(ctx, frame):
    return words_targets(ctx, frame)


def word_kill(ctx, frame):
    for target in word_kill_targets(ctx, frame):
        kill_target(ctx, frame, target)


def kill_target(ctx, frame, target):
    from ...effects import drop_concentration
    from ...rogue_paths import spell_blocked

    if spell_blocked(ctx, frame, target):
        return
    if target.hp <= 100:
        from ..level_04.effects import death_ward

        if death_ward(ctx, frame, target):
            return
        target.hp = target.temp_hp = 0
        target.dead = True
        target.died_round = ctx.state.round
        target.stable = False
        drop_concentration(ctx, frame, target)
        ctx.emit("instant_death", frame, target=target.id)
    else:
        ctx.damage(
            frame,
            target,
            damage_roll(ctx, frame, [12] * 12, "damage"),
            damage_type="psychic",
            spell=True,
        )


def mass_heal_targets(ctx, frame):
    return allocated_targets(ctx, frame, maximum=len(ctx.state.creatures), total=700)


def mass_heal(ctx, frame):
    from ...monk import cleanse
    from ...rogue_paths import spell_blocked

    for unit in mass_heal_targets(ctx, frame):
        if spell_blocked(ctx, frame, unit):
            continue
        ctx.heal(frame, unit, frame.allocations[unit.id])
        for condition in ("blinded", "deafened", "poisoned"):
            cleanse(ctx, frame, unit, condition)


ACTIONS = (
    Spell("spell.mass-heal", 9, mass_heal_targets, mass_heal, heals=True).action(),
    Spell(HEAL, 9, words_targets, power_heal, heals=True).action(),
    Spell("spell.power-word-kill", 9, word_kill_targets, word_kill).action(),
)
