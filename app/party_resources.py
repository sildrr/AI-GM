"""Party-sheet resources shared by narrative play and the combat_v2 adapter."""

from dataclasses import dataclass

from . import class_abilities, dnd2024 as dnd, rule_runtime
from .character_loadout import circle_name
from .combat_v2.druid import ARCHDRUID_SLOT, MOON_STEP, OMEN, RESURGENCE_SLOT
from .combat_v2.druid_traits import NATURAL_RECOVERY, STAR_MAP, WILD_SHAPE
from .store import emit

DIVINE_INTERVENTION = "cleric.divine_intervention"
CONTACT_PATRON = "warlock.contact_patron"
MAGICAL_CUNNING = "warlock.magical_cunning"
PSYCHIC_WHISPERS = "rogue.soulknife.psychic_whispers"
SOULKNIFE_DICE = "rogue.soulknife.psionic_energy"
LAND_RECOVERY = "druid.land.recover_slots"


@dataclass(frozen=True)
class Pool:
    id: str
    name: str
    maximum: int
    on_short: int = 0


def _free_cast_name(feat, spell):
    from .character_loadout import spells
    from .rules_content import entries

    entry = entries().get("feat:" + feat)
    if feat == "ritual-caster" or not entry:
        return "专长免费施法"
    row = spells()[spell]
    return f"{entry['name']} · {row.get('name_zh') or row['name']}"


