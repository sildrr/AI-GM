"""SRD 5.2.1 data, independent of the legacy OTGM 2014 summaries."""

from functools import lru_cache
from pathlib import Path
import json, re

ROOT = Path(__file__).resolve().parent.parent / "rules/dnd2024"
ATTRIBUTION = "This work includes material from the System Reference Document 5.2.1 (“SRD 5.2.1”) by Wizards of the Coast LLC, available at https://www.dndbeyond.com/srd. The SRD 5.2.1 is licensed under the Creative Commons Attribution 4.0 International License, available at https://creativecommons.org/licenses/by/4.0/legalcode."


@lru_cache
def reference():
    return json.loads((ROOT / "reference.json").read_text())


PHB_SPELL_CLASSES = {
    "antipathy-sympathy": ["bard", "druid", "wizard"],
    "mordenkainen-s-sword": ["bard", "wizard"],
    "armor-of-agathys": ["warlock"],
    "arms-of-hadar": ["warlock"],
    "thunderous-smite": ["paladin"],
    "wrathful-smite": ["paladin"],
    "witch-bolt": ["sorcerer", "warlock", "wizard"],
    "arcane-vigor": ["sorcerer", "wizard"],
    "melf-s-acid-arrow": ["wizard"],
    "blindness-deafness": ["bard", "cleric", "sorcerer", "wizard"],
    "aura-of-purity": ["cleric", "paladin"],
    "aura-of-vitality": ["cleric", "druid", "paladin"],
    "blinding-smite": ["paladin"],
    "conjure-barrage": ["ranger"],
    "conjure-volley": ["ranger"],
    "crusader-s-mantle": ["paladin"],
    "destructive-wave": ["paladin"],
    "elemental-weapon": ["druid", "paladin", "ranger"],
    "evard-s-black-tentacles": ["wizard"],
    "fount-of-moonlight": ["bard", "druid"],
    "grasping-vine": ["druid", "ranger"],
    "hunger-of-hadar": ["warlock"],
    "lightning-arrow": ["ranger"],
    "power-word-fortify": ["bard", "cleric"],
    "staggering-smite": ["paladin"],
    "summon-aberration": ["warlock", "wizard"],
    "summon-construct": ["wizard"],
    "summon-elemental": ["druid", "ranger", "wizard"],
    "summon-fey": ["druid", "ranger", "warlock", "wizard"],
    "summon-undead": ["warlock", "wizard"],
    "swift-quiver": ["ranger"],
    "synaptic-static": ["bard", "sorcerer", "warlock", "wizard"],
    "banishing-smite": ["paladin"],
    "bigby-s-hand": ["sorcerer", "wizard"],
    "circle-of-power": ["cleric", "paladin", "wizard"],
    "jallarzi-s-storm-of-radiance": ["warlock", "wizard"],
    "steel-wind-strike": ["ranger", "wizard"],
    "summon-celestial": ["cleric", "paladin"],
    "summon-fiend": ["warlock", "wizard"],
    "otiluke-s-freezing-sphere": ["sorcerer", "wizard"],
    "yolande-s-regal-presence": ["bard", "wizard"],
}

SRD_SPELL_NAMES_ZH = {
    "acid-arrow": "马友夫强酸箭",
    "alarm": "警报术",
    "arcane-hand": "毕格比之手",
    "arcane-sword": "魔邓肯之剑",
    "arcanist-s-magic-aura": "涅斯图魔法灵光",
    "banishment": "放逐术",
    "black-tentacles": "艾伐黑触手",
    "daylight": "昼明术",
    "faithful-hound": "魔邓肯忠犬",
    "fear": "恐惧术",
    "floating-disk": "谭森浮碟术",
    "forbiddance": "禁制术",
    "freezing-sphere": "欧提路克冰封法球",
    "giant-insect": "巨虫术",
    "hideous-laughter": "塔莎狂笑术",
    "instant-summons": "卓姆吉瞬间召唤",
    "irresistible-dance": "奥图迷舞",
    "light": "光亮术",
    "magnificent-mansion": "魔邓肯豪宅术",
    "maze": "迷宫术",
    "private-sanctum": "魔邓肯私人密室",
    "resilient-sphere": "欧提路克弹力法球",
    "resistance": "抵抗术",
    "scrying": "探知术",
    "secret-chest": "李欧蒙秘藏箱",
    "slow": "缓慢术",
    "symbol": "徽记术",
    "telepathic-bond": "拉瑞心灵联结",
    "tiny-hut": "李欧蒙小屋",
}


