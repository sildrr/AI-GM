"""Eyebite's sustained gaze and Flesh to Stone's staged saves."""

from ...actions import actor_for, check_turn, movement_routes, nearby
from ...casting import Spell, targets
from ...effects import (
    POISONED,
    buff,
    clear_matching,
    disabled,
    drop_concentration,
    has,
    save,
    speed,
)
from ...geometry import at_distance, sees_creature
from ...metamagic import SpellTraits, continuing_effect, duration_for
from ...paladin import allowed_budget, immune
from ...registry import Action, Buff
from ...rogue_paths import spell_blocked, theft
from ...state import CastFrame, MoveFrame, PendingAction
from ..cantrips.effects import next_turn_round

EYE = "spell.eyebite"
GAZE = EYE + ".gaze"
LOOK = EYE + ".look"
WAKE = EYE + ".wake"
ASLEEP = EYE + ".asleep"
PANIC = EYE + ".panic"
SAVED = EYE + ".saved"
MODES = {
    "asleep": ("unconscious", ASLEEP),
    "panicked": ("frightened", PANIC),
    "sickened": ("poisoned", POISONED),
}
STONE = "spell.flesh-to-stone"
SLOWED = STONE + ".immobile"
HARDENING = STONE + ".restrained"
PETRIFIED = "condition.petrified"


def gaze_target(ctx, frame, effect=None):
    target = targets(ctx, frame, 60)[0]
    if frame.option not in MODES or not target.hp:
        raise ValueError("请选择存活目标及沉睡、恐慌或病弱")
    if effect and any(
        e.concentration_id == effect.concentration_id
        and e.definition_id in {SAVED, ASLEEP, PANIC, POISONED}
        for e in target.buff
    ):
        raise ValueError("请选择本次法术尚未结算的另一名目标")
    return target


def pupil(caster):
    return next(
        (
            e
            for e in caster.buff
            if e.definition_id == GAZE and e.concentration_id == caster.concentration
        ),
        None,
    )


def apply_gaze(ctx, frame, target, effect):
    caster = actor_for(ctx, frame)
    cast = continuing_effect(frame, effect).model_copy(
        update={"id": effect.concentration_id, "targets": [target.id]}
    )
    theft(ctx, cast, (target,))
    condition, result = MODES[frame.option]
    if spell_blocked(ctx, cast, target) or immune(ctx.state, target, condition):
        return
    passed = save(ctx, cast, target, "wis", effect.dc, spell=True, condition=condition)
    buff(ctx, cast, target, SAVED if passed else result, concentration=True)
    if not passed and condition == "unconscious":
        drop_concentration(ctx, cast, target)


def cast_gaze(ctx, frame):
    caster = actor_for(ctx, frame)
    target = gaze_target(ctx, frame)
    buff(
        ctx,
        frame,
        caster,
        GAZE,
        seconds=duration_for(frame, 60),
        concentration=True,
        dc=caster.spell_dc,
    )
    if effect := pupil(caster):
        apply_gaze(ctx, frame, target, effect)


def check_look(ctx, caster, frame):
    check_turn(ctx, caster)
    allowed_budget(ctx, caster, "actions")
    effect = pupil(caster)
    if not effect or caster.actions <= caster.fighter_surge_actions:
        raise ValueError("需要维持摄心目光及一个魔法动作")
    if frame:
        gaze_target(ctx, frame, effect)


def look(ctx, frame):
    caster = actor_for(ctx, frame)
    effect = pupil(caster)
    ctx.spend(frame, caster, action="actions", magic=True)
    apply_gaze(ctx, frame, gaze_target(ctx, frame, effect), effect)
    ctx.finish()


def check_wake(ctx, caster, frame):
    check_turn(ctx, caster)
    allowed_budget(ctx, caster, "actions")
    candidates = {
        u.id
        for u in ctx.state.creatures.values()
        if u.hp and not u.banished and has(u, ASLEEP) and nearby(ctx, caster, u, 5)
    }
    if (
        not caster.actions
        or not candidates
        or frame
        and (len(frame.targets) != 1 or frame.targets[0] not in candidates)
    ):
        raise ValueError("需要选择触及范围内沉睡的目标，并使用一个动作")


def wake(ctx, frame):
    ctx.spend(frame, actor_for(ctx, frame), action="actions")
    after_damage(ctx, frame, ctx.state.creatures[frame.targets[0]])
    ctx.finish()


def after_damage(ctx, frame, unit):
    clear_matching(ctx, frame, unit, lambda e: e.definition_id == ASLEEP)


