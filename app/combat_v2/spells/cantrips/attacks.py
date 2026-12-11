"""Cantrip attacks."""

from __future__ import annotations

from ...actions import ATTACK
from ...casting import Spell, check_self, spell_damage, targets
from ...d20 import test
from ...effects import buff, save
from ...geometry import at_distance, separated, visible
from ...metamagic import ELEMENTS, SpellTraits, damage_roll, range_for
from ...registry import Buff
from ...state import AttackFrame, BattleObject, DamageDie, PendingAction, Weapon

BURST = "spell.sorcerous-burst"


def burst_target(ctx, frame):
    if frame.option not in ELEMENTS | {"psychic"} or len(frame.targets) != 1:
        raise ValueError("术法爆发需选择伤害类型和一个目标")
    obj = ctx.state.objects.get(frame.targets[0])
    if obj:
        owner = ctx.state.creatures[frame.actor_id]
        if (
            obj.hp is None
            or not obj.hp
            or obj.condition == "destroyed"
            or at_distance(ctx.state, owner.location, obj.location, owner.altitude)
            > range_for(frame, 120)
            or separated(ctx.state, owner.location, obj.location, exclude_object=obj.id)
        ):
            raise ValueError("对象超出范围或已损毁")
        return obj
    return targets(ctx, frame, 120)[0]


def roll_burst(ctx, frame, count, modifier):
    from ...metamagic import rolled_damage

    values = rolled_damage(ctx, frame, [8] * count, "damage")
    extra = min(max(0, modifier), values.count(8))
    maximum = max(0, modifier)
    spent = 0
    while spent < extra:
        val = ctx.roll(frame, 8, "burst_extra")
        spent += 1
        values.append(val)
        if val == 8 and extra < maximum:
            extra += 1
    return sum(values)


def burst(ctx, frame):
    from ...d20 import test
    from ...metamagic import damage_type
    from ...sorcerer import innate_attack
    from ...state import BattleObject

    if frame.effect_index:
        return
    target = burst_target(ctx, frame)
    actor = ctx.state.creatures[frame.actor_id]
    count = 1 + sum(sum(actor.classes.values()) >= rank for rank in (5, 11, 17))
    frame.effect_index = 1
    if isinstance(target, BattleObject):
        natural, bonus = test(
            ctx, frame, actor, "attack", advantage=innate_attack(ctx, frame, actor)
        )
        if (
            natural == 20
            or natural != 1
            and natural + bonus + actor.spell_attack >= target.ac
        ):
            amount = roll_burst(
                ctx, frame, count * (2 if natural == 20 else 1), actor.spell_modifier
            )
            lost = min(target.hp, amount)
            target.hp -= lost
            if not target.hp:
                target.condition = "destroyed"
            ctx.emit(
                "object_damage",
                frame,
                target=target.id,
                amount=lost,
                damage_type=damage_type(ctx, frame, frame.option),
            )
        return
    ctx.state.pending = PendingAction(
        action_id=ATTACK,
        parent=ctx.state.pending,
        frame=AttackFrame(
            id=f"{frame.id}:burst",
            actor_id=actor.id,
            target_id=target.id,
            weapon_id=BURST,
            spell_id=BURST,
            spell_rank=0,
            spell_weapon=Weapon(
                id=BURST,
                kind="spell",
                mode="ranged",
                reach=120,
                attack_bonus=actor.spell_attack,
                damage_dice=count,
                damage_sides=8,
                damage_type=frame.option,
            ),
        ),
    )
    return False


ELDRITCH_BLAST = "spell.eldritch-blast"


def bolts(unit):
    return 1 + sum(sum(unit.classes.values()) >= rank for rank in (5, 11, 17))


