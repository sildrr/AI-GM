"""Character choices consumed by the 2024 combat feat handlers."""

from . import dnd_catalog as catalog

ELEMENTS = {
    "acid": "强酸", "cold": "寒冷", "fire": "火焰", "lightning": "闪电",
    "thunder": "雷鸣", "necrotic": "暗蚀", "poison": "毒素",
    "psychic": "心灵", "radiant": "光耀",
}
SPELL_FEATS = {"magic-initiate", "fey-touched", "shadow-touched", "ritual-caster"}
SKILL_FEATS = {
    "feat:skilled": tuple(catalog.SKILLS),
    "feat:keen-mind": ("arcana", "history", "investigation", "nature", "religion"),
    "feat:observant": ("insight", "investigation", "perception"),
}
CRAFT_TOOLS = (
    "carpenters-tools", "leatherworkers-tools", "masons-tools", "potters-tools",
    "smiths-tools", "tinkers-tools", "weavers-tools", "woodcarvers-tools",
)
OTHER_TOOLS = {
    "disguise-kit": "易容工具", "forgery-kit": "文书伪造工具",
    "herbalism-kit": "草药工具", "navigator-s-tools": "领航工具",
    "poisoners-kit": "制毒工具", "thieves-tools": "盗贼工具",
    "dice-set": "骰子", "dragonchess-set": "龙棋", "playing-card-set": "纸牌",
    "three-dragon-ante-set": "三龙牌",
}
INSTRUMENTS = {
    "bagpipes": "风笛", "drum": "鼓", "dulcimer": "扬琴", "flute": "长笛",
    "lute": "鲁特琴", "lyre": "里拉琴", "horn": "号角", "pan-flute": "排箫",
    "shawm": "肖姆管", "viol": "维奥尔琴",
}


def tools_for(sheet):
    from .character_rules import feat_ids

    feats = feat_ids(sheet)
    tools = set(sheet.get("tool_proficiencies", []))
    if "feat:chef" in feats:
        tools.add("cooks-utensils")
    if "feat:poisoner" in feats:
        tools.add("poisoners-kit")
    if "feat:musician" in feats:
        tools.update(selected(sheet, "feat:musician"))
    for entry in ("feat:skilled", "feat:crafter"):
        tools.update(key for key in selected(sheet, entry) if key not in catalog.SKILLS)
    if tool := sheet.get("battle_master", {}).get("student", {}).get("tool"):
        tools.add(tool)
    return tools


def skill_labels(keys):
    return {key: catalog.SKILLS[key][1] for key in keys}


def additional_groups(sheet, entry):
    skills = set(sheet["skills"])
    expertise = set(sheet["expertise"])
    if entry == "feat:skill-expert":
        return [
            dict(label="技能熟练", count=1, options=skill_labels(key for key in catalog.SKILLS if key not in skills)),
            dict(label="技能专精", count=1, options=skill_labels(
                key for key in catalog.SKILLS if key in skills and key not in expertise
            ), include_previous=True),
        ]
    if entry == "feat:boon-of-skill":
        return [dict(label="技能专精", count=1, options=skill_labels(
            key for key in catalog.SKILLS if key not in expertise
        ))]
    return []


def skill_grants(sheet):
    for row in sheet.get("rule_selections", {}).values():
        entry = row.get("entry_id")
        choices = row.get("feat_choices", [])
        if entry == "feat:boon-of-skill":
            yield from ((key, False) for key in catalog.SKILLS)
        for index, key in enumerate(choices):
            if key not in catalog.SKILLS:
                continue
            if entry in SKILL_FEATS or entry in {"feat:skill-expert", "feat:boon-of-skill"}:
                yield key, (
                    entry == "feat:boon-of-skill"
                    or entry == "feat:skill-expert" and index == 1
                    or key in row.get("feat_skill_expertise", [])
                )


