"""Transfer authoritative party sheets into and out of the independent combat kernel."""

from .scope import BATTLE_SPELL_ALIASES
from .state import Creature, Weapon


def active(room):
    return bool((room.get("combat_v2") or {}).get("active"))


def creature_from_sheet(character, position, *, side="party"):
    from app.character_training import order_skill_bonus
    from app import character_loadout, class_abilities, dnd2024 as dnd, dnd_catalog
    from app import party_resources

    from .druid_traits import WILD_SHAPE
    from .healing_features import HEALING_LIGHT, SECOND_WIND

    from app.character_rules import feat_ids, has as selected, weapon_proficient
    from app.feat_choices import selected as feat_selected, spell_grants, spell_payment

    s = character["dnd"]
    feats = feat_ids(s)
    feat_spells = list(spell_grants(s))
    cls, rank = s["class_id"], s["level"]
    subclass = s.get("subclass")
    from .monk import subclass_key as monk_tradition
    from .barbarian import RELENTLESS, mastery_count, subclass_key as barbarian_path

    path = barbarian_path(subclass) if cls == "barbarian" else None
    from .bard import subclass_key as bard_subclass

    college = bard_subclass(subclass) if cls == "bard" else None
    trickster = cls == "rogue" and subclass == "arcane-trickster" and rank >= 3
    knight = cls == "fighter" and subclass == "eldritch-knight" and rank >= 3
    psi = cls == "fighter" and subclass == "psi-warrior" and rank >= 18
    prepared_knight = s.get("eldritch_spellcasting", {}) if knight else {}
    knight_spells = {
        "spell." + BATTLE_SPELL_ALIASES.get(key, key)
        for key in (
            *prepared_knight.get("cantrips", []),
            *prepared_knight.get("prepared", []),
        )
    }
    battle_master = (
        s.get("battle_master", {})
        if cls == "fighter" and subclass == "battle-master"
        else {}
    )
    proficient_skills = set(s["skills"])
    if skill := battle_master.get("student", {}).get("skill"):
        proficient_skills.add(skill)
    if cls == "ranger" and rank >= 3 and subclass == "fey-wanderer":
        if s.get("ranger_fey_skill") in {"deception", "performance", "persuasion"}:
            proficient_skills.add(s["ranger_fey_skill"])
    if college == "lore" and rank >= 3:
        proficient_skills.update(s.get("bard_lore_skills", []))
    monk = monk_tradition(subclass) if cls == "monk" else None
    fighting_styles = [
        key
        for key in (
            "archery",
            "defense",
            "dueling",
            "great-weapon-fighting",
            "two-weapon-fighting",
            "blind-fighting",
            "unarmed-fighting",
            "thrown-weapon-fighting",
            "protection",
            "interception",
        )
        if (cls == "fighter" or cls in {"paladin", "ranger"} and rank >= 2)
        and selected(s, key)
    ]
    scores = s["abilities"]
    if cls == "monk" and rank >= 20:
        scores = {**scores, **{key: min(25, scores[key] + 4) for key in ("dex", "wis")}}
    if cls == "barbarian" and rank >= 20:
        scores = {**scores, **{key: min(25, scores[key] + 4) for key in ("str", "con")}}
    bonuses = {key: dnd.modifier(score) for key, score in scores.items()}
    pb = dnd.pb(rank)
    pools = party_resources.pools(character)
    resource_maxima = {key: pool.maximum for key, pool in pools.items()}
    short_rest_recovery = {
        key: pool.on_short for key, pool in pools.items() if pool.on_short
    }
    resources = {key: party_resources.left(character, key) for key in pools}
    if cls == "barbarian" and rank >= 11:
        resources[RELENTLESS] = s.get("barbarian_relentless_uses", 0)
    features = [
        "spell." + BATTLE_SPELL_ALIASES.get(row["id"], row["id"])
        for row in character_loadout.cast_options(s)
        if row["ready"] and row["scope"] == "battle"
    ]
    features.extend(sorted(feats))
    if cls == "fighter":
        from app.rule_runtime import counter_info
        from .fighter import sheet_counters

        features.append(SECOND_WIND)
        from .fighter import SURGE
        from .fighter_maneuvers import SUPERIORITY
        from .fighter_psi import ENERGY, LEAP_POOL, MOVE_POOL

        for key, counter in sheet_counters(rank, subclass):
            _, resources[key], resource_maxima[key] = counter_info(
                {}, character, counter
            )
            if key in {SECOND_WIND, ENERGY}:
                short_rest_recovery[key] = 1
            elif key in {SURGE, SUPERIORITY, LEAP_POOL, MOVE_POOL}:
                short_rest_recovery[key] = resource_maxima[key]
    if cls == "rogue":
        features.append("rogue.sneak_attack")
    if cls == "wizard" and subclass == "evoker" and rank >= 6:
        features.append("wizard.evoker.sculpt_spells")
    if WILD_SHAPE in resources:
        features.append(WILD_SHAPE)
    if HEALING_LIGHT in resources:
        features.append(HEALING_LIGHT)
    weapons = {}
    bonded = {
        item["id"]: item["definition_id"]
        for item in s.get("inventory", [])
        if knight
        and item.get("war_bond") == character["id"]
        and item["id"] in s.get("eldritch_bonds", [])
        and item["definition_id"] in dnd_catalog.WEAPONS
    }
    for key in dict.fromkeys([*s.get("weapons", []), *bonded.values()]):
        spec = dnd_catalog.WEAPONS[key]
        props = spec["properties"]
        ranged = "ranged" in props
        ability = (
            "dex"
            if ranged or ("finesse" in props and bonuses["dex"] > bonuses["str"])
            else "str"
        )
        dice, sides = map(int, spec["damage"].split("d"))
        magic_bonus = spec.get("magic_bonus", 0)
        trained = weapon_proficient(s, spec)
        weapons[key] = Weapon(
            id=key,
            base_id=spec.get("base_weapon_id"),
            mode="ranged" if ranged else "melee",
            finesse="finesse" in props,
            attack_ability=ability,
            damage_type=spec["damage_type"],
            reach=spec["range"][1] if ranged else 10 if "reach" in props else 5,
            normal_reach=spec["range"][0] if ranged else None,
            hands=2 if "two-handed" in props else 1,
            thrown=ranged and "thrown" in props,
            attack_bonus=bonuses[ability] + (pb if trained else 0) + magic_bonus,
            damage_dice=dice,
            damage_sides=sides,
            damage_bonus=bonuses[ability] + magic_bonus,
            magical=bool(magic_bonus),
        )
    from .equipment import weapon_instances

    weapons, hand_weapons = weapon_instances(s, weapons, bonded, character["id"])
    bond_keys = (
        [key for key, weapon in weapons.items() if weapon.instance_id in bonded]
        if hand_weapons is not None else list(dict.fromkeys(bonded.values()))
    )
    if cls in {"fighter", "paladin"} or (
        cls == "cleric"
        and rank >= 3
        and subclass in {"war", "war-domain", "domain-of-war"}
    ):
        unarmed_sides = (
            (6 if (hand_weapons if hand_weapons is not None else weapons) or s.get("shield") else 8)
            if "unarmed-fighting" in fighting_styles
            else 0
        )
        weapons["unarmed"] = Weapon(
            id="unarmed",
            kind="unarmed",
            damage_type="bludgeoning",
            damage_dice=int(bool(unarmed_sides)),
            damage_sides=unarmed_sides or 2,
            attack_bonus=pb + bonuses["str"],
            damage_bonus=(
                bonuses["str"] if unarmed_sides else max(0, 1 + bonuses["str"])
            ),
            attack_ability="str",
        )
    from .wizard import ILLUSORY_SELF, OVERCHANNEL, THIRD_EYE, signature_pool

    if cls == "wizard":
        keys = [ILLUSORY_SELF, OVERCHANNEL, THIRD_EYE]
        keys.extend(
            signature_pool("spell." + key)
            for key in s.get("wizard_signature_spells", [])
        )
        from .wizard import PHANTASMAL
        from .spell_summons import SUMMONS

        keys.extend(f"{PHANTASMAL}:{key}" for key in SUMMONS)
        resources.update(
            {key: s["resources"][key] for key in keys if key in s["resources"]}
        )
    ward = s.get("arcane_ward")
    from .warlock import AGONIZING, DEPTHS, INVOCATIONS, PROTECTOR_NAMES, REPEL, SPEAR
    from .warlock_patrons import patron_name
    from app.character_loadout import warlock_fixed_spells

    invocations = (
        {
            key: (
                ["spell." + BATTLE_SPELL_ALIASES.get(spell, spell) for spell in options]
                if key in {AGONIZING, REPEL, SPEAR}
                else options.copy()
            )
            for key, options in s.get("warlock_invocations", {}).items()
            if key in INVOCATIONS and isinstance(options, list)
        }
        if cls == "warlock"
        else {}
    )
    if cls == "warlock":
        invocations[PROTECTOR_NAMES] = list(s.get("warlock_protected_names", []))[
            : max(1, bonuses["cha"])
        ]
    arcanum = (
        [
            "spell." + key
            for key in s.get("warlock_arcanum", [])
            if key in warlock_fixed_spells(s)
        ]
        if cls == "warlock"
        else []
    )
    death = s.get("death") or {}
    from .cleric import STRIKE, POTENT, domain_key
    from .paladin import oath_key
    from app.creature_types import category

    blessing = s.get("cleric_blessing")
    if blessing in {"divine-strike", "potent-spellcasting"}:
        blessing = STRIKE if blessing == "divine-strike" else POTENT

    from .sorcerer import BASTION_EFFECT, subclass_key as sorcery
    from .state import Effect

    sorcerer = sorcery(subclass) if cls == "sorcerer" else None
    created = s.get("sorcerer_created_slots", {}) if cls == "sorcerer" else {}
    slot_sheet = s["slots"] or (
        dnd.slots(cls, rank, subclass) if trickster or knight else {}
    )
    slots = {key: entry["remaining"] for key, entry in slot_sheet.items()}
    for key, count in created.items():
        slots[key] = slots.get(key, 0) + count
    resilience_bonus = rank if sorcerer == "draconic" and rank >= 3 else 0
    champion_bonus = (
        rank * (bonuses["con"] - dnd.modifier(s["abilities"]["con"]))
        if cls == "barbarian"
        else 0
    )
    resilience_delta = (
        resilience_bonus
        - s.get("sorcerer_resilience_hp", 0)
        + champion_bonus
        - s.get("barbarian_champion_hp", 0)
    )
    maximum_hp = max(1, character["max_hp"] + resilience_delta)
    current_hp = (
        min(maximum_hp, max(1, character["hp"] + resilience_delta))
        if character["hp"]
        else 0
    )
    walls = [
        Effect(
            instance_id=f"{character['id']}:{source}:bastion",
            definition_id=BASTION_EFFECT,
            source_id=source,
            option=str(count),
        )
        for source, count in s.get("sorcerer_bastions", {}).items()
        if isinstance(source, str) and type(count) is int and 1 <= count <= 5
    ]
    masteries = s.get("learned_masteries", s.get("masteries", []))
    if cls == "barbarian":
        masteries = [
            key
            for key in masteries
            if key in dnd_catalog.WEAPONS
            and "ammunition" not in dnd_catalog.WEAPONS[key]["properties"]
        ][: mastery_count(rank)]
    if cls in {"rogue", "ranger"}:
        masteries = masteries[:2]
    masteries = sorted(set(masteries) | feat_selected(s, "feat:weapon-master"))
    item_ids = {
        entry.get("definition_id") or (entry.get("name") or "").lower()
        for entry in s.get("inventory", [])
        if entry.get("quantity", 0) > 0
    }
    has_poisoner_kit = bool(
        item_ids.intersection(
            {
                "poisoner-s-kit",
                "poisoners-kit",
                "poisoner-kit",
                "poisoner's kit",
                "毒药工具",
            }
        )
    )
    has_thieves_tools = bool(
        item_ids.intersection(
            {"thieves-tools", "thieves'-tools", "thieves' tools", "盗贼工具"}
        )
    )
    return Creature(
        id=character["id"],
        name=character["name"],
        controller=(
            character.get("owner")
            if character.get("owner") and character["mode"] == "human"
            else "ai"
        ),
        side=side,
        location=position,
        classes={cls: rank},
        hp=current_hp,
        max_hp=maximum_hp,
        buff=walls,
        sorcerer_subclass=sorcerer,
        sorcerer_spells=(
            [feature for feature in features if feature.startswith("spell.")]
            if cls == "sorcerer"
            else []
        ),
        sorcerer_affinity=s.get("sorcerer_affinity") if cls == "sorcerer" else None,
        metamagic=list(s.get("sorcerer_metamagic", [])) if cls == "sorcerer" else [],
        created_slots=created.copy(),
        temp_hp=s["temp_hp"],
        ability_scores=scores,
        ac=character["ac"],
        speed=s.get("effective_speed", s["speed"]),
        movement=s.get("effective_speed", s["speed"]),
        size=s["size"],
        darkvision=int(s.get("darkvision", 0)),
        true_sight=60 if "feat:boon-of-truesight" in feats else 0,
        offense_ability=next(
            (
                ability
                for selection in s.get("rule_selections", {}).values()
                if selection.get("entry_id") == "feat:boon-of-irresistible-offense"
                for ability in selection.get("ability_boosts", {})
                if ability in {"str", "dex"}
            ),
            None,
        ),
        telekinetic_ability=next(
            (
                ability
                for selection in s.get("rule_selections", {}).values()
                if selection.get("entry_id") == "feat:telekinetic"
                for ability in selection.get("ability_boosts", {})
                if ability in {"int", "wis", "cha"}
            ),
            None,
        ),
        creature_type=category(character),
        sleep_immune=bool(
            s.get("sleep_immune") or str(s.get("species", "")).startswith("elf")
        ),
        incapacitated=bool(set(character["conditions"]) & dnd.INCAP),
        unconscious="unconscious" in character["conditions"],
        prone="prone" in character["conditions"],
        feature=features,
        spell_slots=slots,
        spell_slot_maxima={key: value["max"] for key, value in slot_sheet.items()},
        wizard_school=(
            subclass
            if cls == "wizard"
            and subclass in {"evoker", "illusionist", "abjurer", "diviner"}
            else None
        ),
        wizard_spells=(
            [spell for spell in features if spell.startswith("spell.")]
            if cls == "wizard"
            else []
        ),
        spell_ability=(
            "int" if trickster or knight or psi else s.get("spellcasting") or "int"
        ),
        mastered_spells=(
            ["spell." + key for key in s.get("wizard_mastered_spells", [])]
            if cls == "wizard"
            else []
        ),
        signature_spells=(
            ["spell." + key for key in s.get("wizard_signature_spells", [])]
            if cls == "wizard"
            else []
        ),
        portent=s.get("wizard_portent", []) if cls == "wizard" else [],
        arcane_ward_hp=(
            ward.get("hp")
            if ward and cls == "wizard" and subclass == "abjurer"
            else None
        ),
        armor_worn=s.get("armor") not in {None, "none"},
        heavy_armor=dnd_catalog.ARMOR.get(s.get("armor"), {}).get("category")
        == "heavy",
        shield_worn=s.get("shield", False),
        fighting_styles=fighting_styles,
        hand_weapons=hand_weapons,
        blindsight=(
            30
            if cls == "ranger" and rank >= 18
            else 10 if "blind-fighting" in fighting_styles or "feat:skulker" in feats else 0
        ),
        fighter_subclass=subclass if cls == "fighter" else None,
        fighter_spells=sorted(knight_spells & set(features)),
        fighter_maneuvers=list(
            dict.fromkeys(
                [
                    *battle_master.get("maneuvers", []),
                    *battle_master.get("expansion_maneuvers", []),
                ]
            )
        ),
        fighter_maneuver_ability=battle_master.get(
            "dc_ability", "str" if bonuses["str"] >= bonuses["dex"] else "dex"
        ),
        fighter_bonds=bond_keys,
        fighter_unavailable_weapons=sorted(
            set(bond_keys) - set(hand_weapons.values())
            if hand_weapons is not None else
            {key for item_id, key in bonded.items() if item_id not in s.get("equipment_slots", {}).values()}
        ),
        heroic_inspiration=bool(s.get("heroic_inspiration")),
        ranger_subclass=subclass if cls == "ranger" else None,
        ranger_prey=(
            s.get("ranger_prey", "colossus-slayer")
            if cls == "ranger"
            else "colossus-slayer"
        ),
        ranger_defense=(
            s.get("ranger_defense", "multiattack-defense")
            if cls == "ranger"
            else "multiattack-defense"
        ),
        ranger_iron_mind=(
            s.get("ranger_iron_mind")
            if cls == "ranger" and "wis" in s["saves"]
            else None
        ),
        ranger_companion_form=(
            s.get("ranger_companion_form", "land") if cls == "ranger" else "land"
        ),
        ranger_companion_damage=(
            s.get("ranger_companion_damage") if cls == "ranger" else None
        ),
        ranger_companion_hp=s.get("ranger_companion_hp") if cls == "ranger" else None,
        warlock_patron=patron_name(subclass) if cls == "warlock" else None,
        cleric_domain=domain_key(subclass) if cls == "cleric" else None,
        paladin_oath=oath_key(subclass) if cls == "paladin" else None,
        monk_subclass=monk,
        rogue_subclass=subclass if cls == "rogue" else None,
        rogue_poisoner_kit=cls == "rogue"
        and s.get(
            "rogue_poisoner_kit",
            has_poisoner_kit or subclass == "assassin" and rank >= 3,
        ),
        rogue_thieves_tools=cls == "rogue"
        and s.get(
            "rogue_thieves_tools", has_thieves_tools or not s.get("inventory_version")
        ),
        bard_college=college,
        skill_proficiencies=sorted(proficient_skills),
        barbarian_subclass=path,
        barbarian_aspect=(
            s.get("barbarian_aspect", "owl")
            if path == "wild-heart" and rank >= 6
            else None
        ),
        cleric_blessing=(
            blessing if cls == "cleric" and blessing in {STRIKE, POTENT} else None
        ),
        cleric_wish_lockout=s.get("cleric_wish_lockout", 0) if cls == "cleric" else 0,
        fiend_resistance=(
            s.get("warlock_fiend_resistance")
            if cls == "warlock"
            and s.get("warlock_fiend_resistance")
            in {
                "acid",
                "bludgeoning",
                "cold",
                "fire",
                "lightning",
                "necrotic",
                "piercing",
                "poison",
                "psychic",
                "radiant",
                "slashing",
                "thunder",
            }
            else None
        ),
        invocations=invocations,
        arcanum=arcanum,
        hit_dice=s.get("hit_dice", 0),
        prayer_received=s.get("prayer_of_healing_received", False),
        resource_maxima=resource_maxima,
        short_rest_recovery=short_rest_recovery,
        hit_die=dnd_catalog.CLASSES[cls]["hit_die"],
        stable=death.get("stable", False),
        dead=death.get("dead", False),
        death_successes=death.get("successes", 0),
        death_failures=death.get("failures", 0),
        swim_speed=s.get("speed", 30) if DEPTHS in invocations and rank >= 5 else 0,
        resources=resources,
        saves={
            key: value
            + (
                pb
                if key in s["saves"]
                or cls == "monk"
                and rank >= 14
                or cls == "rogue"
                and rank >= 15
                and key in {"wis", "cha"}
                else 0
            )
            for key, value in bonuses.items()
        },
        skills={
            key: bonuses[ability]
            + (
                pb * (2 if key in s["expertise"] else 1)
                if key in proficient_skills
                or cls == "barbarian"
                and rank >= 3
                and key == s.get("barbarian_primal_skill")
                or monk == "mercy"
                and rank >= 3
                and key in {"insight", "medicine"}
                else 0
            )
            + order_skill_bonus(s, key)
            for key, (ability, _) in dnd_catalog.SKILLS.items()
        },
        spell_attack=(
            bonuses["int"] + pb
            if trickster or knight or psi
            else s.get("spell_attack") or 0
        ),
        spell_dc=(
            8 + bonuses["int"] + pb
            if trickster or knight or psi
            else s.get("spell_dc") or 13
        ),
        spell_modifier=(
            bonuses["int"]
            if trickster or knight or psi
            else bonuses.get(s.get("spellcasting"), 0)
        ),
        druid_circle=(
            character_loadout.circle_name(s) or None if cls == "druid" else None
        ),
        druid_land=s.get("druid_land", "arid") if cls == "druid" else None,
        druid_fury=s.get("druid_fury") if cls == "druid" else None,
        druid_spells=(
            [spell for spell in features if spell.startswith("spell.")]
            if cls == "druid"
            else []
        ),
        star_map_held=cls == "druid"
        and character_loadout.circle_name(s) == "stars"
        and s.get("star_map_held", True),
        star_omen=s.get("star_omen") if cls == "druid" else None,
        elemental_adept=sorted(feat_selected(s, "feat:elemental-adept")),
        poison_ability=next((
            ability for value in s.get("rule_selections", {}).values()
            if value.get("entry_id") == "feat:poisoner"
            for ability in value.get("ability_boosts", {}) if ability in {"dex", "int"}
        ), None),
        feat_spell_abilities={
            "spell." + BATTLE_SPELL_ALIASES.get(key, key): ability
            for _, key, ability in feat_spells
        },
        feat_spell_payments={
            "spell." + BATTLE_SPELL_ALIASES.get(key, key): sorted({
                spell_payment(feat, spell) for feat, spell, _ in feat_spells
                if spell == key and spell_payment(feat, spell) in resources
            })
            for _, key, _ in feat_spells
        },
        energy_resistance=sorted(feat_selected(s, "feat:boon-of-energy-resistance")),
        damage_resistances=sorted(set(s.get("resistances", [])) | feat_selected(s, "feat:boon-of-energy-resistance")),
        damage_immunities=s.get("immunities", []),
        damage_vulnerabilities=s.get("vulnerabilities", []),
        mastered_weapons=masteries,
        weapons=weapons,
    )


