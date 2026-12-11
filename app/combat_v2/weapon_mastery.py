"""Weapon Mastery rules from the 2024 equipment rules (SRD 5.2.1)."""

from app.battlefield import axial, center, neighbors, offset
from app.dnd_catalog import WEAPONS

from .effects import SLOW, movement_budget, save
from .geometry import at_distance, cell_at, open_cell
from .registry import Decision, WeaponMastery
from .state import AttackFrame, Effect, PendingAction, Position

SAP = "weapon.mastery.sap.effect"
VEX = "weapon.mastery.vex.effect"
CLEAVE_WINDOW = "weapon.mastery.cleave.target"


def base_id(weapon):
    return weapon.base_id or weapon.id


def weapon_data(weapon):
    from .rogue_paths import psychic_weapon

    if psychic_weapon(weapon.id):
        return {
            "mastery": "vex",
            "properties": ("finesse", "thrown"),
            "damage_type": "psychic",
        }
    return WEAPONS.get(base_id(weapon), {}) if weapon.kind == "weapon" else {}


def is_light(weapon):
    return "light" in weapon_data(weapon).get("properties", ())


def damage_type(weapon):
    return weapon.damage_type or weapon_data(weapon).get("damage_type")


def ability_modifier(actor, weapon):
    ability = weapon.attack_ability
    if not ability:
        if weapon.finesse or "finesse" in weapon_data(weapon).get("properties", ()):
            ability = max(
                ("str", "dex"), key=lambda key: actor.ability_scores.get(key, 10)
            )
        elif weapon.mode == "ranged" and "thrown" not in weapon_data(weapon).get(
            "properties", ()
        ):
            ability = "dex"
        else:
            ability = "str"
    return (actor.ability_scores.get(ability, 10) - 10) // 2