def proficiency_record(sheet, entry, choices):
    if entry in {"feat:keen-mind", "feat:observant"}:
        return {"feat_skill_expertise": [key for key in choices if key in sheet["skills"]]}
    return {}


def spell_groups(sheet, entry):
    from .character_loadout import ritual_spell, spell_name, spells
    from .rules_content import entries

    feat = entry.removeprefix("feat:") if entry else ""
    if feat not in SPELL_FEATS:
        return {}
    available = spells()
    if feat == "magic-initiate":
        return {
            cls: [
                dict(count=count, options={key: spell_name(row) for key, row in available.items()
                     if row["level"] == rank and cls in row["classes"]})
                for rank, count in ((0, 2), (1, 1))
            ]
            for cls in ("cleric", "druid", "wizard")
        }
    if feat == "ritual-caster":
        from .dnd2024 import pb

        return {"spells": [dict(count=pb(sheet["level"]), options={
            key: spell_name(row) for key, row in available.items()
            if row["level"] == 1 and ritual_spell(row)
        })]}
    schools = ("预言", "惑控") if feat == "fey-touched" else ("幻术", "死灵")
    eligible = {}
    for key, row in available.items():
        if row["level"] != 1:
            continue
        header = entries().get("spell:" + key, {}).get("text", "").splitlines()[:4]
        if any(school in line for line in header for school in schools):
            eligible[key] = spell_name(row)
    return {"spells": [dict(count=1, options=eligible)]}


def spell_grants(sheet):
    for record in sheet.get("rule_selections", {}).values():
        entry = record.get("entry_id", "").removeprefix("feat:")
        if entry not in SPELL_FEATS | {"telepathic"}:
            continue
        values = record.get("feat_choices", [])
        if not values and entry != "telepathic":
            continue
        ability = values[1] if entry == "magic-initiate" else next(iter(record.get("ability_boosts", {})), None)
        if ability not in {"int", "wis", "cha"}:
            continue
        spells = list(values[2:] if entry == "magic-initiate" else values)
        if entry == "fey-touched":
            spells.append("misty-step")
        if entry == "shadow-touched":
            spells.append("invisibility")
        if entry == "telepathic":
            spells.append("detect-thoughts")
        from .character_loadout import spells as available_spells

        for spell in spells:
            if spell in available_spells():
                yield entry, spell, ability


def spell_payment(feat, spell):
    return "feat.ritual-caster.quick" if feat == "ritual-caster" else f"feat.{feat}:{spell}"


def options(sheet, entry):
    from .battle_master_catalog import TOOLS
    from .character_rules import weapon_proficient

    if entry in {"feat:blessed-warrior", "feat:druidic-warrior"}:
        from .character_loadout import spell_name, spells
        from .combat_v2.cleric import CLERIC_CANTRIPS
        from .combat_v2.ranger import DRUID_CANTRIPS

        keys = CLERIC_CANTRIPS if entry == "feat:blessed-warrior" else DRUID_CANTRIPS
        return {key: spell_name(spells()[key]) for key in sorted(keys) if key in spells()}, 2
    if entry == "feat:musician":
        return INSTRUMENTS, 3
    if entry == "feat:elemental-adept":
        return dict(list(ELEMENTS.items())[:5]), 1
    if entry == "feat:boon-of-energy-resistance":
        return ELEMENTS, 2
    if entry == "feat:weapon-master":
        return {
            key: weapon["name"] for key, weapon in catalog.WEAPONS.items()
            if weapon.get("mastery") and weapon_proficient(sheet, weapon)
        }, 1
    if entry == "feat:skilled":
        return skill_labels(catalog.SKILLS) | TOOLS | INSTRUMENTS | OTHER_TOOLS, 3
    if entry == "feat:crafter":
        return {key: TOOLS[key] for key in CRAFT_TOOLS}, 3
    if entry in SKILL_FEATS:
        return skill_labels(SKILL_FEATS[entry]), 1
    return {}, 0


