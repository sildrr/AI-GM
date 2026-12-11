"""Cantrip effects."""

from __future__ import annotations

from functools import partial

from app.battlefield import neighbors

from ...actions import actor_for, check_turn, combat_weapons, reveal
from ...casting import Spell, check_self, spell_damage, targets
from ...d20 import test
from ...druid_traits import cantrip_bonus, cantrip_range
from ...effects import (
    LIGHT,
    buff,
    clear_matching,
    drop_concentration,
    effect_expiry,
    has,
    has_concentration_effect,
    save,
)
from ...geometry import (
    at_distance,
    cell_at,
    distance,
    object_position,
    open_cell,
    sees_creature,
    separated,
    visible,
)
from ...metamagic import SpellTraits, damage_roll, range_for
from ...registry import Action, Buff
from ...spell_attacks import spell_strike
from ...state import (
    AttackFrame,
    BattleObject,
    CastFrame,
    Effect,
    PendingAction,
    Position,
    Weapon,
    Zone,
)
from ...warlock import spell_origin, spell_range
from ...weapon_mastery import ability_modifier, base_id

MOCKERY = "spell.vicious-mockery"
MOCKED = MOCKERY + ".mocked"


def mockery_target(ctx, frame):
    from ...bard import audible

    caster = ctx.state.creatures[frame.actor_id]
    target = targets(ctx, frame, 60, requires_sight=False)[0]
    if not (sees_creature(ctx.state, caster, target) or audible(ctx, caster, target)):
        raise ValueError("恶言相加需要可见或可听的目标")
    return target


def mockery(ctx, frame):
    from ...casting import spell_damage

    caster = ctx.state.creatures[frame.actor_id]
    target = mockery_target(ctx, frame)
    if not save(ctx, frame, target, "wis", caster.spell_dc, spell=True):
        count = 1 + sum(
            sum(caster.classes.values()) >= minimum for minimum in (5, 11, 17)
        )
        ctx.damage(
            frame,
            target,
            spell_damage(ctx, frame, [6] * count, "damage"),
            damage_type="psychic",
            spell=True,
        )
        if target.hp:
            buff(ctx, frame, target, MOCKED)
            target.buff[-1].expires_on_source_turn_end = True
            target.buff[-1].source_id = target.id
            target.buff[-1].expires_round = ctx.state.round + int(
                ctx.state.order.index(target.id) <= ctx.state.turn_index
            )


def consume_mockery(ctx, frame, actor):
    if has(actor, MOCKED):
        clear_matching(ctx, frame, actor, lambda effect: effect.definition_id == MOCKED)
        return True
    return False


RESISTANCE = "spell.resistance"
RESISTED = RESISTANCE + ".effect"
BLADE_WARD = "spell.blade-ward"
WARDED = BLADE_WARD + ".effect"
WISP = "spell.starry-wisp"
WISP_GLOW = WISP + ".glow"
SHOCK = "spell.shocking-grasp"
NO_OPPORTUNITY = SHOCK + ".no_opportunity"
FROST = "spell.ray-of-frost"
FROST_SLOW = FROST + ".slow"
FLAME = "spell.produce-flame"
FLAME_LIGHT = FLAME + ".light"
HURL = FLAME + ".hurl"
DANCING = "spell.dancing-lights"
LANTERN = DANCING + ".light"
MOVE_LIGHTS = DANCING + ".move"
SHILLELAGH = "spell.shillelagh"
ENCHANTED = SHILLELAGH + ".weapon"
STRENGTH_OPTIONS = {"strength", "strength-force"}
FORCE_OPTIONS = {"force", "strength-force"}
DAMAGE_TYPES = frozenset(
    "acid bludgeoning cold fire lightning necrotic piercing poison radiant slashing thunder".split()
)
ATTACK_CANTRIPS = {
    WISP: ("radiant", 60, "ranged"),
    SHOCK: ("lightning", 5, "melee"),
    FROST: ("cold", 60, "ranged"),
    FLAME: ("fire", 60, "ranged"),
}


def check_resistance(ctx, frame):
    targets(ctx, frame, 5, willing=True, requires_sight=False)
    if frame.option not in DAMAGE_TYPES:
        raise ValueError("请选择抵抗术可减免的一种伤害类型")


