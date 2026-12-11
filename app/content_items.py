"""Extend inventory definitions from curated source records, without inventing effects."""

import copy
import re
from . import rules_content


def extend(definitions, cat):
    existing = {d["name"]: d for d in definitions.values()}
    for e in rules_content.entries().values():
        if e["kind"] not in ("gear", "magic_item"):
            continue
        if e.get("reference_only"):
            continue
        original = existing.get(e["name"])
        if original:
            original.update(
                rules_id=e["id"],
                rules_source=e["source"],
                description=e["text"][:800],
                english_name=e.get("english_name", ""),
            )
            continue
        key = e["key"]
        header = e.get("header", "")
        magic = e["kind"] == "magic_item"
        kind = "gear"
        slots = []
        icon = "package"
        for token, k, slot, ico in [
            ("药水", "potion", None, "potion"),
            ("卷轴", "scroll", None, "scroll"),
            ("戒指", "magic", "accessory_1", "gem"),
            ("披风", "magic", "cloak", "gem"),
            ("靴", "magic", "feet", "gem"),
            ("手套", "magic", "hands", "gem"),
            ("护符", "magic", "neck", "gem"),
            ("头", "magic", "head", "gem"),
        ]:
            if token in e["name"] or token in header:
                kind = k
                slots = [slot] if slot else []
                icon = ico
                break
        if magic and kind == "gear":
            kind = "magic"
            slots = ["accessory_1"] if "奇物" in header else []
        price = e.get("base_price_cp")
        definitions[key] = dict(
            id=key,
            name=e["name"],
            english_name=e.get("english_name", ""),
            kind=kind,
            base_price_cp=price,
            unit_weight_g=e.get("unit_weight_g", 0),
            unit_bulk=1000,
            stack_max=20 if kind in ("potion", "scroll") else 1,
            icon=icon,
            equipment_slots=slots,
            tradeable=price is not None,
            requires_attunement=e.get("requires_attunement", False),
            description=e["text"][:800],
            rules_id=e["id"],
            rules_source=e["source"],
            rarity=e.get("rarity"),
            effects_status="dm_ruling",
            attunement_requirement=e.get("attunement_requirement", ""),
            weight_unknown=e.get("weight_unknown", False),
            price_basis=e.get("price_basis", "source"),
            abstract_variant=e.get("variant", False)
            or (
                e.get("english_name") == "Shield"
                and bool(re.search(r"\+\d+", e["name"]))
            ),
        )
    # PHB 2024 component pouches supply free, nonconsumed materials with a free hand.
    for item in definitions.values():
        if item.get("rules_id") == "gear:phb-f40c9eecac07":
            item["tags"] = sorted(set(item.get("tags", [])) | {"component_pouch"})
        if item.get("rules_id") == "gear:phb-0655fb7b4b26":
            item["tags"] = sorted(set(item.get("tags", [])) | {"material.protection_evil_good"})
    # Unconditional, source-backed numeric magic items; attunement is checked during sync.
    for key in ["magic-ring-of-protection", "magic-cloak-of-protection"]:
        if key in definitions:
            definitions[key].update(
                passive_bonuses=dict(ac=1, saves=1), effects_status="automatic"
            )
    # Generic weapon/armor +N rules become concrete owned instances, never an untyped weapon.
    for bonus in [1, 2, 3]:
        source = next(
            (
                e
                for e in rules_content.entries().values()
                if e["kind"] == "magic_item"
                and re.search(r"Weapon", e["english_name"])
                and str(bonus) in e["english_name"]
                and "+" in e["english_name"]
            ),
            None,
        )
        if source:
            for base, w in list(cat.WEAPONS.items()):
                if w.get("magic_bonus"):
                    continue
                key = f"magic-weapon-{bonus}-{base}"
                d = copy.deepcopy(definitions[base])
                d.update(
                    id=key,
                    name=f"{d['name']} +{bonus}",
                    stack_max=1,
                    weapon_id=key,
                    description=source["text"][:800],
                    rules_id=source["id"],
                    rules_source=source["source"],
                    base_price_cp=(
                        source["base_price_cp"] + definitions[base]["base_price_cp"]
                        if source.get("base_price_cp") is not None
                        else None
                    ),
                    effects_status="automatic",
                )
                d["tradeable"] = d["base_price_cp"] is not None
                cat.WEAPONS[key] = copy.deepcopy(w) | dict(
                    id=key, name=d["name"], magic_bonus=bonus, base_weapon_id=base
                )
                d["weapon"] = cat.WEAPONS[key]
                definitions[key] = d
        source = next(
            (
                e
                for e in rules_content.entries().values()
                if e["kind"] == "magic_item"
                and re.search(r"Armor", e["english_name"])
                and str(bonus) in e["english_name"]
                and "+" in e["english_name"]
            ),
            None,
        )
        if source:
            for base in list(cat.ARMOR):
                if base == "none" or base not in definitions:
                    continue
                key = f"magic-armor-{bonus}-{base}"
                d = copy.deepcopy(definitions[base])
                d.update(
                    id=key,
                    name=f"{d['name']} +{bonus}",
                    stack_max=1,
                    description=source["text"][:800],
                    rules_id=source["id"],
                    rules_source=source["source"],
                    base_price_cp=(
                        source["base_price_cp"] + definitions[base]["base_price_cp"]
                        if source.get("base_price_cp") is not None
                        else None
                    ),
                    passive_bonuses=dict(ac=bonus),
                    effects_status="automatic",
                )
                d["tradeable"] = d["base_price_cp"] is not None
                definitions[key] = d

    for bonus in [1, 2, 3]:
        source = next(
            (
                e
                for e in rules_content.entries().values()
                if e["kind"] == "magic_item"
                and "Shield" in e["english_name"]
                and "+" in (e["english_name"] + e["name"])
                and str(bonus) in (e["english_name"] + e["name"])
            ),
            None,
        )
        if source:
            key = f"magic-shield-{bonus}"
            d = copy.deepcopy(definitions["shield"])
            d.update(
                id=key,
                name=f"盾牌 +{bonus}",
                stack_max=1,
                rules_id=source["id"],
                rules_source=source["source"],
                description=source["text"][:800],
                passive_bonuses=dict(ac=bonus),
                effects_status="automatic",
                base_price_cp=(
                    source["base_price_cp"] + definitions["shield"]["base_price_cp"]
                    if source.get("base_price_cp")
                    else None
                ),
            )
            d["tradeable"] = d["base_price_cp"] is not None
            definitions[key] = d
