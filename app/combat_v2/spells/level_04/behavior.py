"""Turn control from Compulsion and Confusion."""

from ...actions import MOVE, check_turn, combat_weapons, legal_attack_target, movement_routes
from ...area_spells import area_creatures, make_area
from ...casting import Spell, targets
from ...effects import buff, clear_matching, disabled, has, save
from ...geometry import world_position
from ...metamagic import SpellTraits, continuing_effect, validate_save_targets
from ...paladin import allowed_budget, immune
from ...registry import Action, Buff
from ...rogue_paths import theft
from ...state import AttackFrame, CastFrame, MoveFrame, PendingAction

COMPULSION = "spell.compulsion"
COMPELLED = COMPULSION + ".charmed"
DIRECT = COMPULSION + ".direct"
CONFUSION = "spell.confusion"
CONFUSED = CONFUSION + ".effect"
DIRECTIONS = ((0, -1), (1, 0), (0, 1), (-1, 0))


def compulsion_targets(ctx, frame):
    return targets(ctx, frame, 30, maximum=len(ctx.state.creatures))


def confusion_area(ctx, frame):
    return make_area(ctx, frame, "sphere", 10 + (frame.slot - 4) * 5, 90)


def confusion_targets(ctx, frame):
    units = area_creatures(ctx.state, confusion_area(ctx, frame))
    validate_save_targets(frame, (unit.id for unit in units))
    return units


def control(ctx, frame, units, key, *, condition=None):
    caster = ctx.state.creatures[frame.actor_id]
    theft(ctx, frame, units)
    for unit in units:
        if (
            unit.id in frame.rogue_spell_protected
            or condition and immune(ctx.state, unit, condition)
            or save(ctx, frame, unit, "wis", caster.spell_dc, spell=True, condition=condition)
        ):
            continue
        buff(ctx, frame, unit, key, seconds=60, concentration=True, dc=caster.spell_dc)
        if key == CONFUSED and has(unit, CONFUSED):
            unit.reactions = unit.bonus_actions = 0


def compulsion(ctx, frame):
    control(ctx, frame, compulsion_targets(ctx, frame), COMPELLED, condition="charmed")


def confusion(ctx, frame):
    control(ctx, frame, confusion_targets(ctx, frame), CONFUSED)


def affected_by(ctx, caster):
    if not caster.concentration:
        return []
    return [
        effect for unit in ctx.state.creatures.values() for effect in unit.buff
        if effect.definition_id == COMPELLED and effect.concentration_id == caster.concentration
    ]


def horizontal_direction(ctx, caster, frame):
    if not frame.point or frame.point == caster.location or frame.targets:
        raise ValueError("请选择不同于施法者所在格的指向地格")
    x, y, _ = world_position(ctx.state, caster.location)
    aim_x, aim_y, _ = world_position(ctx.state, frame.point)
    return [aim_x - x, aim_y - y]


def check_direct(ctx, caster, frame):
    check_turn(ctx, caster)
    allowed_budget(ctx, caster, "bonus_actions")
    if not caster.bonus_actions or not affected_by(ctx, caster):
        raise ValueError("需要维持强迫术并具有附赠动作")
    if frame:
        horizontal_direction(ctx, caster, frame)


def direct(ctx, frame):
    caster = ctx.state.creatures[frame.actor_id]
    direction = horizontal_direction(ctx, caster, frame)
    ctx.spend(frame, caster, action="bonus_actions")
    for effect in affected_by(ctx, caster):
        effect.direction = direction
    ctx.emit("compulsion_directed", frame, point=frame.point.model_dump())
    ctx.finish()


