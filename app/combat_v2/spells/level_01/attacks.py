"""Level 1 spell attacks."""

from __future__ import annotations

from ..level_05.control import save_damage
from functools import partial

from .effects import NO_REACTIONS, end_sanctuary, ward_allows
from ..cantrips.effects import next_turn_round
from ...actions import actor_for, check_turn, nearby
from ...area_spells import Area, area_creatures
from ...casting import (
    Spell,
    spell_damage,
    spell_slots_allowed,
    spend_spell_slot,
    targets,
)
from ...d20 import ask
from ...druid_traits import can_cast
from ...effects import (
    POISONED,
    buff,
    clear_matching,
    disabled,
    drop_concentration,
    has,
    save,
)
from ...geometry import at_distance, sees_creature, separated, world_position
from ...metamagic import (
    SpellTraits,
    active_cast,
    continuing_effect,
    range_for,
    rolled_damage,
)
from ...registry import Action, Buff
from ...rogue_paths import theft
from ...spell_attacks import spell_strike
from ...state import AttackFrame, CastFrame, Weapon
from ...warlock import spell_origin, spell_range
from ...wizard import evocation_bonus

ICE = "spell.ice-knife"
ORB = "spell.chromatic-orb"
ORB_TYPES = frozenset({"acid", "cold", "fire", "lightning", "poison", "thunder"})
WITCH = "spell.witch-bolt"
LINK = WITCH + ".link"
ZAP = WITCH + ".zap"
SICKNESS = "spell.ray-of-sickness"
SEARING = "spell.searing-smite"
BURNING = SEARING + ".burning"
WRATHFUL = "spell.wrathful-smite"
AFRAID = WRATHFUL + ".frightened"
THUNDEROUS = "spell.thunderous-smite"
REBUKE = "spell.hellish-rebuke"
SMITES = {SEARING: "fire", WRATHFUL: "necrotic", THUNDEROUS: "thunder"}
TRIGGERED_RANKS = dict.fromkeys((*SMITES, REBUKE), 1)
ATTACKS = {
    ICE: (60, 10, "piercing"),
    ORB: (90, 8, None),
    WITCH: (60, 12, "lightning"),
    SICKNESS: (60, 8, "poison"),
}


def attack_target(ctx, frame, *, spell):
    caster = actor_for(ctx, frame)
    origin = spell_origin(ctx, frame, caster)
    target = targets(ctx, frame, ATTACKS[spell][0], requires_sight=False)[0]
    if (
        target is caster
        or not target.hp
        or (target.hidden and origin.id in target.hidden.from_ids)
        or separated(ctx.state, origin.location, target.location)
    ):
        raise ValueError("法术攻击目标不可用")
    if spell == ORB and frame.option not in ORB_TYPES:
        raise ValueError("请选择繁彩球的伤害类型")
    return target


def attack_spell(ctx, frame):
    spell = frame.spell_id
    caster = actor_for(ctx, frame)
    target = attack_target(ctx, frame, spell=spell)
    reach, sides, element = ATTACKS[spell]
    count = 1 if spell == ICE else frame.slot + (2 if spell == ORB else 1)
    if spell == WITCH:
        from ...metamagic import finish as finish_variants

        buff(
            ctx,
            frame,
            target,
            LINK,
            seconds=60,
            concentration=True,
            dc=range_for(frame, spell_range(caster, WITCH, reach)),
        )
        link = next(
            e
            for e in target.buff
            if e.definition_id == LINK and e.source_id == caster.id
        )
        link.started_round = next_turn_round(ctx.state, caster)
        finish_variants(ctx, frame)
    weapon = Weapon(
        id=spell.removeprefix("spell."),
        kind="spell",
        mode="ranged",
        reach=reach,
        attack_bonus=caster.spell_attack,
        damage_dice=count,
        damage_sides=sides,
        damage_type=element or frame.option,
    )
    spell_strike(ctx, frame, target, weapon, spell_id=spell)
    if spell == ORB:
        frame.orb_targets.append(target.id)
    return False


def orb_damage(ctx, frame, dice):
    points = rolled_damage(ctx, frame, dice, "damage", maximized=frame.overchannel)
    frame.orb_can_jump = len(set(points)) < len(points)
    return sum(points) + evocation_bonus(ctx, frame)


def on_spell_hit(ctx, frame, actor, target):
    if frame.spell_id == SICKNESS and target.hp:
        buff(ctx, frame, target, POISONED, until_next_source_end=True)
        for effect in target.buff:
            if (
                effect.definition_id == POISONED
                and effect.spell_id == SICKNESS
                and effect.source_id == actor.id
            ):
                effect.expires_round = next_turn_round(ctx.state, actor)


