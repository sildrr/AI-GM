"""Level-up choices backed by the character sheet and the current combat adapter."""

from . import character_loadout as loadout, dnd_catalog as catalog

CANTRIPS = {
    "bard": (2, 3, 4), "cleric": (3, 4, 5), "druid": (2, 3, 4),
    "sorcerer": (4, 5, 6), "warlock": (2, 3, 4), "wizard": (3, 4, 5),
    "arcane-trickster": (2, 3, 4),
}
INVOCATION_LIMITS = (1, 3, 3, 3, 5, 5, 6, 6, 7, 7, 7, 8, 8, 8, 9, 9, 9, 10, 10, 10)
METAMAGIC_NAMES = dict(zip(
    ("careful", "distant", "empowered", "extended", "heightened", "quickened",
     "seeking", "subtle", "transmuted", "twinned"),
    ("谨慎法术", "远程法术", "强效法术", "延效法术", "升阶法术", "瞬发法术",
     "追踪法术", "隐秘法术", "转化法术", "孪生法术"),
))


def spell_options(classes, ranks, excluded=(), *, where=None):
    return {
        key: f"{row['level']}环 · {loadout.spell_name(row)}"
        for key, row in loadout.spells().items()
        if key not in excluded and row["level"] in ranks
        and (not classes or loadout.on_spell_list(row, classes))
        and (where is None or where(row))
    }


