"""Verified character choices with entitlement, prerequisites and recorded sources."""

import copy
import re
from . import rules_content as content, dnd_catalog as cat
from .store import emit, uid


def unlocked(c):
    s = c["dnd"]
    return [
        e
        for e in content.find("feature", class_id=s["class_id"], level=s["level"])
        if not e.get("subclass_id") or e["subclass_id"] == s.get("subclass")
    ]


def requirements(c):
    from . import feat_choices

    s = c["dnd"]
    choices = s.get("rule_selections", {})
    if not s.get("detailed_rules"):
        return []
    req = []
    entry, key = feat_choices.background_choice(s)
    if entry and key not in choices:
        req.append(dict(id=key, kind="background_feat", entry_id=entry, level=1,
                        label="背景 · " + content.entries()[entry]["name"]))
    if s["level"] >= 3 and not s.get("subclass"):
        req.append(dict(id="subclass", kind="subclass", level=3, label="职业子职"))
    style = (
        1
        if s["class_id"] == "fighter"
        else 2 if s["class_id"] in ("paladin", "ranger") else None
    )
    if style and s["level"] >= style and "fighting-style" not in choices:
        req.append(
            dict(
                id="fighting-style",
                kind="feat",
                category="fighting",
                level=style,
                label="战斗风格",
            )
        )
    from .martial_training import additional_style_count

    for index in range(additional_style_count(c)):
        key = (
            "additional-fighting-style"
            if index == 0
            else f"additional-fighting-style-{index+1}"
        )
        if key not in choices:
            req.append(
                dict(
                    id=key,
                    kind="feat",
                    category="fighting",
                    level=7,
                    label="勇士额外战斗风格" if index == 0 else "额外战斗风格",
                )
            )
    for e in unlocked(c):
        if e.get("subclass_id"):
            continue
        if e["english_name"] in ("Ability Score Improvement", "Epic Boon"):
            key = f"feat-{e['level']}"
            if key not in choices:
                req.append(
                    dict(
                        id=key,
                        kind="feat",
                        category="any",
                        level=e["level"],
                        label=f"{e['level']}级专长／属性提升",
                    )
                )
    training = mastery_training(c)
    if training and training["missing"]:
        req.append(
            dict(
                id="weapon-masteries",
                kind="weapon_mastery",
                level=s["level"],
                label="武器精通",
            )
        )
    from .rule_passives import requirements as passive_requirements

    from .battle_maneuvers import requirements as maneuver_requirements

    from .eldritch_spellcasting import requirements as casting_requirements

    from .character_training import requirements as training_requirements

    training = training_requirements(c)
    ordered = req + maneuver_requirements(c) + casting_requirements(c) + passive_requirements(c) + training
    return sorted(ordered, key=lambda row: row["level"])


def state(c):
    from . import character_loadout, feat_choices

    pending = requirements(c)
    return dict(
        enabled=bool(c["dnd"].get("detailed_rules")),
        spell_record=character_loadout.spell_record(c["dnd"]),
        requirements=pending,
        selections=copy.deepcopy(c["dnd"].get("rule_selections", {})),
        feat_choices=feat_choices.public(c["dnd"]),
        feat_retraining=c["dnd"].get("feat_retraining", []),
        background_magic=feat_choices.background_magic(c["dnd"]),
        background_musician=c["dnd"].get("background") == "entertainer",
        tools=sorted(feat_choices.tools_for(c["dnd"])),
        armor_training=sorted(armor_training(c["dnd"])),
        martial_weapon_training=martial_training(c["dnd"]),
        choice_entries=choice_entries(c, next(iter(pending), None)),
        subclass=c["dnd"].get("subclass"),
        features=[content.summary(e) for e in unlocked(c)],
        style_retraining=style_retraining(c),
        mastery_training=mastery_training(c),
        battle_master=__import__(
            "app.battle_maneuvers", fromlist=["selection_state"]
        ).selection_state(c),
        eldritch_spellcasting=__import__(
            "app.eldritch_spellcasting", fromlist=["selection_state"]
        ).selection_state(c),
    )


