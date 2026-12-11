"""Executable 2024 class abilities. All costs and outcomes are server-owned.

Registry descriptions are concise implementation notes; source identities point to
our verified content index. Unsupported source entries never become executable.
"""

import math
from . import rules


def eligible(c, cls, level=1, subclass=None):
    s = c["dnd"]
    return (
        not s.get("npc")
        and s["class_id"] == cls
        and s["level"] >= level
        and (subclass is None or s.get("subclass") == subclass)
    )


def has(c, name):
    spec = PASSIVES.get(name)
    return bool(spec and eligible(c, *spec))


PASSIVES = {
    "Disciple of Life": ("cleric", 3, "life-domain"),
    "Blessed Healer": ("cleric", 6, "life-domain"),
    "Supreme Healing": ("cleric", 17, "life-domain"),
    "Avatar of Battle": ("cleric", 17, "war-domain"),
    "Potent Cantrip": ("wizard", 3, "evoker"),
    "Sculpt Spells": ("wizard", 6, "evoker"),
    "Empowered Evocation": ("wizard", 10, "evoker"),
    "Arcane Ward": ("wizard", 3, "abjurer"),
    "Spell Resistance": ("wizard", 14, "abjurer"),
    "Heroic Warrior": ("fighter", 10, "champion"),
    "Survivor": ("fighter", 18, "champion"),
}


def spec(
    name, cls, level, cost, description, pool=None, subclass=None, target="self", **kw
):
    return dict(
        name=name,
        cls=cls,
        level=level,
        cost=cost,
        description=description,
        pool=pool,
        subclass=subclass,
        target=target,
        **kw,
    )


ABILITIES = {
    "second_wind": spec(
        "回气",
        "fighter",
        1,
        "bonus",
        "恢复1d10+战士等级HP。",
        "second_wind",
        english="Second Wind",
    ),
    "action_surge": spec(
        "动作如潮",
        "fighter",
        2,
        "free",
        "本回合获得一个不能用于魔法动作的额外动作；每回合一次。",
        "action_surge",
        english="Action Surge",
        combat_only=True,
    ),
    "know_your_enemy": spec(
        "知己知彼",
        "fighter",
        7,
        "bonus",
        "得知30尺内可见目标的伤害抗性、免疫与易伤。",
        "know_your_enemy",
        "battle-master",
        "single",
        english="Know Your Enemy",
        range=30,
    ),
    "divine_spark_heal": spec(
        "神圣火花·治疗",
        "cleric",
        2,
        "action",
        "恢复30尺内另一个可见生物的HP：d8（随等级增加）+感知调整值。",
        "channel_divinity",
        target="single_other",
        english="Divine Spark",
        range=30,
        magic=True,
    ),
    "divine_spark_radiant": spec(
        "神圣火花·光耀",
        "cleric",
        2,
        "action",
        "30尺内另一个可见生物体质豁免，失败受光耀伤害，成功减半。",
        "channel_divinity",
        target="single_other",
        english="Divine Spark",
        range=30,
        magic=True,
    ),
    "divine_spark_necrotic": spec(
        "神圣火花·暗蚀",
        "cleric",
        2,
        "action",
        "30尺内另一个可见生物体质豁免，失败受暗蚀伤害，成功减半。",
        "channel_divinity",
        target="single_other",
        english="Divine Spark",
        range=30,
        magic=True,
    ),
    "preserve_life": spec(
        "维持生命",
        "cleric",
        3,
        "action",
        "分配5×牧师等级的治疗量给30尺内浴血目标；最多恢复到各自HP上限的一半。",
        "channel_divinity",
        "life-domain",
        "allocation",
        english="Preserve Life",
        range=30,
        magic=True,
    ),
    "radiance_of_dawn": spec(
        "黎明曙光",
        "cleric",
        3,
        "action",
        "选择30尺内生物，体质豁免，承受2d10+牧师等级光耀伤害，成功减半；解除范围内魔法黑暗。",
        "channel_divinity",
        "light-domain",
        "multiple",
        english="Radiance of the Dawn",
        range=30,
        magic=True,
    ),
    "blessing_of_trickster": spec(
        "诡术祝福",
        "cleric",
        3,
        "action",
        "为自己或30尺内一个自愿队友提供隐匿优势；再次使用或施法者长休结束。",
        subclass="trickery-domain",
        target="ally",
        english="Blessing of the Trickster",
        range=30,
        magic=True,
    ),
    "arcane_recovery": spec(
        "奥术回想",
        "wizard",
        1,
        "free",
        "刚完成短休后恢复法术位；总环阶≤法师等级一半向上取整，每个法术位≤5环；每长休一次。",
        "arcane_recovery",
        target="slots",
        english="Arcane Recovery",
        out_of_combat=True,
    ),
    "recharge_ward": spec(
        "补充奥术守御",
        "wizard",
        3,
        "bonus",
        "消耗一个法术位，为已创建的结界恢复2×环阶HP。结界必须先由消耗法术位施展防护法术创建。",
        subclass="abjurer",
        target="slot",
        english="Arcane Ward",
    ),
}
COST_NAMES = {"action": "动作", "bonus": "附赠动作", "free": "无需动作"}