def content_path():
    local = ROOT / "content.json"
    return local if local.is_file() else ROOT / "content.public.json"


@lru_cache
def spells():
    base = json.loads((ROOT / "spells.json").read_text())
    for spell in base:
        if name := SRD_SPELL_NAMES_ZH.get(spell["id"]):
            spell.setdefault("name_zh", name)
    path = content_path()
    if not path.exists():
        return base
    content = json.loads(path.read_text())["entries"]
    known = {sp["id"]: sp for sp in base}
    for e in content:
        if e["kind"] != "spell":
            continue
        key = e["key"]
        if key in known:
            known[key].update(
                name_zh=known[key].get("name_zh", e["name"]),
                text_zh=e["text"],
                rules_id=e["id"],
                rules_source=e["source"],
                classes_verified=True,
            )
        else:

            def field(label):
                match = re.search(r"\*\*" + label + r"[:：]\*\*\s*([^\n]+)", e["text"])
                return match[1] if match else ""

            timing = field("施法时间")
            distance = field("施法距离")
            duration = field("持续时间")
            rank = e["level"]
            classes = e.get("classes") or PHB_SPELL_CLASSES.get(key, [])
            sp = dict(
                id=key,
                name=e.get("english_name") or e["name"],
                name_zh=e["name"],
                level=rank,
                classes=list(classes),
                classes_verified=bool(classes),
                school="",
                casting_time=(
                    "Bonus Action"
                    if "附赠" in timing
                    else (
                        "Reaction"
                        if "反应" in timing
                        else "Action" if "动作" in timing else timing
                    )
                ),
                range=(
                    "Touch"
                    if "触碰" in distance or "触及" in distance
                    else (
                        "Self" if "自身" in distance else distance.replace("尺", "feet")
                    )
                ),
                duration=duration,
                concentration="专注" in duration,
                components=",".join(
                    v
                    for k, v in [("声音", "V"), ("姿势", "S"), ("材料", "M")]
                    if k in field("法术成分")
                ),
                text=e["text"],
                page=0,
                rules_id=e["id"],
                rules_source=e["source"],
            )
            known[key] = sp
    return list(known.values())


def search(query="", section="", limit=12):
    aliases = {
        "濒死": "Death Saving Throw",
        "休息": "Rest",
        "长休": "Long Rest",
        "短休": "Short Rest",
        "专注": "Concentration",
        "疲乏": "Exhaustion",
        "激励": "Heroic Inspiration",
        "精通": "Mastery",
        "施法": "Casting Spells",
        "法术": "Spell",
        "隐匿": "Hiding",
        "掩护": "Cover",
        "借机": "Opportunity Attack",
        "擒抱": "Grappled",
        "附魔": "Magic Items",
        "火球": "Fireball",
        "魔法飞弹": "Magic Missile",
        "治疗真言": "Healing Word",
        "疗伤": "Cure Wounds",
    }
    aliases.update({v[1]: k.replace("-", " ") for k, v in SKILLS.items()})
    aliases.update({v["name"]: k for k, v in CLASSES.items()})
    aliases.update(
        {
            "武器精通": "Mastery",
            "死亡豁免": "Death Saving Throw",
            "英勇激励": "Heroic Inspiration",
        }
    )
    q = aliases.get(query.strip(), query.strip()).lower()
    terms = q.split()
    candidates = []
    for p in reference()["pages"]:
        if section and p["section"] != section:
            continue
        text = p["text"]
        lower = text.lower()
        if terms and not all(t in lower for t in terms):
            continue
        score = sum(lower.count(t) for t in terms) if terms else 0
        pos = lower.find(q) if q else 0
        snippet = text[max(0, pos - 100) : max(0, pos - 100) + 900]
        candidates.append(
            dict(
                page=p["page"],
                section=p["section"],
                label=p["section_label"],
                snippet=snippet,
                score=score,
            )
        )
    return sorted(candidates, key=lambda p: (-p["score"], p["page"]))[:limit]


