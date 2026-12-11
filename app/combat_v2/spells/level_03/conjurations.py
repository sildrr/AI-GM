"""Call Lightning and the spectral pack from Conjure Animals."""

from ..level_05.control import save_damage
from ...actions import actor_for, check_turn
from ...casting import Spell, point_target, spell_damage
from ...d20 import ask
from ...effects import save
from ...geometry import at_distance, open_cell, sees_creature, visible, separated
from ...metamagic import SpellTraits, continuing_effect, range_for
from ...registry import Action, Buff
from ...rogue_paths import theft
from ...state import CastFrame, Effect, Zone
from ...warlock import spell_origin, spell_range

LIGHTNING = "spell.call-lightning"
CLOUD = LIGHTNING + ".cloud"
BOLT = LIGHTNING + ".bolt"
ANIMALS = "spell.conjure-animals"
PACK = ANIMALS + ".pack"
MOVE_PACK = ANIMALS + ".move"


def active(ctx, caster, key):
    return next((z for z in ctx.state.zones if z.effect.definition_id == key
                 and z.effect.concentration_id == caster.concentration), None)


def zone_for(ctx, frame, key, center, *, altitude=0):
    zone = Zone(
        center=center, cells=[center], altitude=altitude,
        damage_dice=frame.slot + int(key == CLOUD and ctx.state.stormy),
        effect=Effect(
            instance_id=frame.id, definition_id=key, spell_id=frame.spell_id,
            spell_rank=frame.slot, source_id=frame.actor_id, concentration_id=frame.id,
            dc=actor_for(ctx, frame).spell_dc, option=frame.option, metamagic=frame.metamagic,
            spell_source_point=frame.spell_source_point, spell_source_altitude=frame.spell_source_altitude,
        ),
    )
    ctx.state.zones.append(zone)
    ctx.emit("zone", frame, definition_id=key, point=center.model_dump())
    return zone


def aim_lightning(ctx, frame, center, altitude):
    from ...geometry import cell_at, world_position
    from math import hypot

    origin = spell_origin(ctx, frame, actor_for(ctx, frame))
    if frame.targets or not frame.point or not cell_at(ctx.state, frame.point):
        raise ValueError("请选择风暴云下方的地格")
    x, y, z = world_position(ctx.state, frame.point)
    cx, cy, cz = world_position(ctx.state, center, altitude)
    if z >= cz or hypot(x - cx, y - cy) > 60 or not visible(ctx.state, origin, frame.point):
        raise ValueError("落雷点须可见且位于风暴云下方")


def cloud_target(ctx, frame):
    from ...geometry import cell_at

    caster = actor_for(ctx, frame)
    origin = spell_origin(ctx, frame, caster)
    center = frame.companion_point or origin.location
    altitude = 60 if frame.altitude is None else frame.altitude
    if (
        not cell_at(ctx.state, center)
        or cell_at(ctx.state, center).height + altitude
        <= cell_at(ctx.state, origin.location).height + origin.altitude
        or at_distance(ctx.state, origin.location, center, origin.altitude, altitude)
        > range_for(frame, spell_range(caster, LIGHTNING, 120))
        or not visible(ctx.state, origin, center, altitude)
    ):
        raise ValueError("风暴云中心超出范围或不可见")
    aim_lightning(ctx, frame, center, altitude)
    return center, altitude


def strike(ctx, frame, zone):
    cast = frame if frame.spell_id == LIGHTNING else continuing_effect(frame, zone.effect)
    units = [
        unit for unit in ctx.state.creatures.values()
        if unit.hp and not unit.banished
        and at_distance(ctx.state, frame.point, unit.location, 0, unit.altitude) <= 5
        and not separated(ctx.state, frame.point, unit.location)
    ]
    theft(ctx, cast, units)
    amount = spell_damage(ctx, cast, [10] * zone.damage_dice, "call_lightning")
    for unit in units:
        if unit.id not in cast.rogue_spell_protected:
            passed = save(ctx, cast, unit, "dex", zone.effect.dc, spell=True)
            ctx.damage(cast, unit, save_damage(ctx, unit, passed, amount, dex=True, frame=cast), damage_type="lightning", spell=True)


def lightning(ctx, frame):
    center, altitude = cloud_target(ctx, frame)
    strike(ctx, frame, zone_for(ctx, frame, CLOUD, center, altitude=altitude))


def check_bolt(ctx, caster, frame):
    check_turn(ctx, caster)
    zone = active(ctx, caster, CLOUD)
    if not zone or caster.actions <= caster.fighter_surge_actions:
        raise ValueError("需要维持召雷术和一个魔法动作")
    if frame:
        aim_lightning(ctx, frame, zone.center, zone.altitude)