def settle_party(room, state):
    """The combat service calls this once under the room transaction at encounter exit."""
    from app import party_resources
    from .healing_features import SECOND_WIND

    for c in room["characters"]:
        unit = state.creatures.get(c["id"])
        if unit is None:
            continue
        sheet = c["dnd"]
        from .sorcerer import (
            BASTION_EFFECT,
            level as sorcerer_level,
            subclass as sorcerous_origin,
        )

        base = unit
        if unit.beast_form:
            original = unit.beast_form.original
            base = unit.model_copy(update={"classes": original.classes, "ability_scores": original.ability_scores})
        bonus = sorcerer_level(base) if sorcerous_origin(base, "draconic", 3) else 0
        if bonus or "sorcerer_resilience_hp" in sheet:
            old_bonus = sheet.get("sorcerer_resilience_hp", 0)
            c["max_hp"] = max(1, c["max_hp"] + bonus - old_bonus)
            sheet["sorcerer_resilience_hp"] = bonus
        if sheet["class_id"] == "barbarian":
            from .barbarian import RELENTLESS, level, modifier
            from app import dnd2024 as dnd

            champion = (
                level(base)
                * (modifier(base, "con") - dnd.modifier(sheet["abilities"]["con"]))
                if level(base) >= 20
                else 0
            )
            old = sheet.get("barbarian_champion_hp", 0)
            if champion or old:
                c["max_hp"] = max(1, c["max_hp"] + champion - old)
                sheet["barbarian_champion_hp"] = champion
            if level(base) >= 11:
                sheet["barbarian_relentless_uses"] = unit.resources.get(RELENTLESS, 0)
        if sheet["class_id"] == "ranger" and unit.ranger_subclass == "beast-master":
            from .ranger_companion import companion

            beast = companion(state, unit)
            if beast:
                sheet["ranger_companion_hp"] = (
                    beast.max_hp if beast.ranger_restore_round is not None else beast.hp
                )
        c["hp"] = min(c["max_hp"], unit.hp)
        wards = {
            effect.source_id: int(effect.option)
            for effect in unit.buff
            if effect.definition_id == BASTION_EFFECT and effect.option
        }
        if wards or "sorcerer_bastions" in sheet:
            sheet["sorcerer_bastions"] = wards
        if unit.created_slots or "sorcerer_created_slots" in sheet:
            sheet["sorcerer_created_slots"] = {
                key: count for key, count in unit.created_slots.items() if count
            }
        sheet["temp_hp"] = unit.temp_hp if not unit.temp_hp_source else 0
        sheet["hit_dice"] = unit.hit_dice
        if unit.prayer_received:
            sheet["prayer_of_healing_received"] = True
        if "death" in sheet:
            sheet["death"].update(
                stable=unit.stable,
                dead=unit.dead,
                successes=unit.death_successes,
                failures=unit.death_failures,
            )
        for rank, count in unit.spell_slots.items():
            count -= unit.created_slots.get(rank, 0)
            if rank in sheet["slots"] or count:
                record = sheet["slots"].setdefault(rank, dict(max=count, remaining=0))
                record.update(max=max(count, record["max"]), remaining=count)
        for key in party_resources.pools(c).keys() & unit.resources.keys():
            party_resources.set_count(c, key, unit.resources[key])
        if sheet["class_id"] == "wizard":
            from .wizard import ILLUSORY_SELF, OVERCHANNEL, THIRD_EYE, ward_maximum
            from .wizard import PHANTASMAL

            sheet["wizard_portent"] = unit.portent.copy()
            if unit.arcane_ward_hp is not None:
                sheet["arcane_ward"] = dict(
                    hp=unit.arcane_ward_hp, max_hp=ward_maximum(unit)
                )
            for key, count in unit.resources.items():
                if key in {ILLUSORY_SELF, OVERCHANNEL, THIRD_EYE} or key.startswith(
                    ("wizard.signature_spells:", PHANTASMAL + ":")
                ):
                    sheet["resources"][key] = count
        if sheet["class_id"] == "cleric" and (
            unit.cleric_wish_lockout or "cleric_wish_lockout" in sheet
        ):
            sheet["cleric_wish_lockout"] = unit.cleric_wish_lockout
        if sheet["class_id"] == "warlock":
            from .warlock import PROTECTOR_NAMES

            if PROTECTOR_NAMES in unit.invocations:
                sheet["warlock_protected_names"] = list(
                    unit.invocations[PROTECTOR_NAMES]
                )
        if unit.heroic_inspiration or "heroic_inspiration" in sheet:
            sheet["heroic_inspiration"] = unit.heroic_inspiration
        if sheet["class_id"] == "fighter":
            from app.rule_runtime import counter_info
            from .fighter import sheet_counters

            for key, counter in sheet_counters(sheet["level"], sheet.get("subclass")):
                if key in unit.resources:
                    storage, _, maximum = counter_info({}, c, counter)
                    sheet["resources"][storage] = unit.resources[key]
                    sheet.setdefault("ability_resource_max", {})[storage] = maximum