ABILITIES = {
    "str": "力量",
    "dex": "敏捷",
    "con": "体质",
    "int": "智力",
    "wis": "感知",
    "cha": "魅力",
}
SKILLS = {
    "athletics": ("str", "运动"),
    "acrobatics": ("dex", "杂技"),
    "sleight-of-hand": ("dex", "巧手"),
    "stealth": ("dex", "隐匿"),
    "arcana": ("int", "奥秘"),
    "history": ("int", "历史"),
    "investigation": ("int", "调查"),
    "nature": ("int", "自然"),
    "religion": ("int", "宗教"),
    "animal-handling": ("wis", "驯兽"),
    "insight": ("wis", "洞悉"),
    "medicine": ("wis", "医药"),
    "perception": ("wis", "察觉"),
    "survival": ("wis", "求生"),
    "deception": ("cha", "欺瞒"),
    "intimidation": ("cha", "威吓"),
    "performance": ("cha", "表演"),
    "persuasion": ("cha", "游说"),
}
# Hit die, primary ability, saving throw proficiencies, armor training, martial weapons.
CLASS_ROWS = [
    ("barbarian", "野蛮人", 12, "str", ["str", "con"], "medium", True),
    ("bard", "吟游诗人", 8, "cha", ["dex", "cha"], "light", False),
    ("cleric", "牧师", 8, "wis", ["wis", "cha"], "medium", False),
    ("druid", "德鲁伊", 8, "wis", ["int", "wis"], "light", False),
    ("fighter", "战士", 10, "str", ["str", "con"], "heavy", True),
    ("monk", "武僧", 8, "dex", ["str", "dex"], "none", False),
    ("paladin", "圣武士", 10, "cha", ["wis", "cha"], "heavy", True),
    ("ranger", "游侠", 10, "wis", ["str", "dex"], "medium", True),
    ("rogue", "游荡者", 8, "dex", ["dex", "int"], "light", False),
    ("sorcerer", "术士", 6, "cha", ["con", "cha"], "none", False),
    ("warlock", "邪术师", 8, "cha", ["wis", "cha"], "light", False),
    ("wizard", "法师", 6, "int", ["int", "wis"], "none", False),
]
CLASSES = {
    r[0]: dict(
        id=r[0],
        name=r[1],
        hit_die=r[2],
        primary=r[3],
        saves=r[4],
        armor=r[5],
        martial=r[6],
    )
    for r in CLASS_ROWS
}
SPECIES = {
    "human": "人类",
    "elf": "精灵",
    "dwarf": "矮人",
    "halfling": "半身人",
    "dragonborn": "龙裔",
    "gnome": "侏儒",
    "goliath": "歌利亚",
    "orc": "兽人",
    "tiefling": "提夫林",
}
BACKGROUNDS = {
    "acolyte": {
        "name": "侍僧",
        "abilities": ["int", "wis", "cha"],
        "skills": ["insight", "religion"],
        "feat": "Magic Initiate (Cleric)",
    },
    "criminal": {
        "name": "罪犯",
        "abilities": ["dex", "con", "int"],
        "skills": ["sleight-of-hand", "stealth"],
        "feat": "Alert",
    },
    "sage": {
        "name": "学者",
        "abilities": ["con", "int", "wis"],
        "skills": ["arcana", "history"],
        "feat": "Magic Initiate (Wizard)",
    },
    "soldier": {
        "name": "士兵",
        "abilities": ["str", "dex", "con"],
        "skills": ["athletics", "intimidation"],
        "feat": "Savage Attacker",
    },
}
WEAPONS = {}