def resistance(ctx, frame):
    target = targets(ctx, frame, 5, willing=True, requires_sight=False)[0]
    buff(
        ctx,
        frame,
        target,
        RESISTED,
        seconds=60,
        concentration=True,
        option=frame.option,
    )


def reduce_damage(ctx, frame, unit, parts, bonus):
    key = f"{RESISTED}:{unit.id}"
    if key in ctx.state.used_this_turn:
        return
    from ..level_02.areas import silenced

    eligible = {
        kind
        for kind, value in [*parts.items(), *bonus]
        if value > 0
        and kind not in unit.damage_immunities
        and (kind != "thunder" or not silenced(ctx.state, unit))
    }
    effect = next(
        (
            e
            for e in reversed(unit.buff)
            if e.definition_id == RESISTED and e.option in eligible
        ),
        None,
    )
    if not effect:
        return
    ctx.state.used_this_turn.append(key)
    kind = effect.option
    reduction = ctx.roll(frame, 4, RESISTANCE)
    deducted = min(reduction, max(0, parts.get(kind, 0)))
    if deducted:
        parts[kind] -= deducted
    for index, (damage_type, amount) in enumerate(bonus):
        if damage_type == kind and amount > 0 and deducted < reduction:
            absorbed = min(reduction - deducted, amount)
            bonus[index] = kind, amount - absorbed
            deducted += absorbed
    ctx.emit(
        "damage_reduced",
        frame,
        target=unit.id,
        rule_id=RESISTANCE,
        damage_type=kind,
        amount=deducted,
    )


def blade_ward(ctx, frame):
    buff(ctx, frame, actor_for(ctx, frame), WARDED, seconds=60, concentration=True)


def attack_penalty(ctx, frame, target):
    return ctx.roll(frame, 4, BLADE_WARD) if has(target, WARDED) else 0


def attack_target(ctx, frame, *, spell_id):
    caster = actor_for(ctx, frame)
    origin = spell_origin(ctx, frame, caster)
    _, feet, _ = ATTACK_CANTRIPS[spell_id]
    feet = cantrip_range(caster, spell_id, feet)
    if len(frame.targets) != 1:
        raise ValueError("请选择一个法术攻击目标")
    if spell_id in {WISP, FLAME} and (obj := ctx.state.objects.get(frame.targets[0])):
        position, altitude = object_position(ctx.state, obj)
        if (
            obj.condition == "destroyed"
            or obj.hp == 0
            or at_distance(
                ctx.state, origin.location, position, origin.altitude, altitude
            )
            > range_for(frame, spell_range(caster, spell_id, feet))
            or separated(ctx.state, origin.location, position, exclude_object=obj.id)
        ):
            raise ValueError("物件超出射程、已毁坏或受到完全掩护")
        return obj
    target = targets(ctx, frame, feet, requires_sight=False)[0]
    if (
        target is caster
        or not target.hp
        or (target.hidden and origin.id in target.hidden.from_ids)
        or separated(ctx.state, origin.location, target.location)
    ):
        raise ValueError("法术攻击目标不可用")
    return target


def object_attack(ctx, frame, weapon, target, *, origin=None, aim=None):
    from ...effects import blessing_bonus
    from ...sorcerer import innate_attack
    from ...warlock_patrons import DISAPPEAR
    from ...wizard import INVISIBLE

    caster = actor_for(ctx, frame)
    origin = origin or spell_origin(ctx, frame, caster)
    location, altitude = object_position(ctx.state, target)
    location = aim or location
    natural, modifier = test(
        ctx,
        frame,
        caster,
        "attack",
        advantage=innate_attack(ctx, frame, caster),
        disadvantage=not visible(ctx.state, origin, location, altitude, exclude_object=target.id)
        or caster.prone
        and weapon.mode == "ranged",
    )
    total = (
        natural
        + modifier
        + weapon.attack_bonus
        + blessing_bonus(ctx, frame, caster, "attack")
    )
    hit = natural == 20 or natural != 1 and total >= target.ac
    clear_matching(
        ctx, frame, caster, lambda e: e.definition_id in {INVISIBLE, DISAPPEAR}
    )
    reveal(ctx, frame, caster, "attack")
    ctx.emit(
        "final_hit" if hit else "final_miss",
        frame,
        target=target.id,
        total=total,
        critical=natural == 20,
    )
    if hit:
        amount = max(
            0,
            weapon.damage_bonus
            + spell_damage(
                ctx,
                frame,
                [weapon.damage_sides]
                * weapon.damage_dice
                * (2 if natural == 20 else 1),
                "damage",
            ),
        )
        ctx.damage_object(frame, target, amount, weapon.damage_type)
        if frame.spell_id == WISP and target.condition != "destroyed":
            target.light[:] = [
                e
                for e in target.light
                if e.definition_id != WISP_GLOW or e.source_id != caster.id
            ]
            target.light.append(
                Effect(
                    instance_id=f"{frame.id}:{target.id}",
                    definition_id=WISP_GLOW,
                    source_id=caster.id,
                    spell_id=WISP,
                    expires_on_source_turn_end=True,
                    expires_round=next_turn_round(ctx.state, caster),
                )
            )
            ctx.emit("buff", frame, owner=target.id, definition_id=WISP_GLOW)


