"""Shared item definitions. Prices are integer copper; mass is integer grams.
Equipment prices/weights and common consumables: SRD 5.2.1 pp.91–99.
Bulk is an application inventory abstraction, not an extra D&D rule.
"""

from . import dnd_catalog as cat

SLOTS = {
    "body": "护甲",
    "main_hand": "主手",
    "off_hand": "副手",
    "head": "头部",
    "neck": "颈部",
    "cloak": "披风",
    "hands": "手套",
    "feet": "鞋靴",
    "accessory_1": "饰品一",
    "accessory_2": "饰品二",
    "accessory_3": "饰品三",
}
DEFINITIONS = {}


def define(key, name, kind, price, lb=0, bulk=1000, stack=1, icon="package", **extra):
    DEFINITIONS[key] = dict(
        id=key,
        name=name,
        kind=kind,
        base_price_cp=price,
        unit_weight_g=round(lb * 453.59237),
        unit_bulk=bulk,
        stack_max=stack,
        icon=icon,
        equipment_slots=[],
        tradeable=price is not None,
        requires_attunement=False,
        **extra
    )


# Price in CP and weight in pounds, transcribed from the local SRD table.
WEAPON_VALUES = {
    "club": (10, 2),
    "dagger": (200, 1),
    "greatclub": (20, 10),
    "handaxe": (500, 2),
    "javelin": (50, 2),
    "light-hammer": (200, 2),
    "mace": (500, 4),
    "quarterstaff": (20, 4),
    "sickle": (100, 2),
    "spear": (100, 3),
    "dart": (5, 0.25),
    "light-crossbow": (2500, 5),
    "shortbow": (2500, 2),
    "sling": (10, 0),
    "battleaxe": (1000, 4),
    "flail": (1000, 2),
    "glaive": (2000, 6),
    "greataxe": (3000, 7),
    "greatsword": (5000, 6),
    "halberd": (2000, 6),
    "lance": (1000, 6),
    "longsword": (1500, 3),
    "maul": (1000, 10),
    "morningstar": (1500, 4),
    "pike": (500, 18),
    "rapier": (2500, 2),
    "scimitar": (2500, 3),
    "shortsword": (1000, 2),
    "trident": (500, 4),
    "warhammer": (1500, 5),
    "war-pick": (500, 2),
    "whip": (200, 3),
    "blowgun": (1000, 1),
    "hand-crossbow": (7500, 3),
    "heavy-crossbow": (5000, 18),
    "longbow": (5000, 2),
    "musket": (50000, 10),
    "pistol": (25000, 3),
}
for key, w in cat.WEAPONS.items():
    price, lb = WEAPON_VALUES[key]
    define(
        key,
        w["name"],
        "weapon",
        price,
        lb,
        bulk=3000 if "two-handed" in w["properties"] else 1500,
        stack=20,
        icon="swords",
        weapon_id=key,
    )
    DEFINITIONS[key]["equipment_slots"] = ["main_hand", "off_hand"]
    DEFINITIONS[key]["two_handed"] = "two-handed" in w["properties"]
    DEFINITIONS[key]["weapon"] = w
ARMOR_VALUES = {
    "padded": (500, 8),
    "leather": (1000, 10),
    "studded-leather": (4500, 13),
    "hide": (1000, 12),
    "chain-shirt": (5000, 20),
    "scale-mail": (5000, 45),
    "breastplate": (40000, 20),
    "half-plate": (75000, 40),
    "ring-mail": (3000, 40),
    "chain-mail": (7500, 55),
    "splint": (20000, 60),
    "plate": (150000, 65),
}
for key, (price, lb) in ARMOR_VALUES.items():
    define(
        key,
        cat.ARMOR[key]["name"],
        "armor",
        price,
        lb,
        bulk=12000,
        icon="shield",
        armor_id=key,
    )
    DEFINITIONS[key]["equipment_slots"] = ["body"]
    DEFINITIONS[key]["armor"] = cat.ARMOR[key]
    DEFINITIONS[key]["strength_min"] = {
        "chain-mail": 13,
        "splint": 15,
        "plate": 15,
    }.get(key, 0)
define("shield", "盾牌", "shield", 1000, 6, bulk=4000, icon="shield")
DEFINITIONS["shield"]["equipment_slots"] = ["off_hand"]
define("healers-kit", "医疗包", "gear", 500, lb=3)
define("poisoners-kit", "毒药工具", "gear", 5000, lb=2)
define("feat-poison", "毒师的毒药", "gear", None, stack=100)
define("cooks-utensils", "厨师工具", "gear", 100, lb=8)
define("cooking-ingredients", "食材", "gear", 10, stack=100)
define("chef-treat", "大厨的应急零嘴", "gear", None, stack=100)
for key, name, value in [
    ("cp", "铜币", 1),
    ("sp", "银币", 10),
    ("ep", "琥珀金币", 50),
    ("gp", "金币", 100),
    ("pp", "铂金币", 1000),
]:
    define(
        "coin-" + key,
        name,
        "currency",
        value,
        1 / 50,
        bulk=1,
        stack=10000,
        icon="coins",
        coin_value_cp=value,
    )