for background_id, name, abilities, skills, feat in [
    (
        "artisan",
        "工匠",
        ["str", "dex", "int"],
        ["investigation", "persuasion"],
        "Crafter",
    ),
    (
        "charlatan",
        "骗子",
        ["dex", "con", "cha"],
        ["deception", "sleight-of-hand"],
        "Skilled",
    ),
    (
        "entertainer",
        "艺人",
        ["str", "dex", "cha"],
        ["acrobatics", "performance"],
        "Musician",
    ),
    ("farmer", "农民", ["str", "con", "wis"], ["animal-handling", "nature"], "Tough"),
    ("guard", "警卫", ["str", "int", "wis"], ["athletics", "perception"], "Alert"),
    (
        "guide",
        "向导",
        ["dex", "con", "wis"],
        ["stealth", "survival"],
        "Magic Initiate (Druid)",
    ),
    ("hermit", "隐士", ["con", "wis", "cha"], ["medicine", "religion"], "Healer"),
    (
        "merchant",
        "商人",
        ["con", "int", "cha"],
        ["animal-handling", "persuasion"],
        "Lucky",
    ),
    ("noble", "贵族", ["str", "int", "cha"], ["history", "persuasion"], "Skilled"),
    (
        "sailor",
        "水手",
        ["str", "dex", "wis"],
        ["acrobatics", "perception"],
        "Tavern Brawler",
    ),
    (
        "scribe",
        "抄写员",
        ["dex", "int", "wis"],
        ["investigation", "perception"],
        "Skilled",
    ),
    ("wayfarer", "流浪者", ["dex", "wis", "cha"], ["insight", "stealth"], "Lucky"),
]:
    BACKGROUNDS[background_id] = dict(
        name=name,
        abilities=abilities,
        skills=skills,
        feat=feat,
        source="玩家手册（2024）·背景描述",
    )


def weapon(
    id,
    name,
    damage,
    type,
    mastery,
    properties="",
    range=(5, 5),
    martial=False,
    versatile=None,
):
    WEAPONS[id] = dict(
        id=id,
        name=name,
        damage=damage,
        damage_type=type,
        mastery=mastery,
        properties=properties.split(),
        range=list(range),
        martial=martial,
        versatile=versatile,
    )


for row in [
    ("club", "短棒", "1d4", "bludgeoning", "slow", "light"),
    ("dagger", "匕首", "1d4", "piercing", "nick", "finesse light thrown"),
    ("greatclub", "巨棒", "1d8", "bludgeoning", "push", "two-handed"),
    ("handaxe", "手斧", "1d6", "slashing", "vex", "light thrown"),
    ("javelin", "标枪", "1d6", "piercing", "slow", "thrown"),
    ("light-hammer", "轻锤", "1d4", "bludgeoning", "nick", "light thrown"),
    ("mace", "硬头锤", "1d6", "bludgeoning", "sap", ""),
    ("quarterstaff", "长棍", "1d6", "bludgeoning", "topple", ""),
    ("sickle", "镰刀", "1d4", "slashing", "nick", "light"),
    ("spear", "矛", "1d6", "piercing", "sap", "thrown"),
]:
    weapon(
        *row,
        range=(
            (30, 120)
            if row[0] == "javelin"
            else (20, 60) if "thrown" in row[5] else (5, 5)
        ),
        versatile="1d8" if row[0] in ("quarterstaff", "spear") else None
    )
for row in [
    (
        "light-crossbow",
        "轻弩",
        "1d8",
        "piercing",
        "slow",
        "ranged ammunition loading two-handed",
        (80, 320),
    ),
    (
        "shortbow",
        "短弓",
        "1d6",
        "piercing",
        "vex",
        "ranged ammunition two-handed",
        (80, 320),
    ),
    ("sling", "投石索", "1d4", "bludgeoning", "slow", "ranged ammunition", (30, 120)),
    ("dart", "飞镖", "1d4", "piercing", "vex", "ranged finesse thrown", (20, 60)),
]:
    weapon(*row)
