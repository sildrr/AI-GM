"""Second-level spell attacks and their follow-up actions."""

from ..level_05.control import save_damage
from functools import partial

from ...actions import actor_for, check_turn
from ...area_spells import area_creatures, make_area
from ...casting import Spell, check_self, spell_damage, targets
from ...effects import buff, clear_matching, has, save
from ...geometry import separated
from ...metamagic import SpellTraits, continuing_effect
from ...registry import Action, Buff
from ...rogue_paths import theft
from ...spell_attacks import spell_strike
from ...state import AttackFrame, CastFrame, PendingAction, Weapon
from ...warlock import spell_origin

ACID_ARROW = "spell.melf-s-acid-arrow"
ACID = ACID_ARROW + ".splash"
RAYS = "spell.scorching-ray"
FLAME_BLADE = "spell.flame-blade"
BLADE = FLAME_BLADE + ".effect"
BLADE_ATTACK = FLAME_BLADE + ".attack"
BLADE_DROP = FLAME_BLADE + ".drop"
BLADE_RECALL = FLAME_BLADE + ".recall"
DRAGON_BREATH = "spell.dragon-s-breath"
BREATH = DRAGON_BREATH + ".effect"
EXHALE = DRAGON_BREATH + ".exhale"
BREATH_TYPES = frozenset({"acid", "cold", "fire", "lightning", "poison"})


def attack_targets(ctx, frame, *, ray=False):
    caster = actor_for(ctx, frame)
    origin = spell_origin(ctx, frame, caster)
    count = frame.slot + 1 if ray else 1
    units = targets(
        ctx,
        frame,
        120 if ray else 90,
        minimum=count,
        maximum=count,
        repeated=ray,
        requires_sight=False,
    )
    if any(
        not unit.hp
        or unit is caster
        or separated(ctx.state, origin.location, unit.location)
        or unit.hidden
        and origin.id in unit.hidden.from_ids
        for unit in units
    ):
        raise ValueError("请选择未被完全掩护的合法法术攻击目标")
    return units


def acid_arrow(ctx, frame):
    caster = actor_for(ctx, frame)
    (target,) = attack_targets(ctx, frame)
    weapon = Weapon(
        id=ACID_ARROW,
        kind="spell",
        mode="ranged",
        reach=90,
        attack_bonus=caster.spell_attack,
        damage_sides=4,
        damage_dice=frame.slot + 2,
        damage_type="acid",
    )
    spell_strike(ctx, frame, target, weapon, spell_id=ACID_ARROW)
    return False


def scorching_ray(ctx, frame):
    caster = actor_for(ctx, frame)
    units = attack_targets(ctx, frame, ray=True)
    weapon = Weapon(
        id=RAYS,
        kind="spell",
        mode="ranged",
        reach=120,
        attack_bonus=caster.spell_attack,
        damage_sides=6,
        damage_dice=2,
        damage_type="fire",
    )
    frame.stage = "complete"
    strikes = [
        AttackFrame(
            id=f"{frame.id}:ray:{index}",
            actor_id=caster.id,
            target_id=unit.id,
            weapon_id=weapon.id,
            spell_weapon=weapon,
            spell_id=RAYS,
            spell_rank=frame.slot,
            free_strike=True,
            overchannel=frame.overchannel,
        )
        for index, unit in enumerate(units)
    ]
    ctx.state.reaction_attacks.extend(strikes[1:])
    ctx.state.pending = PendingAction(
        action_id="core.attack", frame=strikes[0], parent=ctx.state.pending
    )
    return False


