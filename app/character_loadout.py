"""Learned versus prepared spells and the party's rest preparation window."""

from functools import lru_cache

from . import dnd2024 as dnd, dnd_catalog as cat
from .combat_v2.druid_traits import CIRCLE_SPELLS
from .combat_v2.scope import BATTLE_SPELLS, battle_spell
from .store import emit

FULL = (4, 5, 6, 7, 9, 10, 11, 12, 14, 15, 16, 16, 17, 17, 18, 18, 19, 20, 21, 22)
HALF = (2, 3, 4, 5, 6, 6, 7, 7, 9, 9, 10, 10, 11, 11, 12, 12, 14, 14, 15, 15)
LIMITS = {
    "bard": FULL,
    "cleric": FULL,
    "druid": FULL,
    "paladin": HALF,
    "ranger": HALF,
    "wizard": dnd.WIZARD_PREPARED,
    "sorcerer": (2, 4, 6, 7, *FULL[4:]),
    "warlock": (2, 3, 4, 5, 6, 7, 8, 9, 10, 10, 11, 11, 12, 12, 13, 13, 14, 14, 15, 15),
    "arcane-trickster": (
        0,
        0,
        3,
        4,
        4,
        4,
        5,
        6,
        6,
        7,
        8,
        8,
        9,
        10,
        10,
        11,
        11,
        11,
        12,
        13,
    ),
}
EMPTY = (0,) * 20
CLASS_LIST_PREPARATION = {"cleric", "druid", "paladin", "ranger"}


def spell_classes(sheet):
    if sheet.get("subclass") == "arcane-trickster":
        return {"wizard"}
    if sheet["class_id"] == "bard" and sheet["level"] >= 10:
        return {"bard", "cleric", "druid", "wizard"}
    return {sheet["class_id"]}


def on_spell_list(spell, classes):
    from .combat_v2.ranger import RANGER_CLASS_SPELLS

    return bool(classes.intersection(spell["classes"])) or (
        "ranger" in classes and spell["id"] in RANGER_CLASS_SPELLS
    )


@lru_cache
def spells():
    return {row["id"]: row for row in cat.spells()}


def circle_name(sheet):
    return (sheet.get("subclass") or "").removeprefix("circle-of-the-")


def warlock_fixed_spells(sheet):
    from .combat_v2.scope import BATTLE_SPELL_ALIASES
    from .combat_v2.warlock import AT_WILL, CHAIN, CHAIN_FREE, DEPTHS, INVOCATIONS, TOME
    from .combat_v2.warlock_patrons import PATRON_SPELLS, patron_name

    level = sheet["level"]
    selected = sheet.get("warlock_invocations") or {}
    patron = patron_name(sheet.get("subclass"))
    fixed = {"contact-other-plane"} if level >= 9 else set()
    fixed.update(
        BATTLE_SPELL_ALIASES.get(key, key)
        for minimum, group in PATRON_SPELLS.get(patron, {}).items()
        if level >= minimum
        for key in group.split()
    )
    for spell, source in AT_WILL.items():
        key = CHAIN if source == CHAIN_FREE else source
        if key in selected and level >= INVOCATIONS[key].minimum:
            fixed.add(spell.removeprefix("spell."))
    if DEPTHS in selected and level >= 5:
        fixed.add("water-breathing")
    if TOME in selected:
        fixed.update(
            key
            for key in selected[TOME]
            if key in spells()
            and (
                not spells()[key]["level"]
                or spells()[key]["level"] == 1
                and ritual_spell(spells()[key])
            )
        )
    for spell in sheet.get("warlock_arcanum", []):
        entry = spells().get(spell)
        if (
            entry
            and "warlock" in entry["classes"]
            and 6 <= entry["level"] <= 9
            and level >= 2 * entry["level"] - 1
        ):
            fixed.add(spell)
    return fixed