def enable(room, c):
    from . import dnd2024 as dnd

    if dnd.active(room):
        raise ValueError("请在战斗结束后补全成长选择")
    if c["dnd"].get("detailed_rules"):
        return state(c)
    c["dnd"]["detailed_rules"] = True
    c["dnd"]["rule_review"] = uid()
    from .rule_passives import sync

    sync(room, c)
    emit(
        room,
        "system",
        f"{c['name']} 开始补全详细规则选择；不会重置已获得的等级、经验和资产。",
        character_id=c["id"],
    )
    return state(c)


def finish_creation(room, character):
    from . import dnd2024 as dnd

    sheet = character["dnd"]
    if dnd.active(room) or not sheet.get("creation_training"):
        raise ValueError("没有待确认的角色创建")
    if requirements(character):
        raise ValueError("请先完成起始等级的职业、法术与背景选择")
    sheet.pop("creation_training")
    character["hp"] = character["max_hp"]
    room["character_creation_ids"] = [
        identifier for identifier in room.get("character_creation_ids", [])
        if identifier != character["id"]
    ]
    emit(room, "system", f"{character['name']} 已确认 {sheet['level']} 级角色卡。", character_id=character["id"])
    return dict(confirmed=True)


def select(room, c, cmd):
    from . import dnd2024 as dnd
    from . import feat_choices

    if dnd.active(room):
        raise ValueError("战斗中不能修改成长选择")
    s = c["dnd"]
    req = next((r for r in requirements(c) if r["id"] == cmd.get("choice_id")), None)
    if not req:
        raise ValueError("选择已完成或当前等级没有此选择额度")
    e = content.get(cmd.get("entry_id"))
    if e["kind"] != req["kind"]:
        raise ValueError("规则条目类型与选择不符")
    choices = feat_choices.validate(s, e["id"], cmd.get("feat_choices", []))
    if req["kind"] == "subclass":
        if e["class_id"] != s["class_id"]:
            raise ValueError("不能选择其它职业的子职")
        s["subclass"] = e["key"]
        if e["key"] in {"arcane-trickster", "eldritch-knight"}:
            s["slots"] = dnd.slots(s["class_id"], s["level"], e["key"])
    else:
        if req["category"] == "fighting" and e["category"] != "fighting":
            raise ValueError("此额度只能选择战斗风格")
        if req["category"] != "fighting" and e["category"] == "fighting":
            if not any(key == "fighting-style" or key.startswith("additional-fighting-style") for key in s.get("rule_selections", {})):
                raise ValueError("缺少战斗风格特性")
        if e["minimum_level"] > req["level"]:
            raise ValueError("在该选择等级尚不满足专长等级前提")
        if not e.get("repeatable") and e["id"] in feat_ids(s):
            raise ValueError("该专长不可重复选择")
        if e["id"] in content.CLASS_STYLES and (
            req["id"] != "fighting-style" or e["class_id"] != s["class_id"]
        ):
            raise ValueError("仅对应职业可选择该战斗风格替代特性")
        if e["id"] == "feat:magic-initiate":
            used_lists = {
                row["feat_choices"][0] for row in s.get("rule_selections", {}).values()
                if row.get("entry_id") == e["id"] and row.get("feat_choices")
            }
            if choices[0] in used_lists | {feat_choices.background_magic(s)}:
                raise ValueError("重复选择魔法学徒时须选择不同职业的法术列表")
        if e["key"] == "mounted-combatant":
            raise ValueError("骑乘战斗将在坐骑规则接入后开放")
        if error := feat_prerequisite_error(s, e):
            raise ValueError(error)
        boosts = cmd.get("ability_boosts", {})
        if not isinstance(boosts, dict) or any(
            k not in cat.ABILITIES or type(v) is not int or not 1 <= v <= 2
            for k, v in boosts.items()
        ):
            raise ValueError("属性提升格式无效")
        summary = content.summary(e)
        expected = summary["ability_points"]
        if sum(boosts.values()) != expected:
            raise ValueError(f"该专长需要分配{expected}点属性提升")
        allowed_attrs = summary["ability_choices"]
        if e.get("ability_excludes_saves") and any(k in s["saves"] for k in boosts):
            raise ValueError("强健身心须选择尚不具备豁免熟练的属性")
        if expected and not allowed_attrs:
            allowed_attrs = list(cat.ABILITIES)
        cap = 30 if e["category"] == "epic" else 20
        if any(
            k not in allowed_attrs or s["abilities"][k] + v > cap
            for k, v in boosts.items()
        ):
            raise ValueError("属性提升超出专长允许的属性或上限")
        con_before = dnd.modifier(s["abilities"]["con"])
        for k, v in boosts.items():
            s["abilities"][k] += v
        delta = (dnd.modifier(s["abilities"]["con"]) - con_before) * s["level"]
        c["max_hp"] += delta
        if c["hp"] > 0:
            c["hp"] = min(c["max_hp"], c["hp"] + delta)
    from .class_abilities import coverage

    implementation = coverage(e)
    automatic = e["key"] in AUTOMATIC or bool(
        implementation and implementation["state"] == "executable"
    )
    s.setdefault("rule_selections", {})[req["id"]] = dict(
        entry_id=e["id"],
        name=e["name"],
        source=e["source"],
        ability_boosts=cmd.get("ability_boosts", {}),
        feat_choices=choices,
        level=req["level"],
        effects_status="automatic" if automatic else "dm_ruling",
        **feat_choices.proficiency_record(s, e["id"], choices),
    )
    if e["id"] == "feat:blessed-warrior":
        s["paladin_blessed_cantrips"] = choices
    elif e["id"] == "feat:druidic-warrior":
        s["ranger_druidic_cantrips"] = choices
    dnd.refresh(c)
    from .rule_passives import sync

    sync(room, c)
    emit(
        room,
        "rule_choice",
        f"{c['name']} 选择{e['name']}；"
        + (
            "已应用已支持的数值效果。"
            if automatic
            else "原文已记录，特殊效果需DM按来源裁定。"
        ),
        character_id=c["id"],
        entry_id=e["id"],
    )
    return state(c)