def orb_candidates(ctx, frame, *, caster, excluded=(), from_target=None):
    cast = active_cast(ctx, frame)
    anchor = from_target.location if from_target else frame.attack_origin_point
    altitude = from_target.altitude if from_target else frame.orb_origin_altitude
    if anchor is None:
        anchor, altitude = caster.location, caster.altitude
        reach = range_for(cast, spell_range(caster, ORB, 90))
    else:
        reach = 30
    return [
        unit.id
        for unit in ctx.state.creatures.values()
        if unit is not caster
        and unit.hp
        and not unit.banished
        and unit.id not in cast.orb_targets
        and unit.id not in excluded
        and at_distance(ctx.state, anchor, unit.location, altitude, unit.altitude)
        <= reach
        and not separated(ctx.state, anchor, unit.location)
        and (not unit.hidden or caster.id not in unit.hidden.from_ids)
    ]


def resolved_attack(ctx, frame, caster, target, weapon):
    if (
        frame.spell_fizzled
        or frame.level_one_resolved
        or frame.spell_id not in {ICE, ORB}
    ):
        return
    cast = active_cast(ctx, frame)
    if not cast:
        return
    frame.level_one_resolved = True
    if frame.spell_id == ICE:
        area = Area(
            "sphere",
            5,
            target.location,
            world_position(ctx.state, target.location, target.altitude),
        )
        victims = area_creatures(ctx.state, area)
        theft(ctx, cast, victims)
        amount = spell_damage(
            ctx, frame, [6] * (cast.slot + 1), "ice_burst", empower=False
        )
        for unit in victims:
            if unit.id in cast.rogue_spell_protected:
                continue
            passed = save(ctx, frame, unit, "dex", caster.spell_dc, spell=True)
            if not passed:
                ctx.damage(frame, unit, amount, damage_type="cold", spell=True)
    elif frame.orb_can_jump and len(cast.orb_targets) <= cast.slot and ctx.journal:
        choices = orb_candidates(ctx, frame, caster=caster, from_target=target)
        if choices and (
            choice := ask(ctx, frame, caster, ORB, target, "bounce", target_ids=choices)
        ):
            cast.orb_targets.append(choice)
            theft(ctx, cast, (ctx.state.creatures[choice],))
            ctx.state.reaction_attacks.append(
                AttackFrame(
                    id=f"{cast.id}:bounce:{len(cast.orb_targets)}",
                    actor_id=caster.id,
                    target_id=choice,
                    weapon_id=weapon.id,
                    spell_id=ORB,
                    spell_weapon=weapon,
                    spell_rank=cast.slot,
                    attack_origin_point=target.location,
                    orb_origin_altitude=target.altitude,
                    free_strike=True,
                    overchannel=cast.overchannel,
                )
            )


def linked_target(state, caster):
    if not caster.concentration:
        return None
    for unit in state.creatures.values():
        for effect in unit.buff:
            if (
                effect.definition_id == LINK
                and effect.concentration_id == caster.concentration
            ):
                return unit, effect
    return None


def broken_link(state, caster, target, effect):
    return (
        not target.hp
        or target.banished
        or caster.banished
        or disabled(caster)
        or (
            at_distance(
                state,
                caster.location,
                target.location,
                caster.altitude,
                target.altitude,
            )
            > effect.dc
            or separated(state, caster.location, target.location)
        )
    )


def refresh_links(ctx, frame):
    for caster in ctx.state.creatures.values():
        link = linked_target(ctx.state, caster)
        if link and broken_link(ctx.state, caster, *link):
            drop_concentration(ctx, frame, caster)


def check_zap(ctx, caster, frame):
    check_turn(ctx, caster)
    link = linked_target(ctx.state, caster)
    if (
        not caster.bonus_actions
        or not link
        or broken_link(ctx.state, caster, *link)
        or ctx.state.round < link[1].started_round
        or frame
        and frame.targets not in ([], [link[0].id])
    ):
        raise ValueError("需要继续维持巫术箭并进入施法后的回合")


def zap(ctx, frame):
    caster = actor_for(ctx, frame)
    target, effect = linked_target(ctx.state, caster)
    ctx.spend(frame, caster, action="bonus_actions")
    cast = continuing_effect(frame, effect)
    if ward_allows(ctx, cast, caster, target):
        ctx.damage(
            cast,
            target,
            spell_damage(ctx, cast, [12], "witch_bolt"),
            damage_type="lightning",
            spell=True,
        )
    ctx.finish()


def smite_before_damage(ctx, frame, actor, target, weapon, multiplier):
    if (
        frame.spell_weapon
        or weapon.mode != "melee"
        or weapon.kind not in {"weapon", "unarmed"}
    ):
        return None, []
    from ...spell_attacks import attack_cast

    for key, element in SMITES.items():
        result = attack_cast(ctx, frame, actor, target, key, 1)
        if result:
            cast, countered = result
            end_sanctuary(ctx, frame, actor)
            if countered:
                return None, []
            theft(ctx, cast, (target,))
            if target.id in cast.rogue_spell_protected:
                return None, []
            count = cast.slot + int(key == THUNDEROUS)
            amount = sum(ctx.roll(cast, 6, key) for _ in range(count * multiplier))
            return cast, [(element, amount)]
    return None, []