def requirements(character):
    from .feat_choices import ELEMENTS, skill_labels
    from .combat_v2.cleric import POTENT, STRIKE
    from .combat_v2.spells.level_05.dragon import DRAGON_TYPES
    from .combat_v2.warlock_patrons import patron_name

    sheet = character["dnd"]
    cls, level = sheet["class_id"], sheet["level"]
    subclass = sheet.get("subclass")
    stored = sheet.get("class_training", {})
    known = loadout.learned(sheet)
    skills = set(sheet["skills"])
    pending = sheet.get("level_confirmation")
    out = []

    def add(key, label, options, *, count=1, minimum=1, current=(), groups=None):
        if level < minimum or key in stored or (len(current) >= count and groups is None):
            return
        if groups is None:
            remaining = count - len(current)
            eligible = {item: name for item, name in options.items() if item not in current}
            if len(eligible) < remaining:
                return
            groups = [dict(count=remaining, options=eligible)]
        if any(len(group["options"]) < group["count"] for group in groups):
            return
        out.append(dict(id=key, kind="class_training", label=label, level=minimum, groups=groups))

    if cls == "barbarian":
        add("barbarian_primal_skill", "原初学识", skill_labels(
            key for key in catalog.CLASS_SKILLS[cls] if key not in skills
        ), minimum=3, current=[sheet["barbarian_primal_skill"]] if sheet.get("barbarian_primal_skill") else [])
        if subclass == "path-of-the-wild-heart" and not sheet.get("barbarian_aspect"):
            add("barbarian_aspect", "兽之形貌", dict(owl="枭", panther="豹", salmon="鲑"), minimum=6)
    if cls == "cleric":
        if not sheet.get("cleric_order"):
            add("cleric_order", "圣职", dict(protector="保护者", thaumaturge="奇术使"))
        if not sheet.get("cleric_blessing"):
            add("cleric_blessing", "受祝击", {STRIKE: "神圣打击", POTENT: "强力施法"}, minimum=7)
    if cls == "druid":
        if not sheet.get("druid_order"):
            add("druid_order", "原初职能", dict(warden="卫士", magician="术师"))
        if not sheet.get("druid_fury"):
            add("druid_fury", "元素之怒", dict(primal="原力蛮击", potent="强力施法"), minimum=7)
        if subclass == "circle-of-the-land" and not sheet.get("druid_land"):
            add("druid_land", "大地结社 · 地貌", {
                "arid": "干旱", "polar": "极地", "temperate": "温带", "tropical": "热带",
            }, minimum=3)
    if cls == "ranger":
        if subclass == "hunter":
            if not sheet.get("ranger_prey"):
                add("ranger_prey", "猎物", {"colossus-slayer": "巨像杀手", "horde-breaker": "破群者"}, minimum=3)
            if not sheet.get("ranger_defense"):
                add("ranger_defense", "防御战术", {
                    "escape-the-horde": "脱离兽群", "multiattack-defense": "多重攻击防御",
                }, minimum=7)
        if subclass == "fey-wanderer" and not sheet.get("ranger_fey_skill"):
            add("ranger_fey_skill", "妖冶娴都 · 技能熟练", skill_labels(
                key for key in ("deception", "performance", "persuasion") if key not in skills
            ), minimum=3)
        if (subclass == "gloom-stalker" and "wis" in sheet["saves"]
                and not sheet.get("ranger_gained_wis_save") and not sheet.get("ranger_iron_mind")):
            add("ranger_iron_mind", "钢铁意志 · 豁免熟练", {
                key: catalog.ABILITIES[key] for key in ("int", "cha") if key not in sheet["saves"]
            }, minimum=7)
    if cls == "bard" and subclass == "college-of-lore":
        add("bard_lore_skills", "逸闻学院 · 附赠熟练",
            skill_labels(key for key in catalog.SKILLS if key not in skills), count=3,
            minimum=3, current=sheet.get("bard_lore_skills", []))
        add("bard_discoveries", "魔法探秘", spell_options(
            {"cleric", "druid", "wizard"}, range(loadout.max_rank(sheet) + 1),
            loadout.fixed_spells(sheet) - set(sheet.get("bard_discoveries", [])),
        ), count=2, minimum=6, current=sheet.get("bard_discoveries", []))
    if cls == "sorcerer":
        limit = 6 if level >= 17 else 4 if level >= 10 else 2
        add(f"sorcerer_metamagic:{limit}", "超魔法", METAMAGIC_NAMES, count=limit,
            minimum=2, current=sheet.get("sorcerer_metamagic", []))
        if subclass == "draconic-sorcery" and not sheet.get("sorcerer_affinity"):
            add("sorcerer_affinity", "元素亲和", {key: ELEMENTS[key] for key in sorted(DRAGON_TYPES)}, minimum=6)
    if cls == "warlock":
        invocation_requirements(sheet, add)
        if patron_name(subclass) == "fiend" and not sheet.get("warlock_fiend_resistance"):
            add("warlock_fiend_resistance", "邪魔坚韧", ELEMENTS | {
                "bludgeoning": "钝击", "piercing": "穿刺", "slashing": "挥砍",
            }, minimum=10)
        for rank in range(6, 10):
            if not any(loadout.spells().get(key, {}).get("level") == rank
                       for key in sheet.get("warlock_arcanum", [])):
                add(f"warlock_arcanum:{rank}", f"{rank}环玄奥秘法",
                    spell_options({"warlock"}, {rank}), minimum=2 * rank - 1)

    if sheet.get("configured") and (pending or sheet.get("creation_training")):
        spell_requirements(sheet, add, known)
    if cls == "wizard":
        if not sheet.get("wizard_mastered_spells"):
            add("wizard_mastered_spells", "法术精通", {}, minimum=18, groups=[
                dict(count=1, options=spell_options({"wizard"}, {rank}, where=lambda row:
                     row["id"] in known and row["casting_time"].lower() in {"action", "1 action", "动作"}))
                for rank in (1, 2)
            ])
        add("wizard_signature_spells", "招牌法术", spell_options(
            {"wizard"}, {3}, where=lambda row: row["id"] in known,
        ), count=2, minimum=20, current=sheet.get("wizard_signature_spells", []))
    for minimum, count in {"bard": ((2, 2), (9, 2)), "rogue": ((1, 2), (6, 2)),
                           "ranger": ((2, 1), (9, 2))}.get(cls, ()):
        add(f"expertise:{minimum}", "职业专精", skill_labels(
            key for key in catalog.SKILLS if key in skills and key not in sheet["expertise"]
        ), count=count, minimum=minimum)
    return out


