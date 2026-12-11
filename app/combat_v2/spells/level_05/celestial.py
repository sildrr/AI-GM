"""Summon Celestial and its Avenger and Defender forms."""

from ...actions import actor_for, check_turn
from ...casting import Spell, point_target, targets
from ...d20 import ask
from ...geometry import at_distance, sees_creature, separated
from ...metamagic import SpellTraits
from ...paladin import allowed_budget
from ...registry import Action
from ...spell_summons import install_spirit
from ...state import CastFrame, Creature, Weapon

CELESTIAL = "spell.summon-celestial"
HEAL = CELESTIAL + ".healing-touch"
BLESSING = CELESTIAL + ".defender-blessing"


def check_cast(ctx, frame):
    if frame.targets or frame.option not in {"avenger", "defender"}:
        raise ValueError("请选择复仇圣灵或守护圣灵")
    point_target(ctx, frame, 90, free=True)


def summon(ctx, frame):
    caster = actor_for(ctx, frame)
    rank = frame.slot
    defender = frame.option == "defender"
    hp = 40 + 10 * (rank - 5)
    weapon = Weapon(
        id="radiant-mace" if defender else "radiant-bow",
        mode="melee" if defender else "ranged",
        reach=5 if defender else 600,
        attack_bonus=caster.spell_attack,
        damage_type="radiant",
        damage_sides=10 if defender else 6,
        damage_dice=1 if defender else 2,
        damage_bonus=(3 if defender else 2) + rank,
    )
    spirit = Creature(
        id=f"{frame.id}:celestial",
        name="守护圣灵" if defender else "复仇圣灵",
        side=caster.side,
        controller=caster.controller,
        location=frame.point,
        hp=hp,
        max_hp=hp,
        ac=11 + rank + (2 if defender else 0),
        size=3,
        initiative=caster.initiative,
        darkvision=60,
        natural_flight=40,
        creature_type="celestial",
        ability_scores=dict(str=16, dex=14, con=16, int=10, wis=14, cha=16),
        condition_immunities=["charmed", "frightened"],
        damage_resistances=["radiant"],
        weapons={weapon.id: weapon},
        resources={HEAL: 1},
        summoner=caster.id,
        summon_cast=frame.id,
        summon_spell=CELESTIAL,
        summon_rank=rank,
        summon_option=frame.option,
    )
    install_spirit(ctx, frame, caster, spirit)


def healing_target(ctx, frame):
    unit = actor_for(ctx, frame)
    target = targets(ctx, frame, 5, requires_sight=False)[0]
    if (
        target is unit
        or target.dead
        or separated(ctx.state, unit.location, target.location)
    ):
        raise ValueError("治愈之触需指定另一名可触及的生物")
    return target


def check_heal(ctx, unit, frame):
    check_turn(ctx, unit)
    allowed_budget(ctx, unit, "actions")
    if (
        unit.summon_spell != CELESTIAL
        or not unit.resources.get(HEAL)
        or not unit.actions
    ):
        raise ValueError("治愈之触需要天界灵魄的一次使用次数和一个动作")
    if frame:
        healing_target(ctx, frame)


def heal(ctx, frame):
    unit = actor_for(ctx, frame)
    target = healing_target(ctx, frame)
    ctx.spend(frame, unit, action="actions", resource=HEAL)
    from ..level_03.support import HOPEFUL
    from ...effects import has

    amount = sum(
        ctx.roll(frame, 8, "healing", maximized=has(target, HOPEFUL)) for _ in range(2)
    )
    ctx.heal(frame, target, amount + unit.summon_rank)
    ctx.finish()


def after_hit(ctx, frame, unit, target, weapon):
    if (
        unit.summon_spell != CELESTIAL
        or unit.summon_option != "defender"
        or weapon.id != "radiant-mace"
        or not ctx.journal
    ):
        return
    choices = [
        other.id
        for other in ctx.state.creatures.values()
        if other.hp
        and not other.banished
        and (
            other is unit
            or (
                at_distance(
                    ctx.state,
                    target.location,
                    other.location,
                    target.altitude,
                    other.altitude,
                )
                <= 10
                and sees_creature(ctx.state, unit, other)
            )
        )
    ]
    if choices and (
        selected := ask(
            ctx, frame, unit, BLESSING, target, "temporary-hp", target_ids=choices
        )
    ):
        ctx.grant_temp_hp(
            frame,
            ctx.state.creatures[selected],
            ctx.roll(frame, 10, "celestial_temp_hp"),
        )


ACTIONS = (
    Spell(
        CELESTIAL,
        5,
        check_cast,
        summon,
        concentration=True,
        traits=SpellTraits(duration=3600),
    ).action(),
    Action(HEAL, "spell:summon-celestial", check_heal, heal, CastFrame),
)
