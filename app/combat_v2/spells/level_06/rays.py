"""Chain Lightning, Disintegrate and Sunbeam."""

from ...area_spells import area_creatures, make_area
from ...casting import Spell, spell_damage
from ...effects import BLINDED, buff, save
from ...geometry import (
    at_distance,
    cell_at,
    object_position,
    sees_creature,
    separated,
    visible,
)
from ...metamagic import SpellTraits, continuing_effect, range_for
from ...paladin import allowed_budget, immune
from ...registry import Action, Buff
from ...rogue_paths import spell_blocked, theft
from ...state import BattleObject, CastFrame
from ...warlock import spell_origin, spell_range
from ..level_05.control import save_damage
from ..cantrips.effects import next_turn_round

CHAIN = "spell.chain-lightning"
DISINTEGRATE = "spell.disintegrate"
SUNBEAM = "spell.sunbeam"
LIGHT = SUNBEAM + ".light"
BEAM = SUNBEAM + ".beam"


def entities(ctx, frame, feet, *, maximum=1):
    state = ctx.state
    caster = state.creatures[frame.actor_id]
    origin = spell_origin(ctx, frame, caster)
    feet = range_for(frame, spell_range(caster, frame.spell_id, feet))
    if not 1 <= len(frame.targets) <= maximum or len(set(frame.targets)) != len(
        frame.targets
    ):
        raise ValueError("请选择数量合法且互不重复的目标")
    targets = []
    for key in frame.targets:
        target = state.creatures.get(key) or state.objects.get(key)
        if (
            target is None
            or target.hp == 0
            or isinstance(target, BattleObject)
            and target.condition == "destroyed"
        ):
            raise ValueError("法术目标不可用")
        if not isinstance(target, BattleObject) and (target.banished or target.dead):
            raise ValueError("目标不在战场")
        pos, altitude = (
            object_position(state, target)
            if isinstance(target, BattleObject)
            else (target.location, target.altitude)
        )
        if not targets:
            if (
                at_distance(state, origin.location, pos, origin.altitude, altitude)
                > feet
                or not visible(
                    state,
                    origin,
                    pos,
                    altitude,
                    exclude_object=key if isinstance(target, BattleObject) else None,
                )
                or (
                    not isinstance(target, BattleObject)
                    and not sees_creature(state, origin, target)
                )
            ):
                raise ValueError("首个目标须在射程内且可见")
        else:
            head, head_altitude = targets[0][1:]
            if at_distance(state, head, pos, head_altitude, altitude) > 30 or separated(
                state, head, pos, exclude_object=key
            ):
                raise ValueError("分支目标须在首个目标 30 尺内且无遮挡")
        targets.append((target, pos, altitude))
    return [entry[0] for entry in targets]


def chain_targets(ctx, frame):
    return entities(ctx, frame, 150, maximum=frame.slot - 2)


def chain(ctx, frame):
    caster = ctx.state.creatures[frame.actor_id]
    victims = chain_targets(ctx, frame)
    theft(ctx, frame, [unit for unit in victims if not isinstance(unit, BattleObject)])
    amount = spell_damage(ctx, frame, [8] * 10, "chain_lightning")
    for unit in victims:
        if spell_blocked(ctx, frame, unit):
            continue
        if isinstance(unit, BattleObject):
            ctx.damage_object(frame, unit, amount, "lightning")
        else:
            passed = save(ctx, frame, unit, "dex", caster.spell_dc, spell=True)
            ctx.damage(
                frame,
                unit,
                save_damage(ctx, unit, passed, amount, dex=True, frame=frame),
                damage_type="lightning",
                spell=True,
            )


def disintegrate_target(ctx, frame):
    unit = entities(ctx, frame, 60)[0]
    if isinstance(unit, BattleObject) and unit.magical and not unit.magical_force:
        raise ValueError("解离术无法摧毁普通魔法物件")
    if frame.point and not (
        isinstance(unit, BattleObject)
        and unit.size > 3
        and frame.point in unit.footprint
    ):
        raise ValueError("只有巨大以上的物件可以选定局部地格解离")
    return unit