def fixed_spells(sheet):
    cls, level = sheet["class_id"], sheet["level"]
    if cls == "fighter" and sheet.get("subclass") == "psi-warrior" and level >= 18:
        return {"telekinesis"}
    if cls == "rogue" and sheet.get("subclass") == "arcane-trickster" and level >= 3:
        return {"mage-hand"}
    if cls == "warlock":
        return warlock_fixed_spells(sheet)
    if cls == "bard":
        from .combat_v2.bard import subclass_key

        college = subclass_key(sheet.get("subclass"))
        fixed = {"power-word-heal", "power-word-kill"} if level >= 20 else set()
        if college == "glamour" and level >= 3:
            fixed.update({"charm-person", "mirror-image"})
            if level >= 6:
                fixed.add("command")
        if college == "lore" and level >= 6:
            fixed.update(sheet.get("bard_discoveries", []))
        return fixed & spells().keys()
    if cls == "monk" and level >= 3:
        from .combat_v2.monk import subclass_key

        granted = {"elements": "elementalism", "shadow": "minor-illusion"}
        spell = granted.get(subclass_key(sheet.get("subclass")))
        return {spell} if spell in spells() else set()
    if cls == "sorcerer":
        from .combat_v2.sorcerer import known_at, subclass_key

        return known_at(subclass_key(sheet.get("subclass")), level) & spells().keys()
    if cls == "cleric":
        from .combat_v2.cleric import DOMAINS, domain_key

        return {
            spell
            for minimum, group in DOMAINS.get(
                domain_key(sheet.get("subclass")), {}
            ).items()
            if level >= minimum
            for spell in group.split()
            if spell in spells()
        }
    if cls == "ranger":
        from .combat_v2.ranger import DRUID_CANTRIPS, SPELLS

        return {
            "hunter-s-mark",
            *(
                key
                for rank, key in SPELLS.get(sheet.get("subclass"), {}).items()
                if level >= rank
            ),
            *(
                key
                for key in sheet.get("ranger_druidic_cantrips", [])[:2]
                if level >= 2 and key in spells() and key in DRUID_CANTRIPS
            ),
        }
    if cls == "paladin":
        from .combat_v2.paladin import OATH_SPELLS, oath_key

        known = {"divine-smite"} if level >= 2 else set()
        if level >= 5:
            known.add("find-steed")
        if level >= 2:
            from .combat_v2.cleric import CLERIC_CANTRIPS

            known.update(
                spell
                for spell in sheet.get("paladin_blessed_cantrips", [])
                if spell in CLERIC_CANTRIPS
            )
        known.update(
            spell
            for rank, group in OATH_SPELLS.get(
                oath_key(sheet.get("subclass")), {}
            ).items()
            if level >= rank
            for spell in group.split()
            if spell in spells()
        )
        return known
    if cls == "wizard":
        subclass = sheet.get("subclass")
        fixed = set()
        if subclass == "abjurer" and level >= 10:
            fixed.update(("counterspell", "dispel-magic"))
        if subclass == "illusionist" and level >= 3:
            fixed.add("minor-illusion")
            if level >= 6:
                fixed.update(("summon-beast", "summon-fey"))
        if level >= 18:
            fixed.update(sheet.get("wizard_mastered_spells", []))
        if level >= 20:
            fixed.update(sheet.get("wizard_signature_spells", []))
        return fixed
    if cls != "druid":
        return set()
    key = circle_name(sheet) if level >= 3 else None
    if key == "land":
        key = sheet.get("druid_land", "arid")
    if key == "stars" and not sheet.get("star_map_held", True):
        key = None
    return {"speak-with-animals"} | {
        spell
        for minimum, group in CIRCLE_SPELLS.get(key, {}).items()
        if level >= minimum
        for spell in group.split()
        if spell in spells()
    }


def learned(sheet):
    prepared = sheet.get("prepared", [])
    if sheet.get("detailed_rules") and sheet["class_id"] in CLASS_LIST_PREPARATION:
        prepared = [key for key in prepared if spells().get(key, {}).get("level") == 0]
    fighter = sheet.get("eldritch_spellcasting", {})
    return (
        set(sheet.get("known_spells", []))
        | set(prepared)
        | set(fighter.get("cantrips", []))
        | set(fighter.get("prepared", []))
    )