def spell_requirements(sheet, add, known):
    from .dnd2024 import slots

    level = sheet["level"]
    cls = sheet["class_id"]
    track = "arcane-trickster" if cls == "rogue" and sheet.get("subclass") == "arcane-trickster" else cls
    if track not in loadout.LIMITS:
        return
    pending = sheet.get("level_confirmation", {})
    initial = sheet.get("creation_training")
    if track == "arcane-trickster":
        cantrips = 3 if level >= 10 else 2 if level >= 3 else 0
    elif track in CANTRIPS:
        cantrips = CANTRIPS[track][2 if level >= 10 else 1 if level >= 4 else 0]
        cantrips += int(sheet.get("cleric_order") == "thaumaturge" or sheet.get("druid_order") == "magician")
    else:
        cantrips = 0
    classes = loadout.spell_classes(sheet)
    from .feat_choices import spell_grants

    fixed = loadout.fixed_spells(sheet) | {key for _, key, _ in spell_grants(sheet)}
    existing_cantrips = [key for key in known - fixed if loadout.spells().get(key, {}).get("level") == 0]
    if (cls != "druid" or sheet.get("druid_order")) and (cls != "cleric" or sheet.get("cleric_order")):
        add(f"class_cantrips:{level}", "习得职业戏法", spell_options(classes, {0}, known | fixed),
            count=cantrips, current=existing_cantrips, minimum=level)
    if not (highest := loadout.max_rank(sheet)):
        return
    pool = spell_options(classes, range(1, highest + 1), fixed)
    if cls == "wizard":
        learned = known.intersection(pool)
        from_level = pending.get("from_level", 1)
        first = 1 if initial or from_level == 1 else from_level + 1
        for acquired_at in range(first, level + 1):
            if f"class_spellbook:{acquired_at}" in sheet.get("class_training", {}):
                continue
            count = 2 if acquired_at > 1 else max(
                0, 6 - sum(loadout.spells()[key]["level"] == 1 for key in learned)
            )
            maximum = max(map(int, slots("wizard", acquired_at)))
            if count:
                add(f"class_spellbook:{acquired_at}", f"法师法术书 · {acquired_at}级新学法术",
                    spell_options({"wizard"}, range(1, maximum + 1), known), count=count,
                    minimum=acquired_at)
                return
        pool = {key: label for key, label in pool.items() if key in learned}
    existing = [key for key in sheet["prepared"] if key in pool]
    prepares = cls in loadout.CLASS_LIST_PREPARATION or cls == "wizard"
    field = "class_prepared" if prepares else "class_learned"
    label = "准备环阶法术" if prepares else "习得环阶法术（随成长准备）"
    add(f"{field}:{level}", label, pool,
        count=loadout.preparation_limit(sheet), current=existing, minimum=level)


def invocation_requirements(sheet, add):
    from .combat_v2.warlock import AGONIZING, INVOCATIONS, REPEL, SPEAR, TOME

    chosen = sheet.get("warlock_invocations", {})
    level = sheet["level"]
    known = loadout.learned(sheet) | loadout.fixed_spells(sheet)
    cantrips = spell_options(set(), {0}, where=lambda row: row["id"] in known)
    for key, values in chosen.items():
        if values:
            continue
        if key == TOME:
            add(key, INVOCATIONS[key].name, {}, groups=[
                dict(count=3, options=spell_options(set(), {0}, known)),
                dict(count=2, options=spell_options(set(), {1}, known, where=loadout.ritual_spell)),
            ])
        if key in {AGONIZING, REPEL, SPEAR}:
            from .combat_v2.metamagic import ATTACKS, DAMAGE

            eligible = {
                spell: label for spell, label in cantrips.items()
                if (spell in ATTACKS.split() if key == REPEL
                    else any(spell in rows.split() for rows in DAMAGE.values()))
            }
            add(key, INVOCATIONS[key].name + " · 戏法", eligible)
    if len(chosen) < INVOCATION_LIMITS[level - 1]:
        minimum = next(index for index, count in enumerate(INVOCATION_LIMITS, 1) if count > len(chosen))
        add(f"warlock_invocation:{len(chosen)}", "魔能祈唤", {
            key: entry.name for key, entry in INVOCATIONS.items()
            if key not in chosen and entry.minimum <= minimum
            and (not entry.requires or entry.requires in chosen)
            and entry.source.startswith("2024") and not key.endswith("lessons-of-the-first-ones")
            and (key not in {AGONIZING, REPEL, SPEAR} or bool(cantrips))
        }, minimum=minimum)