def smite_after_damage(ctx, frame, caster, target, weapon, cast):
    if not cast or not target.hp:
        return
    from ...paladin import immune
    from ...weapon_mastery import push

    if cast.spell_id == SEARING:
        buff(ctx, cast, target, BURNING, seconds=60, dc=caster.spell_dc)
    elif cast.spell_id == WRATHFUL:
        if not immune(ctx.state, target, "frightened") and not save(
            ctx,
            cast,
            target,
            "wis",
            caster.spell_dc,
            spell=True,
            condition="frightened",
        ):
            buff(ctx, cast, target, AFRAID, seconds=60, dc=caster.spell_dc)
    else:
        ctx.emit("thunder", cast, radius=300)
        if not save(ctx, cast, target, "str", caster.spell_dc, spell=True):
            push(
                ctx,
                frame.model_copy(update={"push_distance": 10}),
                caster,
                target,
                weapon,
                0,
                maximum_size=None,
            )
            target.prone = True
            ctx.emit("prone", cast, target=target.id)


def smite_start_turn(ctx, frame, unit):
    for effect in list(unit.buff):
        if effect.definition_id != BURNING or not unit.hp:
            continue
        cast = continuing_effect(frame, effect)
        amount = spell_damage(ctx, cast, [6] * effect.spell_rank, "searing_smite")
        ctx.damage(cast, unit, amount, damage_type="fire", spell=True)
        if unit.hp and save(ctx, cast, unit, "con", effect.dc, spell=True):
            clear_matching(
                ctx, frame, unit, lambda row: row.instance_id == effect.instance_id
            )


def smite_end_turn(ctx, frame, unit):
    for effect in list(unit.buff):
        if effect.definition_id != AFRAID or not unit.hp:
            continue
        if save(
            ctx,
            continuing_effect(frame, effect),
            unit,
            "wis",
            effect.dc,
            spell=True,
            condition="frightened",
        ):
            clear_matching(
                ctx, frame, unit, lambda row: row.instance_id == effect.instance_id
            )


def hellish_rebuke(ctx, frame, damaged, source):
    from ..level_02.areas import blocks_verbal
    from ...spell_attacks import countered_hit_spell

    if (
        not ctx.journal
        or not source
        or source is damaged
        or not source.hp
        or disabled(damaged)
        or not damaged.reactions
        or has(damaged, NO_REACTIONS)
        or REBUKE not in {*damaged.feature, *damaged.rogue_stolen_spells}
        or not can_cast(damaged, REBUKE)
        or not spell_slots_allowed(ctx, damaged)
        or blocks_verbal(ctx.state, damaged)
        or not nearby(ctx, damaged, source, 60)
        or not sees_creature(ctx.state, damaged, source)
    ):
        return
    options = [key for key, left in damaged.spell_slots.items() if left]
    slot = (
        ask(ctx, frame, damaged, REBUKE, source, "received-damage", target_ids=options)
        if options
        else None
    )
    if not slot:
        return
    rank = int(slot)
    ctx.spend(frame, damaged, action="reactions")
    end_sanctuary(ctx, frame, damaged)
    if countered_hit_spell(ctx, frame, damaged, rank, spell=REBUKE):
        return
    cast = CastFrame(
        id=frame.id + ":rebuke",
        actor_id=damaged.id,
        spell_id=REBUKE,
        slot=rank,
        targets=[source.id],
    )
    spend_spell_slot(ctx, cast, damaged, rank, REBUKE)
    if not ward_allows(ctx, cast, damaged, source):
        return
    theft(ctx, cast, (source,))
    if source.id in cast.rogue_spell_protected:
        return
    passed = save(ctx, cast, source, "dex", damaged.spell_dc, spell=True)
    amount = spell_damage(ctx, cast, [10] * (rank + 1), "damage")
    ctx.damage(
        cast, source, save_damage(ctx, source, passed, amount, dex=True, frame=cast), damage_type="fire", spell=True
    )


ACTIONS = (
    *(
        Spell(
            key,
            1,
            partial(attack_target, spell=key),
            attack_spell,
            concentration=key == WITCH,
            verbal=key != ICE,
            traits=SpellTraits(
                attack=True,
                save=key == ICE,
                duration=60 if key == WITCH else 0,
                damage=(
                    ORB_TYPES
                    if key == ORB
                    else frozenset({value[2], "cold"} if key == ICE else {value[2]})
                ),
                visible_material=key == ORB,
            ),
        ).action()
        for key, value in ATTACKS.items()
    ),
    Action(ZAP, "spell:witch-bolt", check_zap, zap, CastFrame),
)

BUFFS = (
    *(
        Buff(key, source)
        for key, source in (
            (LINK, "spell:witch-bolt"),
            (BURNING, "spell:searing-smite"),
            (AFRAID, "spell:wrathful-smite"),
        )
    ),
)