def pools(c):
    from .character_rules import feat_ids
    from .feat_choices import spell_grants, spell_payment
    from .character_loadout import spells
    from .combat_v2.feats import FATE, GUARDED_MIND, LUCKY, RECOVERY, RECOVERY_DICE

    sheet = c["dnd"]
    cls, level, sub = sheet["class_id"], sheet["level"], sheet.get("subclass")
    wis = max(1, dnd.modifier(sheet["abilities"]["wis"]))
    result = []
    feats = feat_ids(sheet)
    feat_payments = {
        spell_payment(feat, spell): (feat, spell)
        for feat, spell, _ in spell_grants(sheet) if spells()[spell]["level"]
    }
    result.extend(
        Pool(key, _free_cast_name(*feat_payments[key]), 1) for key in sorted(feat_payments)
    )
    if "feat:lucky" in feats:
        result.append(Pool(LUCKY, "幸运点", dnd.pb(level)))
    if "feat:mage-slayer" in feats:
        result.append(Pool(GUARDED_MIND, "审慎护心", 1, 1))
    if "feat:boon-of-fate" in feats:
        result.append(Pool(FATE, "时来运转", 1, 1))
    if "feat:boon-of-recovery" in feats:
        result.extend((Pool(RECOVERY, "背水一战", 1), Pool(RECOVERY_DICE, "重获生机", 10)))
    if cls == "ranger":
        from .combat_v2.ranger import pools as ranger_pools

        result.extend(Pool(*args) for args in ranger_pools(sub, level, wis))
    if cls == "druid":
        if level >= 2:
            result.append(
                Pool(
                    WILD_SHAPE,
                    "荒野形态",
                    4 if level >= 17 else 3 if level >= 6 else 2,
                    1,
                )
            )
        if level >= 5:
            result.append(Pool(RESURGENCE_SLOT, "野性复苏 · 转换法术位", 1))
        if level >= 20:
            result.append(Pool(ARCHDRUID_SLOT, "自然术使", 1))
        if circle_name(sheet) == "land" and level >= 6:
            result.extend(
                (
                    Pool(NATURAL_RECOVERY, "自然恢复 · 免法术位施法", 1),
                    Pool(LAND_RECOVERY, "自然恢复 · 恢复法术位", 1),
                )
            )
        if circle_name(sheet) == "moon" and level >= 10:
            result.append(Pool(MOON_STEP, "月光飞步", wis))
        if circle_name(sheet) == "stars" and level >= 3:
            result.append(Pool(STAR_MAP, "星图 · 免法术位光导箭", wis))
            if level >= 6:
                result.append(Pool(OMEN, "宇宙预兆", wis))
    if cls == "cleric":
        from .combat_v2.cleric import pools as cleric_pools

        result.extend(
            Pool(*record)
            for record in cleric_pools(
                sub, level, dnd.modifier(sheet["abilities"]["wis"])
            )
        )
        if level >= 10:
            result.append(
                Pool(
                    DIVINE_INTERVENTION,
                    "神圣干预",
                    0 if sheet.get("cleric_wish_lockout") else 1,
                )
            )
    if cls == "bard":
        from .combat_v2.bard import pools as bard_pools

        result.extend(
            Pool(*args)
            for args in bard_pools(sub, level, dnd.modifier(sheet["abilities"]["cha"]))
        )
    if cls == "barbarian":
        from .combat_v2.barbarian import pools as barbarian_pools

        result.extend(Pool(*args) for args in barbarian_pools(sub, level))
    if cls == "monk":
        from .combat_v2.monk import pools as monk_pools

        score = sheet["abilities"]["wis"]
        monk_wisdom = dnd.modifier(min(25, score + 4) if level >= 20 else score)
        result.extend(Pool(*args) for args in monk_pools(sub, level, monk_wisdom))
    if cls == "sorcerer":
        from .combat_v2.sorcerer import pools as sorcerer_pools

        result.extend(
            Pool(*args)
            for args in sorcerer_pools(
                sub, level, dnd.modifier(sheet["abilities"]["cha"])
            )
        )
    if cls == "paladin":
        from .combat_v2.paladin import pools as paladin_pools

        result.extend(
            Pool(*record)
            for record in paladin_pools(
                sub, level, dnd.modifier(sheet["abilities"]["cha"])
            )
        )
    if cls == "warlock":
        from .combat_v2.warlock import ARCANUM, DEPTHS, PROTECTORS, TOME
        from .combat_v2.warlock_patrons import patron_name, pools as warlock_pools
        from .character_loadout import spells, warlock_fixed_spells

        selected = sheet.get("warlock_invocations") or {}
        result.extend(
            Pool(*record)
            for record in warlock_pools(
                sub, level, dnd.modifier(sheet["abilities"]["cha"])
            )
        )
        if level >= 9 and PROTECTORS in selected and TOME in selected:
            result.append(Pool(PROTECTORS, "守护馈赠", 1))
        if level >= 5 and DEPTHS in selected:
            result.append(Pool(DEPTHS, "深海赠礼 · 水下呼吸", 1))
        fixed = warlock_fixed_spells(sheet)
        for key in set(sheet.get("warlock_arcanum", [])) & fixed:
            if 6 <= spells()[key]["level"] <= 9:
                result.append(
                    Pool(
                        ARCANUM + "spell." + key,
                        "玄奥秘法 · "
                        + (spells()[key].get("name_zh") or spells()[key]["name"]),
                        1,
                    )
                )
        if level >= 9:
            result.append(Pool(CONTACT_PATRON, "联络宗主", 1))
        if level >= 2:
            result.append(Pool(MAGICAL_CUNNING, "秘法回流", 1))
        if level >= 3 and patron_name(sub) == "celestial":
            result.append(
                Pool("warlock.celestial.healing_light", "治愈之光", level + 1)
            )
    if cls == "rogue":
        from .combat_v2.rogue import pools as rogue_pools
        from .combat_v2.rogue_paths import pools as path_pools

        result.extend(Pool(*args) for args in rogue_pools(level))
        result.extend(Pool(*args) for args in path_pools(sub, level))
    if cls == "rogue" and level >= 3 and sub == "soulknife":
        count = (
            4
            if level < 5
            else 6 if level < 9 else 8 if level < 13 else 10 if level < 17 else 12
        )
        result.extend(
            (
                Pool(PSYCHIC_WHISPERS, "心灵低语 · 免费次数", 1),
                Pool(SOULKNIFE_DICE, "魂刃灵能骰", count, 1),
            )
        )
    return {pool.id: pool for pool in result}


def left(c, key):
    pool = pools(c).get(key)
    if not pool:
        return 0
    sheet = c["dnd"]
    counts = sheet["resources"]
    old_top = sheet.get("ability_resource_max", {}).get(key, pool.maximum)
    return min(
        pool.maximum,
        max(0, counts.get(key, pool.maximum) + max(0, pool.maximum - old_top)),
    )