def bolt(ctx, frame):
    caster = actor_for(ctx, frame)
    ctx.spend(frame, caster, action="actions", magic=True)
    strike(ctx, frame, active(ctx, caster, CLOUD))
    ctx.finish()


def pack_target(ctx, frame):
    if frame.targets or frame.option not in {None, "wolves", "snakes", "birds"}:
        raise ValueError("请选择兽群形态和空地")
    point_target(ctx, frame, 60, free=True)


def animals(ctx, frame):
    zone_for(ctx, frame, PACK, frame.point)


def close_to_pack(state, zone, point, altitude, radius):
    return at_distance(state, zone.center, point, 0, altitude) <= radius and not separated(
        state, zone.center, point
    )


def strength_advantage(state, unit):
    return any(z.effect.definition_id == PACK and z.effect.source_id == unit.id
               and close_to_pack(state, z, unit.location, unit.altitude, 5) for z in state.zones)


def pack_hit(ctx, frame, zone, target):
    key = f"pack-hit:{zone.effect.instance_id}:{target.id}"
    source = ctx.state.creatures[zone.effect.source_id]
    if not target.hp or not sees_creature(ctx.state, source, target) or key in ctx.state.used_this_turn:
        return
    if ctx.journal is None or not ask(ctx, frame, source, ANIMALS, target, "pack-save"):
        return
    ctx.state.used_this_turn.append(key)
    cast = continuing_effect(frame, zone.effect)
    theft(ctx, cast, (target,))
    if target.id not in cast.rogue_spell_protected and not save(ctx, cast, target, "dex", zone.effect.dc, spell=True):
        ctx.damage(cast, target, spell_damage(ctx, cast, [10] * cast.slot, "conjure_animals"),
                   damage_type="slashing", spell=True)


def position_changed(ctx, frame, unit, previous, *, traversed):
    if traversed and ctx.state.current is unit and active(ctx, unit, PACK):
        key = f"pack-may-move:{unit.id}"
        if key not in ctx.state.used_this_turn:
            ctx.state.used_this_turn.append(key)
    for zone in list(ctx.state.zones):
        if zone.effect.definition_id == PACK and close_to_pack(
            ctx.state, zone, unit.location, unit.altitude, 10
        ) and not close_to_pack(ctx.state, zone, *previous, 10):
            pack_hit(ctx, frame, zone, unit)


def end_turn(ctx, frame, unit):
    for zone in list(ctx.state.zones):
        if zone.effect.definition_id == PACK and close_to_pack(ctx.state, zone, unit.location, unit.altitude, 10):
            pack_hit(ctx, frame, zone, unit)


def check_move_pack(ctx, caster, frame):
    check_turn(ctx, caster)
    zone = active(ctx, caster, PACK)
    if not zone or f"pack-may-move:{caster.id}" not in ctx.state.used_this_turn or f"pack-moved:{caster.id}" in ctx.state.used_this_turn:
        raise ValueError("维持兽群且本回合移动后，才可移动兽群一次")
    if frame and (
        not frame.point or not open_cell(ctx.state, frame.point)
        or not visible(ctx.state, caster, frame.point)
        or at_distance(ctx.state, zone.center, frame.point) > 30
        or separated(ctx.state, zone.center, frame.point)
    ):
        raise ValueError("兽群目的地须为 30 尺内可见的空地")


def move_pack(ctx, frame):
    caster = actor_for(ctx, frame)
    zone = active(ctx, caster, PACK)
    previous = zone.model_copy()
    zone.center, zone.cells = frame.point, [frame.point]
    ctx.state.used_this_turn.append(f"pack-moved:{caster.id}")
    ctx.emit("zone_moved", frame, definition_id=PACK, point=frame.point.model_dump())
    for unit in list(ctx.state.creatures.values()):
        if zone not in ctx.state.zones:
            break
        if close_to_pack(ctx.state, zone, unit.location, unit.altitude, 10) and not close_to_pack(
            ctx.state, previous, unit.location, unit.altitude, 10
        ):
            pack_hit(ctx, frame, zone, unit)
    ctx.finish()


ACTIONS = (
    Spell(LIGHTNING, 3, cloud_target, lightning, concentration=True,
          traits=SpellTraits(save=True, duration=600, damage=frozenset({"lightning"}))).action(),
    Spell(ANIMALS, 3, pack_target, animals, concentration=True, traits=SpellTraits(duration=600)).action(),
    Action(BOLT, "spell:call-lightning", check_bolt, bolt, CastFrame),
    Action(MOVE_PACK, "spell:conjure-animals", check_move_pack, move_pack, CastFrame),
)
BUFFS = (Buff(CLOUD, "spell:call-lightning"), Buff(PACK, "spell:conjure-animals"))
