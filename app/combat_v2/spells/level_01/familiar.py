"""Level 1 spell familiar."""

from __future__ import annotations

from ...casting import Spell, spend_spell_slot, summon_point
from ...effects import drop_concentration, trigger_zones
from ...state import Creature, DamageDie, Ritual, Weapon
from ...warlock import INVESTMENT, invoked

STING = "warlock.chain.sting"
CHAIN_FORMS = {
    "imp": (5, 6, 3, "piercing", 13, 21, 20, 40, "fiend"),
    "quasit": (5, 4, 3, "slashing", 13, 25, 40, 0, "fiend"),
    "pseudodragon": (4, 4, 2, "piercing", 14, 10, 15, 60, "dragon"),
    "skeleton": (5, 6, 3, "piercing", 14, 13, 30, 0, "undead"),
    "slaad-tadpole": (4, 4, 2, "piercing", 12, 7, 30, 0, "aberration"),
    "sphinx-of-wonder": (5, 4, 3, "slashing", 13, 24, 20, 40, "celestial"),
    "sprite": (6, 4, 4, "piercing", 15, 10, 10, 40, "fey"),
    "venomous-snake": (4, 4, 2, "piercing", 12, 5, 30, 0, "beast"),
}


def check_chain_cast(ctx, frame):
    mode, _, choice = (frame.option or "owl").partition(":")
    unit = ctx.state.creatures[frame.actor_id]
    if (
        frame.targets
        or mode not in {"owl", *CHAIN_FORMS}
        or choice not in {"", "fly", "swim"}
        or choice
        and not invoked(unit, INVESTMENT)
    ):
        raise ValueError("Choose a Chain familiar and available movement gift")
    summon_point(ctx, frame)