def proficiency_bonus(actor):
    level = sum(actor.classes.values())
    return 2 + min(4, max(0, level - 1) // 4)


def mastery_for(ctx, actor, weapon, enabled, override=None):
    from .rogue_paths import psychic_weapon

    prop = weapon_data(weapon).get("mastery")
    if enabled is False:
        if override:
            raise ValueError("关闭武器精通时不能更换词条")
        return None
    rule = (
        ctx.registry.masteries.get(f"weapon.mastery.{prop}")
        if base_id(weapon) in actor.mastered_weapons or psychic_weapon(weapon.id)
        else None
    )
    if override:
        from .fighter import TACTICAL_MASTERIES, level

        if not rule or level(actor) < 9 or override not in TACTICAL_MASTERIES:
            raise ValueError("战术主宰需要 9 级战士和已精通的武器")
        return ctx.registry.masteries[f"weapon.mastery.{override}"]
    if enabled is True and rule is None:
        raise ValueError("This weapon's mastery has not been learned")
    return rule


def effect_mark(ctx, frame, target, key, *, ends_on_source_end=False):
    state = ctx.state
    next_round = state.round + (state.order.index(frame.actor_id) <= state.turn_index)
    target.buff[:] = [
        effect
        for effect in target.buff
        if (effect.definition_id, effect.source_id) != (key, frame.actor_id)
    ]
    target.buff.append(
        Effect(
            instance_id=f"{frame.id}:{key}:{target.id}",
            definition_id=key,
            source_id=frame.actor_id,
            expires_round=next_round,
            expires_on_source_turn_end=ends_on_source_end,
        )
    )
    ctx.emit("buff", frame, definition_id=key, target=target.id)


def attack_modifiers(ctx, frame, actor, target):
    sap = [effect for effect in actor.buff if effect.definition_id == SAP]
    vex = [
        effect
        for effect in target.buff
        if effect.definition_id == VEX and effect.source_id == actor.id
    ]
    for unit, used in ((actor, sap), (target, vex)):
        for effect in used:
            unit.buff.remove(effect)
            ctx.emit(
                "mastery_consumed",
                frame,
                definition_id=effect.definition_id,
                target=unit.id,
            )
    return bool(vex), bool(sap)


def graze(ctx, frame, actor, target, weapon, dealt):
    amount = max(0, ability_modifier(actor, weapon))
    if amount:
        ctx.damage(frame, target, amount, damage_type=damage_type(weapon))


def slow(ctx, frame, actor, target, weapon, dealt):
    if dealt:
        effect_mark(ctx, frame, target, SLOW)
        target.movement = movement_budget(target)


def vex(ctx, frame, actor, target, weapon, dealt):
    if dealt:
        effect_mark(ctx, frame, target, VEX, ends_on_source_end=True)


def sap(ctx, frame, actor, target, weapon, dealt):
    effect_mark(ctx, frame, target, SAP)


def topple(ctx, frame, actor, target, weapon, dealt):
    dc = 8 + ability_modifier(actor, weapon) + proficiency_bonus(actor)
    if not save(ctx, frame, target, "con", dc):
        target.prone = True
        ctx.emit("prone", frame, target=target.id)


def push_path(source_point, target, feet):
    if source_point == target:
        return []
    origin, source = center(target.model_dump()), center(source_point.model_dump())
    dx, dy = origin["x"] - source["x"], origin["y"] - source["y"]

    def alignment(position):
        xy = center(position)
        return (xy["x"] - origin["x"]) * dx + (xy["y"] - origin["y"]) * dy

    q, r = axial(target.model_dump())
    nq, nr = axial(max(neighbors(target.model_dump()), key=alignment))
    return [
        Position.model_validate(offset(q + n * (nq - q), r + n * (nr - r)))
        for n in range(1, 1 + feet // 5)
    ]


def push(ctx, frame, actor, target, weapon, dealt, *, maximum_size=3):
    if maximum_size is not None and target.size > maximum_size:
        return
    push_target(ctx, frame, actor, target, frame.push_distance)


def push_target(ctx, frame, actor, target, feet):
    from .actions import forced_move

    path = push_path(actor.location, target.location, feet)
    start = cell_at(ctx.state, target.location)
    reachable = []
    previous = target.location
    from .geometry import separated

    for point in path:
        cell = cell_at(ctx.state, point)
        if (
            cell is None
            or cell.height != start.height
            or separated(ctx.state, previous, point, movement=True)
            or not open_cell(ctx.state, point, target, target.altitude)
        ):
            break
        reachable.append(point)
        previous = point
    forced_move(ctx, frame, target, reachable)


def cleave_target(ctx, actor, primary, target_id, weapon):
    from .actions import legal_attack_target

    target = ctx.state.creatures.get(target_id)
    if (
        weapon.mode != "melee"
        or target is None
        or target.id == primary.id
        or not legal_attack_target(ctx.state, actor, target, weapon)
        or at_distance(
            ctx.state,
            primary.location,
            target.location,
            primary.altitude,
            target.altitude,
        )
        > 5
    ):
        return None
    return target


def cleave(ctx, frame, actor, target, weapon, dealt):
    key = f"cleave:{actor.id}"
    if key in ctx.state.used_this_turn or weapon.mode != "melee":
        return
    if frame.cleave_target_id:
        secondary = cleave_target(ctx, actor, target, frame.cleave_target_id, weapon)
        if secondary is not None:
            cleave_attack(ctx, frame, actor, secondary.id)
        return
    choices = [
        key for key in ctx.state.order if cleave_target(ctx, actor, target, key, weapon)
    ]
    if choices:
        ctx.offer(frame, actor, CLEAVE_WINDOW, "choose", target_ids=choices)


def accept_cleave(ctx, frame, actor):
    cleave_attack(ctx, frame, actor, ctx.chosen_target_id)


def cleave_attack(ctx, frame, actor, target_id):
    key = f"cleave:{actor.id}"
    ctx.state.used_this_turn.append(key)
    followup = AttackFrame(
        id=f"{frame.id}:cleave",
        actor_id=actor.id,
        target_id=target_id,
        weapon_id=frame.weapon_id,
        weapon_use=frame.weapon_use,
        two_handed=frame.two_handed,
        extra_attack="cleave",
        mastery=False,
    )
    ctx.emit("cleave", frame, target=target_id)
    ctx.state.pending = PendingAction(
        action_id="core.attack", frame=followup, parent=ctx.state.pending.parent
    )


def resolve_mastery(ctx, frame, actor, target, weapon, timing, dealt=0):
    if frame.spell_weapon or frame.mastery is False:
        return
    rule = mastery_for(ctx, actor, weapon, frame.mastery, frame.mastery_override)
    if rule and rule.timing == timing and rule.handler:
        rule.handler(ctx, frame, actor, target, weapon, dealt)


MASTERY_RULES = (
    WeaponMastery("weapon.mastery.nick", "SRD 5.2.1: Nick", "light"),
    WeaponMastery("weapon.mastery.slow", "SRD 5.2.1: Slow", "hit", slow),
    WeaponMastery("weapon.mastery.vex", "SRD 5.2.1: Vex", "hit", vex),
    WeaponMastery("weapon.mastery.sap", "SRD 5.2.1: Sap", "hit", sap),
    WeaponMastery("weapon.mastery.topple", "SRD 5.2.1: Topple", "hit", topple),
    WeaponMastery("weapon.mastery.push", "SRD 5.2.1: Push", "hit", push),
    WeaponMastery("weapon.mastery.cleave", "SRD 5.2.1: Cleave", "hit", cleave),
    WeaponMastery("weapon.mastery.graze", "SRD 5.2.1: Graze", "miss", graze),
)

CLEAVE_DECISION = Decision(CLEAVE_WINDOW, "SRD 5.2.1: Cleave", accept_cleave)
