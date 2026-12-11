"""Level 3 spell effects."""

from __future__ import annotations

from ... import wizard
from ...area_spells import area_creatures, make_area
from ...casting import (
    Spell,
    heal_with_dice,
    is_visible,
    spell_damage,
    spell_slots_allowed,
    spend_spell_slot,
    targets,
)
from ...druid_traits import can_cast
from ...effects import FLY, HASTE, LETHARGY, buff, disabled, drop_concentration, save
from ...geometry import at_distance, open_cell, separated
from ...paladin import FEAR, immune
from ...registry import Buff, Decision
from ...spell_attacks import attack_cast, splash
from ...spell_summons import SUMMON_FEY, summon_spirit, summon_target
from ...state import Effect, Zone

DAYLIGHT = "spell.daylight.zone"


def check_revivify(ctx, frame):
    owner = ctx.state.creatures[frame.actor_id]
    if len(frame.targets) != 1:
        raise ValueError("请选择一具遗体")
    target = ctx.state.creatures.get(frame.targets[0])
    if target and target.disintegrated:
        raise ValueError("被解离的生物无法用回生术复活")
    if (
        not target
        or not target.dead
        or target.died_round is None
        or ctx.state.round - target.died_round > 10
        or separated(ctx.state, owner.location, target.location)
        or not open_cell(ctx.state, target.location, target, target.altitude)
        or at_distance(
            ctx.state, owner.location, target.location, owner.altitude, target.altitude
        )
        > 5
    ):
        raise ValueError("回生术只能复活触及范围内一分钟内死亡的目标")
    return target


def revivify(ctx, frame):
    target = check_revivify(ctx, frame)
    target.dead = False
    target.died_round = None
    target.hp = 1
    target.stable = False
    target.death_successes = target.death_failures = 0
    ctx.emit("revived", frame, target=target.id, hp=target.hp)


def daylight_target(ctx, frame):
    from ...geometry import cell_at, visible
    from ...warlock import spell_origin

    caster = ctx.state.creatures[frame.actor_id]
    source = spell_origin(ctx, frame, caster)
    if frame.targets:
        obj = ctx.state.objects.get(frame.targets[0])
        if (
            len(frame.targets) != 1
            or frame.point
            or not obj
            or obj.carried_by
            or obj.condition == "destroyed"
        ):
            raise ValueError("选择未携带的物件")
        point, obj_id = obj.location, obj.id
    else:
        point, obj_id = frame.point, None
    if (
        not point
        or not cell_at(ctx.state, point)
        or at_distance(ctx.state, source.location, point, source.altitude) > 60
        or not visible(ctx.state, caster if frame.through_duplicate else source, point)
    ):
        raise ValueError("选择有效的光源位置")
    return point, obj_id


def daylight(ctx, frame):
    from ...effects import has_concentration_effect
    from ..level_02.areas import MAGICAL_DARKNESS

    center, obj_id = daylight_target(ctx, frame)
    ctx.state.zones.append(
        Zone(
            effect=Effect(
                instance_id=frame.id,
                definition_id=DAYLIGHT,
                source_id=frame.actor_id,
                option=obj_id,
                spell_id=frame.spell_id,
                spell_rank=frame.slot,
            ),
            center=center,
            cells=[],
        )
    )
    for zone in list(ctx.state.zones):
        if zone.effect.definition_id != MAGICAL_DARKNESS or zone.effect.spell_rank > 3:
            continue
        obj = ctx.state.objects.get(zone.effect.option)
        if (
            not zone.center
            or at_distance(ctx.state, center, obj.location if obj else zone.center) > 75
        ):
            continue
        if not separated(
            ctx.state,
            center,
            obj.location if obj else zone.center,
            exclude_object=obj.id if obj else None,
        ):
            ctx.state.zones.remove(zone)
            source = ctx.state.creatures[zone.effect.source_id]
            if (
                source.concentration == zone.effect.concentration_id
                and not has_concentration_effect(ctx.state, source.concentration)
            ):
                drop_concentration(ctx, frame, source)
    from ..level_09.prismatic import exposed_to_daylight

    exposed_to_daylight(ctx,frame)
    ctx.emit("sunlight", frame, point=center.model_dump())