def beam_targets(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    targets(ctx, frame, 120, minimum=bolts(unit), maximum=bolts(unit), repeated=True)


def strikes(ctx, frame, *, dice, sides, kind, bonus=0, reach=120):
    from ...warlock import spell_origin

    unit = ctx.state.creatures[frame.actor_id]
    origin = spell_origin(ctx, frame, unit)
    while frame.effect_index < len(frame.targets):
        target = ctx.state.creatures[frame.targets[frame.effect_index]]
        frame.effect_index += 1
        if not target.hp or target.banished:
            continue
        ctx.state.pending = PendingAction(
            action_id=ATTACK,
            parent=ctx.state.pending,
            frame=AttackFrame(
                id=f"{frame.id}:strike:{frame.effect_index}",
                actor_id=unit.id,
                target_id=target.id,
                attack_origin_id=origin.id if origin is not unit else None,
                weapon_id=frame.spell_id,
                spell_id=frame.spell_id,
                spell_rank=frame.slot,
                psychic_damage=frame.psychic_damage,
                spell_weapon=Weapon(
                    id=frame.spell_id,
                    kind="spell",
                    mode="ranged" if reach > 5 else "melee",
                    reach=reach,
                    attack_bonus=unit.spell_attack,
                    damage_dice=dice,
                    damage_sides=sides,
                    damage_bonus=bonus,
                    damage_type=kind,
                ),
            ),
        )
        return False


def beam(ctx, frame):
    return strikes(ctx, frame, dice=1, sides=10, kind="force")


NO_HEAL = "spell.chill-touch.no-healing"
MIND_PENALTY = "spell.mind-sliver.penalty"


def damaging_cantrip(ctx, frame, ability, kind, sides):
    owner = ctx.state.creatures[frame.actor_id]
    target = targets(ctx, frame, 60)[0]
    if not save(ctx, frame, target, ability, owner.spell_dc, spell=True):
        if frame.spell_id == "spell.toll-the-dead" and target.hp < target.max_hp:
            sides = 12
        ctx.damage(
            frame,
            target,
            damage_roll(ctx, frame, [sides] * bolts(owner), "damage"),
            damage_type=kind,
            spell=True,
        )
        if target.hp and frame.spell_id == "spell.mind-sliver":
            buff(ctx, frame, target, MIND_PENALTY, until_next_source_end=True)


TRUE_STRIKE = "spell.true-strike"


def true_strike_target(ctx, frame):
    from ...actions import legal_attack_target

    if not frame.option or len(frame.targets) != 1:
        raise ValueError("Choose a weapon and one target")
    key, radiant, tail = frame.option.partition(":radiant")
    if tail:
        raise ValueError("Invalid weapon damage choice")
    unit = ctx.state.creatures[frame.actor_id]
    weapon = unit.weapons.get(key)
    target = ctx.state.creatures.get(frame.targets[0])
    if (
        not weapon
        or weapon.kind != "weapon"
        or not target
        or not legal_attack_target(ctx.state, unit, target, weapon)
    ):
        raise ValueError("True Strike requires a weapon and legal target")
    return weapon, target, bool(radiant)


def true_strike(ctx, frame):
    from ...weapon_mastery import proficiency_bonus

    if frame.effect_index:
        return
    unit = ctx.state.creatures[frame.actor_id]
    weapon, target, radiant = true_strike_target(ctx, frame)
    frame.effect_index = 1
    ctx.state.pending = PendingAction(
        action_id=ATTACK,
        parent=ctx.state.pending,
        frame=AttackFrame(
            id=f"{frame.id}:strike",
            actor_id=unit.id,
            target_id=target.id,
            weapon_id=weapon.id,
            spell_id=TRUE_STRIKE,
            spell_rank=0,
            psychic_damage=frame.psychic_damage,
            spell_weapon=weapon.model_copy(
                update=dict(
                    attack_bonus=proficiency_bonus(unit) + unit.spell_modifier,
                    damage_bonus=unit.spell_modifier,
                    damage_type="radiant" if radiant else weapon.damage_type,
                )
            ),
            typed_damage=[DamageDie(damage_type="radiant", sides=6)]
            * (bolts(unit) - 1),
        ),
    )
    return False


def thunderclap(ctx, frame):
    from ...warlock import spell_origin
    from ...geometry import separated

    caster = ctx.state.creatures[frame.actor_id]
    origin = spell_origin(ctx, frame, caster)
    damage = damage_roll(ctx, frame, [6] * bolts(caster), "damage")
    ctx.emit("sound", frame, source=caster.id, distance=100)
    for target in ctx.state.creatures.values():
        if (
            target is not origin
            and target.hp
            and not target.banished
            and at_distance(
                ctx.state,
                origin.location,
                target.location,
                origin.altitude,
                target.altitude,
            )
            <= 5
            and not separated(ctx.state, origin.location, target.location)
            and not save(ctx, frame, target, "con", caster.spell_dc, spell=True)
        ):
            ctx.damage(frame, target, damage, damage_type="thunder", spell=True)


FIRE_BOLT = "spell.fire-bolt"


def fire_bolt_target(ctx, frame):
    from ...metamagic import range_for

    if len(frame.targets) != 1:
        raise ValueError("Select one creature or object")
    caster = ctx.state.creatures[frame.actor_id]
    obj = ctx.state.objects.get(frame.targets[0])
    if obj:
        if (
            obj.condition == "destroyed"
            or obj.hp == 0
            or (
                at_distance(ctx.state, caster.location, obj.location, caster.altitude)
                > range_for(frame, 120)
                or separated(
                    ctx.state, caster.location, obj.location, exclude_object=obj.id
                )
            )
        ):
            raise ValueError("Fire Bolt object is unavailable")
        return obj
    unit = targets(ctx, frame, 120, requires_sight=False)[0]
    if (
        not unit.hp
        or (unit.hidden and caster.id in unit.hidden.from_ids)
        or separated(ctx.state, caster.location, unit.location)
    ):
        raise ValueError("Fire Bolt target is unavailable")
    return unit


def fire_bolt(ctx, frame):
    caster = ctx.state.creatures[frame.actor_id]
    unit = fire_bolt_target(ctx, frame)
    count = 1 + sum(sum(caster.classes.values()) >= k for k in (5, 11, 17))
    if isinstance(unit, BattleObject):
        natural, modifier = test(
            ctx,
            frame,
            caster,
            "attack",
            disadvantage=not visible(ctx.state, caster, unit.location),
        )
        total = natural + modifier + caster.spell_attack
        hit = natural == 20 or (natural != 1 and total >= unit.ac)
        ctx.emit(
            "final_hit" if hit else "final_miss", frame, target=unit.id, total=total
        )
        if hit:
            damage = max(
                0,
                spell_damage(
                    ctx, frame, [10] * count * (2 if natural == 20 else 1), "damage"
                ),
            )
            if unit.hp is not None:
                lost = min(damage, unit.hp)
                unit.hp -= lost
                if not unit.hp:
                    unit.condition = "destroyed"
                ctx.emit(
                    "object_damage",
                    frame,
                    target=unit.id,
                    amount=lost,
                    damage_type="fire",
                )
            if unit.flammable and not unit.carried_by:
                unit.burning = True
                ctx.emit("ignite", frame, target=unit.id)
        return True
    attack = AttackFrame(
        id=f"{frame.id}:fire-bolt",
        actor_id=caster.id,
        target_id=unit.id,
        weapon_id="fire-bolt",
        spell_id=FIRE_BOLT,
        spell_weapon=Weapon(
            id="fire-bolt",
            kind="spell",
            mode="ranged",
            reach=120,
            attack_bonus=caster.spell_attack,
            damage_dice=count,
            damage_sides=10,
            damage_type="fire",
        ),
    )
    frame.stage = "complete"
    ctx.state.pending = PendingAction(
        action_id="core.attack", frame=attack, parent=ctx.state.pending
    )
    return False


ACTIONS = (
    Spell(
        BURST,
        0,
        burst_target,
        burst,
        traits=SpellTraits(attack=True, damage=ELEMENTS | {"psychic"}),
    ).action(),
    Spell(ELDRITCH_BLAST, 0, beam_targets, beam).action(),
    Spell(
        "spell.chill-touch",
        0,
        lambda c, f: targets(c, f, 5),
        lambda c, f: strikes(
            c,
            f,
            dice=bolts(c.state.creatures[f.actor_id]),
            sides=10,
            kind="necrotic",
            reach=5,
        ),
    ).action(),
    Spell(
        "spell.poison-spray",
        0,
        lambda c, f: targets(c, f, 30),
        lambda c, f: strikes(
            c,
            f,
            dice=bolts(c.state.creatures[f.actor_id]),
            sides=12,
            kind="poison",
            reach=30,
        ),
    ).action(),
    Spell(
        "spell.sacred-flame",
        0,
        lambda c, f: targets(c, f, 60),
        lambda c, f: damaging_cantrip(c, f, "dex", "radiant", 8),
    ).action(),
    Spell(
        "spell.toll-the-dead",
        0,
        lambda c, f: targets(c, f, 60),
        lambda c, f: damaging_cantrip(c, f, "wis", "necrotic", 8),
    ).action(),
    Spell(
        "spell.mind-sliver",
        0,
        lambda c, f: targets(c, f, 60),
        lambda c, f: damaging_cantrip(c, f, "int", "psychic", 6),
    ).action(),
    Spell(TRUE_STRIKE, 0, true_strike_target, true_strike, verbal=False).action(),
    Spell("spell.thunderclap", 0, check_self, thunderclap, verbal=False).action(),
    Spell(FIRE_BOLT, 0, fire_bolt_target, fire_bolt).action(),
)

BUFFS = (
    Buff(NO_HEAL, "spell:chill-touch"),
    Buff(MIND_PENALTY, "spell:mind-sliver"),
)
