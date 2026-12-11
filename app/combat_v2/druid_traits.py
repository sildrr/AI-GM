"""Druid predicates shared by the combat, spell and movement pipelines."""

from .geometry import at_distance, separated

WILD_SHAPE = "druid.wild_shape"
SEA_AURA = "druid.sea.wrath.effect"
STARRY = "druid.stars.form.effect"
MOON_ADVANTAGE = "druid.moon.moonlight_step.advantage"
GUIDED = "druid.stars.guiding_bolt.advantage"
SANCTUARY = "druid.land.nature_sanctuary.zone"
NATURAL_RECOVERY = "druid.land.natural_recovery"
STAR_MAP = "druid.stars.star_map"
ELEMENTS = {
    "arid": "fire",
    "polar": "cold",
    "temperate": "lightning",
    "tropical": "poison",
}
PRIMAL_STRIKE = "druid.primal_strike"
LUNAR_FORM = "druid.moon.lunar_form"
PRIMAL_TYPES = frozenset({"cold", "fire", "lightning", "thunder"})

CIRCLE_SPELLS = {
    "arid": {
        3: "burning-hands blur fire-bolt",
        5: "fireball",
        7: "blight",
        9: "wall-of-stone",
    },
    "polar": {
        3: "fog-cloud hold-person ray-of-frost",
        5: "sleet-storm",
        7: "ice-storm",
        9: "cone-of-cold",
    },
    "temperate": {
        3: "misty-step shocking-grasp sleep",
        5: "lightning-bolt",
        7: "freedom-of-movement",
        9: "tree-stride",
    },
    "tropical": {
        3: "acid-splash ray-of-sickness web",
        5: "stinking-cloud",
        7: "polymorph",
        9: "insect-plague",
    },
    "moon": {
        3: "cure-wounds moonbeam starry-wisp",
        5: "conjure-animals",
        7: "fount-of-moonlight",
        9: "mass-cure-wounds",
    },
    "sea": {
        3: "fog-cloud gust-of-wind ray-of-frost shatter thunderwave",
        5: "lightning-bolt water-breathing",
        7: "control-water ice-storm",
        9: "conjure-elemental hold-monster",
    },
    "stars": {3: "guidance guiding-bolt"},
}


def level(unit):
    return unit.classes.get("druid", 0)


def circle(unit, name, minimum=3):
    return unit.druid_circle == name and level(unit) >= minimum


def wisdom(unit):
    if "wis" not in unit.ability_scores:
        return unit.spell_modifier
    return (unit.ability_scores["wis"] - 10) // 2


def circle_spells(unit):
    key = unit.druid_land if unit.druid_circle == "land" else unit.druid_circle
    if key == "stars" and not unit.star_map_held:
        return set()
    return {
        f"spell.{spell}"
        for minimum, spells in CIRCLE_SPELLS.get(key, {}).items()
        if level(unit) >= minimum
        for spell in spells.split()
    }


def can_cast(unit, spell_id):
    from .barbarian import raging

    return (
        not unit.beast_form
        and spell_id not in unit.rogue_blocked_spells
        and not raging(unit)
        and (
            not unit.form
            or level(unit) >= 18
            or (circle(unit, "moon") and spell_id in circle_spells(unit))
        )
    )


def is_druid_spell(unit, spell_id):
    return (
        spell_id in unit.druid_spells
        or spell_id in circle_spells(unit)
        or (set(unit.classes) == {"druid"} and spell_id == "spell.thorn-whip")
    )


def cantrip_bonus(unit, spell_id):
    return (
        wisdom(unit)
        if level(unit) >= 7
        and unit.druid_fury == "potent"
        and is_druid_spell(unit, spell_id)
        else 0
    )


def cantrip_range(unit, spell_id, feet):
    if (
        feet >= 10
        and level(unit) >= 15
        and unit.druid_fury == "potent"
        and is_druid_spell(unit, spell_id)
    ):
        return feet + 300
    return feet


def stellar_effect(unit):
    return next((row for row in unit.buff if row.definition_id == STARRY), None)


def constellation(unit):
    effect = stellar_effect(unit)
    return effect.option if effect else None


def extra_flight(unit):
    if any(
        row.definition_id == SEA_AURA and row.option == "stormborn" for row in unit.buff
    ):
        return unit.speed
    return 20 if circle(unit, "stars", 10) and constellation(unit) == "dragon" else 0


