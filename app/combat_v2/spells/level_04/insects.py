"""Giant Insect forms, weapons, and special attacks."""

from ...actions import check_turn
from ...casting import Spell, point_target, targets
from ...effects import POISONED, buff, save
from ...metamagic import SpellTraits
from ...paladin import allowed_budget, immune
from ...registry import Action, Buff
from ...spell_summons import install_spirit
from ...state import CastFrame, Creature, DamageDie, Weapon

INSECT = "spell.giant-insect"
SOURCE = "spell:giant-insect"
WEB = INSECT + ".webbed"
SPEW = INSECT + ".venomous-spew"
FORMS = {"centipede": "巨型蜈蚣", "spider": "巨型蜘蛛", "wasp": "巨型黄蜂"}
WEB_BOLT = "web-bolt"
TRANSIENT_EFFECTS = frozenset({WEB, POISONED})


def placement(ctx, frame):
    if frame.targets or frame.option not in FORMS:
        raise ValueError("请选择巨虫术的形态和空格")
    point_target(ctx, frame, 60, free=True)


def summon(ctx, frame):
    caster = ctx.state.creatures[frame.actor_id]
    rank = frame.slot
    maximum = 30 + 10 * (rank - 4)
    weapons = {
        "poison-jab": Weapon(
            id="poison-jab", attack_bonus=caster.spell_attack, reach=10,
            damage_type="piercing", damage_sides=6, damage_bonus=3 + rank,
            bonus_damage=[DamageDie(damage_type="poison", sides=4)],
        )
    }
    if frame.option == "spider":
        weapons[WEB_BOLT] = Weapon(
            id=WEB_BOLT, mode="ranged", attack_bonus=caster.spell_attack, reach=60,
            damage_type="bludgeoning", damage_sides=10, damage_bonus=3 + rank,
        )
    unit = Creature(
        id=f"{frame.id}:insect", name=FORMS[frame.option],
        side=caster.side, controller=caster.controller, location=frame.point,
        hp=maximum, max_hp=maximum, ac=11 + rank, size=3, speed=40, movement=40,
        climb_speed=40, natural_flight=40 if frame.option == "wasp" else 0,
        darkvision=60, creature_type="beast",
        ability_scores=dict(str=17, dex=13, con=15, int=4, wis=14, cha=3),
        skills={"perception": 2}, weapons=weapons,
        summoner=caster.id, summon_cast=frame.id, summon_spell=INSECT,
        summon_rank=rank, summon_option=frame.option,
        initiative=caster.initiative, spell_dc=caster.spell_dc,
    )
    install_spirit(ctx, frame, caster, unit)


def until_insect_turn(ctx, frame, target, key):
    buff(ctx, frame, target, key)
    for effect in target.buff:
        if effect.instance_id == f"{frame.id}:{target.id}:{key}":
            effect.expires_on_source_turn_start = True
            break


def after_hit(ctx, frame, actor, target, weapon):
    if actor.summon_spell == INSECT and weapon.id == WEB_BOLT and target.hp:
        until_insect_turn(ctx, frame, target, WEB)


def check_spew(ctx, unit, frame):
    check_turn(ctx, unit)
    allowed_budget(ctx, unit, "bonus_actions")
    if unit.summon_spell != INSECT or unit.summon_option != "centipede" or not unit.bonus_actions:
        raise ValueError("需要巨型蜈蚣及可用的附赠动作")
    if frame:
        targets(ctx, frame, 10)


def spew(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    target = targets(ctx, frame, 10)[0]
    ctx.spend(frame, unit, action="bonus_actions")
    if not immune(ctx.state, target, "poisoned") and not save(
        ctx, frame, target, "con", unit.spell_dc, condition="poisoned"
    ):
        until_insect_turn(ctx, frame, target, POISONED)
    ctx.finish()


ACTIONS = (
    Spell(INSECT, 4, placement, summon, concentration=True, traits=SpellTraits(duration=600)).action(),
    Action(SPEW, SOURCE, check_spew, spew, CastFrame),
)
BUFFS = (Buff(WEB, SOURCE),)