def select(room, character, command):
    from . import dnd2024 as dnd
    from .character_rules import requirements as growth_requirements, state
    from .store import emit

    if dnd.active(room):
        raise ValueError("战斗中不能修改职业成长选择")
    key = command.get("choice_id")
    req = next((row for row in growth_requirements(character)
                if row["kind"] == "class_training" and row["id"] == key), None)
    values = command.get("choices")
    if not req or not isinstance(values, list) or any(not isinstance(value, str) for value in values):
        raise ValueError("职业成长选择无效或已完成")
    if len(values) != sum(group["count"] for group in req["groups"]) or len(values) != len(set(values)):
        raise ValueError("请选择规定数量的不同选项")
    offset = 0
    for group in req["groups"]:
        if any(value not in group["options"] for value in values[offset:offset + group["count"]]):
            raise ValueError("所选项目不符合职业或等级要求")
        offset += group["count"]
    sheet = character["dnd"]
    ledger = sheet.setdefault("class_training", {})
    field = key.split(":", 1)[0]
    if field in {"class_cantrips", "class_spellbook", "class_learned", "class_prepared"}:
        if field != "class_prepared":
            sheet["known_spells"] = sorted(loadout.learned(sheet) | set(values))
        if field in {"class_prepared", "class_learned"}:
            sheet["prepared"] = list(dict.fromkeys(sheet["prepared"] + values))
        elif field == "class_cantrips":
            sheet["prepared"] = [
                spell for spell in sheet["prepared"] if loadout.spells()[spell]["level"] > 0
            ]
    elif field == "warlock_invocation":
        sheet.setdefault("warlock_invocations", {})[values[0]] = []
    elif key.startswith("warlock.invocation."):
        sheet["warlock_invocations"][key] = values
    elif field in {"sorcerer_metamagic", "warlock_arcanum", "bard_lore_skills",
                   "bard_discoveries", "wizard_mastered_spells", "wizard_signature_spells"}:
        sheet[field] = sheet.get(field, []) + values
    elif field != "expertise":
        sheet[field] = values[0]
    ledger[key] = values
    dnd.refresh(character)
    emit(room, "rule_choice", f"{character['name']} 完成{req['label']}选择", character_id=character["id"])
    return state(character)


def apply_proficiencies(sheet):
    for skill in [sheet.get("barbarian_primal_skill"), sheet.get("ranger_fey_skill"),
                  *sheet.get("bard_lore_skills", [])]:
        if skill in catalog.SKILLS and skill not in sheet["skills"]:
            sheet["skills"].append(skill)
    for key, values in sheet.get("class_training", {}).items():
        if key.startswith("expertise:"):
            for skill in values:
                if skill in sheet["skills"] and skill not in sheet["expertise"]:
                    sheet["expertise"].append(skill)
    if sheet["class_id"] == "ranger" and sheet.get("subclass") == "gloom-stalker" and sheet["level"] >= 7:
        choice = sheet.get("ranger_iron_mind")
        if not sheet.get("ranger_gained_wis_save") and "wis" not in sheet["saves"]:
            sheet["ranger_gained_wis_save"] = True
        if sheet.get("ranger_gained_wis_save"):
            if "wis" not in sheet["saves"]:
                sheet["saves"].append("wis")
        elif choice and choice not in sheet["saves"]:
            sheet["saves"].append(choice)


def order_skill_bonus(sheet, skill):
    if (
        sheet["class_id"] == "druid" and sheet.get("druid_order") == "magician"
        and skill in {"arcana", "nature"}
        or sheet["class_id"] == "cleric" and sheet.get("cleric_order") == "thaumaturge"
        and skill in {"arcana", "religion"}
    ):
        return max(1, (sheet["abilities"]["wis"] - 10) // 2)
    return 0


def validate(sheet):
    choices = sheet.get("class_training", {})
    if not isinstance(choices, dict) or len(choices) > 120:
        raise ValueError("职业成长记录无效")
    for key, values in choices.items():
        if (
            not isinstance(key, str) or not 0 < len(key) <= 100
            or not isinstance(values, list) or not 1 <= len(values) <= 30
            or any(not isinstance(value, str) or not 0 < len(value) <= 100 for value in values)
            or len(values) != len(set(values))
        ):
            raise ValueError("职业成长选项无效")
        if key.startswith(("class_cantrips:", "class_prepared:", "class_spellbook:", "class_learned:")):
            _, rank = key.split(":", 1)
            allowed = loadout.spells().keys() if key.startswith("class_prepared:") else loadout.learned(sheet)
            if not rank.isdecimal() or not 1 <= int(rank) <= sheet["level"] or not set(values) <= allowed:
                raise ValueError("职业法术成长记录无效")
        if key.startswith("expertise:") and not set(values) <= catalog.SKILLS.keys():
            raise ValueError("职业专精记录无效")