def choice_entries(character, req):
    sheet = character["dnd"]
    if not req or req["kind"] != "feat":
        return None
    allowed = []
    owned = feat_ids(sheet)
    alternate = [
        content.get(identifier) for identifier, (cls, _, _) in content.CLASS_STYLES.items()
        if req["id"] == "fighting-style" and cls == sheet["class_id"]
    ]
    for entry in content.find("feat") + alternate:
        category = entry["category"]
        if entry["key"] == "mounted-combatant" or entry["minimum_level"] > req["level"]:
            continue
        if req["category"] == "fighting" and category != "fighting":
            continue
        if req["category"] != "fighting" and category == "fighting" and "fighting-style" not in sheet.get("rule_selections", {}):
            continue
        if not entry.get("repeatable") and entry["id"] in owned:
            continue
        if feat_prerequisite_error(sheet, entry):
            continue
        summary = content.summary(entry)
        if summary["ability_points"]:
            cap = 30 if category == "epic" else 20
            attrs = summary["ability_choices"] or list(cat.ABILITIES)
            attrs = [key for key in attrs if sheet["abilities"][key] < cap and (
                not entry.get("ability_excludes_saves") or key not in sheet["saves"]
            )]
            if sum(min(2, cap - sheet["abilities"][key]) for key in attrs) < summary["ability_points"]:
                continue
            summary["ability_choices"] = attrs
        allowed.append(summary)
    return allowed


def feat_prerequisite_error(sheet, entry):
    prerequisites = entry.get("prerequisites", "")
    attributes = [key for key, label in cat.ABILITIES.items() if label in prerequisites]
    limit = re.search(r"(\d+)\+", prerequisites.replace(f"等级 {entry['minimum_level']}+", ""))
    if attributes and limit and not any(sheet["abilities"][key] >= int(limit[1]) for key in attributes):
        return "属性尚不满足专长先决条件"
    if any(term in prerequisites for term in ("施法", "契约魔法")) and not sheet.get("spellcasting"):
        return "缺少施法或契约魔法特性"
    if "军用武器" in prerequisites and not martial_training(sheet):
        return "缺少军用武器训练"
    trained = armor_training(sheet)
    for phrase, category in (("重甲", "heavy"), ("中甲", "medium"), ("轻甲", "light"), ("盾牌", "shield")):
        if phrase in prerequisites and category not in trained:
            return "缺少所需护甲训练"
    return None


AUTOMATIC = {
    "ability-score-improvement", "archery", "defense", "dueling", "tough",
    "resilient", "lightly-armored", "moderately-armored", "heavily-armored",
    "martial-weapon-training", "skilled", "skill-expert", "boon-of-skill",
    "blessed-warrior", "druidic-warrior",
}