def attack_cantrip(ctx, frame):
    spell_id = frame.spell_id
    caster = actor_for(ctx, frame)
    target = attack_target(ctx, frame, spell_id=spell_id)
    element, reach, mode = ATTACK_CANTRIPS[spell_id]
    count = 1 + sum(sum(caster.classes.values()) >= rank for rank in (5, 11, 17))
    weapon = Weapon(
        id=spell_id.removeprefix("spell."),
        kind="spell",
        mode=mode,
        reach=reach,
        attack_bonus=caster.spell_attack,
        damage_dice=count,
        damage_sides=8,
        damage_type=element,
        damage_bonus=cantrip_bonus(caster, spell_id),
    )
    if isinstance(target, BattleObject):
        object_attack(ctx, frame, weapon, target)
        return True
    spell_strike(ctx, frame, target, weapon, spell_id=spell_id)
    return False


def next_turn_round(state, unit):
    active = state.current
    return state.round + int(state.order.index(unit.id) <= state.order.index(active.id))


def on_hit(ctx, frame, caster, target):
    if target.dead:
        return
    if frame.spell_id == WISP:
        buff(ctx, frame, target, WISP_GLOW, until_next_source_end=True)
        effect = next(
            e
            for e in reversed(target.buff)
            if e.definition_id == WISP_GLOW and e.source_id == caster.id
        )
        effect.expires_round = next_turn_round(ctx.state, caster)
    elif frame.spell_id == SHOCK:
        buff(ctx, frame, target, NO_OPPORTUNITY)
        target.buff[-1].expires_on_owner_turn_start = True
    elif frame.spell_id == FROST:
        buff(ctx, frame, target, FROST_SLOW, seconds=6)
        target.buff[-1].expires_round = next_turn_round(ctx.state, caster)


def produce_flame(ctx, frame):
    buff(ctx, frame, actor_for(ctx, frame), FLAME_LIGHT, seconds=600)


def check_hurl(ctx, caster, frame):
    from ...fighter import magic_actions

    check_turn(ctx, caster)
    if not magic_actions(caster) or not has(caster, FLAME_LIGHT):
        raise ValueError("需要动作和手中尚存的燃火术火焰")
    if frame:
        if (
            frame.metamagic
            or frame.through_duplicate
            or frame.through_gaze
            or frame.quickened
            or frame.replace_attack
        ):
            raise ValueError("投掷已有火焰沿用原施法者的位置和动作")
        frame.spell_id = FLAME
        attack_target(ctx, frame, spell_id=FLAME)


def hurl(ctx, frame):
    if frame.stage == "complete":
        ctx.finish()
        return
    ctx.spend(frame, actor_for(ctx, frame), action="actions", magic=True)
    if attack_cantrip(ctx, frame):
        ctx.finish()


def light_range(frame, existing):
    return (existing[0].effect.dc or 120) if existing else range_for(frame, 120)