def ready_spells(sheet):
    return set(sheet.get("prepared", [])) | {
        key for key in learned(sheet) if spells().get(key, {}).get("level") == 0
    }


def always_ready_spells(sheet):
    from .feat_choices import spell_grants

    return fixed_spells(sheet) | {key for _, key, _ in spell_grants(sheet)}


def ritual_spell(spell):
    return (
        "ritual" in spell["casting_time"].casefold() or "仪式" in spell["casting_time"]
    )


def spell_name(spell):
    return spell.get("name_zh") or spell["name"]


def max_rank(sheet):
    return max(map(int, sheet.get("slots", {})), default=0)


def preparation_limit(sheet):
    return LIMITS.get(sheet.get("subclass"), LIMITS.get(sheet["class_id"], EMPTY))[
        sheet["level"] - 1
    ]


def can_prepare_after_rest(sheet, kind):
    if not preparation_limit(sheet) or sheet.get("subclass") == "eldritch-knight":
        return False
    return not sheet.get("detailed_rules") or (
        kind == "long" and sheet["class_id"] in CLASS_LIST_PREPARATION | {"wizard"}
        and sheet.get("subclass") != "arcane-trickster"
    )


def preparation_pool(sheet):
    known = learned(sheet)
    if sheet.get("detailed_rules") and sheet["class_id"] in CLASS_LIST_PREPARATION:
        classes = spell_classes(sheet)
        known |= {key for key, spell in spells().items() if on_spell_list(spell, classes)}
    from .feat_choices import spell_grants

    fixed = fixed_spells(sheet) | {key for _, key, _ in spell_grants(sheet)}
    return {
        key for key in known - fixed
        if key in spells() and 1 <= spells()[key]["level"] <= max_rank(sheet)
    }


def preparation_change_limit(sheet):
    if sheet.get("detailed_rules") and sheet["class_id"] in {"paladin", "ranger"}:
        return 1
    return None


def close_preparation(room, actor=None):
    for c in ([actor] if actor else room["characters"]):
        if c.get("dnd"):
            c["dnd"].pop("rest_preparation", None)
            c["dnd"].pop("rest_preparation_kind", None)
            c["dnd"].pop("rest_preparation_confirmed", None)
            c["dnd"].pop("arcane_recovery_window", None)


def prepare(room, c, rest_id, choices):
    sheet = c["dnd"]
    if (
        not rest_id
        or sheet.get("rest_preparation") != rest_id
        or sheet.get("rest_preparation_confirmed")
        or not can_prepare_after_rest(sheet, sheet.get("rest_preparation_kind"))
    ):
        raise ValueError("当前没有可用的休息准备时段")
    if len(choices) != len(set(choices)) or len(choices) > preparation_limit(sheet):
        raise ValueError("准备法术数量超出额度，或选择了重复法术")
    allowed = preparation_pool(sheet)
    if not set(choices) <= allowed:
        raise ValueError("只能从角色可准备的法术中选择")
    if (limit := preparation_change_limit(sheet)) is not None:
        previous = set(sheet["prepared"]) & allowed
        if max(len(previous - set(choices)), len(set(choices) - previous)) > limit:
            raise ValueError("本次长休至多替换一道准备法术")
    known = learned(sheet)
    sheet["known_spells"] = sorted(known)
    legacy_cantrips = [] if sheet.get("detailed_rules") else sorted(
        key for key in known if spells().get(key, {}).get("level") == 0
    )
    sheet["prepared"] = [*legacy_cantrips, *choices]
    sheet["rest_preparation_confirmed"] = True
    emit(
        room,
        "rules",
        f"{c['name']} 确认了准备法术（{len(choices)} 项）",
        c["name"],
        character_id=c["id"],
    )


