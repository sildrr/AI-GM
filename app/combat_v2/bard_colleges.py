"""Dance, Glamour, Lore and Valor combat callbacks."""

from . import bard
from .actions import (
    attack,
    attack_targets,
    checked_weapons,
    forced_move,
    legal_attack_target,
    movement_routes,
)
from .d20 import ask
from .effects import buff, clear_matching, disabled, has, save, speed
from .geometry import sees_creature
from .registry import Action, Buff
from .state import AttackFrame, CastFrame, Weapon
from .weapon_mastery import proficiency_bonus

AGILE = "bard.dance.agile_strikes"
MOVEMENT = "bard.dance.inspiring_movement"
TANDEM = "bard.dance.tandem_footwork"
EVASION = "bard.dance.leading_evasion"
BEGUILING = "bard.glamour.beguiling_magic"
CHARMED = BEGUILING + ".charmed"
FEAR = BEGUILING + ".frightened"
MANTLE = "bard.glamour.mantle_of_inspiration"
MAJESTY = "bard.glamour.mantle_of_majesty"
MAJESTIC = MAJESTY + ".effect"
UNBREAKABLE = "bard.glamour.unbreakable_majesty"
UNBROKEN = UNBREAKABLE + ".effect"
RESET = "bard.glamour.reset_feature"
CANTRIP = "bard.valor.extra_attack.cantrip"
BATTLE_MAGIC = "bard.valor.battle_magic"


def dancing(unit, minimum=3):
    return bard.subclass(unit, "dance", minimum) and not (
        unit.armor_worn or unit.shield_worn or unit.form
    )


def dance_weapon(unit):
    dex = (unit.ability_scores.get("dex", 10) - 10) // 2
    return Weapon(
        id="unarmed",
        kind="unarmed",
        attack_ability="dex",
        attack_bonus=dex + proficiency_bonus(unit),
        damage_type="bludgeoning",
        damage_dice=1,
        damage_sides=bard.die(unit),
        damage_bonus=dex,
    )


def agile_strike(ctx, frame, unit):
    if not dancing(unit) or disabled(unit) or not ctx.journal:
        return
    weapon = dance_weapon(unit)
    choices = [
        target.id
        for target in ctx.state.creatures.values()
        if legal_attack_target(ctx.state, unit, target, weapon)
    ]
    if choices and (
        choice := ask(
            ctx, frame, unit, AGILE, unit, "after-inspiration", target_ids=choices
        )
    ):
        ctx.state.reaction_attacks.append(
            AttackFrame(
                id=f"{frame.id}:agile:{unit.id}",
                actor_id=unit.id,
                target_id=choice,
                weapon_id="unarmed",
                free_strike=True,
            )
        )


def reaction_route(ctx, frame, unit, rule, budget):
    routes = {
        f"{x},{y}": path
        for (x, y), (_, path) in movement_routes(ctx.state, unit, budget).items()
    }
    if routes and (
        choice := ask(ctx, frame, unit, rule, unit, "destination", target_ids=routes)
    ):
        return routes[choice]
    return None


