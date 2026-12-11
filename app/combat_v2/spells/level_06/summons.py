"""Conjure Fey's spirit origin and Summon Fiend's three creature forms."""

from ...actions import actor_for, check_turn
from ...casting import Spell, point_target, spell_damage
from ...d20 import ask
from ...effects import buff, save
from ...geometry import at_distance, cell_at, open_cell, separated, visible
from ...metamagic import SpellTraits
from ...paladin import allowed_budget, immune
from ...registry import Action, Buff
from ...spell_summons import install_spirit
from ...state import AttackFrame, CastFrame, Creature, PendingAction, Weapon
from ..cantrips.effects import next_turn_round
from ..level_02.step import teleport
from ..level_03.conjurations import active, zone_for
from ..level_05.control import save_damage

FIEND = "spell.summon-fiend"
THROES = FIEND + ".death-throes"
CLAWS = FIEND + ".claws-teleport"
FEY = "spell.conjure-fey"
FEY_ORIGIN = FEY + ".spirit"
FEY_STEP = FEY + ".step"
FEY_FEAR = FEY + ".frightened"
FORMS = {
    "demon": (50, "恶魔灵魄", (("bite", "melee", 5, "necrotic", 1, 12),)),
    "devil": (
        40,
        "魔鬼灵魄",
        (
            ("fiery-strike", "melee", 5, "fire", 2, 6),
            ("fiery-strike-ranged", "ranged", 150, "fire", 2, 6),
        ),
    ),
    "yugoloth": (60, "尤格罗斯灵魄", (("claws", "melee", 5, "slashing", 1, 8),)),
}


def fiend_point(ctx, frame):
    if frame.targets or frame.option not in FORMS:
        raise ValueError("请选择恶魔、魔鬼或尤格罗斯魔")
    point_target(ctx, frame, 90, free=True)


def summon(ctx, frame):
    caster = actor_for(ctx, frame)
    rank, form = frame.slot, frame.option
    base_hp, name, attacks = FORMS[form]
    hp = base_hp + 15 * (rank - 6)
    weapons = {
        key: Weapon(
            id=key,
            mode=mode,
            reach=reach,
            damage_type=kind,
            attack_bonus=caster.spell_attack,
            damage_dice=dice,
            damage_sides=sides,
            damage_bonus=3 + rank,
            magical=True,
        )
        for key, mode, reach, kind, dice, sides in attacks
    }
    spirit = Creature(
        id=f"{frame.id}:fiend",
        name=name,
        controller=caster.controller,
        side=caster.side,
        location=frame.point,
        initiative=caster.initiative,
        creature_type="fiend",
        size=3,
        speed=40,
        movement=40,
        climb_speed=40 if form == "demon" else 0,
        natural_flight=60 if form == "devil" else 0,
        hp=hp,
        max_hp=hp,
        ac=12 + rank,
        ability_scores={
            "str": 13,
            "dex": 16,
            "con": 15,
            "int": 10,
            "wis": 10,
            "cha": 16,
        },
        darkvision=60,
        magic_resistance=True,
        damage_resistances=["fire"],
        damage_immunities=["poison"],
        condition_immunities=["poisoned"],
        spell_dc=caster.spell_dc,
        weapons=weapons,
        summoner=caster.id,
        summon_cast=frame.id,
        summon_spell=FIEND,
        summon_rank=rank,
        summon_option=form,
    )
    install_spirit(ctx, frame, caster, spirit)


def death_throes(ctx, frame, spirit):
    if (
        spirit.summon_spell != FIEND
        or spirit.summon_option != "demon"
        or spirit.resources.get(THROES)
    ):
        return
    spirit.resources[THROES] = 1
    cast = CastFrame(
        id=frame.id + ":throes:" + spirit.id,
        actor_id=spirit.id,
        slot=spirit.summon_rank,
    )
    damage = sum(ctx.roll(cast, 10, THROES) for _ in range(2)) + spirit.summon_rank
    for unit in list(ctx.state.creatures.values()):
        if (
            unit is spirit
            or not unit.hp
            or unit.banished
            or at_distance(
                ctx.state,
                spirit.location,
                unit.location,
                spirit.altitude,
                unit.altitude,
            )
            > 10
            or separated(ctx.state, spirit.location, unit.location)
        ):
            continue
        passed = save(ctx, cast, unit, "dex", spirit.spell_dc, magical=True)
        ctx.damage(
            cast,
            unit,
            save_damage(ctx, unit, passed, damage, dex=True, frame=cast),
            damage_type="fire",
        )


def after_attack(ctx, frame, unit, target, weapon):
    if (
        unit.summon_spell != FIEND
        or weapon.id != "claws"
        or not unit.hp
        or unit.banished
        or not ctx.journal
    ):
        return
    state = ctx.state
    choices = {
        f"{p.x},{p.y}": p
        for cell in state.cells
        if (p := cell.location) != unit.location
        and at_distance(state, unit.location, p, unit.altitude, unit.altitude) <= 30
        and open_cell(state, p, unit, unit.altitude)
        and visible(state, unit, p, unit.altitude)
    }
    if choices and (
        choice := ask(ctx, frame, unit, CLAWS, target, "teleport", target_ids=choices)
    ):
        teleport(ctx, frame, unit, choices[choice], altitude=unit.altitude)