def validate(sheet, entry, choices, *, replacing=None):
    if not isinstance(choices, list) or any(not isinstance(key, str) for key in choices):
        raise ValueError("专长选项格式无效")
    extra = additional_groups(sheet, entry)
    if extra:
        if len(choices) != len(extra):
            raise ValueError("请完成专长的熟练与专精选择")
        for index, group in enumerate(extra):
            if choices[index] not in group["options"] and not (
                group.get("include_previous") and choices[index] == choices[0]
            ):
                raise ValueError("技能不符合该专长的熟练或专精条件")
        return list(choices)
    groups = spell_groups(sheet, entry)
    if groups:
        if not isinstance(choices, list) or any(not isinstance(key, str) for key in choices):
            raise ValueError("法术专长选项格式无效")
        if entry == "feat:magic-initiate":
            if len(choices) < 2 or choices[0] not in groups or choices[1] not in {"int", "wis", "cha"}:
                raise ValueError("请选法术列表和施法属性")
            chosen_groups = groups[choices[0]]
            chosen = choices[2:]
        else:
            chosen_groups = groups["spells"]
            chosen = choices
        if len(chosen) != sum(group["count"] for group in chosen_groups) or len(set(chosen)) != len(chosen):
            raise ValueError("请选择规定数量的不同法术")
        for group in chosen_groups:
            count = group["count"]
            if any(key not in group["options"] for key in chosen[:count]):
                raise ValueError("所选法术不在此专长允许的列表")
            chosen = chosen[count:]
        return list(choices)
    allowed, count = options(sheet, entry)
    if (
        not isinstance(choices, list) or len(choices) != count
        or any(not isinstance(key, str) or key not in allowed for key in choices)
        or len(set(choices)) != count
    ):
        raise ValueError("请选择符合此专长要求且不重复的选项")
    if entry == "feat:elemental-adept":
        for key, selection in sheet.get("rule_selections", {}).items():
            if key != replacing and selection.get("entry_id") == entry:
                if set(choices).intersection(selection.get("feat_choices", [])):
                    raise ValueError("复选元素掌控必须选择不同的伤害类型")
    if entry == "feat:skilled" and set(choices) & (set(sheet["skills"]) | tools_for(sheet)):
        raise ValueError("熟习须选择尚未熟练的技能或工具")
    if entry in {"feat:keen-mind", "feat:observant"} and set(choices) & set(sheet["expertise"]):
        raise ValueError("请选择尚未专精的技能")
    return list(choices)


def selected(sheet, entry):
    allowed, _ = options(sheet, entry)
    return {
        key for value in sheet.get("rule_selections", {}).values()
        if value.get("entry_id") == entry
        for key in value.get("feat_choices", []) if key in allowed
    }


def public(sheet):
    entries = (
        "feat:elemental-adept", "feat:boon-of-energy-resistance", "feat:weapon-master",
        "feat:musician", "feat:crafter", *SKILL_FEATS,
    )
    if sheet["class_id"] == "paladin":
        entries += ("feat:blessed-warrior",)
    if sheet["class_id"] == "ranger":
        entries += ("feat:druidic-warrior",)
    result = {
        entry: dict(options=allowed, count=count)
        for entry in entries
        for allowed, count in [options(sheet, entry)]
    }
    for feat in SPELL_FEATS:
        entry = "feat:" + feat
        result[entry] = dict(spell_groups=spell_groups(sheet, entry))
    for entry in ("feat:skill-expert", "feat:boon-of-skill"):
        result[entry] = dict(groups=additional_groups(sheet, entry))
    for entry, excluded in (
        ("feat:skilled", set(sheet["skills"]) | tools_for(sheet)),
        ("feat:keen-mind", set(sheet["expertise"])),
        ("feat:observant", set(sheet["expertise"])),
    ):
        result[entry]["options"] = {
            key: label for key, label in result[entry]["options"].items() if key not in excluded
        }
    return result