def disintegrate(ctx, frame):
    caster = ctx.state.creatures[frame.actor_id]
    unit = disintegrate_target(ctx, frame)
    if spell_blocked(ctx, frame, unit):
        return
    if isinstance(unit, BattleObject):
        if unit.size <= 3:
            ctx.destroy_object(frame, unit)
        else:
            pos, _ = object_position(ctx.state, unit)
            center = frame.point or pos
            if center not in unit.footprint:
                raise ValueError("解离大型物件的一部分时请选择其占据的地格")
            cells = [
                point
                for point in unit.footprint
                if at_distance(ctx.state, center, point) > 5
            ]
            if cells:
                unit.cells = cells
                unit.location = cells[0]
                ctx.emit("object_breached", frame, target=unit.id)
            else:
                ctx.destroy_object(frame, unit)
        return
    theft(ctx, frame, (unit,))
    if not save(ctx, frame, unit, "dex", caster.spell_dc, spell=True):
        amount = 40 + spell_damage(
            ctx, frame, [6] * (10 + 3 * (frame.slot - 6)), "disintegrate"
        )
        previous = unit.hp
        ctx.damage(frame, unit, amount, damage_type="force", spell=True)
        if previous and not unit.hp:
            unit.dead = True
            unit.stable = False
            unit.disintegrated = True
            unit.died_round = ctx.state.round
            unit.weapons = {
                key: weapon for key, weapon in unit.weapons.items() if weapon.magical
            }
            ctx.emit("disintegrated", frame, target=unit.id)


def beam_area(ctx, frame):
    if not frame.point or not cell_at(ctx.state, frame.point):
        raise ValueError("请选择阳炎射线方向")
    return make_area(ctx, frame, "line", 60)


def illuminate(ctx, frame):
    caster = ctx.state.creatures[frame.actor_id]
    victims = area_creatures(ctx.state, beam_area(ctx, frame))
    theft(ctx, frame, victims)
    amount = spell_damage(ctx, frame, [8] * 6, "sunbeam")
    for unit in victims:
        if spell_blocked(ctx, frame, unit):
            continue
        passed = save(
            ctx, frame, unit, "con", caster.spell_dc, spell=True, condition="blinded"
        )
        ctx.damage(
            frame,
            unit,
            save_damage(ctx, unit, passed, amount),
            damage_type="radiant",
            spell=True,
        )
        if unit.hp and not passed and not immune(ctx.state, unit, "blinded"):
            buff(ctx, frame, unit, BLINDED)
            effect = next(
                (
                    e
                    for e in reversed(unit.buff)
                    if e.definition_id == BLINDED
                    and e.spell_id == SUNBEAM
                    and e.source_id == caster.id
                ),
                None,
            )
            if effect:
                effect.expires_round = next_turn_round(ctx.state, caster)


def cast_sunbeam(ctx, frame):
    buff(
        ctx,
        frame,
        ctx.state.creatures[frame.actor_id],
        LIGHT,
        seconds=60,
        concentration=True,
    )
    illuminate(ctx, frame)


def light_effect(caster):
    return next(
        (
            e
            for e in caster.buff
            if e.definition_id == LIGHT and e.concentration_id == caster.concentration
        ),
        None,
    )


def check_beam(ctx, caster, frame):
    from ...actions import check_turn

    check_turn(ctx, caster)
    allowed_budget(ctx, caster, "actions")
    if caster.actions <= caster.fighter_surge_actions or not light_effect(caster):
        raise ValueError("再次发射阳炎射线需要维持专注及一个魔法动作")
    if frame:
        beam_area(ctx, frame)


def fire_beam(ctx, frame):
    caster = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, caster, action="actions", magic=True)
    effect = light_effect(caster)
    frame.spell_id, frame.slot = SUNBEAM, effect.spell_rank
    frame.spell_source_point = effect.spell_source_point
    frame.spell_source_altitude = effect.spell_source_altitude
    illuminate(ctx, frame)
    ctx.finish()


ACTIONS = (
    Spell(
        CHAIN,
        6,
        chain_targets,
        chain,
        traits=SpellTraits(save=True, damage=frozenset({"lightning"})),
    ).action(),
    Spell(
        DISINTEGRATE,
        6,
        disintegrate_target,
        disintegrate,
        traits=SpellTraits(save=True, damage=frozenset({"force"})),
    ).action(),
    Spell(
        SUNBEAM,
        6,
        beam_area,
        cast_sunbeam,
        concentration=True,
        preview_area=beam_area,
        traits=SpellTraits(save=True, damage=frozenset({"radiant"}), duration=60),
    ).action(),
    Action(BEAM, "spell:sunbeam", check_beam, fire_beam, CastFrame),
)
BUFFS = (Buff(LIGHT, "spell:sunbeam"),)