def daylight_sources(state):
    for zone in state.zones:
        if zone.effect.definition_id == DAYLIGHT:
            obj = state.objects.get(zone.effect.option)
            if zone.effect.option and (
                not obj or obj.covered or obj.hp == 0 or obj.condition == "destroyed"
            ):
                continue
            yield (obj.location if obj else zone.center, obj.id if obj else None)


FEAR_SPELL = "spell.fear"
FEAR_PANIC = FEAR_SPELL + ".panic"


def fear_area(ctx, frame):
    return make_area(ctx, frame, "cone", 30)


def cast_fear(ctx, frame):
    from ...rogue_paths import theft

    caster = ctx.state.creatures[frame.actor_id]
    victims = area_creatures(ctx.state, fear_area(ctx, frame))
    theft(ctx, frame, victims)
    for unit in victims:
        if immune(ctx.state, unit, "frightened"):
            continue
        if not save(
            ctx, frame, unit, "wis", caster.spell_dc, condition="frightened", spell=True
        ):
            buff(
                ctx,
                frame,
                unit,
                FEAR,
                seconds=60,
                dc=caster.spell_dc,
                option=FEAR_PANIC,
                concentration=True,
            )
            ctx.emit("fear_dropped_weapons", frame, target=unit.id)


def fear_turn(ctx, frame, unit):
    from ...actions import movement_routes
    from ...effects import disabled, speed
    from ...geometry import at_distance
    from ...state import MoveFrame, PendingAction

    effect = next((e for e in unit.buff if e.option == FEAR_PANIC), None)
    if effect is None or disabled(unit):
        return False
    caster = ctx.state.creatures[effect.source_id]

    def distance(point):
        return at_distance(
            ctx.state, caster.location, point, caster.altitude, unit.altitude
        )

    if not movement_routes(
        ctx.state,
        unit,
        unit.movement + speed(unit),
        can_step=lambda a, b: distance(b) >= distance(a),
    ):
        return True
    if unit.actions and speed(unit):
        ctx.spend(frame, unit, action="actions")
        unit.dashes += 1
        unit.movement += speed(unit)
    routes = movement_routes(
        ctx.state, unit, unit.movement, can_step=lambda a, b: distance(b) >= distance(a)
    )
    if not routes:
        return True
    _, path = max(routes.values(), key=lambda route: (distance(route[1][-1]), route[0]))
    ctx.state.pending = PendingAction(
        action_id="core.move",
        frame=MoveFrame(id=frame.id + ":flee", actor_id=unit.id, path=path),
    )
    return True


def recover_from_fear(ctx, frame, unit):
    from ...effects import clear_matching
    from ...geometry import sees_creature
    from ...metamagic import continuing_effect

    for effect in list(unit.buff):
        if effect.option != FEAR_PANIC or not unit.hp:
            continue
        caster = ctx.state.creatures[effect.source_id]
        if not sees_creature(ctx.state, unit, caster) and save(
            ctx,
            continuing_effect(frame, effect),
            unit,
            "wis",
            effect.dc,
            condition="frightened",
            spell=True,
        ):
            clear_matching(
                ctx, frame, unit, lambda entry: entry.instance_id == effect.instance_id
            )


LIGHTNING_ARROW = "spell.lightning-arrow"
TRIGGERED_RANKS = {LIGHTNING_ARROW: 3}


def lightning_arrow(ctx, frame, actor, target, weapon):
    from ...rogue_paths import theft

    if frame.spell_weapon or weapon.kind != "weapon" or weapon.mode != "ranged":
        return False
    result = attack_cast(ctx, frame, actor, target, LIGHTNING_ARROW, 3)
    if not result:
        return False
    cast, countered = result
    if countered:
        return False
    theft(ctx, cast, (target,))
    amount = spell_damage(
        ctx, cast, [8] * (cast.slot + 1) * (2 if frame.critical else 1), LIGHTNING_ARROW
    )
    if target.id not in cast.rogue_spell_protected:
        ctx.damage(
            cast,
            target,
            amount if frame.hit else amount // 2,
            damage_type="lightning",
            spell=True,
        )
    splash(ctx, cast, actor, target, 10, cast.slot - 1, 8, "lightning")
    return True


COUNTER = "spell.counterspell"


def mass_healing_word(ctx, frame):
    heal_with_dice(ctx, frame, targets(ctx, frame, 60, maximum=6), frame.slot - 1, 4)


def fly(ctx, frame):
    for unit in targets(ctx, frame, 5, maximum=frame.slot - 2, willing=True):
        buff(ctx, frame, unit, FLY, seconds=600, concentration=True)