def background_choice(sheet):
    from .character_rules import background_feat

    entry = background_feat(sheet)
    if entry in {"feat:musician", "feat:magic-initiate", "feat:skilled", "feat:crafter"}:
        return entry, "background-" + entry.removeprefix("feat:")
    return None, None


def background_magic(sheet):
    background = catalog.BACKGROUNDS.get(sheet.get("background"), {})
    value = background.get("feat", "")
    if value.startswith("Magic Initiate ("):
        return value.split("(", 1)[1].rstrip(")").lower()


def reselect(room, character, command):
    from . import dnd2024
    from .character_rules import state
    from .rules_content import get

    if dnd2024.active(room):
        raise ValueError("战斗中不能改变专长选项")
    sheet = character["dnd"]
    key = command.get("choice_id")
    records = sheet.setdefault("rule_selections", {})
    background_entry, background_key = background_choice(sheet)
    if key in {"background-crafter", "background-skilled"}:
        if key != background_key or key in records:
            raise ValueError("没有待完成的背景专长选项")
        entry = get(background_entry)
        records[key] = dict(
            entry_id=background_entry, level=1, name="背景 · " + entry["name"],
            source=entry["source"], effects_status="automatic",
            feat_choices=validate(sheet, background_entry, command.get("feat_choices")),
        )
        dnd2024.refresh(character)
        return state(character)
    if key == "background-musician":
        if sheet.get("background") != "entertainer" or key in records:
            raise ValueError("背景乐器熟练已选过或该背景没有音乐家专长")
        records[key] = dict(
            entry_id="feat:musician", level=sheet["level"], name="背景 · 音乐家",
            feat_choices=validate(sheet, "feat:musician", command.get("feat_choices")),
        )
        return state(character)
    if key == "background-magic-initiate":
        cls = background_magic(sheet)
        choices = command.get("feat_choices")
        if not cls or not isinstance(choices, list) or not choices or choices[0] != cls:
            raise ValueError("请使用背景指定的法术列表")
        if key in records and sheet["level"] <= records[key]["level"]:
            raise ValueError("魔法学徒的替换需要提升等级")
        if key in records:
            old = records[key]["feat_choices"]
            if choices[:2] != old[:2] or len(set(old[2:]) - set(choices[2:])) != 1:
                raise ValueError("升级时可替换一道来自相同法术列表的法术")
        records[key] = dict(
            entry_id="feat:magic-initiate", level=sheet["level"], name="背景 · 魔法学徒",
            feat_choices=validate(sheet, "feat:magic-initiate", choices),
        )
        return state(character)
    record = records.get(key, {})
    entry = record.get("entry_id")
    if entry and entry.removeprefix("feat:") in SPELL_FEATS:
        choices = validate(sheet, entry, command.get("feat_choices"))
        old = record.get("feat_choices", [])
        if entry in {"feat:fey-touched", "feat:shadow-touched"} and old:
            raise ValueError("该专长的法术选项已经保存")
        if entry == "feat:magic-initiate" and old and (
            sheet["level"] <= record.get("feat_spell_level", record["level"])
            or choices[:2] != old[:2] or len(set(old[2:]) - set(choices[2:])) != 1
        ):
            raise ValueError("升级时可替换一道来自相同法术列表的法术")
        if entry == "feat:ritual-caster" and old and (not set(old) < set(choices)):
            raise ValueError("熟练加值提高时可以追加仪式法术")
        record["feat_choices"] = choices
        record["feat_spell_level"] = sheet["level"]
        return state(character)
    if not options(sheet, entry)[1]:
        raise ValueError("该专长没有可配置选项")
    if record.get("feat_choices") and entry not in sheet.get("feat_retraining", []):
        raise ValueError("该专长目前没有可用的重选次数")
    choices = validate(sheet, entry, command.get("feat_choices"), replacing=key)
    record.update(proficiency_record(sheet, entry, choices), feat_choices=choices)
    dnd2024.refresh(character)
    sheet["feat_retraining"] = [value for value in sheet.get("feat_retraining", []) if value != entry]
    return state(character)