def chain_cast(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    form, _, gift = (frame.option or "owl").partition(":")
    prior = next(
        (
            u
            for u in ctx.state.creatures.values()
            if u.familiar and u.summoner == unit.id and u.hp
        ),
        None,
    )
    if prior:
        prior.hp = 0
    summon_familiar(ctx, frame)
    familiar = ctx.state.creatures[f"{frame.id}:owl"]
    if form != "owl":
        hit, sides, bonus, damage_type, ac, hp, speed, flight, kind = CHAIN_FORMS[form]
        familiar.name = {
            "imp": "小魔鬼",
            "quasit": "小恶魔",
            "pseudodragon": "伪龙",
            "skeleton": "骷髅",
            "slaad-tadpole": "史拉蟾蝌蚪",
            "sphinx-of-wonder": "求索斯芬克斯",
            "sprite": "小仙灵",
            "venomous-snake": "毒蛇",
        }[form]
        familiar.hp = familiar.max_hp = hp
        familiar.ac, familiar.speed, familiar.movement = ac, speed, speed
        familiar.natural_flight, familiar.creature_type = flight, kind
        familiar.darkvision = (
            120
            if form in {"imp", "quasit"}
            else 60 if form not in {"sprite", "venomous-snake"} else 0
        )
        familiar.magic_darkvision = form == "imp"
        familiar.magic_resistance = form in {
            "imp",
            "quasit",
            "pseudodragon",
            "sphinx-of-wonder",
        }
        if form == "skeleton":
            familiar.size = 2
            familiar.damage_vulnerabilities = ["bludgeoning"]
        familiar.damage_immunities = {
            "imp": ["fire", "poison"],
            "quasit": ["poison"],
            "skeleton": ["poison"],
        }.get(form, [])
        familiar.condition_immunities = (
            ["poisoned"] if "poison" in familiar.damage_immunities else []
        )
        familiar.damage_resistances = {
            "imp": ["cold"],
            "sphinx-of-wonder": ["necrotic", "psychic", "radiant"],
            "slaad-tadpole": ["acid", "cold", "fire", "lightning", "thunder"],
        }.get(form, [])
        extra = {
            "imp": ("poison", 6, 2),
            "venomous-snake": ("poison", 6, 1),
            "sphinx-of-wonder": ("radiant", 6, 2),
        }.get(form)
        familiar.weapons[STING] = Weapon(
            id=STING,
            attack_bonus=hit,
            damage_sides=sides,
            damage_bonus=bonus,
            damage_type=damage_type,
            bonus_damage=(
                []
                if not extra
                else [DamageDie(damage_type=extra[0], sides=extra[1])] * extra[2]
            ),
        )
        if form in {"sprite", "skeleton"}:
            key = "chain-bow"
            familiar.weapons[key] = Weapon(
                id=key,
                mode="ranged",
                reach=40 if form == "sprite" else 80,
                attack_bonus=hit,
                damage_dice=0 if form == "sprite" else 1,
                damage_sides=6,
                damage_bonus=1 if form == "sprite" else 3,
                damage_type="piercing",
            )
    else:
        familiar.weapons[STING] = Weapon(
            id=STING,
            attack_bonus=3,
            damage_dice=0,
            damage_bonus=1,
            damage_type="slashing",
        )
    if invoked(unit, INVESTMENT):
        familiar.spell_dc = unit.spell_dc
        if gift == "swim":
            familiar.swim_speed = 40
        else:
            familiar.natural_flight = max(40, familiar.natural_flight)


def familiar_target(ctx, frame):
    caster = ctx.state.creatures[frame.actor_id]
    if caster.ritual and (
        caster.ritual.purpose is not None
        or caster.ritual.maintained_round == ctx.state.round
    ):
        raise ValueError("Casting already maintained this round")
    summon_point(ctx, frame)


def find_familiar(ctx, frame):
    state = ctx.state
    caster = state.creatures[frame.actor_id]
    if not caster.ritual:
        caster.ritual = Ritual(
            id=frame.id,
            started_round=state.round,
            maintained_round=state.round,
            slot=frame.slot,
        )
        caster.concentration = frame.id
        ctx.emit("long_cast_started", frame, rounds=600)
        return
    caster.ritual.rounds += 1
    caster.ritual.maintained_round = state.round
    if caster.ritual.rounds < 600:
        ctx.emit("long_cast_progress", frame, rounds=caster.ritual.rounds)
        return
    spend_spell_slot(ctx, frame, caster, caster.ritual.slot, "spell.find-familiar")
    drop_concentration(ctx, frame, caster)
    summon_familiar(ctx, frame)


def summon_familiar(ctx, frame, *, creature_type=None, until_long_rest=False):
    from ...d20 import test

    state = ctx.state
    caster = state.creatures[frame.actor_id]
    existing = next(
        (
            unit
            for unit in state.creatures.values()
            if unit.familiar and unit.summoner == caster.id and unit.hp
        ),
        None,
    )
    if existing:
        existing.location = frame.point
        existing.altitude = 0
        if creature_type:
            existing.creature_type = creature_type
        existing.expires_on_summoner_long_rest = until_long_rest
        ctx.emit("familiar_reformed", frame, target=existing.id)
        return
    unit = Creature(
        id=f"{frame.id}:owl",
        name="猫头鹰魔宠",
        side=caster.side,
        controller=caster.controller,
        location=frame.point,
        hp=1,
        max_hp=1,
        ac=11,
        size=0,
        darkvision=120,
        speed=5,
        movement=5,
        natural_flight=60,
        summoner=caster.id,
        familiar=True,
        creature_type=creature_type or "unknown",
        expires_on_summoner_long_rest=until_long_rest,
    )
    state.creatures[unit.id] = unit
    current = state.current.id
    state.order.append(unit.id)
    natural, omen = test(ctx, frame, unit, "initiative")
    unit.initiative = natural + 1 + omen
    state.order.sort(key=lambda key: state.creatures[key].initiative, reverse=True)
    state.turn_index = state.order.index(current)
    ctx.emit("summon", frame, target=unit.id, initiative=unit.initiative)
    trigger_zones(ctx, frame, unit)


ACTIONS = (
    Spell(
        "spell.find-familiar", 1, familiar_target, find_familiar, long_cast=True
    ).action(),
)