for row in [
    ("battleaxe", "战斧", "1d8", "slashing", "topple", ""),
    ("flail", "链枷", "1d8", "bludgeoning", "sap", ""),
    ("glaive", "长柄刀", "1d10", "slashing", "graze", "heavy reach two-handed"),
    ("greataxe", "巨斧", "1d12", "slashing", "cleave", "heavy two-handed"),
    ("greatsword", "巨剑", "2d6", "slashing", "graze", "heavy two-handed"),
    ("halberd", "戟", "1d10", "slashing", "cleave", "heavy reach two-handed"),
    ("lance", "骑枪", "1d10", "piercing", "topple", "heavy reach two-handed"),
    ("longsword", "长剑", "1d8", "slashing", "sap", ""),
    ("maul", "巨锤", "2d6", "bludgeoning", "topple", "heavy two-handed"),
    ("morningstar", "钉头锤", "1d8", "piercing", "sap", ""),
    ("pike", "长矛", "1d10", "piercing", "push", "heavy reach two-handed"),
    ("rapier", "刺剑", "1d8", "piercing", "vex", "finesse"),
    ("scimitar", "弯刀", "1d6", "slashing", "nick", "finesse light"),
    ("shortsword", "短剑", "1d6", "piercing", "vex", "finesse light"),
    ("trident", "三叉戟", "1d8", "piercing", "topple", "thrown"),
    ("warhammer", "战锤", "1d8", "bludgeoning", "push", ""),
    ("war-pick", "战镐", "1d8", "piercing", "sap", ""),
    ("whip", "鞭", "1d4", "slashing", "slow", "finesse reach"),
]:
    weapon(
        *row,
        martial=True,
        range=(
            (20, 60)
            if row[0] == "trident"
            else (10, 10) if "reach" in row[5] else (5, 5)
        ),
        versatile=(
            "1d10"
            if row[0] in ("battleaxe", "longsword", "trident", "warhammer", "war-pick")
            else None
        )
    )
for row in [
    (
        "hand-crossbow",
        "手弩",
        "1d6",
        "piercing",
        "vex",
        "ranged ammunition light loading",
        (30, 120),
    ),
    (
        "heavy-crossbow",
        "重弩",
        "1d10",
        "piercing",
        "push",
        "ranged ammunition heavy loading two-handed",
        (100, 400),
    ),
    (
        "longbow",
        "长弓",
        "1d8",
        "piercing",
        "slow",
        "ranged ammunition heavy two-handed",
        (150, 600),
    ),
    ("blowgun", "吹管", "1", "piercing", "vex", "ranged ammunition loading", (25, 100)),
    (
        "musket",
        "火枪",
        "1d12",
        "piercing",
        "slow",
        "ranged ammunition loading two-handed",
        (40, 120),
    ),
    (
        "pistol",
        "手枪",
        "1d10",
        "piercing",
        "vex",
        "ranged ammunition loading",
        (30, 90),
    ),
]:
    weapon(*row, martial=True)