def verify_lights(ctx, frame, caster, *, existing=()):
    origin = spell_origin(ctx, frame, caster) if frame.spell_id == DANCING else caster
    positions = frame.light_points or ([frame.point] if frame.point is not None else [])
    if (
        (frame.light_points and frame.point is not None)
        or frame.targets
        or frame.altitude
    ):
        raise ValueError("请用 light_points 指定光源位置")
    if (
        len(positions) != len({point.key() for point in positions})
        or not 1 <= len(positions) <= 4
    ):
        raise ValueError("请选择一至四个不同格的光源位置")
    if (
        frame.option not in {None, "figure"}
        or frame.option == "figure"
        and len(positions) != 1
    ):
        raise ValueError("人形光只占一个格")
    if existing and len(positions) != len(existing):
        raise ValueError("为所有现存光源按顺序给出目的地")
    limit = light_range(frame, existing)
    if any(
        not cell_at(ctx.state, point)
        or at_distance(ctx.state, origin.location, point, origin.altitude) > limit
        or separated(ctx.state, origin.location, point)
        for point in positions
    ):
        raise ValueError("光源位置超出施法距离或受到完全掩护")
    if len(positions) > 1 and any(
        not any(
            other != point and at_distance(ctx.state, point, other) <= 20
            for other in positions
        )
        for point in positions
    ):
        raise ValueError("每个光源须在另一个光源 20 尺内")
    for zone, point in zip(existing, positions):
        if at_distance(ctx.state, zone.center, point) > 60:
            raise ValueError("每个光源一次最多移动 60 尺")
    return positions


def check_dancing(ctx, frame):
    verify_lights(ctx, frame, actor_for(ctx, frame))


def dancing(ctx, frame):
    from ...effects import effect_expiry

    caster = actor_for(ctx, frame)
    for index, point in enumerate(verify_lights(ctx, frame, caster)):
        ctx.state.zones.append(
            Zone(
                center=point,
                cells=[point],
                effect=Effect(
                    instance_id=f"{frame.id}:light:{index}",
                    definition_id=LANTERN,
                    source_id=caster.id,
                    concentration_id=frame.id,
                    spell_id=DANCING,
                    expires_round=effect_expiry(ctx.state, 60),
                    option=frame.option,
                    dc=light_range(frame, ()),
                ),
            )
        )
        ctx.emit(
            "dancing_light",
            frame,
            target=f"{frame.id}:light:{index}",
            point=point.model_dump(),
        )


def active_lights(state, caster):
    if not caster.concentration:
        return []
    return [
        z
        for z in state.zones
        if z.effect.definition_id == LANTERN
        and z.effect.source_id == caster.id
        and z.effect.concentration_id == caster.concentration
    ]


def check_move_lights(ctx, caster, frame):
    check_turn(ctx, caster)
    lights = active_lights(ctx.state, caster)
    if not caster.bonus_actions or not lights:
        raise ValueError("需要附赠动作和仍在维持的舞光术")
    if frame:
        if frame.option is not None:
            raise ValueError("移动时保留原有光源形态")
        verify_lights(ctx, frame, caster, existing=lights)


def move_lights(ctx, frame):
    caster = actor_for(ctx, frame)
    lights = active_lights(ctx.state, caster)
    positions = verify_lights(ctx, frame, caster, existing=lights)
    ctx.spend(frame, caster, action="bonus_actions")
    for zone, point in zip(lights, positions):
        zone.center = point
        zone.cells = [point]
        ctx.emit(
            "dancing_light_moved",
            frame,
            target=zone.effect.instance_id,
            point=point.model_dump(),
        )
    ctx.finish()


def refresh_lights(ctx, frame, caster):
    lights = active_lights(ctx.state, caster)
    if not lights:
        return
    in_range = [
        z
        for z in lights
        if at_distance(ctx.state, caster.location, z.center, caster.altitude)
        <= (z.effect.dc or 120)
    ]
    if len(in_range) > 1:
        in_range = [
            z
            for z in in_range
            if any(
                other is not z and at_distance(ctx.state, z.center, other.center) <= 20
                for other in in_range
            )
        ]
    for zone in lights:
        if zone not in in_range:
            ctx.state.zones.remove(zone)
            ctx.emit("dancing_light_ended", frame, target=zone.effect.instance_id)
    if not has_concentration_effect(ctx.state, caster.concentration):
        drop_concentration(ctx, frame, caster)


def end_turn(ctx, unit):
    for obj in ctx.state.objects.values():
        obj.light[:] = [
            e
            for e in obj.light
            if not (
                e.definition_id == WISP_GLOW
                and e.source_id == unit.id
                and e.expires_round is not None
                and e.expires_round <= ctx.state.round
            )
        ]


def shillelagh_weapons(actor):
    return {
        key: weapon
        for key, weapon in combat_weapons(actor).items()
        if weapon.kind == "weapon"
        and weapon.mode == "melee"
        and base_id(weapon) in {"club", "quarterstaff"}
    }