def haste(ctx, frame):
    (unit,) = targets(ctx, frame, 30, willing=True)
    buff(ctx, frame, unit, HASTE, seconds=60, concentration=True)
    if unit is ctx.state.current:
        unit.haste_action = 1


def counter_rank(unit):
    from ...warlock import pact_slot

    rank = pact_slot(unit)
    return int(rank) if rank and int(rank) >= 3 else 3


def counter_options(ctx, caster, unit):
    from ..level_08.protection import can_use_magic

    signature = wizard.signature_pool(COUNTER)
    free = signature in wizard.free_casts(unit, COUNTER, 3)
    rank = counter_rank(unit)
    paid = unit.spell_slots.get(str(rank), 0) and spell_slots_allowed(ctx, unit)
    if (
        ctx.state.allied(unit, caster)
        or f"quickened-spell:{unit.id}" in ctx.state.used_this_turn
        or not (COUNTER in unit.feature or wizard.always_prepared(unit, COUNTER))
        or disabled(unit)
        or not can_use_magic(unit)
        or not can_cast(unit, COUNTER)
        or not unit.reactions
        or not (free or paid)
        or not is_visible(ctx, unit, caster, 60)
    ):
        return None
    return ([signature, f"slot:{rank}"] if paid else [signature]) if free else []


def offer_counter(ctx, frame):
    caster = ctx.state.creatures[frame.actor_id]
    for key in ctx.state.order:
        if key in frame.offered:
            continue
        unit = ctx.state.creatures[key]
        payments = counter_options(ctx, caster, unit)
        if payments is not None:
            frame.offered.append(key)
            ctx.offer(frame, unit, COUNTER, key, target_ids=payments)
            return True
    return False


def counterspell(ctx, frame, unit):
    from ..level_01.effects import end_sanctuary

    end_sanctuary(ctx, frame, unit)
    caster = ctx.state.creatures[frame.actor_id]
    signature = wizard.signature_pool(COUNTER)
    ctx.spend(frame, unit, action="reactions")
    if ctx.chosen_target_id == signature:
        unit.resources.setdefault(signature, 1)
        ctx.spend(frame, unit, resource=signature)
    counter = frame.model_copy(update={
        "actor_id": unit.id, "spell_id": COUNTER,
        "slot": 3 if ctx.chosen_target_id == signature else counter_rank(unit),
        "spell_source_point": unit.location, "spell_source_altitude": unit.altitude,
    })
    blocked = not save(ctx, counter, caster, "con", unit.spell_dc, spell=True)
    if ctx.chosen_target_id != signature:
        if blocked or not wizard.school(unit, "abjurer", 10):
            spend_spell_slot(ctx, frame, unit, counter_rank(unit), COUNTER)
        else:
            ctx.emit("slot_retained", frame, owner=unit.id, spell=COUNTER, rank=3)
    if blocked:
        frame.stage = "canceled"
        ctx.emit("countered", frame, caster=caster.id)


ACTIONS = (
    Spell("spell.revivify", 3, check_revivify, revivify).action(),
    Spell("spell.daylight", 3, daylight_target, daylight).action(),
    Spell(FEAR_SPELL, 3, fear_area, cast_fear, concentration=True, preview_area=fear_area).action(),
    Spell(
        "spell.mass-healing-word",
        3,
        lambda ctx, f: targets(ctx, f, 60, maximum=6),
        mass_healing_word,
        bonus=True,
        heals=True,
    ).action(),
    Spell(
        "spell.fly",
        3,
        lambda ctx, f: targets(ctx, f, 5, maximum=f.slot - 2, willing=True),
        fly,
        concentration=True,
    ).action(),
    Spell(
        "spell.haste",
        3,
        lambda ctx, f: targets(ctx, f, 30, willing=True),
        haste,
        concentration=True,
    ).action(),
    Spell(
        SUMMON_FEY,
        3,
        lambda c, f: summon_target(c, f, SUMMON_FEY),
        summon_spirit,
        concentration=True,
    ).action(),
)

BUFFS = (
    Buff(FLY, "spell:fly"),
    Buff(LETHARGY, "spell:haste"),
    Buff(HASTE, "spell:haste", lambda _: 2),
    Buff(DAYLIGHT, "spell:daylight"),
)

DECISIONS = (Decision(COUNTER, "spell:counterspell", counterspell),)