for key, name, price, lb, bulk, stack, icon in [
    ("arrow", "箭", 5, 0.05, 20, 100, "arrow"),
    ("bolt", "弩矢", 5, 0.075, 20, 100, "arrow"),
    ("rations", "口粮（一日）", 50, 2, 1000, 20, "food"),
    ("torch", "火把", 1, 1, 500, 20, "flame"),
    ("rope", "绳索", 100, 5, 2500, 5, "rope"),
    ("backpack", "背包", 200, 5, 3000, 1, "backpack"),
    ("waterskin", "水袋", 20, 5, 2000, 5, "bottle"),
]:
    define(key, name, "gear", price, lb, bulk=bulk, stack=stack, icon=icon)
define(
    "acid-vial", "酸液", "gear", 2500, 1, stack=20,
    use_effect="throw-save", use_cost="action", range_ft=20, saving_throw="dex",
    damage_type="acid", damage_dice=2, damage_sides=6,
)
define(
    "potion-of-healing",
    "治疗药水",
    "potion",
    5000,
    0.5,
    bulk=250,
    stack=20,
    icon="potion",
    use_effect="heal",
    heal_dice="2d4+2",
    use_cost="bonus",
    range_ft=5,
    description="附赠动作，恢复2d4+2点HP；可喂给5英尺内的生物。",
)
# Higher-tier prices are an explicit app economy policy; SRD supplies effects, not fixed sale prices.
for suffix, name, dice, price in [
    ("greater", "强效治疗药水", "4d4+4", 20000),
    ("superior", "超强治疗药水", "8d4+8", 200000),
    ("supreme", "至尊治疗药水", "10d4+20", 2000000),
]:
    define(
        "potion-of-healing-" + suffix,
        name,
        "potion",
        price,
        0.5,
        bulk=250,
        stack=20,
        icon="potion",
        use_effect="heal",
        heal_dice=dice,
        use_cost="bonus",
        range_ft=5,
        description="附赠动作，恢复" + dice + "点HP；高阶药水价格为本应用统一定价。",
    )
SUPPORTED = {
    "cure-wounds",
    "healing-word",
    "magic-missile",
    "fire-bolt",
    "ray-of-frost",
    "eldritch-blast",
    "guiding-bolt",
    "burning-hands",
    "sacred-flame",
    "bless",
}
from .battle_text import SPELLS

for spell in cat.spells():
    if spell["id"] in SUPPORTED and spell["level"] <= 1:
        define(
            "scroll-" + spell["id"],
            SPELLS[spell["id"]]["name"] + "卷轴",
            "scroll",
            3000 if spell["level"] == 0 else 5000,
            0,
            bulk=100,
            stack=20,
            icon="scroll",
            use_effect="scroll",
            spell_id=spell["id"],
            spell_level=spell["level"],
            use_cost=(
                "bonus"
                if spell["casting_time"].startswith("Bonus Action")
                else "action"
            ),
            range_ft=SPELLS[spell["id"]]["range_ft"],
            description="按法术正常施法时间使用；须在职业法术列表内，不消耗法术位。攻击加值+5，豁免DC13。",
        )

# The source-backed extension is generated offline; existing IDs and owned assets remain stable.
from .content_items import extend

extend(DEFINITIONS, cat)

# PHB 2024 Stoneskin consumes diamond dust worth at least 100 GP.
define("diamond-dust-100gp", "钻石尘（价值100GP）", "gear", 10000,
       tags=["material.diamond_dust"], weight_unknown=True,
       rules_id="spell:stoneskin", price_basis="spell_component_value",
       description="一份价值100GP的钻石尘，用于石肤术并作为耗材；未推定其重量。")
DEFINITIONS["diamond-dust-100gp"]["equipment_slots"] = ["main_hand", "off_hand"]

define("diamond-50gp", "钻石（价值50GP）", "gear", 5000,
       tags=["material.diamond"], weight_unknown=True,
       rules_id="spell:chromatic-orb", price_basis="spell_component_value",
       description="一颗价值50GP的钻石，用于繁彩球，不被法术消耗；未推定其重量。")
DEFINITIONS["diamond-50gp"]["equipment_slots"] = ["main_hand", "off_hand"]