def sanctuary_source(state, target):
    from .effects import disabled

    for zone in state.zones:
        if zone.effect.definition_id != SANCTUARY or target.location not in zone.cells:
            continue
        source = state.creatures[zone.effect.source_id]
        center = zone.center
        floor = next(cell.height for cell in state.cells if cell.location == center)
        elevation = next(
            cell.height for cell in state.cells if cell.location == target.location
        )
        if (
            state.allied(source, target)
            and not disabled(source)
            and floor <= elevation + target.altitude < floor + 15
            and not separated(state, center, target.location)
        ):
            yield source


def resistance(state, unit, damage_type):
    from .feats import night_spirit_resists
    from .spells.level_03.support import ENERGY_WARD
    from .spells.level_04.protection import resists
    from .spells.level_04.auras import MOON_AURA
    from .effects import has

    if night_spirit_resists(state, unit, damage_type):
        return True

    if damage_type == "radiant" and has(unit, MOON_AURA):
        return True
    if resists(state, unit, damage_type):
        return True
    if any(
        effect.definition_id == ENERGY_WARD and effect.option == damage_type
        for effect in unit.buff
    ):
        return True
    if damage_type == "poison" and any(
        e.definition_id == "spell.protection-from-poison.effect" for e in unit.buff
    ):
        return True
    from .fighter_psi import psi

    if damage_type == "psychic" and psi(unit, 10):
        return True
    from .ranger import RESIST

    if any(e.definition_id == RESIST and e.option == damage_type for e in unit.buff):
        return True
    from .warlock_patrons import patron

    if (
        (damage_type == "radiant" and patron(unit, "celestial", 6))
        or (damage_type == "psychic" and patron(unit, "great-old-one", 10))
        or damage_type == unit.fiend_resistance
        and patron(unit, "fiend", 10)
    ):
        return True
    from .cleric import domain

    if domain(unit, "war", 17) and damage_type in {
        "bludgeoning",
        "piercing",
        "slashing",
    }:
        return True
    from .paladin import ancients_resistance

    if ancients_resistance(state, unit, damage_type):
        return True
    from .sorcerer import subclass

    if (damage_type == "psychic" and subclass(unit, "aberrant", 6)) or (
        damage_type == unit.sorcerer_affinity and subclass(unit, "draconic", 6)
    ):
        return True
    from .spells.level_05.dragon import dragon_resists
    from .effects import has

    from .monk import resist
    from .barbarian_paths import resistance as barbarian_resistance

    if (
        resist(unit, damage_type)
        or barbarian_resistance(unit, damage_type)
        or has(unit, "sorcerer.wild.surge.resistance")
        or dragon_resists(state, unit, damage_type)
    ):
        return True
    if damage_type in unit.damage_resistances:
        return True
    if circle(unit, "land", 10) and ELEMENTS.get(unit.druid_land) == damage_type:
        return True
    if damage_type in {"cold", "lightning", "thunder"} and any(
        row.definition_id == SEA_AURA and row.option == "stormborn" for row in unit.buff
    ):
        return True
    if (
        damage_type in {"bludgeoning", "piercing", "slashing"}
        and circle(unit, "stars", 14)
        and constellation(unit)
    ):
        return True
    return any(
        ELEMENTS.get(source.druid_land) == damage_type
        for source in sanctuary_source(state, unit)
    )


def immune_to(unit, condition):
    from .warlock_patrons import patron

    return (
        (condition == "charmed" and patron(unit, "archfey", 10))
        or condition in unit.condition_immunities
        or (condition == "poisoned" and circle(unit, "land", 10))
    )


def primal_strike(ctx, frame, actor, weapon, multiplier):
    key = f"{PRIMAL_STRIKE}:{actor.id}"
    element = frame.primal_type
    if (
        frame.spell_weapon
        or level(actor) < 7
        or actor.druid_fury != "primal"
        or (weapon.kind != "weapon" and not actor.form)
        or ctx.state.current is not actor
        or key in ctx.state.used_this_turn
        or element not in PRIMAL_TYPES
    ):
        return None
    ctx.state.used_this_turn.append(key)
    dice = 2 if level(actor) >= 15 else 1
    amount = sum(ctx.roll(frame, 8, "primal_strike") for _ in range(dice * multiplier))
    return element, amount


def lunar_damage(ctx, frame, actor, weapon, multiplier):
    key = f"{LUNAR_FORM}:{actor.id}"
    if (
        frame.spell_weapon
        or not frame.lunar_bonus
        or not actor.form
        or not circle(actor, "moon", 14)
        or key in ctx.state.used_this_turn
    ):
        return None
    ctx.state.used_this_turn.append(key)
    return "radiant", sum(
        ctx.roll(frame, 10, "lunar_form") for _ in range(2 * multiplier)
    )
