"""Weird's recurring fear and Time Stop's isolated turns."""

from ...area_spells import area_creatures, make_area
from ...casting import Spell, check_self, spell_damage
from ...effects import buff, clear_matching, disabled, save
from ...geometry import at_distance
from ...metamagic import SpellTraits, continuing_effect, duration_for
from ...paladin import immune
from ...registry import Buff
from ...rogue_paths import spell_blocked, theft
from ..level_05.control import save_damage

WEIRD = "spell.weird"
TERROR = WEIRD + ".frightened"
STOP = "spell.time-stop"


def victims(ctx, frame):
    state = ctx.state
    caster = state.creatures[frame.actor_id]
    area = make_area(ctx, frame.model_copy(update={"targets": []}), "sphere", 30, 120)
    candidates = {u.id: u for u in area_creatures(state, area)}
    if frame.targets and (
        len(set(frame.targets)) != len(frame.targets)
        or not set(frame.targets) <= candidates.keys()
    ):
        raise ValueError("请选择怪影范围内互不重复的生物")
    return (
        [candidates[key] for key in frame.targets]
        if frame.targets
        else [unit for unit in candidates.values() if not state.allied(caster, unit)]
    )


def weird(ctx, frame):
    actor = ctx.state.creatures[frame.actor_id]
    units = victims(ctx, frame)
    theft(ctx, frame, units)
    for unit in units:
        if spell_blocked(ctx, frame, unit):
            continue
        passed = save(
            ctx, frame, unit, "wis", actor.spell_dc, spell=True, condition="frightened"
        )
        amount = spell_damage(ctx, frame, [10] * 10, "weird")
        ctx.damage(
            frame,
            unit,
            save_damage(ctx, unit, passed, amount),
            damage_type="psychic",
            spell=True,
        )
        if unit.hp and not passed and not immune(ctx.state, unit, "frightened"):
            buff(
                ctx,
                frame,
                unit,
                TERROR,
                dc=actor.spell_dc,
                seconds=duration_for(frame, 60),
                concentration=True,
            )


def repeat_weird(ctx, frame, unit):
    if not unit.hp or unit.banished or immune(ctx.state, unit, "frightened"):
        return
    from ..level_08.protection import suppressed

    for effect in list(unit.buff):
        if effect.definition_id != TERROR or suppressed(unit, effect):
            continue
        cast = continuing_effect(frame, effect)
        if save(ctx, cast, unit, "wis", effect.dc, spell=True, condition="frightened"):
            clear_matching(ctx, frame, unit, lambda e: e is effect)
        else:
            damage = spell_damage(ctx, cast, [10] * 5, "weird-repeat")
            ctx.damage(cast, unit, damage, damage_type="psychic", spell=True)


def stop(ctx, frame):
    state = ctx.state
    actor = state.creatures[frame.actor_id]
    state.time_stop_owner = actor.id
    state.time_stop_turns = 1 + ctx.roll(frame, 4, "time-stop")
    state.time_stop_origin = actor.location
    state.time_stop_altitude = actor.altitude
    state.time_stop_reactions = {
        unit.id: unit.reactions
        for unit in state.creatures.values()
        if unit is not actor
    }
    for key in state.time_stop_reactions:
        state.creatures[key].reactions = 0
    ctx.emit("time_stop", frame, owner=actor.id, turns=state.time_stop_turns)


def end_stop(ctx, frame):
    state = ctx.state
    if not state.time_stop_owner:
        return
    for key, budget in state.time_stop_reactions.items():
        if unit := state.creatures.get(key):
            if not disabled(unit):
                unit.reactions = budget
    ctx.emit("time_resumed", frame, owner=state.time_stop_owner)
    state.time_stop_owner = state.time_stop_origin = None
    state.time_stop_turns = state.time_stop_altitude = 0
    state.time_stop_reactions.clear()


def extra_turn(ctx, frame, unit):
    state = ctx.state
    if state.time_stop_owner != unit.id:
        return False
    if not disabled(unit) and state.time_stop_turns:
        state.time_stop_turns -= 1
        return True
    end_stop(ctx, frame)
    return False


def affected(ctx, frame, target):
    state = ctx.state
    if (
        state.time_stop_owner
        and frame.actor_id == state.time_stop_owner
        and target.id != state.time_stop_owner
    ):
        end_stop(ctx, frame)


def moved(ctx, frame, unit):
    state = ctx.state
    if (
        state.time_stop_owner == unit.id
        and at_distance(
            state,
            state.time_stop_origin,
            unit.location,
            state.time_stop_altitude,
            unit.altitude,
        )
        > 1000
    ):
        end_stop(ctx, frame)


def check_stop(ctx, frame):
    check_self(ctx, frame)
    if ctx.state.time_stop_owner:
        raise ValueError("时间停止期间不能再次施放时间停止")


ACTIONS = (
    Spell(
        WEIRD,
        9,
        victims,
        weird,
        concentration=True,
        traits=SpellTraits(save=True, duration=60, damage=frozenset({"psychic"})),
    ).action(),
    Spell(STOP, 9, check_stop, stop, traits=SpellTraits(range_kind="self")).action(),
)
BUFFS = (Buff(TERROR, "spell:weird"),)