def has(s, key):
    return s.get("subclass") == key or any(
        v.get("entry_id") == "feat:" + key
        for v in s.get("rule_selections", {}).values()
    )


def validate(c):
    from .character_training import validate as validate_training

    s = c["dnd"]
    validate_training(s)
    if type(s.get("detailed_rules", False)) is not bool:
        raise ValueError("详细规则开关无效")
    if "creation_training" in s and (
        s["creation_training"] is not True or not s.get("configured")
        or not s.get("detailed_rules") or s["xp"] != cat.XP[s["level"] - 1]
    ):
        raise ValueError("起始角色创建状态无效")
    if "rule_review" in s and (
        not isinstance(s["rule_review"], str) or not 1 <= len(s["rule_review"]) <= 100
    ):
        raise ValueError("规则确认标记无效")
    values = s.get("rule_selections", {})
    if not isinstance(values, dict) or len(values) > 30:
        raise ValueError("成长选择记录无效")
    if s.get("subclass"):
        e = content.get("subclass:" + s["subclass"])
        if e["class_id"] != s["class_id"] or s["level"] < 3:
            raise ValueError("子职与职业或等级不符")
    for key, v in values.items():
        e = content.get(v["entry_id"])
        if "retrained_at_level" in v and (
            type(v["retrained_at_level"]) is not int
            or not v["level"] <= v["retrained_at_level"] <= s["level"]
        ):
            raise ValueError("战斗风格更换等级无效")
        if (
            e["kind"] not in ("feat", "subclass")
            or type(v["level"]) is not int
            or not 1 <= v["level"] <= s["level"]
        ):
            raise ValueError("成长选择的条目或等级无效")


def style_retraining(c):
    s = c["dnd"]
    old = s.get("rule_selections", {}).get("fighting-style")
    pending = s.get("level_confirmation")
    if (
        s["class_id"] != "fighter"
        or not s.get("detailed_rules")
        or not old
        or not pending
        or pending["from_level"] >= s["level"]
        or old.get("retrained_at_level", old["level"]) >= s["level"]
    ):
        return None
    owned = {
        v["entry_id"] for k, v in s["rule_selections"].items() if k != "fighting-style"
    }
    return dict(
        level=s["level"],
        current=old.get("name") or content.get(old["entry_id"])["name"],
        options=[
            dict(id=e["id"], name=e["name"])
            for e in content.entries().values()
            if e["kind"] == "feat"
            and e.get("category") == "fighting"
            and e["id"] not in owned
            and e["id"] != old["entry_id"]
        ],
    )


def replace_style(room, c, cmd):
    from . import dnd2024 as dnd

    if dnd.active(room):
        raise ValueError("战斗中不能更换战斗风格")
    if not style_retraining(c):
        raise ValueError("仅在获得战士等级且尚未确认升级时，可以更换一次原有战斗风格")
    entry = content.get(cmd.get("entry_id"))
    if entry.get("category") != "fighting":
        raise ValueError("必须选择另一项战斗风格")
    if entry["id"] == c["dnd"]["rule_selections"]["fighting-style"]["entry_id"]:
        raise ValueError("请选择不同的风格，或保留当前风格并确认升级")
    old = c["dnd"]["rule_selections"].pop("fighting-style")
    try:
        select(room, c, dict(choice_id="fighting-style", entry_id=entry["id"]))
        c["dnd"]["rule_selections"]["fighting-style"]["retrained_at_level"] = c["dnd"][
            "level"
        ]
    except Exception:
        c["dnd"]["rule_selections"]["fighting-style"] = old
        raise
    return state(c)


def mastery_training(c):
    sheet = c["dnd"]
    if sheet["class_id"] not in {"barbarian", "fighter", "paladin", "ranger", "rogue"}:
        return None
    from .martial_training import mastery_limit

    limit = mastery_limit({}, c)
    options = {
        key: weapon for key, weapon in cat.WEAPONS.items()
        if weapon.get("mastery") and weapon_proficient(sheet, weapon)
        and (sheet["class_id"] != "barbarian" or "ammunition" not in weapon["properties"])
    }
    selected = [key for key in sheet.get("learned_masteries", sheet["masteries"]) if key in options]
    return dict(
        limit=limit,
        selected=selected,
        missing=max(0, limit - len(selected)),
        initial=bool(sheet.get("creation_training")),
        can_replace=bool(c["dnd"].get("mastery_retrain_available")),
        options=[
            dict(id=k, name=w["name"], mastery=w["mastery"])
            for k, w in options.items()
        ],
    )


