"""A moving celestial cylinder and the spectral sword."""

from ...actions import actor_for, check_turn
from ...casting import Spell, point_target, spell_damage
from ...d20 import ask
from ...effects import effect_expiry, save
from ...geometry import (
    at_distance,
    cell_at,
    sees_creature,
    separated,
    visible,
    world_position,
)
from ...metamagic import SpellTraits, continuing_effect, duration_for
from ...paladin import allowed_budget
from ...registry import Action
from ...rogue_paths import spell_blocked, theft
from ...state import AttackFrame, CastFrame, PendingAction, Weapon
from ..level_03.conjurations import active, zone_for
from ..level_05.control import save_damage

SWORD = "spell.mordenkainen-s-sword"
EDGE = SWORD + ".blade"
STRIKE = SWORD + ".strike"
HEAVEN = "spell.conjure-celestial"
PILLAR = HEAVEN + ".pillar"
MOVE = HEAVEN + ".move"


def strike_target(ctx, frame):
    if not frame.targets:
        return None
    victim = (
        ctx.state.creatures.get(frame.targets[0]) if len(frame.targets) == 1 else None
    )
    if (
        not victim
        or not victim.hp
        or victim.banished
        or separated(ctx.state, frame.point, victim.location)
        or (
            at_distance(ctx.state, frame.point, victim.location, 0, victim.altitude) > 5
        )
    ):
        raise ValueError("请选择灵体剑 5 尺内的存活目标")
    return victim


def sword_point(ctx, frame):
    point_target(ctx, frame, 90)
    strike_target(ctx, frame)


def sword_hit(ctx, frame, zone):
    target = strike_target(ctx, frame)
    if not target:
        return False
    caster = actor_for(ctx, frame)
    weapon = Weapon(
        id="spectral-sword",
        kind="spell",
        damage_type="force",
        damage_dice=4,
        damage_sides=12,
        damage_bonus=caster.spell_modifier,
        attack_bonus=caster.spell_attack,
    )
    child = AttackFrame(
        id=frame.id + ":sword",
        actor_id=caster.id,
        target_id=target.id,
        weapon_id=weapon.id,
        spell_weapon=weapon,
        spell_id=SWORD,
        spell_rank=zone.effect.spell_rank,
        attack_origin_point=zone.center,
        spell_source_point=zone.effect.spell_source_point,
        spell_source_altitude=zone.effect.spell_source_altitude,
    )
    frame.stage = "complete"
    ctx.state.pending = PendingAction(
        action_id="core.attack", frame=child, parent=ctx.state.pending
    )
    return True


def sword(ctx, frame):
    zone = zone_for(ctx, frame, EDGE, frame.point)
    zone.effect.expires_round = effect_expiry(ctx.state, duration_for(frame, 60))
    ctx.state.used_this_turn.append(f"{SWORD}:{frame.actor_id}")
    return not sword_hit(ctx, frame, zone)


def check_strike(ctx, caster, frame):
    check_turn(ctx, caster)
    allowed_budget(ctx, caster, "bonus_actions")
    zone = active(ctx, caster, EDGE)
    if (
        not zone
        or not caster.bonus_actions
        or f"{SWORD}:{caster.id}" in ctx.state.used_this_turn
    ):
        raise ValueError("施放后的回合才能用附赠动作操纵灵体剑")
    if frame:
        if (
            not frame.point
            or not cell_at(ctx.state, frame.point)
            or not visible(ctx.state, caster, frame.point)
            or (at_distance(ctx.state, zone.center, frame.point) > 30)
        ):
            raise ValueError("剑的落点须可见，且在原位置 30 尺内")
        strike_target(ctx, frame)


def strike(ctx, frame):
    if frame.stage == "complete":
        ctx.finish()
        return
    caster = actor_for(ctx, frame)
    ctx.spend(frame, caster, action="bonus_actions")
    zone = active(ctx, caster, EDGE)
    zone.center, zone.cells = frame.point, [frame.point]
    ctx.emit("zone_move", frame, definition_id=EDGE, point=frame.point.model_dump())
    if not sword_hit(ctx, frame, zone):
        ctx.finish()


def in_pillar(state, center, point, altitude=0):
    x, y, z = world_position(state, point, altitude)
    a, b, c = world_position(state, center)
    return (x - a) ** 2 + (y - b) ** 2 <= 100 + 1e-6 and 0 <= z - c < 40


