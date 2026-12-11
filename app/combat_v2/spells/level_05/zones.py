"""Elemental restraint, Jallarzi's storm, and Yolande's aura."""

from ...actions import actor_for
from ...area_spells import SCULPT
from ...casting import Spell, check_self, point_target, spell_damage
from ...d20 import ask
from ...effects import buff, clear_matching, effect_expiry, save
from ...geometry import at_distance, separated, sees_creature, world_position
from ...metamagic import SpellTraits, continuing_effect
from ...paladin import immune
from ...registry import Buff
from ...rogue_paths import theft
from ...weapon_mastery import push_target
from ..level_03.conjurations import zone_for
from .control import save_damage

ELEMENTAL = "spell.conjure-elemental"
SPIRIT = ELEMENTAL + ".spirit"
BOUND = ELEMENTAL + ".restrained"
ELEMENTS = {"air": "lightning", "earth": "thunder", "fire": "fire", "water": "cold"}
JALLARZI = "spell.jallarzi-s-storm-of-radiance"
STORM = JALLARZI + ".zone"
YOLANDE = "spell.yolande-s-regal-presence"
PRESENCE = YOLANDE + ".effect"


def elemental_target(ctx, frame):
    if frame.targets or frame.option not in ELEMENTS:
        raise ValueError("请选择风、土、火、水之一及空置地格")
    point_target(ctx, frame, 60, free=True, requires_sight=False)


def elemental(ctx, frame):
    zone_for(ctx, frame, SPIRIT, frame.point)


def storm_target(ctx, frame):
    if frame.targets:
        raise ValueError("请指定光辉风暴的区域中心")
    point_target(ctx, frame, 120)
    if frame.protected:
        ctx.registry.area_rules[SCULPT].validate(
            ctx, frame, storm_victims(ctx.state, frame.point)
        )


def storm_cells(state, center):
    cx, cy, _ = world_position(state, center)
    for cell in state.cells:
        x, y, _ = world_position(state, cell.location)
        if (x - cx) ** 2 + (y - cy) ** 2 <= 100 + 1e-6 and not separated(
            state, center, cell.location
        ):
            yield cell.location


def storm_victims(state, center):
    cells = {point.key() for point in storm_cells(state, center)}
    floor = world_position(state, center)[2]
    return [
        unit
        for unit in state.creatures.values()
        if unit.hp
        and not unit.banished
        and unit.location.key() in cells
        and 0 <= world_position(state, unit.location, unit.altitude)[2] - floor < 40
    ]


def storm(ctx, frame):
    zone = zone_for(ctx, frame, STORM, frame.point)
    zone.effect.expires_round = effect_expiry(ctx.state, 60)
    zone.cells = list(storm_cells(ctx.state, zone.center))
    zone.protected = list(frame.protected)
    for unit in list(ctx.state.creatures.values()):
        if in_storm(ctx.state, zone, unit.location, unit.altitude):
            storm_hit(ctx, frame, zone, unit)


def in_storm(state, zone, point, altitude):
    return (
        point in zone.cells
        and 0
        <= world_position(state, point, altitude)[2]
        - world_position(state, zone.center)[2]
        < 40
    )


def storm_affects(state, unit):
    return any(
        z.effect.definition_id == STORM
        and in_storm(state, z, unit.location, unit.altitude)
        for z in state.zones
    )


def blinded(state, unit):
    return storm_affects(state, unit) and not immune(state, unit, "blinded")


def deafened(state, unit):
    return storm_affects(state, unit) and not immune(state, unit, "deafened")


def storm_hit(ctx, frame, zone, unit):
    key = f"storm:{zone.effect.instance_id}:{unit.id}"
    if (
        not unit.hp
        or unit.banished
        or zone not in ctx.state.zones
        or key in ctx.state.used_this_turn
    ):
        return
    ctx.state.used_this_turn.append(key)
    if unit.id in zone.protected:
        ctx.emit(
            "save",
            frame,
            target=unit.id,
            ability="con",
            dc=zone.effect.dc,
            success=True,
            automatic=True,
        )
        return
    cast = continuing_effect(frame, zone.effect)
    theft(ctx, cast, (unit,))
    if unit.id in cast.rogue_spell_protected:
        return
    passed = save(ctx, cast, unit, "con", zone.effect.dc, spell=True)
    dice = [10] * (cast.slot - 3)
    radiant = save_damage(
        ctx, unit, passed, spell_damage(ctx, cast, dice, "storm_radiant")
    )
    thunder = save_damage(
        ctx, unit, passed, spell_damage(ctx, cast, dice, "storm_thunder", empower=False)
    )
    if radiant or thunder:
        ctx.damage(
            cast,
            unit,
            radiant,
            damage_type="radiant",
            extra=[("thunder", thunder)],
            spell=True,
        )


def held_by(unit, zone):
    return next(
        (
            e
            for e in unit.buff
            if e.definition_id == BOUND
            and e.concentration_id == zone.effect.concentration_id
        ),
        None,
    )


