"""Canonical creature categories; unidentified NPCs are never assumed humanoid."""

CREATURE_TYPES = (
    "aberration", "beast", "celestial", "construct", "dragon", "elemental",
    "fey", "fiend", "giant", "humanoid", "monstrosity", "ooze", "plant", "undead",
)


def category(actor):
    sheet = actor["dnd"]
    return sheet.get("creature_type", "unknown" if sheet.get("npc") else "humanoid")


def validate(value):
    if value not in (*CREATURE_TYPES, "unknown"):
        raise ValueError("生物类型无效；必须使用标准生物类别或unknown")
    return value
