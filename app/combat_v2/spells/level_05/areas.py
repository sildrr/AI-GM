"""Level 5 spell areas."""

from __future__ import annotations

from ...area_spells import VOLLEY, Area, Burst, cast_ranged_area, ranged_area
from ...casting import Spell
from ...effects import buff, clear_matching, has, save
from ...geometry import world_position
from ...metamagic import SpellTraits, continuing_effect
from ...registry import Buff

CONE = "spell.cone-of-cold"
STATIC = "spell.synaptic-static"
MUDDLED = STATIC + ".muddled"
WAVE = "spell.destructive-wave"


class DestructiveWave(Burst):
    def area_for(self, ctx, frame):
        from ...warlock import spell_origin

        caster = spell_origin(ctx, frame, ctx.state.creatures[frame.actor_id])
        if frame.option not in {"radiant", "necrotic"} or frame.point or frame.area_points:
            raise ValueError("湮灭波须选择光耀或暗蚀伤害，以及自身周围的目标")
        origin = world_position(ctx.state, caster.location, caster.altitude)
        return Area("sphere", self.size, caster.location, origin)

    def creatures_for(self, ctx, frame, area):
        eligible = {unit.id: unit for unit in super().creatures_for(ctx, frame, area)}
        if not frame.targets or len(frame.targets) != len(set(frame.targets)) or not set(frame.targets) <= eligible.keys():
            raise ValueError("湮灭波的目标必须是不重复的 30 尺内生物")
        return [eligible[key] for key in frame.targets]

    def secondary_for(self, frame):
        return frame.option, 5, 6, 0


def knock_prone(ctx, frame, unit):
    from ...paladin import immune

    if not immune(ctx.state, unit, "prone"):
        unit.prone = True
        ctx.emit("prone", frame, target=unit.id)


WAVE_BURST = DestructiveWave(WAVE, 5, "sphere", 30, "con", 5, 6, "thunder",
                             dice_per_slot=0, on_failed_save=knock_prone)


def muddle(ctx, frame, unit):
    caster = ctx.state.creatures[frame.actor_id]
    buff(ctx, frame, unit, MUDDLED, seconds=60, dc=caster.spell_dc)


def muddled_penalty(ctx, frame, unit, kind, *, concentration):
    if (kind in {"attack", "check"} or concentration) and has(unit, MUDDLED):
        return ctx.roll(frame, 6, MUDDLED)
    return 0


def end_turn(ctx, frame, unit):
    if not unit.hp or unit.banished:
        return
    for effect in list(unit.buff):
        if effect.definition_id == MUDDLED and save(
            ctx, continuing_effect(frame, effect), unit, "int", effect.dc, spell=True
        ):
            clear_matching(ctx, frame, unit, lambda current: current.instance_id == effect.instance_id)

ACTIONS = (
    Spell(VOLLEY, 5, ranged_area, cast_ranged_area).action(),
    Burst(CONE, 5, "cone", 60, "con", 8, 8, "cold", sculptable=True).action(),
    Spell(
        WAVE, 5, WAVE_BURST.validate, WAVE_BURST.resolve,
        traits=SpellTraits(range_kind="self", save=True, damage=frozenset({"thunder", "radiant", "necrotic"})),
    ).action(),
    Burst(
        STATIC, 5, "sphere", 20, "int", 8, 6, "psychic",
        cast_range=120, dice_per_slot=0, on_failed_save=muddle,
    ).action(),
    Burst(
        "spell.flame-strike", 5, "cylinder", 10, "dex", 5, 6, "fire",
        sculptable=True, secondary_damage=("radiant", 5, 6, 1),
    ).action(),
)
BUFFS = (Buff(MUDDLED, "spell:synaptic-static"),)