def inspiring_movement(ctx, frame, enemy):
    if not enemy.hp or enemy.banished or not ctx.journal:
        return
    for unit in ctx.state.creatures.values():
        if (
            not bard.subclass(unit, "dance", 6)
            or ctx.state.allied(unit, enemy)
            or disabled(unit)
            or not unit.reactions
            or not unit.resources.get(bard.INSPIRATION)
            or bard.distance(ctx, unit, enemy) > 5
            or not sees_creature(ctx.state, unit, enemy)
            or not ask(ctx, frame, unit, MOVEMENT, enemy, "enemy-end-turn")
        ):
            continue
        choices = [
            ally.id
            for ally in ctx.state.creatures.values()
            if (
                ally is not unit
                and ctx.state.allied(ally, unit)
                and ally.hp
                and not ally.banished
                and ally.reactions
                and not disabled(ally)
                and bard.distance(ctx, unit, ally) <= 30
            )
        ]
        ctx.spend(frame, unit, action="reactions", resource=bard.INSPIRATION)
        if path := reaction_route(ctx, frame, unit, MOVEMENT, speed(unit) // 2):
            forced_move(ctx, frame, unit, path)
        if choices and (
            choice := ask(
                ctx, frame, unit, MOVEMENT, unit, "choose-ally", target_ids=choices
            )
        ):
            ally = ctx.state.creatures[choice]
            if path := reaction_route(ctx, frame, ally, MOVEMENT, speed(ally) // 2):
                ctx.spend(frame, ally, action="reactions")
                forced_move(ctx, frame, ally, path)
        agile_strike(ctx, frame, unit)


def tandem(ctx, frame):
    bonuses = {}
    for owner in ctx.state.creatures.values():
        if (
            not bard.subclass(owner, "dance", 6)
            or disabled(owner)
            or not owner.resources.get(bard.INSPIRATION)
            or not ctx.journal
            or not ask(ctx, frame, owner, TANDEM, owner, "initiative")
        ):
            continue
        ctx.spend(frame, owner, resource=bard.INSPIRATION)
        amount = ctx.roll(frame, bard.die(owner), TANDEM)
        for ally in ctx.state.creatures.values():
            if (
                ally is owner
                or ctx.state.allied(ally, owner)
                and not ally.banished
                and bard.distance(ctx, owner, ally) <= 30
                and bard.perceives(ctx, ally, owner)
            ):
                bonuses[ally.id] = max(bonuses.get(ally.id, 0), amount)
    return bonuses


def evasion_users(ctx, frame, targets):
    dancers = [
        unit
        for unit in targets
        if bard.subclass(unit, "dance", 14) and not disabled(unit)
    ]
    protected = {unit.id for unit in dancers}
    if not ctx.journal:
        return protected
    for unit in dancers:
        for target in targets:
            if (
                target.id not in protected
                and bard.distance(ctx, unit, target) <= 5
                and ask(ctx, frame, unit, EVASION, target, "share")
            ):
                protected.add(target.id)
    return protected


def check_mantle(ctx, unit, frame):
    bard.check(
        ctx, unit, 3, group="glamour", budget="bonus_actions", pool=bard.INSPIRATION
    )
    choices = {
        target.id
        for target in ctx.state.creatures.values()
        if target is not unit
        and target.hp
        and not target.banished
        and bard.distance(ctx, unit, target) <= 60
    }
    if (
        not choices
        or frame
        and (
            not 1 <= len(frame.targets) <= bard.maximum(bard.charisma(unit))
            or len(set(frame.targets)) != len(frame.targets)
            or not set(frame.targets) <= set(choices)
        )
    ):
        raise ValueError("灵感织衣目标或数量不合法")


def mantle(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, action="bonus_actions", resource=bard.INSPIRATION)
    amount = 2 * ctx.roll(frame, bard.die(unit), MANTLE)
    for key in frame.targets:
        target = ctx.state.creatures[key]
        ctx.grant_temp_hp(frame, target, amount)
    for key in frame.targets:
        target = ctx.state.creatures[key]
        if ctx.journal and target.reactions and not disabled(target):
            if path := reaction_route(ctx, frame, target, MANTLE, speed(target)):
                ctx.spend(frame, target, action="reactions")
                forced_move(ctx, frame, target, path)
    ctx.finish()


def eligible_majesty(unit):
    return bard.subclass(unit, "glamour", 6) and (
        unit.resources.get(MAJESTY) or has(unit, MAJESTIC)
    )


def begin_majesty(ctx, frame, unit):
    from .effects import drop_concentration

    if not has(unit, MAJESTIC):
        ctx.spend(frame, unit, resource=MAJESTY)
        drop_concentration(ctx, frame, unit)


def charmed_by(state, target, source_id):
    if any(e.definition_id == "spell.calm-emotions.immune" for e in target.buff):
        return False
    from .spells.level_03.fey import charmed_by as fey_charm
    from .spells.level_04.behavior import COMPELLED
    from .domination import active_effect
    from .spells.level_08.compulsion import charmed_by as attracted

    domination = active_effect(state, target)
    return (
        (domination is not None and domination.source_id == source_id)
        or fey_charm(target, source_id)
        or attracted(state,target,source_id)
        or any(
            e.definition_id in {CHARMED, COMPELLED} and e.source_id == source_id
            for e in target.buff
        )
    )


def check_unbreakable(ctx, unit, frame):
    bard.check(ctx, unit, 14, group="glamour", budget="bonus_actions", pool=UNBREAKABLE)


def unbreakable(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, unit, action="bonus_actions", resource=UNBREAKABLE)
    buff(ctx, frame, unit, UNBROKEN, seconds=60)
    ctx.finish()


def majestic_guard(ctx, frame, actor, target):
    key = f"{UNBROKEN}:{actor.id}:{target.id}"
    if (
        frame.hit
        and has(target, UNBROKEN)
        and not disabled(target)
        and key not in ctx.state.used_this_turn
    ):
        ctx.state.used_this_turn.append(key)
        counter = CastFrame(id=f"{frame.id}:majesty", actor_id=target.id)
        if not save(ctx, counter, actor, "cha", target.spell_dc):
            frame.hit = False
            frame.critical = False


def check_reset(ctx, unit, frame):
    bard.check(ctx, unit, 3, group="glamour")
    can_magic = not unit.resources.get(BEGUILING) and unit.resources.get(
        bard.INSPIRATION
    )
    can_majesty = (
        bard.level(unit) >= 6
        and not unit.resources.get(MAJESTY)
        and any(int(rank) >= 3 and count for rank, count in unit.spell_slots.items())
    )
    if (
        not (can_magic or can_majesty)
        or frame
        and not (
            frame.option == BEGUILING
            and can_magic
            or frame.option == MAJESTY
            and can_majesty
            and frame.slot >= 3
            and unit.spell_slots.get(str(frame.slot))
        )
    ):
        raise ValueError("没有符合条件的惑心魔法或威仪作锦次数")


def reset(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    if frame.option == BEGUILING:
        ctx.spend(frame, unit, resource=bard.INSPIRATION)
    else:
        ctx.spend(frame, unit, slot=str(frame.slot))
    unit.resources[frame.option] = 1
    ctx.emit(
        "recovered_resource", frame, owner=unit.id, resource=frame.option, remaining=1
    )
    ctx.finish()


def school_eligible(spell_id):
    from app.character_loadout import spells
    from .wizard import ILLUSION

    if spell_id in ILLUSION or spell_id in {
        "spell.hideous-laughter",
        "spell.silence",
        "spell.mirror-image",
    }:
        return True
    entry = spells().get(spell_id.removeprefix("spell."), {})
    label = " ".join(entry.get("text", "").splitlines()[1:2]).lower()
    return any(school in label for school in ("enchantment", "illusion")) or (
        entry.get("school") or ""
    ).lower() in {"e", "i", "enchantment", "illusion"}


def beguiling(ctx, frame, unit, spell):
    from .paladin import immune

    if (
        not ctx.journal
        or not bard.subclass(unit, "glamour", 3)
        or not unit.resources.get(BEGUILING)
        or not spell.rank
        or frame.payment
        or spell.long_cast
        or not school_eligible(spell.id)
    ):
        return
    choices = {
        target.id: target
        for target in ctx.state.creatures.values()
        if target is not unit
        and target.hp
        and not target.banished
        and bard.distance(ctx, unit, target) <= 60
        and sees_creature(ctx.state, unit, target)
    }
    if not choices or not (
        key := ask(ctx, frame, unit, BEGUILING, unit, "after-spell", target_ids=choices)
    ):
        return
    target = choices[key]
    condition = ask(
        ctx,
        frame,
        unit,
        BEGUILING,
        target,
        "condition",
        target_ids=["charmed", "frightened"],
    )
    if condition:
        ctx.spend(frame, unit, resource=BEGUILING)
        if not immune(ctx.state, target, condition) and not save(
            ctx, frame, target, "wis", unit.spell_dc, condition=condition
        ):
            buff(
                ctx,
                frame,
                target,
                CHARMED if condition == "charmed" else FEAR,
                seconds=60,
                dc=unit.spell_dc,
            )


def end_turn(ctx, frame, unit):
    inspiring_movement(ctx, frame, unit)
    for effect in list(unit.buff):
        if effect.definition_id in {CHARMED, FEAR} and unit.hp and not unit.banished:
            source = CastFrame(
                id=f"{frame.id}:beguiling:{effect.source_id}", actor_id=effect.source_id
            )
            condition = "charmed" if effect.definition_id == CHARMED else "frightened"
            if save(ctx, source, unit, "wis", effect.dc, condition=condition):
                clear_matching(ctx, frame, unit, lambda row: row is effect)


def cantrip_budget(unit, spell):
    return (
        bard.subclass(unit, "valor", 6)
        and not (spell.rank or spell.bonus or spell.long_cast)
        and (unit.actions or unit.bard_attacks and not unit.bard_used_cantrip)
    )


def spend_cantrip(ctx, frame, unit):
    if unit.bard_attacks and not unit.bard_used_cantrip:
        unit.bard_attacks -= 1
    else:
        ctx.spend(frame, unit, action="actions")
        unit.bard_attacks = 1
    unit.bard_used_cantrip = True


def after_cast(ctx, frame, unit, spell):
    beguiling(ctx, frame, unit, spell)
    key = f"{BATTLE_MAGIC}:{unit.id}"
    if (
        bard.subclass(unit, "valor", 14)
        and ctx.state.current is unit
        and not spell.long_cast
        and spell.budget(unit, frame) == "actions"
        and key not in ctx.state.used_this_turn
    ):
        ctx.state.used_this_turn.append(key)


def check_battle_magic(ctx, unit, frame):
    bard.check(ctx, unit, 14, group="valor", budget="bonus_actions")
    if f"{BATTLE_MAGIC}:{unit.id}" not in ctx.state.used_this_turn:
        raise ValueError("战斗魔法需要先施展一道动作法术")
    weapons = [
        value
        for value in checked_weapons(unit, frame).values()
        if value.kind == "weapon"
    ]
    attack_targets(ctx, unit, frame, weapons)


def battle_magic(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    if frame.stage == "build":
        ctx.spend(frame, unit, action="bonus_actions")
        ctx.state.used_this_turn.remove(f"{BATTLE_MAGIC}:{unit.id}")
        frame.free_strike = True
    attack(ctx, frame)


COLLEGE_ACTIONS = (
    Action(
        MANTLE,
        "feature:college-of-glamour-3-mantle-of-inspiration",
        check_mantle,
        mantle,
        CastFrame,
    ),
    Action(
        UNBREAKABLE,
        "feature:college-of-glamour-14-unbreakable-majesty",
        check_unbreakable,
        unbreakable,
        CastFrame,
    ),
    Action(
        RESET,
        "feature:college-of-glamour-3-beguiling-magic",
        check_reset,
        reset,
        CastFrame,
    ),
    Action(
        BATTLE_MAGIC,
        "feature:college-of-valor-14-battle-magic",
        check_battle_magic,
        battle_magic,
        AttackFrame,
    ),
)
COLLEGE_BUFFS = tuple(
    Buff(key, source)
    for key, source in (
        (CHARMED, "feature:college-of-glamour-3-beguiling-magic"),
        (FEAR, "feature:college-of-glamour-3-beguiling-magic"),
        (MAJESTIC, "feature:college-of-glamour-6-mantle-of-majesty"),
        (UNBROKEN, "feature:college-of-glamour-14-unbreakable-majesty"),
    )
)