def learn(c, choices, *, dm_verified=False):
    sheet = c["dnd"]
    if len(choices) != len(set(choices)):
        raise ValueError("法术登记有重复项")
    if sheet.get("subclass") == "eldritch-knight":
        raise ValueError("此子职的法术从职业成长登记")
    classes = spell_classes(sheet)
    if any(
        key not in spells()
        or not (
            on_spell_list(spells()[key], classes)
            or dm_verified and not spells()[key].get("classes_verified")
        )
        or spells()[key]["level"] > max_rank(sheet)
        for key in choices
    ):
        raise ValueError("只能登记角色职业列表内且已解锁环阶的法术")
    sheet["known_spells"] = sorted(learned(sheet) | set(choices))


def cast_options(sheet):
    fixed = always_ready_spells(sheet)
    prepared = ready_spells(sheet)
    result = {}
    for key in sorted(learned(sheet) | prepared | fixed):
        if key not in spells():
            continue
        spell = spells()[key]
        rank = spell["level"]
        ready = (
            key in fixed
            or key in prepared
            or rank == 0
            or (
                sheet["class_id"] == "fighter"
                and sheet.get("subclass") == "eldritch-knight"
                and key in sheet.get("eldritch_spellcasting", {}).get("prepared", [])
            )
        )
        ritual = ritual_spell(spell) and (ready or sheet["class_id"] == "wizard")
        if not ready and not ritual:
            continue
        pact = sheet["class_id"] == "warlock"
        options = [
            int(level)
            for level, pool in sorted(sheet["slots"].items())
            if ready and rank and rank <= int(level) and pool["remaining"] > 0
        ]
        result[key] = dict(
            id=key,
            name=spell_name(spell),
            rank=rank,
            ready=ready,
            ritual=ritual,
            scope=("battle" if battle_spell(key) else "story"),
            slots=options,
            always=key in fixed,
            pact=pact,
        )
    return sorted(result.values(), key=lambda value: (value["rank"], value["name"]))


def public_preparation(sheet):
    if (
        not sheet.get("rest_preparation")
        or sheet.get("rest_preparation_confirmed")
        or not can_prepare_after_rest(sheet, sheet.get("rest_preparation_kind"))
    ):
        return None
    eligible = {
        key: dict(id=key, name=spell_name(spells()[key]), rank=spells()[key]["level"])
        for key in preparation_pool(sheet)
    }
    return dict(
        rest_id=sheet["rest_preparation"],
        limit=preparation_limit(sheet),
        change_limit=preparation_change_limit(sheet),
        choices=sorted(
            eligible.values(), key=lambda value: (value["rank"], value["name"])
        ),
        prepared=[key for key in sheet["prepared"] if key in eligible],
    )


def spell_record(sheet):
    from .feat_choices import spell_grants

    fixed = fixed_spells(sheet) | {key for _, key, _ in spell_grants(sheet)}
    known = learned(sheet) - fixed
    prepared = set(sheet.get("prepared", [])) - fixed
    data = spells()
    return dict(
        cantrips=sorted(key for key in known if data.get(key, {}).get("level") == 0),
        learned=sorted(key for key in known if data.get(key, {}).get("level", 0) > 0),
        prepared=sorted(key for key in prepared if data.get(key, {}).get("level", 0) > 0),
        always=sorted(fixed & data.keys()),
        class_list=bool(sheet.get("detailed_rules") and sheet["class_id"] in CLASS_LIST_PREPARATION),
    )


