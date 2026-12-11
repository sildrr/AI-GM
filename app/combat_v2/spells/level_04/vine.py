"""Grasping Vine's persistent origin, attack, and grapple."""

from collections import deque

from app.battlefield import neighbors

from ...actions import check_turn, skill_check
from ...casting import Spell, point_target
from ...effects import buff, clear_matching, effect_expiry
from ...geometry import at_distance, cell_at, open_cell, separated
from ...metamagic import SpellTraits, continuing_effect
from ...paladin import allowed_budget, immune
from ...registry import Action, Buff
from ...state import AttackFrame, CastFrame, PendingAction, Position, Weapon
from ..level_03.conjurations import active, zone_for

VINE = "spell.grasping-vine"
ORIGIN = VINE + ".origin"
GRAPPLE = VINE + ".grappled"
STRIKE = VINE + ".strike"
RELEASE = VINE + ".release"
ESCAPE = VINE + ".escape"
SOURCE = "spell:grasping-vine"


def strike_target(ctx, frame, point):
    target = ctx.state.creatures.get(frame.targets[0]) if len(frame.targets) == 1 else None
    if (
        not target or not target.hp or target.banished
        or at_distance(ctx.state, point, target.location, 0, target.altitude) > 30
        or separated(ctx.state, point, target.location)
    ):
        raise ValueError("请选择距擒抱藤 30 尺内且无遮挡的生物")
    return target


def placement(ctx, frame):
    point_target(ctx, frame, 60, free=True)
    strike_target(ctx, frame, frame.point)


def pull_route(state, target, point):
    if target.altitude:
        return []
    start = target.location

    def remaining(position):
        return at_distance(state, point, position)

    paths = deque([(start, [])])
    visited = {start.key()}
    best = start, []
    while paths:
        origin, path = paths.popleft()
        if remaining(origin) < remaining(best[0]):
            best = origin, path
        if len(path) >= 6:
            continue
        for raw in neighbors(origin.model_dump()):
            step = Position.model_validate(raw)
            if (
                step.key() not in visited and step != point
                and open_cell(state, step, target)
                and cell_at(state, step).height == cell_at(state, origin).height
                and not separated(state, origin, step, movement=True)
                and remaining(step) < remaining(origin)
            ):
                visited.add(step.key())
                paths.append((step, [*path, step]))
    return best[1]


def queue_strike(ctx, frame, zone):
    caster = ctx.state.creatures[frame.actor_id]
    target = strike_target(ctx, frame, zone.center)
    strike = AttackFrame(
        id=f"{frame.id}:vine", actor_id=caster.id, target_id=target.id,
        weapon_id="grasping-vine", spell_id=VINE, spell_rank=zone.effect.spell_rank,
        attack_origin_point=zone.center,
        forced_path=pull_route(ctx.state, target, zone.center),
        spell_weapon=Weapon(
            id="grasping-vine", kind="spell", reach=30, attack_bonus=caster.spell_attack,
            damage_type="bludgeoning", damage_dice=4, damage_sides=8,
        ),
    )
    frame.stage = "complete"
    ctx.state.pending = PendingAction(action_id="core.attack", frame=strike, parent=ctx.state.pending)


def cast(ctx, frame):
    zone = zone_for(ctx, frame, ORIGIN, frame.point)
    zone.effect.expires_round = effect_expiry(ctx.state, 60)
    ctx.state.used_this_turn.append(f"vine-cast:{frame.actor_id}")
    queue_strike(ctx, frame, zone)
    return False


def check_strike(ctx, caster, frame):
    check_turn(ctx, caster)
    allowed_budget(ctx, caster, "bonus_actions")
    zone = active(ctx, caster, ORIGIN)
    if not zone or not caster.bonus_actions or f"vine-cast:{caster.id}" in ctx.state.used_this_turn:
        raise ValueError("需要维持擒抱藤，且在施法后的回合使用附赠动作")
    if frame:
        strike_target(ctx, frame, zone.center)