def check_shillelagh(ctx, frame):
    if (
        frame.option not in shillelagh_weapons(actor_for(ctx, frame))
        or frame.targets
        or frame.point
    ):
        raise ValueError("请选择持有的短棒或长棍")


def shillelagh(ctx, frame):
    buff(ctx, frame, actor_for(ctx, frame), ENCHANTED, seconds=60, option=frame.option)


def refresh_weapon(ctx, frame, actor):
    if has(actor, ENCHANTED):
        weapons = shillelagh_weapons(actor)
        clear_matching(
            ctx,
            frame,
            actor,
            lambda e: e.definition_id == ENCHANTED and e.option not in weapons,
        )


def enchanted_weapon(actor, frame, weapon):
    if (
        frame.spell_weapon
        or actor.in_antimagic
        or weapon.mode != "melee"
        or not any(
            e.definition_id == ENCHANTED and e.option == frame.weapon_id
            for e in actor.buff
        )
    ):
        return weapon
    level = sum(actor.classes.values())
    sides = 6 if level >= 17 else 12 if level >= 11 else 10 if level >= 5 else 8
    stat = "str" if frame.damage_choice in STRENGTH_OPTIONS else actor.spell_ability
    delta = (actor.ability_scores.get(stat, 10) - 10) // 2 - ability_modifier(
        actor, weapon
    )
    return weapon.model_copy(
        update={
            "attack_ability": stat,
            "attack_bonus": weapon.attack_bonus + delta,
            "damage_bonus": weapon.damage_bonus + delta,
            "damage_dice": 2 if level >= 17 else 1,
            "damage_sides": sides,
            "damage_type": (
                "force" if frame.damage_choice in FORCE_OPTIONS else weapon.damage_type
            ),
            "magical": True,
        }
    )


def word(ctx, frame):
    owner = ctx.state.creatures[frame.actor_id]
    victims = targets(ctx, frame, 5, maximum=len(ctx.state.creatures))
    count = 1 + sum(sum(owner.classes.values()) >= rank for rank in (5, 11, 17))
    amount = damage_roll(ctx, frame, [6] * count, "damage")
    for target in victims:
        if target is not owner and not save(
            ctx, frame, target, "con", owner.spell_dc, spell=True
        ):
            ctx.damage(frame, target, amount, damage_type="radiant", spell=True)


def spare_target(ctx, frame):
    owner = ctx.state.creatures[frame.actor_id]
    limit = 15 * 2 ** sum(sum(owner.classes.values()) >= rank for rank in (5, 11, 17))
    target = targets(ctx, frame, limit)[0]
    if target.hp or target.dead:
        raise ValueError("维生术要求生命值为 0 且尚未死亡的生物")
    return target


def spare(ctx, frame):
    target = spare_target(ctx, frame)
    target.stable = True
    ctx.emit("stabilized", frame, target=target.id)


def light_target(ctx, frame):
    from ...metamagic import range_for

    caster = ctx.state.creatures[frame.actor_id]
    if len(frame.targets) != 1:
        raise ValueError("Select one object")
    obj = ctx.state.objects.get(frame.targets[0])
    if (
        not obj
        or obj.size > 3
        or at_distance(ctx.state, caster.location, obj.location, caster.altitude)
        > range_for(frame, 5)
    ):
        raise ValueError("Object must be within touch range and Large or smaller")
    return obj


def light(ctx, frame):
    obj = light_target(ctx, frame)
    for other in ctx.state.objects.values():
        other.light[:] = [
            effect for effect in other.light if effect.source_id != frame.actor_id
        ]
    obj.light.append(
        Effect(
            instance_id=frame.id,
            definition_id=LIGHT,
            source_id=frame.actor_id,
            expires_round=effect_expiry(ctx.state, 3600),
            spell_id=frame.spell_id,
            spell_rank=frame.slot,
        )
    )
    ctx.emit("light", frame, target=obj.id, bright=20, dim=40)