def panic_turn(ctx, frame, unit):
    if disabled(unit) or not speed(unit):
        return False
    effect = next((e for e in unit.buff if e.definition_id == PANIC), None)
    if not effect or immune(ctx.state, unit, "frightened"):
        return False
    state = ctx.state
    source = state.creatures[effect.source_id]

    def distance(point):
        return at_distance(
            state, source.location, point, source.altitude, unit.altitude
        )

    def escapes(point):
        if distance(point) < 60:
            return False
        observer = unit.model_copy(update={"location": point})
        return not sees_creature(state, observer, source)

    if escapes(unit.location):
        clear_matching(ctx, frame, unit, lambda e: e is effect)
        return False
    if unit.actions:
        try:
            allowed_budget(ctx, unit, "actions", spend=True)
        except ValueError:
            pass
        else:
            ctx.spend(frame, unit, action="actions")
            unit.dashes += 1
            unit.movement += speed(unit)
    routes = movement_routes(
        state,
        unit,
        unit.movement,
        can_step=lambda a, b: distance(b) >= distance(a),
        avoid_hazards=True,
    )
    if routes:
        escapes_now = [
            (cost, path) for cost, path in routes.values() if escapes(path[-1])
        ]
        _, path = (
            min(escapes_now, key=lambda r: r[0])
            if escapes_now
            else max(routes.values(), key=lambda r: (distance(r[1][-1]), -r[0]))
        )
        ctx.state.pending = PendingAction(
            action_id="core.move",
            frame=MoveFrame(id=frame.id + ":eyebite-flee", actor_id=unit.id, path=path),
        )
    return True


def moved(ctx, frame, unit):
    def escaped(effect):
        if effect.definition_id != PANIC:
            return False
        caster = ctx.state.creatures[effect.source_id]
        return at_distance(
            ctx.state, unit.location, caster.location, unit.altitude, caster.altitude
        ) >= 60 and not sees_creature(ctx.state, unit, caster)

    clear_matching(ctx, frame, unit, escaped)


def stone_target(ctx, frame):
    unit = targets(ctx, frame, 60)[0]
    if not unit.hp:
        raise ValueError("请选择存活的石化目标")
    return unit


def harden(ctx, frame):
    caster = actor_for(ctx, frame)
    target = stone_target(ctx, frame)
    if spell_blocked(ctx, frame, target):
        return
    success = target.creature_type == "construct" or save(
        ctx, frame, target, "con", caster.spell_dc, spell=True, condition="restrained"
    )
    if success:
        buff(ctx, frame, target, SLOWED, dc=caster.spell_dc)
        effect = next(
            (
                e
                for e in target.buff
                if e.definition_id == SLOWED and e.source_id == caster.id
            ),
            None,
        )
        if effect:
            effect.expires_round = next_turn_round(ctx.state, caster)
        return
    if not immune(ctx.state, target, "restrained"):
        buff(
            ctx,
            frame,
            target,
            HARDENING,
            seconds=duration_for(frame, 60),
            concentration=True,
            dc=caster.spell_dc,
        )
        effect = next(
            (
                e
                for e in target.buff
                if e.definition_id == HARDENING and e.concentration_id == frame.id
            ),
            None,
        )
        if effect:
            effect.failures = 1


def end_turn(ctx, frame, unit):
    if not unit.hp or unit.banished:
        return
    for effect in list(unit.buff):
        if effect.definition_id != HARDENING:
            continue
        cast = continuing_effect(frame, effect).model_copy(
            update={"id": effect.concentration_id}
        )
        if save(ctx, cast, unit, "con", effect.dc, spell=True, condition="petrified"):
            effect.successes += 1
            if effect.successes >= 3:
                clear_matching(ctx, frame, unit, lambda e: e is effect)
        else:
            effect.failures += 1
            if effect.failures >= 3:
                if not immune(ctx.state, unit, "petrified"):
                    buff(ctx, cast, unit, PETRIFIED, concentration=True, dc=effect.dc)
                    if has(unit, PETRIFIED):
                        unit.buff[-1].expires_round = effect.expires_round
                        drop_concentration(ctx, cast, unit)
                clear_matching(ctx, frame, unit, lambda e: e is effect)


def keep_petrified(ctx, caster):
    if not caster.concentration:
        return
    for unit in ctx.state.creatures.values():
        for effect in unit.buff:
            if (
                effect.definition_id == PETRIFIED
                and effect.source_id == caster.id
                and effect.concentration_id == caster.concentration
                and effect.expires_round is not None
                and effect.expires_round <= ctx.state.round
            ):
                effect.expires_round = effect.concentration_id = None
                caster.concentration = caster.extended_concentration = None
                return


ACTIONS = (
    Spell(
        EYE,
        6,
        gaze_target,
        cast_gaze,
        concentration=True,
        traits=SpellTraits(range_kind="self", save=True, duration=60),
    ).action(),
    Spell(
        STONE,
        6,
        stone_target,
        harden,
        concentration=True,
        traits=SpellTraits(save=True, duration=60),
    ).action(),
    Action(LOOK, "spell:eyebite", check_look, look, CastFrame),
    Action(WAKE, "spell:eyebite", check_wake, wake, CastFrame),
)
BUFFS = (
    *(Buff(key, "spell:eyebite") for key in (GAZE, SAVED, ASLEEP, PANIC)),
    *(Buff(key, "spell:flesh-to-stone") for key in (SLOWED, HARDENING, PETRIFIED)),
)
