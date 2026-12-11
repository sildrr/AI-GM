"""Fourth-level wards and protective auras."""

from ...actions import actor_for, nearby
from ...casting import Spell, check_self, spell_damage, targets
from ...effects import buff, has
from ...geometry import separated
from ...metamagic import SpellTraits, continuing_effect
from ...registry import Buff
from ..level_03.support import in_aura

STONE = "spell.stoneskin"
SHIELD = "spell.fire-shield"
LIFE = "spell.aura-of-life"
PURITY = "spell.aura-of-purity"
STONE_EFFECT = STONE + ".effect"
SHIELD_EFFECT = SHIELD + ".effect"
LIFE_EFFECT = LIFE + ".effect"
PURITY_EFFECT = PURITY + ".effect"
PURITY_CONDITIONS = frozenset({
    "blinded", "charmed", "deafened", "frightened", "paralyzed", "poisoned", "stunned",
})
SHIELD_DAMAGE = {"warm": ("cold", "fire"), "chill": ("fire", "cold")}


def skin_target(ctx, frame):
    unit = targets(ctx, frame, 5, willing=True, requires_sight=False)[0]
    if separated(ctx.state, actor_for(ctx, frame).location, unit.location):
        raise ValueError("石肤术目标被地形阻挡")
    return unit


def stoneskin(ctx, frame):
    buff(ctx, frame, skin_target(ctx, frame), STONE_EFFECT, seconds=3600, concentration=True)


def shield_target(ctx, frame):
    check_self(ctx, frame)
    if frame.option not in SHIELD_DAMAGE:
        raise ValueError("请选择温暖或冻寒护盾")


def fire_shield(ctx, frame):
    buff(ctx, frame, actor_for(ctx, frame), SHIELD_EFFECT, seconds=600, option=frame.option)


def life(ctx, frame):
    buff(ctx, frame, actor_for(ctx, frame), LIFE_EFFECT, seconds=600, concentration=True)


def purity(ctx, frame):
    buff(ctx, frame, actor_for(ctx, frame), PURITY_EFFECT, seconds=600, concentration=True)


def aura_source(state, target, key):
    return next((
        source for source in state.creatures.values()
        if source.hp and not source.banished and state.allied(source, target)
        and has(source, key) and in_aura(state, source, target)
    ), None)


def purity_advantage(state, target, condition):
    return condition in PURITY_CONDITIONS and aura_source(state, target, PURITY_EFFECT) is not None


def resists(state, unit, kind):
    if kind in {"bludgeoning", "piercing", "slashing"} and has(unit, STONE_EFFECT):
        return True
    if any(
        effect.definition_id == SHIELD_EFFECT and SHIELD_DAMAGE[effect.option][0] == kind
        for effect in unit.buff
    ):
        return True
    return (
        kind == "necrotic" and aura_source(state, unit, LIFE_EFFECT) is not None
        or kind == "poison" and aura_source(state, unit, PURITY_EFFECT) is not None
    )


def life_start(ctx, frame, unit):
    if unit.hp or unit.dead or unit.banished:
        return
    source = aura_source(ctx.state, unit, LIFE_EFFECT)
    if source:
        effect = next(effect for effect in source.buff if effect.definition_id == LIFE_EFFECT)
        ctx.heal(continuing_effect(frame, effect), unit, 1)


def retaliation(ctx, frame, attacker, defender, shield):
    if shield is None or not attacker.hp or not nearby(ctx, defender, attacker):
        return
    cast = continuing_effect(frame, shield)
    amount = spell_damage(ctx, cast, [8, 8], "fire_shield_damage", empower=False)
    ctx.damage(cast, attacker, amount, damage_type=SHIELD_DAMAGE[shield.option][1], spell=True)


ACTIONS = (
    Spell(STONE, 4, skin_target, stoneskin, concentration=True,
          traits=SpellTraits(range_kind="touch", duration=3600)).action(),
    Spell(SHIELD, 4, shield_target, fire_shield,
          traits=SpellTraits(range_kind="self", duration=600)).action(),
    Spell(LIFE, 4, check_self, life, concentration=True,
          traits=SpellTraits(range_kind="self", duration=600)).action(),
    Spell(PURITY, 4, check_self, purity, concentration=True,
          traits=SpellTraits(range_kind="self", duration=600)).action(),
)
BUFFS = tuple(Buff(key, "spell:" + spell.removeprefix("spell.")) for key, spell in (
    (STONE_EFFECT, STONE), (SHIELD_EFFECT, SHIELD), (LIFE_EFFECT, LIFE), (PURITY_EFFECT, PURITY),
))
