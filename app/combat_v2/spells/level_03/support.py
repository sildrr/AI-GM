"""Third-level protection, healing, and weapon auras."""

from ...actions import actor_for
from ...casting import Spell, check_self, targets
from ...d20 import ask
from ...effects import buff, has
from ...geometry import at_distance, separated
from ...metamagic import SpellTraits, continuing_effect
from ...registry import Buff

ENERGY = "spell.protection-from-energy"
ENERGY_WARD = ENERGY + ".effect"
ELEMENTS = frozenset({"acid", "cold", "fire", "lightning", "thunder"})
HOPE = "spell.beacon-of-hope"
HOPEFUL = HOPE + ".effect"
VITALITY = "spell.aura-of-vitality"
HEALING_AURA = VITALITY + ".effect"
MANTLE = "spell.crusader-s-mantle"
RADIANT_AURA = MANTLE + ".effect"


def energy_target(ctx, frame):
    if frame.option not in ELEMENTS:
        raise ValueError("请选择强酸、寒冷、火焰、闪电或雷鸣")
    return targets(ctx, frame, 5, willing=True, requires_sight=False)[0]


def energy(ctx, frame):
    buff(ctx, frame, energy_target(ctx, frame), ENERGY_WARD,
         seconds=3600, concentration=True, option=frame.option)


def hope_targets(ctx, frame):
    units = targets(ctx, frame, 30, maximum=len(ctx.state.creatures), requires_sight=False)
    caster = actor_for(ctx, frame)
    if any(unit.dead or separated(ctx.state, caster.location, unit.location) for unit in units):
        raise ValueError("希望信标需要存活且未被地形阻挡的目标")
    return units


def hope(ctx, frame):
    for unit in hope_targets(ctx, frame):
        buff(ctx, frame, unit, HOPEFUL, seconds=60, concentration=True)


def in_aura(state, source, unit):
    return not unit.banished and at_distance(
        state, source.location, unit.location, source.altitude, unit.altitude
    ) <= 30 and not separated(state, source.location, unit.location)


def mantle_dice(state, unit):
    return any(
        source.hp and not source.banished and state.allied(source, unit)
        and has(source, RADIANT_AURA) and in_aura(state, source, unit)
        for source in state.creatures.values()
    )


def vitality_targets(ctx, frame):
    source = actor_for(ctx, frame)
    units = [
        unit for unit in ctx.state.creatures.values()
        if not unit.dead and in_aura(ctx.state, source, unit)
    ]
    if frame.targets and (len(frame.targets) != 1 or frame.targets[0] not in {unit.id for unit in units}):
        raise ValueError("活力灵光请选择 30 尺内一名生物")
    return units


def offer_healing(ctx, frame, source, units, selected=None):
    choices = [unit.id for unit in units if unit.hp < unit.max_hp]
    if selected is None and choices and ctx.journal:
        selected = ask(ctx, frame, source, VITALITY, source, "heal-creature", target_ids=choices)
    if selected:
        target = ctx.state.creatures[selected]
        amount = sum(ctx.roll(frame, 6, "healing", maximized=has(target, HOPEFUL)) for _ in range(2))
        ctx.heal(frame, target, amount)


def vitality(ctx, frame):
    source = actor_for(ctx, frame)
    buff(ctx, frame, source, HEALING_AURA, seconds=60, concentration=True)
    offer_healing(ctx, frame, source, vitality_targets(ctx, frame), next(iter(frame.targets), None))


def start_turn(ctx, frame, unit):
    effect = next((e for e in unit.buff if e.definition_id == HEALING_AURA), None)
    if effect and unit.hp and not unit.banished:
        cast = continuing_effect(frame, effect)
        offer_healing(ctx, cast, unit, vitality_targets(ctx, cast))


def mantle(ctx, frame):
    buff(ctx, frame, actor_for(ctx, frame), RADIANT_AURA, seconds=60, concentration=True)


ACTIONS = (
    Spell(ENERGY, 3, energy_target, energy, concentration=True, traits=SpellTraits(range_kind="touch", duration=3600)).action(),
    Spell(HOPE, 3, hope_targets, hope, concentration=True, traits=SpellTraits(duration=60)).action(),
    Spell(VITALITY, 3, vitality_targets, vitality, concentration=True, traits=SpellTraits(range_kind="self", duration=60)).action(),
    Spell(MANTLE, 3, check_self, mantle, concentration=True, traits=SpellTraits(range_kind="self", duration=60)).action(),
)
BUFFS = (
    Buff(ENERGY_WARD, "spell:protection-from-energy"),
    Buff(HOPEFUL, "spell:beacon-of-hope"),
    Buff(HEALING_AURA, "spell:aura-of-vitality"),
    Buff(RADIANT_AURA, "spell:crusader-s-mantle"),
)