def strike_again(ctx, frame):
    caster = ctx.state.creatures[frame.actor_id]
    if frame.stage == "complete":
        ctx.finish()
        return
    ctx.spend(frame, caster, action="bonus_actions")
    queue_strike(ctx, frame, active(ctx, caster, ORIGIN))


def held(ctx, zone):
    return [
        unit for unit in ctx.state.creatures.values() if unit.hp
        and any(effect.definition_id == GRAPPLE and effect.concentration_id == zone.effect.instance_id
                for effect in unit.buff)
    ]


def on_hit(ctx, frame, caster, target):
    zone = active(ctx, caster, ORIGIN)
    if not zone or not target.hp or target.size > 4 or immune(ctx.state, target, "grappled"):
        return
    grabbed = held(ctx, zone)
    if target not in grabbed and len(grabbed) >= zone.effect.spell_rank - 3:
        return
    origin = continuing_effect(frame, zone.effect).model_copy(update={"id": zone.effect.instance_id})
    buff(ctx, origin, target, GRAPPLE, seconds=60, concentration=True, dc=zone.effect.dc)
    for effect in target.buff:
        if effect.definition_id == GRAPPLE and effect.concentration_id == zone.effect.instance_id:
            effect.expires_round = zone.effect.expires_round


def refresh_grapple(ctx, frame, target):
    def out_of_reach(effect):
        if effect.definition_id != GRAPPLE:
            return False
        zone = next((
            zone for zone in ctx.state.zones
            if zone.effect.definition_id == ORIGIN
            and zone.effect.instance_id == effect.concentration_id
        ), None)
        return (
            zone is None or target.banished or not target.hp
            or at_distance(ctx.state, zone.center, target.location, 0, target.altitude) > 30
            or separated(ctx.state, zone.center, target.location)
        )

    clear_matching(ctx, frame, target, out_of_reach)


def check_release(ctx, caster, frame):
    check_turn(ctx, caster)
    zone = active(ctx, caster, ORIGIN)
    candidates = {unit.id for unit in held(ctx, zone)} if zone else set()
    if not candidates or frame and (len(frame.targets) != 1 or frame.targets[0] not in candidates):
        raise ValueError("请选择被自己的擒抱藤抓住的生物")


def release(ctx, frame):
    caster = ctx.state.creatures[frame.actor_id]
    target = ctx.state.creatures[frame.targets[0]]
    clear_matching(ctx, frame, target, lambda effect: effect.definition_id == GRAPPLE and effect.source_id == caster.id)
    ctx.finish()


def check_escape(ctx, unit, frame):
    check_turn(ctx, unit)
    allowed_budget(ctx, unit, "actions")
    sources = {effect.source_id for effect in unit.buff if effect.definition_id == GRAPPLE}
    if not unit.actions or not sources or frame and (
        frame.option not in {"athletics", "acrobatics"}
        or len(frame.targets) != 1 or frame.targets[0] not in sources
    ):
        raise ValueError("请选择擒抱藤的施法者及运动或特技检定")


def escape(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    grapple = next(effect for effect in unit.buff
                   if effect.definition_id == GRAPPLE and effect.source_id == frame.targets[0])
    ctx.spend(frame, unit, action="actions")
    if skill_check(ctx, frame, unit, frame.option, grapple.dc) >= grapple.dc:
        clear_matching(ctx, frame, unit, lambda effect: effect.instance_id == grapple.instance_id)
    ctx.finish()


ACTIONS = (
    Spell(VINE, 4, placement, cast, bonus=True, concentration=True,
          traits=SpellTraits(attack=True, damage=frozenset({"bludgeoning"}), duration=60)).action(),
    Action(STRIKE, SOURCE, check_strike, strike_again, CastFrame),
    Action(RELEASE, SOURCE, check_release, release, CastFrame),
    Action(ESCAPE, SOURCE, check_escape, escape, CastFrame),
)
BUFFS = (Buff(ORIGIN, SOURCE), Buff(GRAPPLE, SOURCE))