def validate(sheet):
    validate_warlock_choices(sheet)
    validate_sorcerer_choices(sheet)
    if {"bard_discoveries", "bard_lore_skills"}.intersection(sheet):
        from .combat_v2.bard import subclass_key

        if sheet["class_id"] != "bard" or subclass_key(sheet.get("subclass")) != "lore":
            raise ValueError("只有逸闻学院可登记魔法探秘和附赠熟练")
        discoveries = sheet.get("bard_discoveries", [])
        if (
            not isinstance(discoveries, list)
            or len(discoveries) > 2
            or any(
                not isinstance(key, str)
                or key not in spells()
                or not {"cleric", "druid", "wizard"}.intersection(
                    spells()[key]["classes"]
                )
                or spells()[key]["level"] > max_rank(sheet)
                for key in discoveries
            )
            or len(set(discoveries)) != len(discoveries)
            or discoveries
            and sheet["level"] < 6
        ):
            raise ValueError("魔法探秘法术无效")
        skills = sheet.get("bard_lore_skills", [])
        if (
            not isinstance(skills, list)
            or len(skills) > 3
            or any(
                not isinstance(skill, str) or skill not in cat.SKILLS
                for skill in skills
            )
            or len(set(skills)) != len(skills)
            or skills
            and sheet["level"] < 3
        ):
            raise ValueError("逸闻学院附赠熟练无效")
    if "barbarian_aspect" in sheet:
        from .combat_v2.barbarian import subclass_key

        if (
            sheet["class_id"] != "barbarian"
            or sheet["level"] < 6
            or subclass_key(sheet.get("subclass")) != "wild-heart"
            or sheet["barbarian_aspect"] not in ("owl", "panther", "salmon")
        ):
            raise ValueError("兽之形貌选项无效")
    if "barbarian_primal_skill" in sheet:
        from .dnd_catalog import CLASS_SKILLS

        if (
            sheet["class_id"] != "barbarian"
            or sheet["level"] < 3
            or sheet["barbarian_primal_skill"] not in CLASS_SKILLS["barbarian"]
        ):
            raise ValueError("原初学识技能无效")
    if "paladin_blessed_cantrips" in sheet:
        from .combat_v2.cleric import CLERIC_CANTRIPS

        keys = sheet["paladin_blessed_cantrips"]
        if (
            sheet["class_id"] != "paladin"
            or sheet["level"] < 2
            or not isinstance(keys, list)
            or len(keys) != 2
            or not all(isinstance(key, str) and key in CLERIC_CANTRIPS for key in keys)
            or len(set(keys)) != len(keys)
        ):
            raise ValueError("祝福武者需要两道不同的牧师戏法")
    if "cleric_blessing" in sheet:
        from .combat_v2.cleric import STRIKE, POTENT

        if (
            sheet["class_id"] != "cleric"
            or sheet["level"] < 7
            or sheet["cleric_blessing"]
            not in {None, STRIKE, POTENT, "divine-strike", "potent-spellcasting"}
        ):
            raise ValueError("受祝击选项无效")
    if "cleric_wish_lockout" in sheet and (
        sheet["class_id"] != "cleric"
        or sheet["level"] < 20
        or type(sheet["cleric_wish_lockout"]) is not int
        or not 0 <= sheet["cleric_wish_lockout"] <= 8
    ):
        raise ValueError("进阶神圣干预恢复计数无效")
    known = sheet.get("known_spells", [])
    if (
        not isinstance(known, list)
        or any(not isinstance(key, str) or key not in spells() for key in known)
        or len(set(known)) != len(known)
    ):
        raise ValueError("已学法术记录无效")


