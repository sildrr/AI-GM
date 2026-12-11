"""Source-backed player rules, separate from GM-only adventure documents."""

import copy
import json
import re
from functools import lru_cache
from . import dnd_catalog as cat

CLASS_STYLES = {
    "feat:blessed-warrior": ("paladin", "受祝福的勇士", "Blessed Warrior"),
    "feat:druidic-warrior": ("ranger", "德鲁伊教战士", "Druidic Warrior"),
}


@lru_cache
def data():
    return json.loads((cat.ROOT / "content.json").read_text())


@lru_cache
def entries():
    from .content_names import FEATURE_NAMES

    names = {spell["rules_id"]: spell["name_zh"] for spell in cat.spells() if "rules_id" in spell}
    names.update(FEATURE_NAMES)
    return {
        entry["id"]: {**entry, "name": names[entry["id"]]}
        if entry["id"] in names
        else entry
        for entry in data()["entries"]
    }


def get(identifier):
    item = entries().get(identifier)
    if not item and identifier in CLASS_STYLES:
        cls, name, english = CLASS_STYLES[identifier]
        source = entries()[f"feature:{cls}-2-fighting-style"]
        item = dict(
            id=identifier, key=identifier.removeprefix("feat:"), kind="feat", category="fighting",
            name=name, english_name=english, class_id=cls, minimum_level=2,
            ability_points=0, ability_choices=[], prerequisites="", repeatable=False,
            text=source["text"], source=source["source"],
        )
    if not item:
        raise ValueError("规则条目不存在或来源尚未补齐")
    result = copy.deepcopy(item)
    from .class_abilities import coverage

    result["implementation"] = coverage(item)
    result["related_entry_summaries"] = [
        {
            k: entries()[identifier][k]
            for k in ("id", "name", "kind", "level")
            if k in entries()[identifier]
        }
        for identifier in item.get("related_entries", [])
        if identifier in entries()
    ]
    return result


def find(kind="", query="", class_id="", level=None):
    query = query.lower().strip()
    return [
        e
        for e in entries().values()
        if (not kind or e["kind"] == kind)
        and (not class_id or e.get("class_id") == class_id)
        and (level is None or e.get("level", 0) <= level)
        and (
            not query
            or query
            in (e["name"] + " " + e.get("english_name", "") + " " + e["key"]).lower()
        )
    ]


def summary(e):
    result = {k: v for k, v in e.items() if k != "text"}
    from .class_abilities import coverage

    result["implementation"] = coverage(e)
    if e["kind"] == "feat":
        paragraph = re.search(r"\*\*\*属性值提升[^\n]*\n?([^\n]*)", e["text"])
        result["ability_points"] = e.get(
            "ability_points",
            (2 if e["key"] == "ability-score-improvement" else 1 if paragraph else 0),
        )
        result["ability_choices"] = e.get(
            "ability_choices",
            (
                list(cat.ABILITIES)
                if e["key"] == "ability-score-improvement"
                else [
                    k
                    for k, v in cat.ABILITIES.items()
                    if paragraph and v in paragraph[0]
                ]
            ),
        )
    return result