def select_masteries(room, c, cmd):
    from . import dnd2024 as dnd

    if dnd.active(room):
        raise ValueError("战斗中不能更换武器精通")
    training = mastery_training(c)
    if not training:
        raise ValueError("该角色没有职业武器精通额度")
    selected = cmd.get("masteries")
    options = {w["id"] for w in training["options"]}
    old = set(training["selected"])
    if (
        not isinstance(selected, list)
        or any(not isinstance(w, str) or w not in options for w in selected)
        or len(set(selected)) != len(selected)
        or len(selected) != training["limit"]
    ):
        raise ValueError("请选择足额且不重复的合法武器精通")
    new = set(selected)
    if new == old:
        raise ValueError("武器精通没有变化")
    if not training["initial"] and (removed := old - new):
        if not (
            training["can_replace"]
            and len(removed) == 1
            and len(new - old) <= training["missing"] + 1
        ):
            raise ValueError("每次长休后只能更换一种已选武器精通；升级仅补充新增额度")
        c["dnd"]["mastery_retrain_available"] = False
    c["dnd"]["learned_masteries"] = list(selected)
    if c["dnd"].get("inventory_version") == 1:
        from .inventory import sync

        sync(room, c)
    else:
        c["dnd"]["masteries"] = [w for w in selected if w in c["dnd"]["weapons"]]
    emit(
        room,
        "system",
        c["name"]
        + " 更新武器精通："
        + "、".join(cat.WEAPONS[k]["name"] for k in selected),
        character_id=c["id"],
    )
    return state(c)


def background_feat(sheet):
    if name := cat.BACKGROUNDS.get(sheet.get("background"), {}).get("feat"):
        return "feat:" + name.split(" (", 1)[0].lower().replace(" ", "-")


def feat_ids(sheet):
    feats = {
        selection["entry_id"]
        for selection in sheet.get("rule_selections", {}).values()
        if selection.get("entry_id", "").startswith("feat:")
    }
    if entry := background_feat(sheet):
        feats.add(entry)
    return feats


def armor_training(sheet):
    cls = sheet["class_id"]
    feats = feat_ids(sheet)
    armor = cat.CLASSES[cls]["armor"]
    trained = set()
    if armor in {"light", "medium", "heavy"} or "feat:lightly-armored" in feats:
        trained.add("light")
    if (
        armor in {"medium", "heavy"} or "feat:moderately-armored" in feats
        or cls == "druid" and sheet.get("druid_order") == "warden"
        or cls == "bard" and sheet.get("subclass") in {"valor", "college-of-valor"}
    ):
        trained.add("medium")
    if armor == "heavy" or "feat:heavily-armored" in feats or (
        cls == "cleric" and sheet.get("cleric_order") == "protector"
    ):
        trained.add("heavy")
    if cls in {"barbarian", "cleric", "druid", "fighter", "paladin", "ranger"} or (
        "feat:lightly-armored" in feats
        or cls == "bard" and sheet.get("subclass") in {"valor", "college-of-valor"}
    ):
        trained.add("shield")
    return trained


def martial_training(sheet):
    cls = sheet["class_id"]
    return (
        cat.CLASSES[cls]["martial"]
        or "feat:martial-weapon-training" in feat_ids(sheet)
        or cls == "cleric" and sheet.get("cleric_order") == "protector"
        or cls == "druid" and sheet.get("druid_order") == "warden"
        or cls == "bard" and sheet.get("subclass") in {"valor", "college-of-valor"}
    )


def weapon_proficient(sheet, weapon):
    return (
        not weapon["martial"] or martial_training(sheet)
        or sheet["class_id"] == "rogue" and bool({"light", "finesse"}.intersection(weapon["properties"]))
        or sheet["class_id"] == "monk" and "light" in weapon["properties"] and "ranged" not in weapon["properties"]
    )