ARMOR = {
    "none": dict(name="无甲", base=10, dex=None, category="none"),
    "padded": dict(name="布甲", base=11, dex=None, category="light", stealth=True),
    "leather": dict(name="皮甲", base=11, dex=None, category="light"),
    "studded-leather": dict(name="镶钉皮甲", base=12, dex=None, category="light"),
    "hide": dict(name="兽皮甲", base=12, dex=2, category="medium"),
    "chain-shirt": dict(name="链甲衫", base=13, dex=2, category="medium"),
    "scale-mail": dict(name="鳞甲", base=14, dex=2, category="medium", stealth=True),
    "breastplate": dict(name="胸甲", base=14, dex=2, category="medium"),
    "half-plate": dict(
        name="半身板甲", base=15, dex=2, category="medium", stealth=True
    ),
    "ring-mail": dict(name="环甲", base=14, dex=0, category="heavy", stealth=True),
    "chain-mail": dict(name="锁甲", base=16, dex=0, category="heavy", stealth=True),
    "splint": dict(name="条板甲", base=17, dex=0, category="heavy", stealth=True),
    "plate": dict(name="板甲", base=18, dex=0, category="heavy", stealth=True),
}
CONDITIONS = [
    "blinded",
    "charmed",
    "deafened",
    "frightened",
    "grappled",
    "incapacitated",
    "invisible",
    "paralyzed",
    "petrified",
    "poisoned",
    "prone",
    "restrained",
    "stunned",
    "unconscious",
]
CONDITION_NAMES = dict(
    zip(
        CONDITIONS,
        [
            "目盲",
            "魅惑",
            "耳聋",
            "恐慌",
            "被擒抱",
            "失能",
            "隐形",
            "麻痹",
            "石化",
            "中毒",
            "倒地",
            "束缚",
            "震慑",
            "昏迷",
        ],
    )
)
FULL_SLOTS = [
    [2],
    [3],
    [4, 2],
    [4, 3],
    [4, 3, 2],
    [4, 3, 3],
    [4, 3, 3, 1],
    [4, 3, 3, 2],
    [4, 3, 3, 3, 1],
    [4, 3, 3, 3, 2],
    [4, 3, 3, 3, 2, 1],
    [4, 3, 3, 3, 2, 1],
    [4, 3, 3, 3, 2, 1, 1],
    [4, 3, 3, 3, 2, 1, 1],
    [4, 3, 3, 3, 2, 1, 1, 1],
    [4, 3, 3, 3, 2, 1, 1, 1],
    [4, 3, 3, 3, 2, 1, 1, 1, 1],
    [4, 3, 3, 3, 3, 1, 1, 1, 1],
    [4, 3, 3, 3, 3, 2, 1, 1, 1],
    [4, 3, 3, 3, 3, 2, 2, 1, 1],
]
XP = [
    0,
    300,
    900,
    2700,
    6500,
    14000,
    23000,
    34000,
    48000,
    64000,
    85000,
    100000,
    120000,
    140000,
    165000,
    195000,
    225000,
    265000,
    305000,
    355000,
]
CLASS_SKILLS = {
    "barbarian": [
        "animal-handling",
        "athletics",
        "intimidation",
        "nature",
        "perception",
        "survival",
    ],
    "bard": list(SKILLS),
    "cleric": ["history", "insight", "medicine", "persuasion", "religion"],
    "druid": [
        "animal-handling",
        "arcana",
        "insight",
        "medicine",
        "nature",
        "perception",
        "religion",
        "survival",
    ],
    "fighter": [
        "acrobatics",
        "animal-handling",
        "athletics",
        "history",
        "insight",
        "intimidation",
        "persuasion",
        "perception",
        "survival",
    ],
    "monk": ["acrobatics", "athletics", "history", "insight", "religion", "stealth"],
    "paladin": [
        "athletics",
        "insight",
        "intimidation",
        "medicine",
        "persuasion",
        "religion",
    ],
    "ranger": [
        "animal-handling",
        "athletics",
        "insight",
        "investigation",
        "nature",
        "perception",
        "stealth",
        "survival",
    ],
    "rogue": [
        "acrobatics",
        "athletics",
        "deception",
        "insight",
        "intimidation",
        "investigation",
        "perception",
        "persuasion",
        "sleight-of-hand",
        "stealth",
    ],
    "sorcerer": [
        "arcana",
        "deception",
        "insight",
        "intimidation",
        "persuasion",
        "religion",
    ],
    "warlock": [
        "arcana",
        "deception",
        "history",
        "intimidation",
        "investigation",
        "nature",
        "religion",
    ],
    "wizard": [
        "arcana",
        "history",
        "insight",
        "investigation",
        "medicine",
        "nature",
        "religion",
    ],
}
for k, v in CLASSES.items():
    v.update(
        skills=CLASS_SKILLS[k],
        skill_count=4 if k == "rogue" else 3 if k in ("bard", "ranger") else 2,
    )
