"""Shared battle control and saving throws for the two Dominate spells."""

from .effects import buff, clear_matching, disabled, save
from .metamagic import continuing_effect

PERSON = "spell.dominate-person"
MONSTER = "spell.dominate-monster"
DOMINATED = PERSON + ".charmed"
MONSTER_DOMINATED = MONSTER + ".charmed"
EFFECTS = {PERSON: DOMINATED, MONSTER: MONSTER_DOMINATED}
CHARM_EFFECTS = frozenset(EFFECTS.values())
DURATION = {
    PERSON: {5: 60, 6: 600, 7: 3600, 8: 28800, 9: 28800},
    MONSTER: {8: 3600, 9: 28800},
}


def target(ctx, frame, *, humanoid=False):
    from .casting import targets

    unit = targets(ctx, frame, 60)[0]
    if not unit.hp or (humanoid and unit.creature_type != "humanoid"):
        raise ValueError(
            "人类支配术需要存活的类人生物" if humanoid else "怪物支配术需要存活的生物"
        )
    return unit


def cast(ctx, frame):
    from .paladin import immune

    caster = ctx.state.creatures[frame.actor_id]
    unit = target(ctx, frame, humanoid=frame.spell_id == PERSON)
    if immune(ctx.state, unit, "charmed") or save(
        ctx,
        frame,
        unit,
        "wis",
        caster.spell_dc,
        advantage=not ctx.state.allied(unit, caster),
        spell=True,
        condition="charmed",
    ):
        return
    seconds = DURATION[frame.spell_id][frame.slot]
    buff(
        ctx,
        frame,
        unit,
        EFFECTS[frame.spell_id],
        seconds=seconds,
        concentration=True,
        dc=caster.spell_dc,
    )


def active_effect(state, unit):
    from .paladin import immune
    from .spells.level_08.protection import suppressed

    if unit.dead or unit.banished:
        return None
    for effect in reversed(unit.buff):
        if (
            effect.definition_id not in CHARM_EFFECTS
            or not effect.concentration_id
            or suppressed(unit, effect)
        ):
            continue
        source = state.creatures.get(effect.source_id)
        if (
            source is not None
            and source.id != unit.id
            and source.concentration == effect.concentration_id
            and not disabled(source)
            # An aura gained by switching sides cannot suppress its own cause.
            and not immune(state, unit, "charmed", original_allies=True)
        ):
            return effect
    return None


def command_source(state, unit):
    """Follow live effects, keeping the original controller if a chain is cyclic."""
    current = unit
    visited = {unit.id}
    while effect := active_effect(state, current):
        if effect.source_id in visited:
            return unit
        visited.add(effect.source_id)
        current = state.creatures[effect.source_id]
    return current


def after_damage(ctx, frame, unit):
    effect = active_effect(ctx.state, unit)
    if effect and save(
        ctx,
        continuing_effect(frame, effect),
        unit,
        "wis",
        effect.dc,
        spell=True,
        condition="charmed",
    ):
        clear_matching(
            ctx, frame, unit, lambda row: row.instance_id == effect.instance_id
        )