def elemental_exposure(ctx, frame, zone, unit, *, repeated=False):
    state = ctx.state
    owner = state.creatures[zone.effect.source_id]
    if zone not in state.zones or not unit.hp or unit.banished or not owner.hp:
        return
    if not repeated:
        if (
            immune(state, unit, "restrained")
            or not sees_creature(state, owner, unit)
            or any(
                other.hp and not other.banished and held_by(other, zone)
                for other in state.creatures.values()
            )
        ):
            return
        if not ctx.journal or not ask(
            ctx, frame, owner, ELEMENTAL, unit, "elemental-save"
        ):
            return
    cast = continuing_effect(frame, zone.effect)
    cast.id = zone.effect.instance_id
    theft(ctx, cast, (unit,))
    if unit.id in cast.rogue_spell_protected:
        return
    if save(ctx, cast, unit, "dex", zone.effect.dc, spell=True, condition="restrained"):
        if repeated:
            effect = held_by(unit, zone)
            clear_matching(ctx, frame, unit, lambda e: e is effect)
        return
    count = (4 if repeated else 8) + cast.slot - 5
    amount = spell_damage(ctx, cast, [8] * count, "elemental_spirit")
    ctx.damage(cast, unit, amount, damage_type=ELEMENTS[zone.effect.option], spell=True)
    if not repeated and unit.hp and zone in state.zones:
        buff(ctx, cast, unit, BOUND, concentration=True)


def presence(ctx, frame):
    caster = actor_for(ctx, frame)
    buff(
        ctx, frame, caster, PRESENCE, seconds=60, concentration=True, dc=caster.spell_dc
    )


def in_presence(state, center, altitude, unit):
    return at_distance(
        state, center, unit.location, altitude, unit.altitude
    ) <= 10 and not separated(state, center, unit.location)


def presence_hit(ctx, frame, source, effect, target):
    key = f"presence:{effect.instance_id}:{target.id}"
    if (
        source is target
        or not target.hp
        or target.banished
        or not source.hp
        or source.banished
        or not sees_creature(ctx.state, source, target)
        or key in ctx.state.used_this_turn
        or not ctx.journal
    ):
        return
    if not ask(ctx, frame, source, YOLANDE, target, "presence-save"):
        return
    ctx.state.used_this_turn.append(key)
    cast = continuing_effect(frame, effect)
    theft(ctx, cast, (target,))
    if target.id in cast.rogue_spell_protected:
        return
    passed = save(ctx, cast, target, "wis", effect.dc, spell=True)
    amount = spell_damage(ctx, cast, [6] * 4, "regal_presence")
    ctx.damage(
        cast,
        target,
        save_damage(ctx, target, passed, amount),
        damage_type="psychic",
        spell=True,
    )
    if not passed and target.hp:
        if not immune(ctx.state, target, "prone"):
            target.prone = True
            ctx.emit("prone", cast, target=target.id)
        if ask(ctx, frame, source, YOLANDE, target, "presence-push"):
            push_target(ctx, cast, source, target, 10)


def moved(ctx, frame, unit, previous):
    state = ctx.state
    for zone in list(state.zones):
        key = zone.effect.definition_id
        if (
            key == STORM
            and in_storm(state, zone, unit.location, unit.altitude)
            and not in_storm(state, zone, *previous)
        ):
            storm_hit(ctx, frame, zone, unit)
        elif (
            key == SPIRIT
            and unit.location == zone.center
            and not unit.altitude
            and previous != (zone.center, 0)
        ):
            elemental_exposure(ctx, frame, zone, unit)
    for source in list(state.creatures.values()):
        effect = next((e for e in source.buff if e.definition_id == PRESENCE), None)
        if not effect:
            continue
        for target in list(state.creatures.values()) if source is unit else [unit]:
            if effect not in source.buff or not in_presence(
                state, source.location, source.altitude, target
            ):
                continue
            if source is unit:
                was_inside = in_presence(state, *previous, target)
            else:
                old = unit.model_copy(
                    update={"location": previous[0], "altitude": previous[1]}
                )
                was_inside = in_presence(state, source.location, source.altitude, old)
            if not was_inside:
                presence_hit(ctx, frame, source, effect, target)


def start_turn(ctx, frame, unit):
    for zone in list(ctx.state.zones):
        if zone.effect.definition_id != SPIRIT:
            continue
        if held_by(unit, zone):
            elemental_exposure(ctx, frame, zone, unit, repeated=True)
        elif at_distance(
            ctx.state, zone.center, unit.location, 0, unit.altitude
        ) <= 5 and not separated(ctx.state, zone.center, unit.location):
            elemental_exposure(ctx, frame, zone, unit)


def end_turn(ctx, frame, unit):
    for zone in list(ctx.state.zones):
        if zone.effect.definition_id == STORM and in_storm(
            ctx.state, zone, unit.location, unit.altitude
        ):
            storm_hit(ctx, frame, zone, unit)
    for source in list(ctx.state.creatures.values()):
        effect = next((e for e in source.buff if e.definition_id == PRESENCE), None)
        if effect and in_presence(ctx.state, source.location, source.altitude, unit):
            presence_hit(ctx, frame, source, effect, unit)


ACTIONS = (
    Spell(
        ELEMENTAL,
        5,
        elemental_target,
        elemental,
        concentration=True,
        traits=SpellTraits(duration=600),
    ).action(),
    Spell(
        JALLARZI,
        5,
        storm_target,
        storm,
        concentration=True,
        sculptable=True,
        traits=SpellTraits(
            save=True, duration=60, damage=frozenset({"radiant", "thunder"})
        ),
    ).action(),
    Spell(
        YOLANDE,
        5,
        check_self,
        presence,
        concentration=True,
        traits=SpellTraits(range_kind="self", duration=60),
    ).action(),
)
BUFFS = tuple(
    Buff(key, "spell:" + spell.removeprefix("spell."))
    for key, spell in (
        (SPIRIT, ELEMENTAL),
        (BOUND, ELEMENTAL),
        (STORM, JALLARZI),
        (PRESENCE, YOLANDE),
    )
)