def set_count(c, key, value):
    maximum = pools(c)[key].maximum
    if type(value) is not int or value < 0:
        raise ValueError("职业资源不足")
    sheet = c["dnd"]
    # The combat kernel can temporarily create resources outside normal limits.
    sheet["resources"][key] = value
    sheet.setdefault("ability_resource_max", {})[key] = maximum


def spend(c, key):
    set_count(c, key, left(c, key) - 1)


def grant_celestial_resilience(room, c):
    from .combat_v2.warlock_patrons import patron_name

    sheet = c["dnd"]
    rank = sheet["level"]
    if (
        sheet["class_id"] != "warlock"
        or rank < 10
        or patron_name(sheet.get("subclass")) != "celestial"
    ):
        return
    cha = dnd.modifier(sheet["abilities"]["cha"])
    sheet["temp_hp"] = max(sheet["temp_hp"], rank + cha)
    selected = set(sheet.get("warlock_resilience_allies", [])[:5])
    for ally in room["characters"]:
        if ally is not c and ally["id"] in selected and ally["hp"]:
            ally["dnd"]["temp_hp"] = max(ally["dnd"]["temp_hp"], rank // 2 + cha)


def recover(room, c, kind):
    sheet = c["dnd"]
    if sheet["class_id"] == "barbarian":
        sheet.pop("barbarian_relentless_uses", None)
    if kind == "long":
        sheet.pop("sorcerer_created_slots", None)
        sheet.pop("sorcerer_bastions", None)
    if kind == "short" and sheet["class_id"] == "sorcerer":
        from .combat_v2.sorcerer import POINTS, RESTORATION

        rank = sheet["level"]
        if rank >= 5 and left(c, RESTORATION) and left(c, POINTS) < rank:
            restored = min(rank - left(c, POINTS), rank // 2)
            set_count(c, POINTS, left(c, POINTS) + restored)
            spend(c, RESTORATION)
            emit(
                room,
                "rules",
                f"{c['name']} 通过术法复苏恢复 {restored} 点术法点",
                c["name"],
            )
    if kind == "long" and sheet.get("cleric_wish_lockout"):
        sheet["cleric_wish_lockout"] -= 1
    if sheet["class_id"] == "wizard":
        from .combat_v2.wizard import (
            ILLUSORY_SELF,
            OVERCHANNEL,
            THIRD_EYE,
            signature_pool,
        )
        from .combat_v2.spell_summons import SUMMONS
        from .combat_v2.wizard import PHANTASMAL

        keys = [ILLUSORY_SELF, THIRD_EYE]
        keys.extend(
            signature_pool("spell." + key)
            for key in sheet.get("wizard_signature_spells", [])
        )
        if kind == "long":
            keys.extend([OVERCHANNEL, *(f"{PHANTASMAL}:{key}" for key in SUMMONS)])
            if sheet.get("subclass") == "diviner" and sheet["level"] >= 3:
                from . import rules

                sheet["wizard_portent"] = [
                    rules.roll("1d20")["total"]
                    for _ in range(3 if sheet["level"] >= 14 else 2)
                ]
                emit(
                    room,
                    "rules",
                    f"{c['name']} 的预兆骰已刷新",
                    c["name"],
                    audience=f"character:{c['id']}",
                    character_id=c["id"],
                    portent=sheet["wizard_portent"],
                )
        for key in keys:
            sheet["resources"].pop(key, None)
    for key, pool in pools(c).items():
        value = (
            pool.maximum
            if kind == "long"
            else min(pool.maximum, left(c, key) + pool.on_short)
        )
        set_count(c, key, value)
    if kind == "long" and OMEN in pools(c):
        from . import rules

        if sheet.get("star_map_held", True):
            rolled = rules.roll("1d6")
            omen = "weal" if rolled["total"] % 2 == 0 else "woe"
            sheet["star_omen"] = omen
            emit(
                room,
                "dice",
                f"{c['name']} 的宇宙预兆 · {'吉兆' if omen == 'weal' else '凶兆'}",
                c["name"],
                result=rolled,
                character_id=c["id"],
            )
        else:
            sheet.pop("star_omen", None)


# Rest recovery for the class counters that predate the rule library.
LEGACY_RECOVERY = {
    "second_wind": 1,
    "action_surge": "full",
    "rage": 1,
    "focus": "full",
    "channel_divinity": 1,
    "arcane_recovery": 0,
    "indomitable": 0,
    "warding_flare": 0,
    "know_your_enemy": 0,
}


def _recovery(short):
    """How a resource comes back: ``short`` is "full", a count, or 0 (long rest only)."""
    return dict(short=short, long=True)


def _library_recovery(resource):
    short = 0
    for rule in resource.recoveries:
        if rule.event != "short_rest":
            continue
        if rule.mode == "fill":
            return _recovery("full")
        amount = getattr(rule.amount, "value", None)
        short = amount if isinstance(amount, int) else 1
    return _recovery(short)


def display(room, c):
    sheet = c["dnd"]
    results = {
        key: dict(
            id=key,
            name=pool.name,
            remaining=left(c, key),
            maximum=pool.maximum,
            recovery=_recovery(
                "full" if pool.on_short >= pool.maximum > 0 else pool.on_short
            ),
        )
        for key, pool in pools(c).items()
    }
    library = rule_runtime.library()
    for identifier, binding in library.resource_bindings.items():
        key = binding.get("key")
        if (
            binding["kind"] == "counter"
            and key not in results
            and rule_runtime.owned_resource(c, key, library)
        ):
            _, remaining, maximum = rule_runtime.counter_info(
                room, c, identifier, library
            )
            results[key] = dict(
                id=key,
                name=library.resources[identifier].name,
                remaining=remaining,
                maximum=maximum,
                recovery=_library_recovery(library.resources[identifier]),
            )
    names = {
        "second_wind": "回气",
        "action_surge": "动作如潮",
        "rage": "狂暴",
        "focus": "专注点",
        "channel_divinity": "引导神力",
        "arcane_recovery": "奥术回想",
        "indomitable": "不屈",
        "warding_flare": "守御闪光",
        "know_your_enemy": "料敌机先",
    }
    for key, name in names.items():
        if key in results:
            continue
        top = class_abilities.maximum(c, key) or dnd.resource_max(sheet, key)
        if top:
            remaining = (
                class_abilities.remaining(c, key)
                if class_abilities.maximum(c, key)
                else sheet["resources"].get(key, top)
            )
            results[key] = dict(
                id=key,
                name=name,
                remaining=remaining,
                maximum=top,
                recovery=_recovery(LEGACY_RECOVERY.get(key, 0)),
            )
    return list(results.values())


def recovery_choices(c):
    sheet = c["dnd"]
    cls = sheet["class_id"]
    if sheet.get("rest_preparation_kind") != "short" or not sheet.get(
        "rest_preparation"
    ):
        return None
    if (
        cls == "wizard"
        and sheet.get("arcane_recovery_window")
        and class_abilities.remaining(c, "arcane_recovery")
    ):
        key, name = "arcane_recovery", "奥术回想"
    elif left(c, LAND_RECOVERY):
        key, name = LAND_RECOVERY, "自然恢复"
    else:
        return None
    limit = (sheet["level"] + 1) // 2
    slots = {
        rank: value["max"] - value["remaining"]
        for rank, value in sheet["slots"].items()
        if int(rank) <= min(5, limit) and value["max"] > value["remaining"]
    }
    return dict(id=key, name=name, limit=limit, slots=slots) if slots else None


def recover_slots(room, c, rest_id, ranks):
    sheet = c["dnd"]
    choice = recovery_choices(c)
    if not choice or rest_id != sheet.get("rest_preparation"):
        raise ValueError("当前无法在短休后恢复额外法术位")
    from collections import Counter

    counts = Counter(str(rank) for rank in ranks)
    if (
        not ranks
        or sum(ranks) > choice["limit"]
        or any(count > choice["slots"].get(rank, 0) for rank, count in counts.items())
    ):
        raise ValueError("所选法术位超出恢复额度或尚未消耗")
    for rank, count in counts.items():
        sheet["slots"][rank]["remaining"] += count
    if choice["id"] == "arcane_recovery":
        sheet["resources"]["arcane_recovery"] = 0
        sheet.pop("arcane_recovery_window", None)
    else:
        spend(c, LAND_RECOVERY)
    emit(
        room,
        "rules",
        f"{c['name']} 使用{choice['name']}恢复法术位 "
        + "、".join(f"{rank}环×{count}" for rank, count in counts.items()),
        c["name"],
        character_id=c["id"],
    )