def rest_options(character):
    from .character_rules import feat_ids
    from .dnd2024 import pb

    feats = feat_ids(character["dnd"])
    return {
        key: maximum for key, maximum in (
            ("musician", pb(character["dnd"]["level"])),
            ("inspiring-leader", 6),
            ("chef", 4 + pb(character["dnd"]["level"])),
        )
        if f"feat:{key}" in feats
    }


def grant_rest_benefits(character, party, feats, choices):
    from .dnd2024 import modifier, pb

    sheet = character["dnd"]
    proficiency = pb(sheet["level"])
    if "feat:musician" in feats:
        recipients = choices.get("musician")
        allies = [
            unit for unit in party if unit is not character
            and not unit["dnd"].get("heroic_inspiration")
            and (recipients is None or unit["id"] in recipients)
        ]
        for ally in allies[:proficiency]:
            ally["dnd"]["heroic_inspiration"] = True
    if "feat:inspiring-leader" in feats:
        ability = next(
            (
                key for choice in sheet.get("rule_selections", {}).values()
                if choice.get("entry_id") == "feat:inspiring-leader"
                for key in choice.get("ability_boosts", {}) if key in {"wis", "cha"}
            ),
            None,
        )
        if ability:
            amount = sheet["level"] + modifier(sheet["abilities"][ability])
            recipients = choices.get("inspiring-leader")
            allies = [unit for unit in party if recipients is None or unit["id"] in recipients]
            for ally in allies[:6]:
                ally["dnd"]["temp_hp"] = max(ally["dnd"]["temp_hp"], amount)


def craft_poison(room, character):
    from . import dnd2024, inventory
    from .character_rules import feat_ids

    if dnd2024.active(room) or "feat:poisoner" not in feat_ids(character["dnd"]):
        raise ValueError("需要毒师专长并在战斗外制作")
    bag = inventory.items(character)
    if not any(item["definition_id"] in {"poisoners-kit", "poisoner-s-kit", "poisoner-kit"} for item in bag):
        raise ValueError("需要毒药工具")
    cost = 5000
    coins = inventory.balance(room, bag)
    if coins < cost:
        raise ValueError("制作需要价值 50 金币的材料")
    inventory.set_balance(room, bag, coins - cost)
    count = dnd2024.pb(character["dnd"]["level"])
    inventory.add(room, bag, "feat-poison", count)
    inventory.touch(character)
    room["elapsed_hours"] = room.get("elapsed_hours", 0) + 1
    return dict(quantity=count)


def chef_supplies(character):
    bag = character["dnd"].get("inventory", [])
    if any(item["definition_id"] == "cooks-utensils" for item in bag):
        return next((item for item in bag if item["definition_id"] == "cooking-ingredients"), None)
    return None


def cook(room, character, *, during_rest=False):
    from . import dnd2024, inventory
    from .character_rules import feat_ids

    sheet = character["dnd"]
    if dnd2024.active(room) or "feat:chef" not in feat_ids(sheet):
        raise ValueError("需要大厨专长并在战斗外准备零嘴")
    food = chef_supplies(character)
    if not food:
        raise ValueError("需要厨师工具和食材")
    inventory.remove(character, food["id"], 1)
    count = dnd2024.pb(sheet["level"])
    hour = room.get("elapsed_hours", 0) + (8 if during_rest else 1)
    inventory.add(
        room, inventory.items(character), "chef-treat", count,
        dict(expires_at=hour + 8, temp_hp_grant=count),
    )
    inventory.touch(character)
    if not during_rest:
        room["elapsed_hours"] = hour
    return dict(quantity=count)
