"""Evard's Black Tentacles and its escape action."""

from ...actions import actor_for, check_turn, skill_check
from ...area_spells import make_area
from ...casting import Spell, point_target, spell_damage
from ...effects import buff, clear_matching, effect_expiry, has, save
from ...geometry import cell_at
from ...metamagic import SpellTraits, continuing_effect, duration_for
from ...paladin import immune
from ...registry import Action, Buff
from ...rogue_paths import theft
from ...state import CastFrame, Effect, Zone

SPELL = "spell.evard-s-black-tentacles"
TERRAIN = SPELL + ".terrain"
BOUND = SPELL + ".restrained"
ESCAPE = SPELL + ".escape"


def target(ctx, frame):
    point_target(ctx, frame, 90)
    return make_area(ctx, frame, "cube", 20, 90)


def hit(ctx, frame, zone, unit):
    if not unit.hp or unit.banished:
        return
    key = f"tentacle-save:{zone.effect.instance_id}:{unit.id}"
    if key in ctx.state.used_this_turn:
        return
    ctx.state.used_this_turn.append(key)
    cast = continuing_effect(frame, zone.effect)
    cast.id = zone.effect.instance_id
    theft(ctx, cast, (unit,))
    if unit.id in cast.rogue_spell_protected or save(
        ctx, cast, unit, "str", zone.effect.dc, spell=True, condition="restrained"
    ):
        return
    amount = spell_damage(ctx, cast, [6, 6, 6], "tentacle_damage", empower=False)
    ctx.damage(cast, unit, amount, damage_type="bludgeoning", spell=True)
    if unit.hp and zone in ctx.state.zones and not immune(ctx.state, unit, "restrained"):
        buff(ctx, cast, unit, BOUND, concentration=True, dc=zone.effect.dc)


def tentacle_cells(ctx, frame):
    area = target(ctx, frame)
    floor = cell_at(ctx.state, frame.point).height
    return [
        cell.location for cell in ctx.state.cells
        if cell.height == floor and area.reaches(ctx.state, cell.location)
    ]


def place(ctx, frame):
    cells = tentacle_cells(ctx, frame)
    caster = actor_for(ctx, frame)
    effect = Effect(
        instance_id=frame.id, definition_id=TERRAIN, source_id=caster.id,
        concentration_id=frame.id, spell_id=SPELL, spell_rank=frame.slot,
        expires_round=effect_expiry(ctx.state, duration_for(frame, 60)),
        dc=caster.spell_dc, metamagic=frame.metamagic,
    )
    zone = Zone(effect=effect, center=frame.point, cells=cells)
    ctx.state.zones.append(zone)
    ctx.emit("zone", frame, definition_id=TERRAIN, cells=[point.model_dump() for point in cells])
    for unit in list(ctx.state.creatures.values()):
        if zone not in ctx.state.zones:
            break
        if unit.location in cells and unit.altitude == 0:
            hit(ctx, frame, zone, unit)


def trigger(ctx, frame, unit, previous=None):
    if unit.altitude:
        return
    for zone in list(ctx.state.zones):
        if (
            zone in ctx.state.zones and zone.effect.definition_id == TERRAIN
            and unit.location in zone.cells
            and (previous is None or previous[1] or previous[0] not in zone.cells)
        ):
            hit(ctx, frame, zone, unit)


def check_escape(ctx, unit, frame):
    check_turn(ctx, unit)
    if not unit.actions or not has(unit, BOUND):
        raise ValueError("需要一个动作且正被黑触手束缚")


def escape(ctx, frame):
    unit = actor_for(ctx, frame)
    effect = max((row for row in unit.buff if row.definition_id == BOUND), key=lambda row: row.dc)
    ctx.spend(frame, unit, action="actions")
    if skill_check(ctx, frame, unit, "athletics", effect.dc) >= effect.dc:
        clear_matching(ctx, frame, unit, lambda row: row.instance_id == effect.instance_id)
    ctx.finish()


ACTIONS = (
    Spell(
        SPELL, 4, target, place, concentration=True,
        traits=SpellTraits(save=True, damage=frozenset({"bludgeoning"}), duration=60),
        preview_area=tentacle_cells,
    ).action(),
    Action(ESCAPE, "spell:evard-s-black-tentacles", check_escape, escape, CastFrame),
)
BUFFS = (Buff(BOUND, "spell:evard-s-black-tentacles"),)