def directed_move(ctx, frame, unit, direction, *, compelled=None):
    try:
        allowed_budget(ctx, unit, "move")
    except ValueError:
        return False

    def forward(point):
        x, y, _ = world_position(ctx.state, point)
        return x * direction[0] + y * direction[1]

    routes = movement_routes(
        ctx.state, unit, unit.movement,
        can_step=lambda start, end: forward(end) > forward(start) + 1e-6,
        avoid_hazards=compelled is not None,
    )
    if not routes:
        return False
    _, path = min(routes.values(), key=lambda route: (-forward(route[1][-1]), route[0]))
    ctx.state.pending = PendingAction(
        action_id=MOVE,
        frame=MoveFrame(
            id=f"{frame.id}:directed-move", actor_id=unit.id, path=path,
            compulsion_effect_id=compelled.instance_id if compelled else None,
        ),
    )
    return True


def compulsion_turn(ctx, frame, unit):
    if disabled(unit):
        return False
    effect = next((
        row for row in reversed(unit.buff)
        if row.definition_id == COMPELLED and row.direction is not None
    ), None)
    if effect is None:
        return False
    direction, effect.direction = effect.direction, None
    if immune(ctx.state, unit, "charmed"):
        return False
    if directed_move(ctx, frame, unit, direction, compelled=effect):
        return True
    unit.movement = 0
    return False


def finish_compelled_move(ctx, frame, unit):
    unit.movement = 0
    if not frame.compulsion_effect_id or not frame.index or not unit.hp or unit.banished:
        return
    effect = next((
        row for row in unit.buff if row.instance_id == frame.compulsion_effect_id
    ), None)
    if effect and save(
        ctx, continuing_effect(frame, effect), unit, "wis", effect.dc,
        spell=True, condition="charmed",
    ):
        clear_matching(ctx, frame, unit, lambda row: row.instance_id == effect.instance_id)


def confusion_turn(ctx, frame, unit):
    if disabled(unit) or not has(unit, CONFUSED):
        return False
    unit.reactions = unit.bonus_actions = 0
    result = ctx.roll(frame, 10, "confusion_behavior")
    ctx.emit("confusion_behavior", frame, target=unit.id, result=result)
    if result >= 9:
        return False
    unit.actions = unit.haste_action = 0
    if result == 1:
        direction = DIRECTIONS[ctx.roll(frame, 4, "confusion_direction") - 1]
        if directed_move(ctx, frame, unit, direction):
            ctx.state.pending.frame.confused_movement = True
            return True
    unit.movement = 0
    if result < 7:
        return False

    weapons = [weapon for weapon in combat_weapons(unit).values() if weapon.mode == "melee"]
    candidates = []
    for target in ctx.state.creatures.values():
        weapon = next((
            weapon for weapon in weapons
            if legal_attack_target(ctx.state, unit, target, weapon, allow_allies=True)
        ), None)
        if weapon:
            candidates.append((target, weapon))
    if not candidates:
        return False
    index = ctx.roll(frame, len(candidates), "confusion_target") - 1 if len(candidates) > 1 else 0
    target, weapon = candidates[index]
    ctx.state.pending = PendingAction(
        action_id="core.attack",
        frame=AttackFrame(
            id=f"{frame.id}:confused-attack", actor_id=unit.id, target_id=target.id,
            weapon_id=weapon.id, free_strike=True, confused_strike=True,
        ),
    )
    return True


def end_turn(ctx, frame, unit):
    if not unit.hp or unit.banished:
        return
    for effect in list(unit.buff):
        if effect.definition_id == CONFUSED and save(
            ctx, continuing_effect(frame, effect), unit, "wis", effect.dc, spell=True
        ):
            clear_matching(ctx, frame, unit, lambda row: row.instance_id == effect.instance_id)


ACTIONS = (
    Spell(COMPULSION, 4, compulsion_targets, compulsion, concentration=True,
          traits=SpellTraits(save=True, duration=60)).action(),
    Spell(CONFUSION, 4, confusion_targets, confusion, concentration=True,
          traits=SpellTraits(save=True, duration=60), preview_area=confusion_area).action(),
    Action(DIRECT, "spell:compulsion", check_direct, direct, CastFrame),
)
BUFFS = (Buff(COMPELLED, "spell:compulsion"), Buff(CONFUSED, "spell:confusion"))