def fey_target(ctx, frame):
    if not frame.targets:
        return None
    target = (
        ctx.state.creatures.get(frame.targets[0]) if len(frame.targets) == 1 else None
    )
    if (
        not target
        or not target.hp
        or target.banished
        or at_distance(ctx.state, frame.point, target.location, 0, target.altitude) > 5
        or separated(ctx.state, frame.point, target.location)
    ):
        raise ValueError("请选择妖精精魂触及范围内的生物")
    return target


def fey_point(ctx, frame):
    point_target(ctx, frame, 60, free=True)
    fey_target(ctx, frame)


def queue_fey(ctx, frame, zone, target):
    if target is None:
        return False
    caster = actor_for(ctx, frame)
    rank = zone.effect.spell_rank
    weapon = Weapon(
        id="conjured-fey-strike",
        kind="spell",
        reach=5,
        attack_bonus=caster.spell_attack,
        damage_sides=12,
        damage_dice=rank - 3,
        damage_bonus=caster.spell_modifier,
        damage_type="psychic",
    )
    attack = AttackFrame(
        id=frame.id + ":fey",
        actor_id=caster.id,
        target_id=target.id,
        weapon_id=weapon.id,
        spell_id=FEY,
        spell_rank=rank,
        spell_weapon=weapon,
        attack_origin_point=zone.center,
        spell_source_point=zone.effect.spell_source_point,
        spell_source_altitude=zone.effect.spell_source_altitude,
    )
    frame.stage = "complete"
    ctx.state.pending = PendingAction(
        action_id="core.attack", frame=attack, parent=ctx.state.pending
    )
    return True


def conjure(ctx, frame):
    target = fey_target(ctx, frame)
    zone = zone_for(ctx, frame, FEY_ORIGIN, frame.point)
    ctx.state.used_this_turn.append(f"{FEY}:{frame.actor_id}")
    return not queue_fey(ctx, frame, zone, target)


def check_fey_step(ctx, caster, frame):
    check_turn(ctx, caster)
    allowed_budget(ctx, caster, "bonus_actions")
    zone = active(ctx, caster, FEY_ORIGIN)
    if (
        not zone
        or not caster.bonus_actions
        or f"{FEY}:{caster.id}" in ctx.state.used_this_turn
    ):
        raise ValueError("在施法后的回合用附赠动作移动妖精")
    if frame:
        point = frame.point
        if (
            not point
            or not cell_at(ctx.state, point)
            or at_distance(ctx.state, zone.center, point) > 30
            or not visible(ctx.state, caster, point)
            or not open_cell(ctx.state, point, None)
        ):
            raise ValueError("妖精新位置需为空格，且在原位置的 30 尺内并对施法者可见")
        fey_target(ctx, frame)


def step_fey(ctx, frame):
    if frame.stage == "complete":
        ctx.finish()
        return
    caster = actor_for(ctx, frame)
    ctx.spend(frame, caster, action="bonus_actions")
    zone = active(ctx, caster, FEY_ORIGIN)
    zone.center, zone.cells = frame.point, [frame.point]
    ctx.emit(
        "zone_move", frame, definition_id=FEY_ORIGIN, point=zone.center.model_dump()
    )
    if not queue_fey(ctx, frame, zone, fey_target(ctx, frame)):
        ctx.finish()


def fey_hit(ctx, frame, caster, target):
    zone = active(ctx, caster, FEY_ORIGIN)
    if (
        frame.spell_id != FEY
        or not zone
        or not target.hp
        or immune(ctx.state, target, "frightened")
    ):
        return
    cast = frame.model_copy(update={"id": zone.effect.concentration_id})
    buff(ctx, cast, target, FEY_FEAR, concentration=True)
    effect = next(
        (
            e
            for e in target.buff
            if e.definition_id == FEY_FEAR and e.concentration_id == cast.id
        ),
        None,
    )
    if effect:
        effect.expires_round = next_turn_round(ctx.state, caster)


def fey_fear_sources(state, target):
    from ..level_08.protection import suppressed

    for effect in target.buff:
        if suppressed(target,effect) or effect.definition_id != FEY_FEAR or effect.source_id not in state.creatures:
            continue
        source = state.creatures[effect.source_id]
        zone = next(
            (
                z
                for z in state.zones
                if z.effect.definition_id == FEY_ORIGIN
                and z.effect.concentration_id == effect.concentration_id
            ),
            None,
        )
        if zone:
            yield source
            yield source.model_copy(
                update={
                    "location": zone.center,
                    "altitude": 0,
                    "hidden": None,
                    "feature": [],
                    "buff": [],
                }
            )


ACTIONS = (
    Spell(
        FIEND,
        6,
        fiend_point,
        summon,
        concentration=True,
        traits=SpellTraits(duration=3600),
    ).action(),
    Spell(
        FEY,
        6,
        fey_point,
        conjure,
        concentration=True,
        traits=SpellTraits(attack=True, damage=frozenset({"psychic"}), duration=600),
    ).action(),
    Action(FEY_STEP, "spell:conjure-fey", check_fey_step, step_fey, CastFrame),
)
BUFFS = (Buff(FEY_FEAR, "spell:conjure-fey"),)
