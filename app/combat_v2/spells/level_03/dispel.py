"""Dispel Magic targeting and spell-level checks."""

from ...actions import actor_for, refresh_conditions
from ...casting import Spell
from ...d20 import test
from ...effects import clear_matching, drop_concentration, has_concentration_effect
from ...geometry import at_distance, object_position, separated
from ...metamagic import range_for
from ...warlock import spell_origin, spell_range

DISPEL = "spell.dispel-magic"


def dispel_target(ctx, frame):
    if frame.point or len(frame.targets) != 1:
        raise ValueError("请选择一名生物、一个物件或一处魔法效应")
    state = ctx.state
    caster = actor_for(ctx, frame)
    origin = spell_origin(ctx, frame, caster)
    key = frame.targets[0]
    unit, obj = state.creatures.get(key), state.objects.get(key)
    zone = next(
        (z for z in state.zones if z.effect.instance_id == key and z.effect.spell_id),
        None,
    )
    if unit is not None and not unit.banished:
        point, altitude = unit.location, unit.altitude
    elif obj is not None:
        point, altitude = object_position(state, obj)
    elif zone is not None and zone.center is not None:
        point, altitude = zone.center, 0
    else:
        raise ValueError("找不到此解除魔法目标")
    if at_distance(
        state, origin.location, point, origin.altitude, altitude
    ) > range_for(frame, spell_range(caster, DISPEL, 120)) or separated(
        state, origin.location, point, exclude_object=obj.id if obj else None
    ):
        raise ValueError("解除魔法目标超出范围或受到完全掩护")
    return unit, obj, zone


def dispel(ctx, frame):
    unit, obj, zone = dispel_target(ctx, frame)
    caster = actor_for(ctx, frame)
    removed = {}
    from ..level_08.protection import ANTIMAGIC
    from ..level_09.prismatic import break_layer, wall_of, WALL
    from ..level_07.areas import BEAD

    prismatic = (
        wall_of(ctx.state, obj)
        if obj
        else zone if zone and zone.effect.definition_id == WALL else None
    )
    if prismatic:
        if prismatic.damage_dice == 7:
            break_layer(ctx, frame, prismatic, "dispel")
        return

    from ...rogue_paths import spell_blocked

    if (direct := unit or obj) and spell_blocked(ctx, frame, direct):
        return

    def passes(spell, rank, source):
        if spell is None or rank is None or spell == ANTIMAGIC:
            return False
        key = spell, rank, source
        if key not in removed:
            if rank <= frame.slot:
                removed[key] = True
            else:
                natural, bonus = test(
                    ctx, frame, caster, f"check:{caster.spell_ability}"
                )
                removed[key] = natural + bonus + caster.spell_modifier >= 10 + rank
        return removed[key]

    def applies(effect):
        return passes(effect.spell_id, effect.spell_rank, effect.source_id)

    if unit is not None:
        clear_matching(ctx, frame, unit, applies)
        owner = ctx.state.creatures.get(unit.summoner)
        if (
            unit.summon_cast
            and owner
            and passes(unit.summon_spell, unit.summon_rank, owner.id)
        ):
            if owner.concentration == unit.summon_cast:
                drop_concentration(ctx, frame, owner)
            else:
                unit.hp = unit.temp_hp = 0
                ctx.emit("summon_ended", frame, target=unit.id)
    elif obj is not None:
        ended = [effect for effect in obj.light if applies(effect)]
        obj.light[:] = [effect for effect in obj.light if effect not in ended]
        for effect in ended:
            check_concentration(ctx, frame, effect)
    elif zone is not None and applies(zone.effect):
        if zone.effect.definition_id == BEAD:
            drop_concentration(ctx, frame, ctx.state.creatures[zone.effect.source_id])
            return
        ctx.state.zones.remove(zone)
        for target in ctx.state.creatures.values():
            clear_matching(
                ctx,
                frame,
                target,
                lambda e: e.concentration_id == zone.effect.concentration_id
                and e.spell_id == zone.effect.spell_id,
            )
        check_concentration(ctx, frame, zone.effect)
    for (spell, rank, _), success in removed.items():
        ctx.emit(
            "dispel",
            frame,
            spell=spell,
            rank=rank,
            success=success,
            target=frame.targets[0],
        )
    refresh_conditions(ctx, frame)


def check_concentration(ctx, frame, effect):
    owner = ctx.state.creatures.get(effect.source_id)
    if (
        owner
        and effect.concentration_id
        and owner.concentration == effect.concentration_id
        and not has_concentration_effect(ctx.state, owner.concentration)
    ):
        drop_concentration(ctx, frame, owner)


ACTIONS = (Spell(DISPEL, 3, dispel_target, dispel).action(),)