def validate_warlock_choices(sheet):
    """Validate the stored choices consumed by the combat adapter."""
    from .combat_v2.warlock import AGONIZING, INVOCATIONS, REPEL, SPEAR, TOME

    fields = (
        "warlock_invocations",
        "warlock_arcanum",
        "warlock_fiend_resistance",
        "warlock_protected_names",
        "warlock_resilience_allies",
    )
    if not any(key in sheet for key in fields):
        return
    if sheet["class_id"] != "warlock":
        raise ValueError("只有魔契师可以登记魔能祈唤与玄奥秘法")
    level = sheet["level"]
    choices = sheet.get("warlock_invocations", {})
    if not isinstance(choices, dict):
        raise ValueError("魔能祈唤记录无效")
    for key, selected in choices.items():
        entry = INVOCATIONS.get(key)
        if (
            not entry
            or level < entry.minimum
            or entry.requires
            and entry.requires not in choices
            or not isinstance(selected, list)
            or any(
                not isinstance(spell, str) or spell not in spells()
                for spell in selected
            )
            or len(set(selected)) != len(selected)
        ):
            raise ValueError("魔能祈唤选项或先决条件无效")
        if key in {AGONIZING, REPEL, SPEAR}:
            if not selected or any(spells()[spell]["level"] for spell in selected):
                raise ValueError("需为祈唤指定不同的已学戏法")
            if key == REPEL and any(
                spell
                not in {
                    "eldritch-blast",
                    "chill-touch",
                    "poison-spray",
                    "true-strike",
                    "fire-bolt",
                    "produce-flame",
                    "ray-of-frost",
                    "shocking-grasp",
                    "thorn-whip",
                    "starry-wisp",
                }
                for spell in selected
            ):
                raise ValueError("斥力魔爆要求带攻击检定的戏法")
        if key == TOME:
            cantrips = [spell for spell in selected if spells()[spell]["level"] == 0]
            rituals = [
                spell
                for spell in selected
                if spells()[spell]["level"] == 1 and ritual_spell(spells()[spell])
            ]
            if selected and (
                len(cantrips) != 3 or len(rituals) != 2 or len(selected) != 5
            ):
                raise ValueError("影之书需指定三道戏法及两道一环仪式")
    arcanum = sheet.get("warlock_arcanum", [])
    if not isinstance(arcanum, list) or len(arcanum) > 4:
        raise ValueError("玄奥秘法记录无效")
    ranks = set()
    for key in arcanum:
        row = spells().get(key) if isinstance(key, str) else None
        if (
            not row
            or "warlock" not in row["classes"]
            or row["level"] in ranks
            or not 6 <= row["level"] <= 9
            or level < 2 * row["level"] - 1
        ):
            raise ValueError("玄奥秘法必须是已解锁的魔契师法术，每环一道")
        ranks.add(row["level"])
    for key, limit in (
        ("warlock_protected_names", max(1, (sheet["abilities"]["cha"] - 10) // 2)),
        ("warlock_resilience_allies", 5),
    ):
        ids = sheet.get(key, [])
        if (
            not isinstance(ids, list)
            or len(ids) > limit
            or any(
                not isinstance(item, str) or not 1 <= len(item) <= 100 for item in ids
            )
            or len(set(ids)) != len(ids)
        ):
            raise ValueError("魔契师的队伍目标记录无效")


def validate_sorcerer_choices(sheet):
    from .combat_v2.metamagic import VARIANTS
    from .combat_v2.spells.level_05.dragon import DRAGON_TYPES

    fields = {"sorcerer_metamagic", "sorcerer_affinity", "sorcerer_created_slots"}
    if not fields.intersection(sheet):
        return
    rank = sheet["level"]
    if sheet["class_id"] != "sorcerer":
        raise ValueError("只有术士可登记术士成长选项")
    options = sheet.get("sorcerer_metamagic", [])
    limit = 6 if rank >= 17 else 4 if rank >= 10 else 2 if rank >= 2 else 0
    if (
        not isinstance(options, list)
        or len(options) > limit
        or not all(isinstance(key, str) and key in VARIANTS for key in options)
        or len(set(options)) != len(options)
    ):
        raise ValueError("超魔法选择无效")
    element = sheet.get("sorcerer_affinity")
    if element is not None and (
        not isinstance(element, str) or element not in DRAGON_TYPES
    ):
        raise ValueError("龙族元素亲和无效")
    slots = sheet.get("sorcerer_created_slots", {})
    if not isinstance(slots, dict) or any(
        key not in {"1", "2", "3", "4", "5"}
        or type(count) is not int
        or not 0 <= count <= 100
        for key, count in slots.items()
    ):
        raise ValueError("术法点生成的法术位无效")