def ability_options(character):
    """Display combat actions by ownership, even outside an active encounter."""
    from app.character_loadout import circle_name
    from app import party_resources

    s = character["dnd"]
    rows = []
    cls, rank = s["class_id"], s["level"]
    pools = party_resources.pools(character)

    def add(key, name, resource=None):
        rows.append(
            dict(
                id=key,
                name=name,
                scope="battle",
                available=not resource or party_resources.left(character, resource) > 0,
                options=[],
            )
        )

    if cls == "ranger":
        from .ranger import FAVORED, TIRELESS, VEIL
        from .spells.level_01.mark import MARK, MOVE_MARK
        from .ranger_companion import COMMAND, DEPLOY, REVIVE, TRAINING

        add(MARK, "宿敌·免费施放猎人印记", FAVORED)
        add(MOVE_MARK, "转移猎人印记")
        if rank >= 10:
            add(TIRELESS, "不知疲倦", TIRELESS)
        if rank >= 14:
            add(VEIL, "自然面纱", VEIL)
        if rank >= 3 and s.get("subclass") == "beast-master":
            add(DEPLOY, "原初伴侣")
            add(COMMAND, "命令野兽")
            add(REVIVE, "复活野兽")
            if rank >= 7:
                add(TRAINING, "特殊训练")

    if cls == "druid":
        from .druid import (
            ARCHDRUID_SLOT,
            COMPANION,
            LAND_AID,
            MOON_STEP,
            RESURGENCE,
            RESURGENCE_SLOT,
            SEA_WRATH,
            STAR_FORM,
        )
        from .druid_traits import SANCTUARY, WILD_SHAPE

        if rank >= 2:
            add(COMPANION, "荒野伙伴")
            add(WILD_SHAPE, "荒野形态", WILD_SHAPE)
        if rank >= 5:
            add(RESURGENCE, "野性复苏")
            add(RESURGENCE_SLOT, "野性复苏 · 转换法术位", RESURGENCE_SLOT)
        if rank >= 20:
            add(ARCHDRUID_SLOT, "自然术使", ARCHDRUID_SLOT)
        circle = circle_name(s)
        if circle == "land" and rank >= 3:
            add(LAND_AID, "大地之援", WILD_SHAPE)
            if rank >= 14:
                add(SANCTUARY, "自然庇护", WILD_SHAPE)
        if MOON_STEP in pools:
            add(MOON_STEP, "月光飞步", MOON_STEP)
        if circle == "sea" and rank >= 3:
            add(SEA_WRATH, "瀚海之怒", WILD_SHAPE)
        if circle == "stars" and rank >= 3:
            add(STAR_FORM, "星耀形态", WILD_SHAPE)
            if rank >= 6:
                from .druid import OMEN

                add(OMEN, "宇宙预兆", OMEN)
    if cls == "rogue":
        from .rogue import AIM, DASH, DISENGAGE, HIDE
        from .rogue_paths import (
            BLADE_BONUS,
            FAST,
            HAND,
            HAND_MOVE,
            HAND_USE,
            TELEPORT,
            VEIL,
        )

        if rank >= 2:
            add(DASH, "灵巧动作 · 疾走")
            add(DISENGAGE, "灵巧动作 · 撤离")
            add(HIDE, "灵巧动作 · 躲藏")
        if rank >= 3:
            add(AIM, "稳定瞄准")
            if s.get("subclass") == "thief":
                add(FAST, "快手")
            if s.get("subclass") == "arcane-trickster":
                add(HAND, "法师之手诈术")
                add(HAND_MOVE, "移动法师之手")
                add(HAND_USE, "法师之手操作")
            if s.get("subclass") == "soulknife":
                add(BLADE_BONUS, "附赠心灵之刃")
                if rank >= 9:
                    add(TELEPORT, "心灵传送")
                if rank >= 13:
                    add(VEIL, "灵能面纱", VEIL)
    if cls == "bard":
        from .bard import FONT, INSPIRATION, subclass_key
        from .bard_colleges import BATTLE_MAGIC, MANTLE, UNBREAKABLE

        add(INSPIRATION, "诗人激励", INSPIRATION)
        if rank >= 5:
            add(FONT, "激励之源")
        college = subclass_key(s.get("subclass"))
        if college == "glamour" and rank >= 3:
            add(MANTLE, "灵感织衣", INSPIRATION)
            if rank >= 14:
                add(UNBREAKABLE, "不破威仪", UNBREAKABLE)
        if college == "valor" and rank >= 14:
            add(BATTLE_MAGIC, "战斗魔法")
    if cls == "barbarian":
        from .barbarian import RAGE, subclass_key
        from .barbarian_paths import HEALING, INTIMIDATE, TRAVEL, ZEALOUS

        add(RAGE, "狂暴", RAGE)
        path = subclass_key(s.get("subclass"))
        for group, minimum, key, name, pool in (
            ("berserker", 14, INTIMIDATE, "威慑之姿", INTIMIDATE),
            ("world-tree", 14, TRAVEL, "世界树之奇旅", None),
            ("zealot", 3, HEALING, "神之勇者", HEALING),
            ("zealot", 10, ZEALOUS, "狂热威仪", ZEALOUS),
        ):
            if path == group and rank >= minimum:
                add(key, name, pool)
    if cls == "monk":
        from .monk import FLURRY, PATIENT, UNARMED, WIND, subclass_key
        from .monk_subclasses import (
            BURST,
            CLOAK,
            DARKNESS,
            HEALING,
            SHADOW_STEP,
            ULTIMATE,
            WHOLENESS,
        )

        add(UNARMED, "附赠徒手打击")
        if rank >= 2:
            add(FLURRY, "疾风连击")
            add(PATIENT, "坚强防御")
            add(WIND, "疾步如风")
        tradition = subclass_key(s.get("subclass"))
        for group, minimum, key, name, pool in (
            ("elements", 6, BURST, "元能爆发", None),
            ("mercy", 3, HEALING, "予命之手", None),
            ("mercy", 17, ULTIMATE, "命极之手", ULTIMATE),
            ("shadow", 3, DARKNESS, "暗影技艺 · 黑暗术", None),
            ("shadow", 6, SHADOW_STEP, "暗影步", None),
            ("shadow", 17, CLOAK, "幽影斗篷", None),
            ("open-hand", 6, WHOLENESS, "混元体", WHOLENESS),
        ):
            if tradition == group and rank >= minimum:
                add(key, name, pool)
    if cls == "sorcerer":
        from .sorcerer import (
            INNATE_ACTION,
            BASTION,
            TRANCE,
            CAVALCADE,
            FLESH,
            IMPLOSION,
            WINGS,
            POINTS,
            subclass_key,
        )

        add(INNATE_ACTION, "先天术法", INNATE_ACTION)
        school = subclass_key(s.get("subclass"))
        for group, minimum, key, name, pool in (
            ("clockwork", 6, BASTION, "律令之壁", POINTS),
            ("clockwork", 14, TRANCE, "序列意识", TRANCE),
            ("clockwork", 18, CAVALCADE, "时械矩阵", CAVALCADE),
            ("aberrant", 14, FLESH, "血肉启示", POINTS),
            ("aberrant", 18, IMPLOSION, "扭曲爆裂", IMPLOSION),
            ("draconic", 14, WINGS, "龙翼", WINGS),
        ):
            if school == group and rank >= minimum:
                add(key, name, pool)
    if cls == "paladin":
        from .paladin import (
            ABJURE,
            ANGEL,
            ATHLETE,
            CHANNEL,
            ELDER,
            LAY_HANDS,
            LEGEND,
            NIMBUS,
            SACRED,
            SENSE,
            VOW,
            WRATH,
            oath_key,
        )

        add(LAY_HANDS, "圣疗", LAY_HANDS)
        if rank >= 3:
            add(SENSE, "神圣感知", CHANNEL)
        if rank >= 9:
            add(ABJURE, "弃绝众敌", CHANNEL)
        key = oath_key(s.get("subclass"))
        if rank >= 3 and key:
            detail = {
                "ancients": (WRATH, "自然之怒"),
                "devotion": (SACRED, "神圣武器"),
                "glory": (ATHLETE, "绝伦健将"),
                "vengeance": (VOW, "仇敌誓言"),
            }
            action, name = detail[key]
            add(action, name, CHANNEL)
        if rank >= 20 and key:
            detail = {
                "ancients": (ELDER, "上古斗士"),
                "devotion": (NIMBUS, "至圣光轮"),
                "glory": (LEGEND, "现世传说"),
                "vengeance": (ANGEL, "复仇天使"),
            }
            action, name = detail[key]
            add(action, name, action)
    if cls == "cleric":
        from .cleric import (
            CHANNEL,
            CORONA,
            DAWN,
            DUPLICITY,
            PRESERVE,
            PRIEST,
            SPARK,
            TRICKSTER,
            TURN,
            domain_key,
        )

        if rank >= 2:
            add(SPARK, "神圣火花", CHANNEL)
            add(TURN, "驱散亡灵", CHANNEL)
        key = domain_key(s.get("subclass"))
        if rank >= 3 and key == "life":
            add(PRESERVE, "维持生命", CHANNEL)
        if rank >= 3 and key == "light":
            add(DAWN, "黎明曙光", CHANNEL)
            if rank >= 17:
                add(CORONA, "光冕", CORONA)
        if rank >= 3 and key == "war":
            add(PRIEST, "战争祭司", PRIEST)
        if rank >= 3 and key == "trickery":
            add(TRICKSTER, "诡术祝福")
            add(DUPLICITY, "召现分身", CHANNEL)
    if cls == "fighter":
        from app.class_abilities import remaining
        from .fighter_maneuvers import MANEUVERS
        from .fighter import BOND, CHARGE, SURGE
        from .healing_features import SECOND_WIND
        from .fighter_maneuvers import KNOW, RESET, rule
        from .fighter_psi import BONUS_ATTACK, BULWARK, LEAP, MOVE
        from .spells.level_05.telekinesis import CONTROL, TELEKINESIS

        add(SECOND_WIND, "回气")
        rows[-1]["available"] = remaining(character, "second_wind") > 0
        if rank >= 2:
            add(SURGE, "动作如潮")
            rows[-1]["available"] = remaining(character, "action_surge") > 0
        branch = s.get("subclass")
        if branch == "battle-master" and rank >= 3:
            training = s.get("battle_master", {})
            for key in dict.fromkeys(
                [
                    *training.get("maneuvers", []),
                    *training.get("expansion_maneuvers", []),
                ]
            ):
                if key in MANEUVERS and MANEUVERS[key][2] == "active":
                    add(rule(key), MANEUVERS[key][0])
            if rank >= 7:
                add(KNOW, "料敌机先")
                add(RESET, "重置料敌机先")
        if branch == "eldritch-knight" and rank >= 3:
            add(BOND, "召唤联结武器")
            if rank >= 15:
                add(CHARGE, "奥能冲锋")
        if branch == "psi-warrior" and rank >= 3:
            add(MOVE, "念力控物")
            if rank >= 7:
                add(LEAP, "灵力跃动")
            if rank >= 15:
                add(BULWARK, "力场壁垒")
            if rank >= 18:
                add(TELEKINESIS, "心灵遥控")
                add(CONTROL, "继续操控心灵遥控")
                add(BONUS_ATTACK, "念力宗师·附赠攻击")
    if cls == "warlock":
        from .warlock import (
            BLADE,
            CHAIN_ATTACK,
            CHAIN_COMMAND,
            FUNNEL,
            GAZE,
            INVOCATIONS,
            PROTECTOR_PAGE,
            PROTECTORS,
            CHAIN,
            INVESTMENT,
        )
        from .warlock_patrons import TETHER

        if "warlock.celestial.healing_light" in pools:
            key = "warlock.celestial.healing_light"
            add(key, "治愈之光", key)
        if TETHER in pools:
            add(TETHER, "锐眼斗士", TETHER)
        selected = s.get("warlock_invocations", {})
        for invocation, action, suffix in (
            (BLADE, BLADE, " · 召唤或绑定"),
            (CHAIN, CHAIN_ATTACK, " · 魔宠攻击"),
            (INVESTMENT, CHAIN_COMMAND, " · 迅捷打击"),
            (FUNNEL, FUNNEL, ""),
            (GAZE, GAZE, ""),
            (PROTECTORS, PROTECTOR_PAGE, " · 书页"),
        ):
            entry = INVOCATIONS[invocation]
            if (
                invocation in selected
                and rank >= entry.minimum
                and (not entry.requires or entry.requires in selected)
            ):
                add(action, entry.name + suffix)
                if invocation == FUNNEL:
                    rows[-1]["available"] = bool(s.get("hit_dice"))
    return rows


