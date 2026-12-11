"""The three 2024 Undead Spirit stat blocks and their combat riders."""

from ...actions import actor_for, nearby
from ...casting import Spell, point_target
from ...effects import POISONED, buff, drop_concentration, has, save
from ...geometry import separated
from ...metamagic import SpellTraits
from ...paladin import immune
from ...registry import Buff
from ...spell_summons import install_spirit
from ...state import CastFrame, Creature, Weapon

SUMMON_UNDEAD = "spell.summon-undead"
FEAR = SUMMON_UNDEAD + ".frightened"
FORMS = {
    "ghostly": ("幽体灵魄", 30, "melee", 5, 1, 8, "necrotic"),
    "putrid": ("腐尸灵魄", 30, "melee", 5, 1, 6, "slashing"),
    "skeletal": ("骷髅灵魄", 20, "ranged", 150, 2, 4, "necrotic"),
}


def target(ctx, frame):
    if frame.targets or frame.option not in FORMS:
        raise ValueError("请选择幽体、腐尸或骷髅形态")
    point_target(ctx, frame, 90, free=True)


def summon(ctx, frame):
    caster = actor_for(ctx, frame)
    name, base_hp, mode, reach, count, sides, damage_type = FORMS[frame.option]
    hp = base_hp + 10 * (frame.slot - 3)
    weapon = Weapon(id=frame.option, mode=mode, reach=reach, damage_dice=count,
                    damage_sides=sides, damage_type=damage_type,
                    damage_bonus=3 + frame.slot, attack_bonus=caster.spell_attack)
    spirit = Creature(
        id=f"{frame.id}:spirit", name=name, side=caster.side, controller=caster.controller,
        location=frame.point, hp=hp, max_hp=hp, ac=11 + frame.slot, darkvision=60,
        speed=30, creature_type="undead", initiative=caster.initiative, summoner=caster.id,
        natural_flight=40 if frame.option == "ghostly" else 0,
        ability_scores={"str": 12, "dex": 16, "con": 15, "int": 4, "wis": 10, "cha": 9},
        condition_immunities=["exhaustion", "frightened", "paralyzed", "poisoned"],
        damage_immunities=["necrotic", "poison"], weapons={weapon.id: weapon},
        summon_spell=SUMMON_UNDEAD, summon_cast=frame.id, summon_rank=frame.slot,
        summon_option=frame.option, spell_dc=caster.spell_dc,
    )
    install_spirit(ctx, frame, caster, spirit)


def end_next_turn(ctx, unit, key, source):
    for effect in unit.buff:
        if effect.definition_id == key and effect.source_id == source:
            effect.expires_on_source_turn_end = False
            effect.expires_on_target_turn_end = True
            effect.expires_round = ctx.state.round + int(
                ctx.state.order.index(unit.id) <= ctx.state.turn_index
            )


def after_hit(ctx, frame, actor, target):
    if actor.summon_spell != SUMMON_UNDEAD or not target.hp:
        return
    if actor.summon_option == "ghostly" and not immune(ctx.state, target, "frightened"):
        buff(ctx, frame, target, FEAR)
        end_next_turn(ctx, target, FEAR, actor.id)
    if actor.summon_option == "putrid" and has(target, POISONED) and not immune(
        ctx.state, target, "paralyzed"
    ):
        key = "condition.paralyzed"
        buff(ctx, frame, target, key)
        end_next_turn(ctx, target, key, actor.id)
        drop_concentration(ctx, frame, target)


def aura(ctx, frame, unit):
    for spirit in ctx.state.creatures.values():
        if (
            spirit.summon_spell == SUMMON_UNDEAD and spirit.summon_option == "putrid"
            and spirit.hp and not spirit.banished and unit.id not in {spirit.id, spirit.summoner}
            and unit.hp and nearby(ctx, spirit, unit)
            and not separated(ctx.state, spirit.location, unit.location)
            and not immune(ctx.state, unit, "poisoned")
        ):
            cast = CastFrame(id=f"{frame.id}:{spirit.id}:aura", actor_id=spirit.id)
            if not save(ctx, cast, unit, "con", spirit.spell_dc, condition="poisoned"):
                buff(ctx, cast, unit, POISONED)
                for effect in unit.buff:
                    if effect.definition_id == POISONED and effect.source_id == spirit.id:
                        effect.expires_on_owner_turn_start = True


ACTIONS = (Spell(SUMMON_UNDEAD, 3, target, summon, concentration=True, traits=SpellTraits(duration=3600)).action(),)
BUFFS = (Buff(FEAR, "spell:summon-undead"),)