def pull_path(ctx, frame):
    caster = ctx.state.creatures[frame.actor_id]
    (victim,) = targets(ctx, frame, cantrip_range(caster, "spell.thorn-whip", 30))
    if frame.point is None:
        return []
    if victim.size > 3 or victim.altitude or caster.altitude:
        raise ValueError("This target cannot be pulled along the ground")
    state = ctx.state
    candidates = [(victim.location, [])]
    while candidates:
        origin, path = candidates.pop(0)
        if origin == frame.point and path:
            return path
        if len(path) == 2:
            continue
        for p in neighbors(origin.model_dump()):
            pos = Position.model_validate(p)
            if (
                open_cell(state, pos, victim)
                and cell_at(state, pos).height == cell_at(state, origin).height
                and distance(state, pos, caster.location)
                < distance(state, origin, caster.location)
            ):
                candidates.append((pos, [*path, pos]))
    raise ValueError("Pull must move the target at most 10 feet toward the caster")


def thorn_whip(ctx, frame):
    caster = ctx.state.creatures[frame.actor_id]
    path = pull_path(ctx, frame)
    level = sum(caster.classes.values())
    count = 1 + sum(level >= threshold for threshold in (5, 11, 17))
    strike = AttackFrame(
        id=f"{frame.id}:whip",
        actor_id=caster.id,
        target_id=frame.targets[0],
        weapon_id="thorn-whip",
        spell_id="spell.thorn-whip",
        overchannel=frame.overchannel,
        forced_path=path,
        spell_weapon=Weapon(
            id="thorn-whip",
            kind="spell",
            attack_bonus=caster.spell_attack,
            reach=30,
            damage_dice=count,
            damage_sides=6,
            damage_type="piercing",
            damage_bonus=cantrip_bonus(caster, "spell.thorn-whip"),
        ),
    )
    frame.stage = "complete"
    ctx.state.pending = PendingAction(
        action_id="core.attack", frame=strike, parent=ctx.state.pending
    )
    return False


ACTIONS = (
    Spell(MOCKERY, 0, mockery_target, mockery).action(),
    Spell(
        RESISTANCE,
        0,
        check_resistance,
        resistance,
        concentration=True,
        traits=SpellTraits(range_kind="touch", duration=60),
    ).action(),
    Spell(
        BLADE_WARD,
        0,
        check_self,
        blade_ward,
        concentration=True,
        traits=SpellTraits(range_kind="self", duration=60),
    ).action(),
    *(
        Spell(
            key,
            0,
            partial(attack_target, spell_id=key),
            attack_cantrip,
            traits=SpellTraits(
                range_kind="touch" if key == SHOCK else "point",
                damage=frozenset({value[0]}),
                attack=True,
            ),
        ).action()
        for key, value in ATTACK_CANTRIPS.items()
        if key != FLAME
    ),
    Spell(
        FLAME,
        0,
        check_self,
        produce_flame,
        bonus=True,
        traits=SpellTraits(range_kind="self", duration=600),
    ).action(),
    Action(HURL, "spell:produce-flame", check_hurl, hurl, CastFrame),
    Spell(
        DANCING,
        0,
        check_dancing,
        dancing,
        concentration=True,
        traits=SpellTraits(duration=60),
    ).action(),
    Action(
        MOVE_LIGHTS, "spell:dancing-lights", check_move_lights, move_lights, CastFrame
    ),
    Spell(
        SHILLELAGH,
        0,
        check_shillelagh,
        shillelagh,
        bonus=True,
        traits=SpellTraits(range_kind="self", duration=60),
    ).action(),
    Spell(
        "spell.word-of-radiance",
        0,
        lambda c, f: targets(c, f, 5, maximum=len(c.state.creatures)),
        word,
    ).action(),
    Spell("spell.spare-the-dying", 0, spare_target, spare).action(),
    Spell("spell.light", 0, light_target, light).action(),
    Spell("spell.thorn-whip", 0, pull_path, thorn_whip).action(),
)

BUFFS = (
    Buff(LIGHT, "spell:light"),
    Buff(MOCKED, "spell:vicious-mockery"),
    *(
        Buff(buff_id, "spell:" + spell_id.removeprefix("spell."))
        for buff_id, spell_id in (
            (RESISTED, RESISTANCE),
            (WARDED, BLADE_WARD),
            (WISP_GLOW, WISP),
            (NO_OPPORTUNITY, SHOCK),
            (FROST_SLOW, FROST),
            (FLAME_LIGHT, FLAME),
            (LANTERN, DANCING),
            (ENCHANTED, SHILLELAGH),
        )
    ),
)