def live_unit(room, character_id):
    if not active(room):
        return None
    return (room["combat_v2"].get("state") or {}).get("creatures", {}).get(character_id)


def place_scene_entities(room, state, placements):
    """Load the DM's placements as ordinary timed battle objects."""
    from app import battlefield as grid
    from app.scene_illusions import layout
    from .geometry import cell_at, open_cell
    from .state import BattleObject, Position

    def read_cell(data):
        point = Position.model_validate(data)
        if cell_at(state, point) is None:
            raise ValueError("场景实体超出战场")
        return point.model_dump()

    entities = layout(room, placements, read_cell=read_cell, neighbors=grid.neighbors)
    draft = state.model_copy(deep=True)
    for entity in entities:
        cells = [Position.model_validate(point) for point in entity["cells"]]
        if entity["id"] in draft.objects:
            raise ValueError("场景实体ID已被占用")
        kind = entity["kind"]
        draft.objects[entity["id"]] = BattleObject(
            id=entity["id"],
            name=entity["name"],
            location=cells[0],
            cells=cells,
            kind="door" if kind == "passage" else "object",
            condition="open" if kind == "passage" else "intact",
            blocks_movement=kind == "barrier",
            blocks_sight=kind == "barrier",
            supports_ground=kind in {"bridge", "passage"},
            expires_round=state.round + entity["rounds"],
        )
    if any(
        unit.hp and not open_cell(draft, unit.location, unit, unit.altitude)
        for unit in draft.creatures.values()
    ):
        raise ValueError("开战站位被场景实体阻挡")
    return draft