def resolved_attack(ctx, frame, unit):
    if frame.spell_id != ACID_ARROW or frame.spell_fizzled or not unit.hp:
        return
    if frame.hit:
        buff(ctx, frame, unit, ACID, seconds=60)
        effect = next(
            e
            for e in unit.buff
            if e.definition_id == ACID and e.source_id == frame.actor_id
        )
        effect.started_round = ctx.state.round + (
            ctx.state.order.index(unit.id) <= ctx.state.turn_index
        )
    else:
        amount = spell_damage(ctx, frame, [4] * (frame.spell_rank + 2), "acid_splash")
        ctx.damage(frame, unit, amount // 2, damage_type="acid", spell=True)


def end_turn(ctx, frame, unit):
    for effect in list(unit.buff):
        if (
            effect.definition_id != ACID
            or ctx.state.round < effect.started_round
            or not unit.hp
        ):
            continue
        cast = continuing_effect(frame, effect)
        amount = spell_damage(
            ctx, cast, [4] * effect.spell_rank, "acid_arrow_linger", empower=False
        )
        clear_matching(ctx, frame, unit, lambda e: e.instance_id == effect.instance_id)
        ctx.damage(cast, unit, amount, damage_type="acid", spell=True)


def blade_effect(caster):
    return next((e for e in caster.buff if e.definition_id == BLADE), None)


def flame_blade(ctx, frame):
    buff(ctx, frame, actor_for(ctx, frame), BLADE, seconds=600, concentration=True)


def check_blade(ctx, caster, frame, *, action):
    check_turn(ctx, caster)
    effect = blade_effect(caster)
    if not effect or (effect.option == "dropped") != (action == "recall"):
        raise ValueError("需要维持火焰刀，且刀刃状态须与动作匹配")
    if (
        action == "attack"
        and not caster.actions
        or action == "recall"
        and not caster.bonus_actions
    ):
        raise ValueError("没有可用动作")
    if frame and action == "attack":
        (target,) = targets(ctx, frame, 5, requires_sight=False)
        if (
            not target.hp
            or target is caster
            or separated(ctx.state, caster.location, target.location)
        ):
            raise ValueError("火焰刀需要触及范围内的生物")


def use_blade(ctx, frame, *, action):
    if frame.stage == "complete":
        ctx.finish()
        return
    caster = actor_for(ctx, frame)
    effect = blade_effect(caster)
    if action == "drop":
        effect.option = "dropped"
    elif action == "recall":
        ctx.spend(frame, caster, action="bonus_actions")
        effect.option = None
    else:
        target = ctx.state.creatures[frame.targets[0]]
        ctx.spend(frame, caster, action="actions", magic=True)
        frame.slot = effect.spell_rank
        frame.spell_id = FLAME_BLADE
        weapon = Weapon(
            id=FLAME_BLADE,
            kind="spell",
            magical=True,
            damage_type="fire",
            damage_sides=6,
            damage_dice=effect.spell_rank + 1,
            damage_bonus=caster.spell_modifier,
            attack_bonus=caster.spell_attack,
        )
        spell_strike(ctx, frame, target, weapon, spell_id=FLAME_BLADE)
        return
    ctx.emit("flame_blade", frame, actor=caster.id, option=action)
    ctx.finish()


def breath_target(ctx, frame):
    if frame.option not in BREATH_TYPES:
        raise ValueError("请选择龙息的伤害类型")
    return targets(ctx, frame, 5, willing=True, requires_sight=False)[0]


def grant_breath(ctx, frame):
    caster = actor_for(ctx, frame)
    buff(
        ctx,
        frame,
        breath_target(ctx, frame),
        BREATH,
        seconds=60,
        concentration=True,
        option=frame.option,
        dc=caster.spell_dc,
    )


def check_exhale(ctx, caster, frame):
    check_turn(ctx, caster)
    if not caster.actions or not has(caster, BREATH):
        raise ValueError("需要龙息术效果和一个魔法动作")
    if frame:
        make_area(ctx, frame, "cone", 15)


def exhale(ctx, frame):
    unit = actor_for(ctx, frame)
    effect = next(e for e in reversed(unit.buff) if e.definition_id == BREATH)
    area = make_area(ctx, frame, "cone", 15)
    ctx.spend(frame, unit, action="actions", magic=True)
    cast = continuing_effect(frame, effect)
    victims = [u for u in area_creatures(ctx.state, area) if u is not unit]
    theft(ctx, cast, victims)
    amount = spell_damage(ctx, cast, [6] * (effect.spell_rank + 1), "dragon_breath")
    for target in victims:
        if target.id not in cast.rogue_spell_protected:
            passed = save(ctx, cast, target, "dex", effect.dc, spell=True)
            ctx.damage(
                cast,
                target,
                save_damage(ctx, target, passed, amount, dex=True, frame=cast),
                damage_type=effect.option,
                spell=True,
            )
    ctx.finish()


ACTIONS = (
    Spell(
        ACID_ARROW,
        2,
        attack_targets,
        acid_arrow,
        traits=SpellTraits(attack=True, damage=frozenset({"acid"})),
    ).action(),
    Spell(
        RAYS,
        2,
        partial(attack_targets, ray=True),
        scorching_ray,
        traits=SpellTraits(attack=True, damage=frozenset({"fire"})),
    ).action(),
    Spell(
        FLAME_BLADE,
        2,
        check_self,
        flame_blade,
        bonus=True,
        concentration=True,
        traits=SpellTraits(range_kind="self", duration=600),
    ).action(),
    Spell(
        DRAGON_BREATH,
        2,
        breath_target,
        grant_breath,
        bonus=True,
        concentration=True,
        traits=SpellTraits(range_kind="touch", duration=60),
    ).action(),
    *(
        Action(
            key,
            "spell:flame-blade",
            partial(check_blade, action=name),
            partial(use_blade, action=name),
            CastFrame,
        )
        for name, key in (
            ("attack", BLADE_ATTACK),
            ("drop", BLADE_DROP),
            ("recall", BLADE_RECALL),
        )
    ),
    Action(EXHALE, "spell:dragon-s-breath", check_exhale, exhale, CastFrame),
)
BUFFS = (
    Buff(ACID, "spell:melf-s-acid-arrow"),
    Buff(BLADE, "spell:flame-blade"),
    Buff(BREATH, "spell:dragon-s-breath"),
)
