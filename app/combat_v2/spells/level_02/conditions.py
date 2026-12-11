"""Second-level control, condition suppression, and saving-throw effects."""

from ..level_05.control import save_damage
from functools import partial

from ...area_spells import area_creatures, make_area
from ...casting import Spell, spell_damage, targets
from ...effects import BLINDED, buff, clear_matching, drop_concentration, has, save
from ...metamagic import SpellTraits, continuing_effect
from ...paladin import immune
from ...registry import Buff
from ...rogue_paths import theft

HOLD = "spell.hold-person"
PARALYZED = "condition.paralyzed"
SENSES = "spell.blindness-deafness"
DEAFENED = "condition.deafened"
ENFEEBLE = "spell.ray-of-enfeeblement"
WEAK = ENFEEBLE + ".effect"
WEAK_ATTACK = ENFEEBLE + ".attack"
MIND_SPIKE = "spell.mind-spike"
TRACKED = MIND_SPIKE + ".tracked"
CALM = "spell.calm-emotions"
COMPOSED = CALM + ".immune"


def humanoid_targets(ctx, frame):
    selected = targets(ctx, frame, 60, maximum=frame.slot - 1)
    if any(unit.creature_type != "humanoid" for unit in selected):
        raise ValueError("人类定身术只对类人生物生效")
    return selected


def hold(ctx, frame):
    paralyze(ctx, frame, humanoid_targets(ctx, frame))


def paralyze(ctx, frame, units):
    caster = ctx.state.creatures[frame.actor_id]
    for unit in units:
        if not immune(ctx.state, unit, "paralyzed") and not save(
            ctx, frame, unit, "wis", caster.spell_dc, condition="paralyzed", spell=True
        ):
            buff(
                ctx,
                frame,
                unit,
                PARALYZED,
                seconds=60,
                concentration=True,
                dc=caster.spell_dc,
            )
            if has(unit, PARALYZED):
                drop_concentration(ctx, frame, unit)


def sense_targets(ctx, frame):
    if frame.option not in {"blinded", "deafened"}:
        raise ValueError("请选择目盲或耳聋")
    return targets(ctx, frame, 120, maximum=frame.slot - 1)


def impair_sense(ctx, frame):
    caster = ctx.state.creatures[frame.actor_id]
    for unit in sense_targets(ctx, frame):
        if not immune(ctx.state, unit, frame.option) and not save(
            ctx, frame, unit, "con", caster.spell_dc, condition=frame.option, spell=True
        ):
            key = BLINDED if frame.option == "blinded" else DEAFENED
            buff(ctx, frame, unit, key, seconds=60, dc=caster.spell_dc)


def enfeeble_target(ctx, frame):
    return targets(ctx, frame, 60, requires_sight=False)


def enfeeble(ctx, frame):
    caster = ctx.state.creatures[frame.actor_id]
    unit = enfeeble_target(ctx, frame)[0]
    if save(ctx, frame, unit, "con", caster.spell_dc, spell=True):
        buff(ctx, frame, unit, WEAK_ATTACK, seconds=60)
        for effect in unit.buff:
            if effect.definition_id == WEAK_ATTACK and effect.source_id == caster.id:
                effect.expires_on_source_turn_start = True
    else:
        buff(ctx, frame, unit, WEAK, seconds=60, concentration=True, dc=caster.spell_dc)


def attack_penalty(ctx, frame, unit, weapon):
    if has(unit, WEAK_ATTACK):
        clear_matching(
            ctx, frame, unit, lambda effect: effect.definition_id == WEAK_ATTACK
        )
        return True
    ability = weapon.attack_ability or ("str" if weapon.mode == "melee" else "dex")
    return has(unit, WEAK) and not frame.spell_weapon and ability == "str"


def end_turn(ctx, frame, unit):
    if not unit.hp or unit.banished:
        return
    for effect in list(unit.buff):
        if effect.spell_id not in {HOLD, "spell.hold-monster", SENSES, ENFEEBLE} or effect.dc is None:
            continue
        ability = "wis" if effect.definition_id == PARALYZED else "con"
        condition = {
            PARALYZED: "paralyzed", BLINDED: "blinded", DEAFENED: "deafened",
        }.get(effect.definition_id)
        if save(
            ctx, continuing_effect(frame, effect), unit, ability, effect.dc,
            condition=condition, spell=True,
        ):
            clear_matching(
                ctx, frame, unit, lambda row: row.instance_id == effect.instance_id
            )


def spike(ctx, frame):
    caster = ctx.state.creatures[frame.actor_id]
    unit = targets(ctx, frame, 120)[0]
    passed = save(ctx, frame, unit, "wis", caster.spell_dc, spell=True)
    amount = spell_damage(ctx, frame, [8] * (frame.slot + 1), "damage", empower=False)
    ctx.damage(
        frame,
        unit,
        save_damage(ctx, unit, passed, amount),
        damage_type="psychic",
        spell=True,
    )
    if not passed and unit.hp:
        from ...actions import reveal

        buff(ctx, frame, unit, TRACKED, seconds=3600, concentration=True)
        reveal(ctx, frame, unit, "mind-spike", observer=caster.id)


def tracks(observer, target):
    return any(
        e.definition_id == TRACKED and e.source_id == observer.id for e in target.buff
    )


def calm_targets(ctx, frame):
    area = make_area(ctx, frame, "sphere", 20)
    if frame.option not in {None, "immune"} or frame.allocations:
        raise ValueError("安定心神只结算免疫和压制魅惑、恐慌")
    return [
        unit for unit in area_creatures(ctx.state, area)
        if unit.creature_type == "humanoid"
    ]


def calm(ctx, frame):
    caster = ctx.state.creatures[frame.actor_id]
    units = calm_targets(ctx, frame)
    theft(ctx, frame, units)
    for unit in units:
        if unit.id not in frame.rogue_spell_protected and not save(
            ctx, frame, unit, "cha", caster.spell_dc, spell=True
        ):
            buff(ctx, frame, unit, COMPOSED, seconds=60, concentration=True)


ACTIONS = (
    Spell(
        HOLD,
        2,
        humanoid_targets,
        hold,
        concentration=True,
        traits=SpellTraits(save=True),
    ).action(),
    Spell(
        SENSES, 2, sense_targets, impair_sense, traits=SpellTraits(save=True)
    ).action(),
    Spell(
        ENFEEBLE,
        2,
        enfeeble_target,
        enfeeble,
        concentration=True,
        traits=SpellTraits(save=True),
    ).action(),
    Spell(
        MIND_SPIKE,
        2,
        partial(targets, feet=120),
        spike,
        concentration=True,
        verbal=False,
        traits=SpellTraits(save=True, damage=frozenset({"psychic"})),
    ).action(),
    Spell(
        CALM, 2, calm_targets, calm, concentration=True, traits=SpellTraits(save=True)
    ).action(),
)
BUFFS = (
    Buff(PARALYZED, "spell:hold-person"),
    Buff(DEAFENED, "spell:blindness-deafness"),
    Buff(WEAK, "spell:ray-of-enfeeblement"),
    Buff(WEAK_ATTACK, "spell:ray-of-enfeeblement"),
    Buff(TRACKED, "spell:mind-spike"),
    Buff(COMPOSED, "spell:calm-emotions"),
)