def maximum(c, pool):
    from . import rule_runtime

    resource_id = rule_runtime.owned_resource(c, pool)
    if resource_id:
        return rule_runtime.counter_info({}, c, resource_id)[2]
    s = c["dnd"]
    lv = s["level"]
    if pool == "action_surge":
        return (2 if lv >= 17 else 1) if eligible(c, "fighter", 2) else 0
    if pool == "channel_divinity":
        return (
            (4 if lv >= 18 else 3 if lv >= 6 else 2) if eligible(c, "cleric", 2) else 0
        )
    if pool == "arcane_recovery":
        return int(eligible(c, "wizard"))
    if pool == "know_your_enemy":
        return int(eligible(c, "fighter", 7, "battle-master"))
    if pool == "indomitable":
        return (
            (3 if lv >= 17 else 2 if lv >= 13 else 1)
            if eligible(c, "fighter", 9)
            else 0
        )
    if pool == "warding_flare":
        return (
            max(1, (s["abilities"]["wis"] - 10) // 2)
            if eligible(c, "cleric", 3, "light-domain")
            else 0
        )
    if pool == "second_wind":
        return (4 if lv >= 10 else 3 if lv >= 4 else 2) if eligible(c, "fighter") else 0
    return 0


def remaining(c, pool):
    from . import rule_runtime

    resource_id = rule_runtime.owned_resource(c, pool)
    if resource_id:
        return rule_runtime.counter_info({}, c, resource_id)[1]
    s = c["dnd"]
    top = maximum(c, pool)
    old_max = s.get("ability_resource_max", {}).get(pool, top)
    return min(
        top, max(0, s.get("resources", {}).get(pool, top) + max(0, top - old_max))
    )


def sync(c):
    from . import rule_runtime

    rule_runtime.sync_resources({}, c)
    s = c["dnd"]
    maxima = s.setdefault("ability_resource_max", {})
    for pool in POLICY_POOLS:
        if maximum(c, pool) or pool in s.get("resources", {}):
            s["resources"][pool] = remaining(c, pool)
            maxima[pool] = maximum(c, pool)


def targets(room, c, a):
    from . import dnd2024 as dnd, tactical

    result = []
    for t in dnd.actors(room):
        if t["dnd"]["death"]["dead"]:
            continue
        if a["target"] == "single_other" and t["id"] == c["id"]:
            continue
        if a["target"] == "ally" and (t not in room["characters"]):
            continue
        if a["target"] == "allocation" and t["hp"] >= t["max_hp"] // 2:
            continue
        if a.get("english") in {"Divine Spark", "Know Your Enemy"} and (
            "blinded" in c["conditions"] or "invisible" in t["conditions"]
        ):
            continue
        # Tactical geometry is authoritative. No client-supplied distance is trusted.
        if dnd.active(room) and tactical.enabled(room):
            if not tactical.can_see(room, c["id"], t["id"]):
                continue
            if tactical.distance(room, c["id"], t["id"]) > a.get("range", 0):
                continue
        elif t not in room["characters"]:
            continue
        result.append(dict(id=t["id"], name=t["name"], hp=t["hp"], max_hp=t["max_hp"]))
    return result


def options(room, c):
    from . import dnd2024 as dnd

    s = c["dnd"]
    battle = room.get("combat") or {}
    result = []
    from . import rule_runtime

    dynamic = {
        b["key"]: {}
        for b in rule_runtime.library().bindings.values()
        if b.get("op") == "feature"
    }
    for key, a in (
        ABILITIES | {k: v for k, v in dynamic.items() if k not in ABILITIES}
    ).items():
        if key == "auto_indomitable" and rule_runtime.owned_resource(c, "indomitable"):
            continue
        if rule_runtime.library().alias("feature", key):
            row = rule_runtime.option(room, c, key)
            if row:
                result.append(row)
            continue
        if not eligible(c, a["cls"], a["level"], a["subclass"]):
            continue
        reason = ""
        if not c["hp"] or s["death"]["dead"] or set(c["conditions"]) & dnd.INCAP:
            reason = "角色失能，不能使用"
        elif a.get("combat_only") and not dnd.active(room):
            reason = "仅能在战斗回合中使用"
        elif a.get("out_of_combat") and dnd.active(room):
            reason = "只能在战斗外短休后使用"
        elif dnd.active(room):
            if battle.get("reaction"):
                reason = "请先处理借机攻击反应"
            elif battle["order"][battle["index"]] != c["id"]:
                reason = "尚未轮到该角色"
            elif a["cost"] != "free":
                b = battle["budgets"][c["id"]]
                if b[a["cost"]] <= 0 and not (
                    a["cost"] == "action"
                    and not a.get("magic")
                    and b.get("nonmagic_actions", 0) > 0
                ):
                    reason = "本回合" + COST_NAMES[a["cost"]] + "资源已用完"
        pool = a["pool"]
        display_pool = pool or {
            "auto_indomitable": "indomitable",
            "auto_warding_flare": "warding_flare",
        }.get(key)
        if not reason and pool and remaining(c, pool) <= 0:
            reason = a["name"] + "次数已用完，资源不足"
        if (
            key == "action_surge"
            and battle.get("active")
            and s.get("surge_turn") == [battle.get("encounter_id"), battle["serial"]]
        ):
            reason = "本回合已使用动作如潮"
        if key == "arcane_recovery" and not s.get("arcane_recovery_window"):
            reason = "请先完成一次短休"
        if key == "recharge_ward" and not s.get("arcane_ward"):
            reason = "尚未创建奥术守御"
        choice_targets = (
            targets(room, c, a)
            if a["target"]
            in ("single", "single_other", "ally", "multiple", "allocation")
            else []
        )
        if (
            not reason
            and a["target"]
            in ("single", "single_other", "ally", "multiple", "allocation")
            and not choice_targets
        ):
            reason = "范围内没有合法目标"
        if key == "recharge_ward" and not any(
            x["remaining"] for x in s["slots"].values()
        ):
            reason = "没有可用法术位"
        description = a["description"]
        if a.get("policy"):
            description += " 当前：已开启。" if policy(c, key) else " 当前：已关闭。"
        result.append(
            dict(
                id=key,
                name=a["name"],
                cost=a["cost"],
                cost_name=COST_NAMES[a["cost"]],
                remaining=remaining(c, display_pool) if display_pool else None,
                maximum=maximum(c, display_pool) if display_pool else None,
                description=description,
                available=not reason,
                unavailable_reason=reason,
                enabled=bool(policy(c, key)) if a.get("policy") else None,
                target=a["target"],
                targets=choice_targets,
                range=a.get("range"),
                slots=s["slots"] if a["target"] in ("slot", "slots") else {},
                allocation_max=s["level"] * 5 if a["target"] == "allocation" else None,
                recovery_max=(
                    math.ceil(s["level"] / 2) if a["target"] == "slots" else None
                ),
            )
        )
    return result


def execute(room, c, cmd):
    from . import dnd2024 as dnd

    key = cmd.get("feature")
    from . import rule_runtime

    if rule_runtime.library().alias("feature", key):
        return rule_runtime.run_legacy(room, c, "feature", key, cmd)
    a = ABILITIES.get(key)
    option = next((x for x in options(room, c) if x["id"] == key), None)
    if not option or not a:
        raise ValueError("此职业特性尚未实现或角色不具备")
    if not option["available"]:
        raise ValueError(option["unavailable_reason"])
    # Validate the complete intent before spending anything.
    chosen = cmd.get("targets") or ([cmd["target_id"]] if cmd.get("target_id") else [])
    if not isinstance(chosen, list):
        raise ValueError("能力目标必须为列表")
    allocations = cmd.get("allocations", [])
    if a["target"] == "allocation":
        if not isinstance(allocations, list) or not allocations:
            raise ValueError("请选择治疗目标并分配治疗量")
        if any(
            not isinstance(x, dict)
            or type(x.get("amount")) is not int
            or x["amount"] <= 0
            for x in allocations
        ):
            raise ValueError("治疗量必须为正整数")
        chosen = [x.get("target_id") for x in allocations]
        if sum(x["amount"] for x in allocations) > option["allocation_max"]:
            raise ValueError("分配治疗量超过上限")
    if a["target"] in ("single", "single_other", "ally", "multiple", "allocation"):
        legal = {x["id"] for x in option["targets"]}
        if (
            not chosen
            or any(not isinstance(x, str) or x not in legal for x in chosen)
            or len(set(chosen)) != len(chosen)
        ):
            raise ValueError("目标无效、不可见或超过能力范围")
        if a["target"] in ("single", "single_other", "ally") and len(chosen) != 1:
            raise ValueError("此能力仅能选择一个目标")
    selected = [dnd.actor(room, x) for x in chosen]
    slot = cmd.get("slot_level", 0)
    restores = cmd.get("restore_slots", [])
    if a["target"] == "slot":
        if (
            type(slot) is not int
            or not 1 <= slot <= 9
            or s_slot(c, slot)["remaining"] <= 0
        ):
            raise ValueError("法术位不足或环阶无效")
    if a["target"] == "slots":
        if not isinstance(restores, list) or not restores:
            raise ValueError("请选择要恢复的法术位")
        if (
            any(type(x) is not int or not 1 <= x <= 5 for x in restores)
            or sum(restores) > option["recovery_max"]
        ):
            raise ValueError("恢复法术位的环阶总和或单个环阶超过上限")
        for rank in set(restores):
            ss = s_slot(c, rank)
            if (
                restores.count(rank)
                > ss.get("max", ss.get("maximum", 0)) - ss["remaining"]
            ):
                raise ValueError("不能恢复超过法术位上限")
    if a["cost"] != "free":
        dnd.turn_budget(room, c, a["cost"], magic=a.get("magic", False))
    sync(c)
    s = c["dnd"]
    if a["pool"]:
        s["resources"][a["pool"]] -= 1
    result = dict(feature=key, targets=chosen)
    if key == "auto_indomitable":
        raise ValueError("不屈已改为豁免失败后的逐次选择，无需开启自动策略")
    if key == "second_wind":
        result.update(dnd.heal(room, c, rules.roll("d10")["total"] + s["level"]))
    elif key == "action_surge":
        b = room["combat"]["budgets"][c["id"]]
        b["nonmagic_actions"] = b.get("nonmagic_actions", 0) + 1
        s["surge_turn"] = [room["combat"].get("encounter_id"), room["combat"]["serial"]]
        result["nonmagic_actions"] = b["nonmagic_actions"]
    elif key.startswith("divine_spark_"):
        count = 1 + sum(s["level"] >= x for x in (7, 13, 18))
        healing = key.endswith("_heal")
        value = max(
            0,
            (
                count * 8
                if healing and has(c, "Supreme Healing")
                else rules.roll(f"{count}d8")["total"]
            )
            + dnd.modifier(s["abilities"]["wis"]),
        )
        if healing:
            result["healing"] = dnd.heal(room, selected[0], value)
        else:
            from .rule_ongoing import damage_roll as modify_damage_roll

            value = max(0, modify_damage_roll(room, c, value)[0])
            save = dnd.d20(selected[0], "con", "save", dc=s["spell_dc"])
            result.update(
                save=save,
                damage=dnd.damage(
                    room,
                    selected[0],
                    value // 2 if save["success"] else value,
                    "radiant" if key.endswith("radiant") else "necrotic",
                    damage_source=c,
                ),
            )
    elif key == "preserve_life":
        result["healing"] = [
            dict(
                target=t["id"],
                **dnd.heal(room, t, min(x["amount"], t["max_hp"] // 2 - t["hp"])),
            )
            for t, x in zip(selected, allocations)
        ]
    elif key == "know_your_enemy":
        result.update(
            {
                x: list(selected[0]["dnd"][x])
                for x in ("resistances", "immunities", "vulnerabilities")
            }
        )
    elif key == "radiance_of_dawn":
        value = rules.roll("2d10")["total"] + s["level"]
        from .rule_ongoing import damage_roll as modify_damage_roll

        value = max(0, modify_damage_roll(room, c, value)[0])
        result["effects"] = []
        for t in selected:
            save = dnd.d20(t, "con", "save", dc=s["spell_dc"])
            result["effects"].append(
                dict(
                    target=t["id"],
                    save=save,
                    damage=dnd.damage(
                        room, t, value // 2 if save["success"] else value, "radiant", damage_source=c
                    ),
                )
            )
        # Darkness areas are not yet modelled as geometry; only represented effects can be cleared.
        for t in dnd.actors(room):
            if t["id"] in {x["id"] for x in targets(room, c, a)}:
                t["dnd"]["effects"] = [
                    e
                    for e in t["dnd"]["effects"]
                    if e.get("type") != "magical-darkness"
                ]
    elif key == "blessing_of_trickster":
        for t in dnd.actors(room):
            t["dnd"]["effects"] = [
                e
                for e in t["dnd"]["effects"]
                if not (
                    e.get("type") == "trickster-blessing" and e.get("source") == c["id"]
                )
            ]
        selected[0]["dnd"]["effects"].append(
            dict(type="trickster-blessing", source=c["id"])
        )
    elif key == "arcane_recovery":
        for rank in restores:
            s["slots"][str(rank)]["remaining"] += 1
        s.pop("arcane_recovery_window", None)
        result["restored_slots"] = restores
    elif a.get("policy"):
        policies = s.setdefault("ability_policies", {})
        policies[key] = not policies.get(key, False)
        result["enabled"] = policies[key]
    elif key == "recharge_ward":
        s["slots"][str(slot)]["remaining"] -= 1
        ward = s["arcane_ward"]
        ward["hp"] = min(ward["max_hp"], ward["hp"] + 2 * slot)
        result["ward"] = dict(ward)
    text = f"{c['name']} 使用{a['name']}"
    if a.get("policy"):
        text = f"{c['name']} {'开启' if result['enabled'] else '关闭'}{a['name']}"
    return result, text


def s_slot(c, rank):
    return c["dnd"]["slots"].get(str(rank), dict(remaining=0, max=0))


def after_rest(room, c, kind):
    s = c["dnd"]
    sync(c)
    from . import rule_runtime

    for pool in POLICY_POOLS:
        if rule_runtime.owned_resource(c, pool):
            continue
        if pool not in s["resources"]:
            continue
        if (
            kind == "long"
            or pool == "action_surge"
            or pool == "warding_flare"
            and s["level"] >= 6
        ):
            s["resources"][pool] = maximum(c, pool)
        elif pool == "channel_divinity":
            s["resources"][pool] = min(maximum(c, pool), s["resources"][pool] + 1)
    rule_runtime.recover(room, c, kind)
    if kind == "short" and eligible(c, "wizard"):
        s["arcane_recovery_window"] = True
    if kind == "long":
        s.pop("arcane_recovery_window", None)
        s.pop("arcane_ward", None)
        from . import dnd2024 as dnd

        for t in dnd.actors(room):
            t["dnd"]["effects"] = [
                e
                for e in t["dnd"]["effects"]
                if not (
                    e.get("type") == "trickster-blessing" and e.get("source") == c["id"]
                )
            ]


def start_turn(room, c):
    from . import dnd2024 as dnd

    token = [room["combat"].get("encounter_id"), room["combat"]["serial"]]
    if c["dnd"].get("ability_prepared_turn") == token:
        return
    c["dnd"]["ability_prepared_turn"] = token
    from .martial_training import start_turn as martial_start_turn

    martial_start_turn(room, c)


def ward_on_cast(c, spell, slot):
    if not has(c, "Arcane Ward") or not slot or spell_school(spell) != "Abjuration":
        return
    s = c["dnd"]
    maximum_hp = max(0, 2 * s["level"] + (s["abilities"]["int"] - 10) // 2)
    if "arcane_ward" not in s:
        s["arcane_ward"] = dict(hp=maximum_hp, max_hp=maximum_hp)
    else:
        w = s["arcane_ward"]
        w["max_hp"] = maximum_hp
        w["hp"] = min(maximum_hp, w["hp"] + slot * 2)


def spell_school(spell):
    import re

    if spell.get("school"):
        return spell["school"].title()
    m = re.search(
        r"(Abjuration|Conjuration|Divination|Enchantment|Evocation|Illusion|Necromancy|Transmutation)",
        spell.get("text", ""),
    )
    if m:
        return m[1]
    for zh, en in {
        "防护": "Abjuration",
        "咒法": "Conjuration",
        "预言": "Divination",
        "惑控": "Enchantment",
        "塑能": "Evocation",
        "幻术": "Illusion",
        "死灵": "Necromancy",
        "变化": "Transmutation",
    }.items():
        if zh in spell.get("text", "")[:150]:
            return en
    return ""


# Reactions use an explicit, persistent opt-in. Legacy characters never spend a
# new resource automatically; turning a policy off restores that behaviour.
ABILITIES.update(
    {
        "auto_indomitable": spec(
            "自动百折不挠",
            "fighter",
            9,
            "free",
            "开关：豁免失败时自动消耗一次百折不挠，重掷并加战士等级，必须使用新结果。默认关闭。",
            english="Indomitable",
            policy=True,
        ),
        "auto_warding_flare": spec(
            "自动守御之光",
            "cleric",
            3,
            "free",
            "开关：可见30尺内敌人攻击队友时，自动消耗反应及次数令攻击劣势；6级起还给予目标临时HP。默认关闭。",
            subclass="light-domain",
            english="Warding Flare",
            policy=True,
        ),
        "auto_projected_ward": spec(
            "自动投射守御",
            "wizard",
            6,
            "free",
            "开关：可见30尺内队友受伤时，自动消耗反应用结界吸收伤害。默认关闭。",
            subclass="abjurer",
            english="Projected Ward",
            policy=True,
        ),
    }
)
POLICY_POOLS = (
    "action_surge",
    "channel_divinity",
    "arcane_recovery",
    "know_your_enemy",
    "indomitable",
    "warding_flare",
)


def policy(c, key):
    a = ABILITIES[key]
    return eligible(c, a["cls"], a["level"], a["subclass"]) and c["dnd"].get(
        "ability_policies", {}
    ).get(key, False)


def retry_save(c, result):
    from .rule_runtime import library, entitled

    lib = library()
    definition = lib.definitions.get("feature.indomitable")
    if definition and entitled(c, definition, lib):
        return result  # The optional template owns the roll and resource.
    if (
        result.get("success")
        or result.get("automatic")
        or not policy(c, "auto_indomitable")
        or remaining(c, "indomitable") <= 0
    ):
        return result
    sync(c)
    c["dnd"]["resources"]["indomitable"] -= 1
    notation = (
        "d20 adv"
        if result.get("advantage")
        else "d20 dis" if result.get("disadvantage") else "d20"
    )
    raw = rules.roll(notation)
    total = result["total"] - result["natural"] + raw["total"] + c["dnd"]["level"]
    return dict(
        result,
        original=dict(result),
        natural=raw["total"],
        rolls=raw["rolls"],
        total=total,
        success=total >= result["dc"],
        indomitable_bonus=c["dnd"]["level"],
        bonus=result.get("bonus", 0) + c["dnd"]["level"],
    )


def reaction_ready(room, source, target):
    from . import dnd2024 as dnd, tactical

    return (
        dnd.active(room)
        and tactical.enabled(room)
        and tactical.mobile(source)
        and "blinded" not in source["conditions"]
        and "invisible" not in target["conditions"]
        and room["combat"]["budgets"].get(source["id"], {}).get("reaction", 0) > 0
        and tactical.can_see(room, source["id"], target["id"])
        and tactical.distance(room, source["id"], target["id"]) <= 30
    )


def warding_flare(room, attacker, target):
    from . import dnd2024 as dnd, tactical
    from .store import emit

    for protector in room["characters"]:
        if (
            policy(protector, "auto_warding_flare")
            and tactical.team(room, target["id"])
            == tactical.team(room, protector["id"])
            and tactical.team(room, attacker["id"])
            != tactical.team(room, protector["id"])
            and remaining(protector, "warding_flare") > 0
            and reaction_ready(room, protector, attacker)
        ):
            sync(protector)
            dnd.turn_budget(room, protector, "reaction")
            protector["dnd"]["resources"]["warding_flare"] -= 1
            temp = 0
            if protector["dnd"]["level"] >= 6:
                temp = max(
                    0,
                    rules.roll("2d6")["total"]
                    + dnd.modifier(protector["dnd"]["abilities"]["wis"]),
                )
                target["dnd"]["temp_hp"] = max(target["dnd"]["temp_hp"], temp)
            emit(
                room,
                "rules",
                f"{protector['name']} 使用守御之光，使对 {target['name']} 的攻击具有劣势",
                character_id=protector["id"],
                result=dict(feature="warding_flare", target=target["id"], temp_hp=temp),
            )
            return True
    return False


def projected_ward(room, target, amount):
    from . import dnd2024 as dnd, tactical
    from .store import emit

    absorbed = 0
    for protector in room["characters"]:
        if amount <= 0:
            break
        ward = protector["dnd"].get("arcane_ward", {})
        if (
            protector["id"] != target["id"]
            and ward.get("hp", 0) > 0
            and policy(protector, "auto_projected_ward")
            and tactical.team(room, target["id"])
            == tactical.team(room, protector["id"])
            and reaction_ready(room, protector, target)
        ):
            dnd.turn_budget(room, protector, "reaction")
            reduction = min(amount, ward["hp"])
            ward["hp"] -= reduction
            amount -= reduction
            absorbed += reduction
            emit(
                room,
                "rules",
                f"{protector['name']} 投射守御，为 {target['name']} 吸收{reduction}伤害",
                character_id=protector["id"],
                result=dict(
                    feature="projected_ward", target=target["id"], absorbed=reduction
                ),
            )
    return amount, absorbed


def coverage(entry):
    """Describe implemented scope, never infer automation from source presence."""
    from .rule_runtime import library

    lib = library()
    mapped = {}
    for definition in lib.definitions.values():
        binding = lib.bindings[definition.id]
        group = binding.get("source_group") or [definition.id]
        if binding.get("source_complete") and all(
            lib.status.get(key, {}).get("execution_ready") for key in group
        ):
            for source in definition.provenance.content_ids:
                mapped.setdefault(source, set()).update(group)
    if (
        entry.get("class_id") == "fighter"
        and not entry.get("subclass_id")
        and entry.get("english_name")
        in {
            "Fighter Subclass",
            "Subclass Feature",
            "Ability Score Improvement",
            "Epic Boon",
        }
    ):
        return dict(
            state="executable",
            label="成长入口已接入",
            abilities=[],
            definition_ids=[],
            engine="character-growth",
            note="自动解锁成长选择与子职等级资格；具体子职和专长效果按对应条目的执行状态显示。",
        )
    if entry.get("class_id") == "fighter" and entry.get("english_name") in {
        "Fighting Style",
        "Additional Fighting Style",
    }:
        from .rules_content import entries

        styles = [
            e["id"] for e in entries().values() if e.get("category") == "fighting"
        ]
        if styles and all(key in mapped for key in styles):
            return dict(
                state="executable",
                label="战斗风格已接入",
                abilities=[],
                definition_ids=sorted(
                    {identifier for key in styles for identifier in mapped[key]}
                ),
                engine="rule-contract/0.2",
                note="已接入风格选择、勇士额外额度、基础风格升级更换及各项效果。",
            )
    if (
        entry.get("class_id") == "fighter"
        and not entry.get("subclass_id")
        and entry.get("english_name") == "Weapon Mastery"
    ):
        return dict(
            state="partial",
            label="精通成长与更换已接入",
            abilities=[],
            definition_ids=["feature.weapon_mastery"],
            engine="rule-contract/0.2",
            note="已支持精通选择、等级额度和长休更换；推离、削弱、缓速等自动结算，顺劈仍需人工裁定。",
        )
    if entry.get("id") in mapped:
        names = sorted(mapped[entry["id"]])
        return dict(
            state="executable",
            label="新模板已接入",
            abilities=[
                lib.bindings[key]["key"]
                for key in names
                if lib.bindings[key].get("op") == "feature"
            ],
            definition_ids=names,
            engine="rule-contract/0.2",
            note="已核对该条目的本批规则范围；由数据模板执行。属性提升沿用成长选择，非战斗叙事仍由DM裁定。",
        )
    if entry.get("kind") == "subclass":
        from .rules_content import entries

        features = [
            e
            for e in entries().values()
            if e.get("kind") == "feature"
            and e.get("class_id") == entry.get("class_id")
            and e.get("subclass_id") == entry.get("key")
        ]
        ready = [e["id"] for e in features if e["id"] in mapped]
        if ready:
            if (
                entry.get("class_id") == "fighter"
                and entry.get("key") == "battle-master"
            ):
                return dict(
                    state="partial",
                    label="战斗大师与20项战技已接入",
                    abilities=[],
                    engine="rule-contract/0.2",
                    source_entries=ready,
                    note="已接入2024正式战技、卓越骰成长、战争学徒和料敌机先；反应由对应角色选择，非战斗叙事仍由DM裁定。",
                )
            if entry.get("class_id") == "fighter" and entry.get("key") == "psi-warrior":
                return dict(
                    state="partial",
                    label="灵能武士特性已接入",
                    abilities=[],
                    engine="rule-contract/0.2",
                    note="灵能骰、各等级能力、位置及专注已接入；物件属性需DM登记，心灵遥控使用职业专用入口。",
                    source_entries=ready,
                )
            if (
                entry.get("class_id") == "fighter"
                and entry.get("key") == "eldritch-knight"
            ):
                return dict(
                    state="partial",
                    label="非法术子职特性已接入",
                    abilities=[],
                    engine="rule-contract/0.2",
                    source_entries=ready,
                    note="战争联结、战争魔法、奥法打击、奥能冲锋及精通战争魔法已接入；施法成长、法术选择和新增法术暂未补充，施法联动只使用现有已支持且已准备的法师法术。",
                )
            champion_authored = (
                entry.get("class_id") == "fighter"
                and entry.get("key") == "champion"
                and len(ready) == len(features)
            )
            return dict(
                state="executable" if champion_authored else "partial",
                label=(
                    "勇士各等级特性已接入" if champion_authored else "部分特性已模板化"
                ),
                abilities=[],
                engine="rule-contract/0.2",
                note=(
                    "勇士各等级特性与重击后的可选移动已接入；额外风格沿用成长选择。"
                    if champion_authored
                    else f"新模板已接入{len(ready)}项子职特性，其余条目不因此视为自动结算。"
                ),
                source_entries=ready,
            )
    if entry.get("kind") != "feature":
        return None
    cls, sub, name = (
        entry.get("class_id"),
        entry.get("subclass_id"),
        entry.get("english_name"),
    )
    active = [
        key
        for key, a in ABILITIES.items()
        if a.get("english") == name and a["cls"] == cls and a["subclass"] == sub
    ]
    passive = PASSIVES.get(name)
    automatic = bool(
        passive
        and passive[0] == cls
        and (passive[2] if len(passive) > 2 else None) == sub
    )
    if active or automatic:
        partial = name in {"Know Your Enemy", "Radiance of the Dawn"}
        note = {
            "Know Your Enemy": "已实现30尺侦察；消耗卓越骰重置次数尚未实现。",
            "Radiance of the Dawn": "已实现范围选择、体质豁免和伤害；尚未建模的地图魔法黑暗仍需DM裁定。",
        }.get(name, "服务端已结算；法术相关效果适用于已自动支持的法术。")
        if any(ABILITIES[key].get("policy") for key in active):
            note = "已实现显式开关的自动响应；默认关闭，开启后按说明自动扣次数或反应，不弹逐次确认窗口。"
        return dict(
            state="partial" if partial else "executable",
            label="部分可执行" if partial else "已接入执行",
            abilities=active,
            note=note,
        )
    if name == "Remarkable Athlete" and cls == "fighter" and sub == "champion":
        return dict(
            state="partial",
            label="部分可执行",
            abilities=[],
            note="先攻与力量（运动）检定优势已实现；重击后立即免借机移动尚未接入。",
        )
    existing = {
        ("fighter", "champion", "Improved Critical"),
        ("fighter", "champion", "Superior Critical"),
    }
    if (cls, sub, name) in existing:
        return dict(
            state="executable",
            label="已接入执行",
            abilities=[],
            note="武器攻击重击阈值已自动应用。",
        )
    if name == "Channel Divinity" and cls == "cleric":
        return dict(
            state="partial",
            label="部分可执行",
            abilities=[
                "divine_spark_heal",
                "divine_spark_radiant",
                "divine_spark_necrotic",
            ],
            note="次数与短休/长休恢复、神圣火花已实现；驱散亡灵及其升级尚未实现。",
        )
    if name == "Extra Attack" and cls in (
        "fighter",
        "barbarian",
        "monk",
        "paladin",
        "ranger",
    ):
        return dict(
            state="executable",
            label="已接入执行",
            abilities=[],
            note="攻击动作的额外武器攻击次数由服务器维护。",
        )
    if name in {"Spellcasting", "Ability Score Improvement", "Epic Boon"}:
        return dict(
            state="partial",
            label="部分可执行",
            abilities=[],
            note="已接入基础施法或成长选择；准备限制、额外学派/子职额度及未实现专长仍按资料裁定。",
        )
    return dict(
        state="reference",
        label="尚未接入执行",
        abilities=[],
        note="资料已接入；此条目尚无完整自动执行逻辑，不能仅凭名称宣告效果生效。",
    )