def light_victims(state, center):
    return [
        u
        for u in state.creatures.values()
        if not u.dead
        and not u.banished
        and in_pillar(state, center, u.location, u.altitude)
    ]


def choose_light(ctx, frame, zone, target):
    state = ctx.state
    caster = state.creatures[zone.effect.source_id]
    key = f"{PILLAR}:{zone.effect.instance_id}:{target.id}"
    if (
        not ctx.journal
        or zone not in state.zones
        or key in state.used_this_turn
        or not caster.hp
        or caster.banished
        or (not sees_creature(state, caster, target))
    ):
        return
    choice = ask(
        ctx,
        frame,
        caster,
        HEAVEN,
        target,
        "celestial-light",
        target_ids=("heal", "sear"),
    )
    if not choice:
        return
    state.used_this_turn.append(key)
    cast = continuing_effect(frame, zone.effect)
    theft(ctx, cast, (target,))
    if spell_blocked(ctx, cast, target):
        return
    if choice == "heal":
        amount = sum(ctx.roll(cast, 12, "healing") for _ in range(cast.slot - 3))
        ctx.heal(cast, target, max(0, amount + caster.spell_modifier))
    else:
        passed = save(ctx, cast, target, "dex", zone.effect.dc, spell=True)
        damage = spell_damage(ctx, cast, [12] * (cast.slot - 1), "searing-light")
        ctx.damage(
            cast,
            target,
            save_damage(ctx, target, passed, damage, dex=True, frame=cast),
            damage_type="radiant",
            spell=True,
        )


def occupy_pillar(state, zone):
    zone.cells = [
        c.location for c in state.cells if in_pillar(state, zone.center, c.location)
    ]


def conjure(ctx, frame):
    zone = zone_for(ctx, frame, PILLAR, frame.point)
    occupy_pillar(ctx.state, zone)
    for target in light_victims(ctx.state, zone.center):
        choose_light(ctx, frame, zone, target)


def moved(ctx, frame, unit, previous):
    state = ctx.state
    for zone in list(state.zones):
        if zone.effect.definition_id != PILLAR or zone not in state.zones:
            continue
        if (
            not unit.dead
            and not unit.banished
            and in_pillar(state, zone.center, unit.location, unit.altitude)
            and (previous is None or not in_pillar(state, zone.center, *previous))
        ):
            choose_light(ctx, frame, zone, unit)


def record_move(ctx, unit):
    if ctx.state.current is unit and active(ctx, unit, PILLAR):
        key = f"{MOVE}:{unit.id}"
        if key not in ctx.state.used_this_turn:
            ctx.state.used_this_turn.append(key)


def check_move(ctx, caster, frame):
    check_turn(ctx, caster)
    zone = active(ctx, caster, PILLAR)
    if not zone or f"{MOVE}:{caster.id}" not in ctx.state.used_this_turn:
        raise ValueError("施法者在自己回合移动后可移动圣光柱")
    if frame and (
        not frame.point
        or not cell_at(ctx.state, frame.point)
        or (at_distance(ctx.state, zone.center, frame.point) > 30)
    ):
        raise ValueError("圣光柱最多移动 30 尺")


def move(ctx, frame):
    caster = actor_for(ctx, frame)
    state = ctx.state
    state.used_this_turn.remove(f"{MOVE}:{caster.id}")
    zone = active(ctx, caster, PILLAR)
    old = zone.center
    zone.center = frame.point
    occupy_pillar(state, zone)
    ctx.emit("zone_move", frame, definition_id=PILLAR, point=frame.point.model_dump())
    for target in light_victims(state, zone.center):
        if not in_pillar(state, old, target.location, target.altitude):
            choose_light(ctx, frame, zone, target)
    ctx.finish()


ACTIONS = (
    Spell(
        SWORD,
        7,
        sword_point,
        sword,
        concentration=True,
        traits=SpellTraits(attack=True, duration=60),
    ).action(),
    Action(STRIKE, "spell:mordenkainen-s-sword", check_strike, strike, CastFrame),
    Spell(
        HEAVEN,
        7,
        lambda c, f: point_target(c, f, 90, requires_sight=False),
        conjure,
        concentration=True,
        traits=SpellTraits(duration=600),
    ).action(),
    Action(MOVE, "spell:conjure-celestial", check_move, move, CastFrame),
)
