"""Level 5 spell quiver."""

from __future__ import annotations

from ... import ranger
from ...casting import Spell
from ...effects import buff
from ...registry import Action, Buff
from ...state import CastFrame

SWIFT = "spell.swift-quiver"
QUIVER = SWIFT + ".effect"
RELOAD = SWIFT + ".attack"


def quiver_targets(ctx, frame):
    from ...actions import combat_weapons, legal_attack_target
    from ...equipment import weapon_use
    from ...weapon_mastery import weapon_data

    actor = ctx.state.creatures[frame.actor_id]
    weapon = combat_weapons(actor).get(frame.option)
    properties = weapon_data(weapon).get("properties", ()) if weapon else ()
    if not weapon or weapon.mode != "ranged" or "ammunition" not in properties:
        raise ValueError("请选择使用箭矢或弩矢的远程武器")
    weapon = weapon_use(actor, weapon)
    if not 1 <= len(frame.targets) <= 2 or any(
        (target := ctx.state.creatures.get(key)) is None
        or not legal_attack_target(ctx.state, actor, target, weapon)
        for key in frame.targets
    ):
        raise ValueError("请选择武器射程内的目标")


def quiver_attack(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    for key in frame.targets:
        ranger.queue_attack(ctx, frame, unit, key, frame.option, generated_ammunition=True)


def cast_quiver(ctx, frame):
    caster = ctx.state.creatures[frame.actor_id]
    buff(ctx, frame, caster, QUIVER, seconds=60, concentration=True)
    quiver_attack(ctx, frame)


def check_reload(ctx, caster, frame):
    from ...actions import check_turn
    from ...effects import has

    check_turn(ctx, caster)
    if not caster.bonus_actions or not has(caster, QUIVER):
        raise ValueError("迅捷箭袋未生效或附赠动作不可用")
    if frame:
        quiver_targets(ctx, frame)


def reload(ctx, frame):
    ctx.spend(frame, ctx.state.creatures[frame.actor_id], action="bonus_actions")
    quiver_attack(ctx, frame)
    ctx.finish()


ACTIONS = (
    Spell(
        SWIFT, 5, quiver_targets, cast_quiver, bonus=True, concentration=True
    ).action(),
    Action(RELOAD, "spell:swift-quiver", check_reload, reload, CastFrame),
)

BUFFS = (Buff(QUIVER, "spell:swift-quiver"),)
