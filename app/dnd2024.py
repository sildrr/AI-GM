"""Deterministic 2024 core mechanics; all mutations run inside Store.edit.
SRD passages remain available for features that require a GM ruling.
"""

import math, re, copy
from . import rules, class_abilities as abilities
from .eldritch_knight import spell_scope
from .rule_context import with_room
from .rule_decisions import with_decisions
from . import dnd_catalog as cat
from .store import emit, uid
from . import creature_types

RULESET = "dnd2024"
SYSTEM_PROMPT = """本战役使用 D&D 2024 / SRD 5.2.1，禁止套用2014的种族属性加值、半数生命骰长休、旧疲乏或旧施法限制。
你必须使用 lookup_rules 查询不确定的规则，使用 dnd_resolve 执行检定、战斗、施法、伤害、休息和资源操作。
服务器角色卡、战斗先攻和规则事件是数值事实。不要另掷已结算的骰子，不要用绝对HP改写绕开伤害、濒死或专注规则。
武器精通仅角色已选择该武器精通时生效；普通检定/豁免自然20不自动成功，自然1不自动失败。
每回合最多消耗一个法术位施法；2024长休恢复所有生命骰；疲乏每级D20检定-2、速度-5英尺。
可用lookup_rules的entry_id读取本地2024规则条目；query结果包含content_entries目录ID。子职、专长与特性以角色已记录选择为准，魔法物品以物品目录实际支持的加值为准，不能仅凭原文名称声称服务器已执行完整效果。
未自动结算的法术、职业特性、反应触发或特殊几何/视线必须查询原文并明确裁定，不能声称服务器已自动处理。lookup_rules可用page参数读取完整页；复杂特性用apply_ruling引用source_page、reason，再记录已确认的属性/技能/资源变化。
对真人角色使用check只会创建待完成检定，返回waiting_for_player时须等待玩家掷骰；本轮只描述请求，不能编造结果或提前推进成功/失败的剧情。"""
DAMAGE_TYPES = {
    "acid",
    "bludgeoning",
    "cold",
    "fire",
    "force",
    "lightning",
    "necrotic",
    "piercing",
    "poison",
    "psychic",
    "radiant",
    "slashing",
    "thunder",
}
INCAP = {"incapacitated", "unconscious", "paralyzed", "petrified", "stunned"}

WIZARD_PREPARED = (
    4,
    5,
    6,
    7,
    9,
    10,
    11,
    12,
    14,
    15,
    16,
    16,
    17,
    18,
    19,
    21,
    22,
    23,
    24,
    25,
)


def prepared_limit(class_id, level):
    if class_id == "wizard":
        return WIZARD_PREPARED[max(1, min(20, level)) - 1]
    return 50


def modifier(score):
    return (score - 10) // 2


def pb(level):
    return 2 + (level - 1) // 4


def slots(class_id, level, subclass=None):
    if class_id == "rogue" and subclass == "arcane-trickster":
        from .combat_v2.rogue_paths import arcane_slots

        return arcane_slots(level)
    if class_id == "fighter" and subclass == "eldritch-knight" and level >= 3:
        from .eldritch_spellcasting import pools

        return pools(level)
    if class_id in ("bard", "cleric", "druid", "sorcerer", "wizard"):
        return {
            str(i + 1): {"max": n, "remaining": n}
            for i, n in enumerate(cat.FULL_SLOTS[level - 1])
        }
    if class_id in ("paladin", "ranger"):
        return {
            str(i + 1): {"max": n, "remaining": n}
            for i, n in enumerate(cat.FULL_SLOTS[math.ceil(level / 2) - 1])
        }
    if class_id == "warlock":
        rank = min(5, math.ceil(level / 2))
        n = 1 if level == 1 else 2 if level < 11 else 3 if level < 17 else 4
        return {str(rank): {"max": n, "remaining": n}}
    return {}


def infer_class(c):
    for k, v in cat.CLASSES.items():
        if v["name"] in c.get("role", "") or k in c.get("role", "").lower():
            return k
    return "fighter"


def make_sheet(
    c,
    class_id=None,
    species="human",
    background=None,
    scores=None,
    boosts=None,
    skill_choices=None,
    method="standard",
    rolled=None,
):
    cls = class_id or infer_class(c)
    if cls not in cat.CLASSES or species not in cat.SPECIES:
        raise ValueError("无效的职业或物种")
    spec = cat.CLASSES[cls]
    background = background or (
        "sage"
        if cls in ("wizard", "sorcerer", "warlock", "bard")
        else "acolyte" if cls in ("cleric", "druid") else "soldier"
    )
    if background not in cat.BACKGROUNDS:
        raise ValueError("无效背景")
    if scores is None:
        priority = list(
            dict.fromkeys([spec["primary"], "dex", "con", "wis", "str", "cha", "int"])
        )[:6]
        # Spellcasting ability and weapon ability aren't always the same: rangers prioritize Dexterity.
        if cls == "ranger":
            priority = ["dex", "wis", "con", "str", "int", "cha"]
        if cls == "paladin":
            priority = ["str", "cha", "con", "wis", "dex", "int"]
        scores = dict(zip(priority, [15, 14, 13, 12, 10, 8]))
    if set(scores) != set(cat.ABILITIES) or not all(
        type(v) is int for v in scores.values()
    ):
        raise ValueError("属性必须完整且为整数")
    if method == "standard":
        if sorted(scores.values()) != [8, 10, 12, 13, 14, 15]:
            raise ValueError("标准数组15、14、13、12、10、8，各分配一次")
    elif method == "point-buy":
        costs = {8: 0, 9: 1, 10: 2, 11: 3, 12: 4, 13: 5, 14: 7, 15: 9}
        if (
            any(v not in costs for v in scores.values())
            or sum(costs[v] for v in scores.values()) > 27
        ):
            raise ValueError("购点属性须为8–15，总花费不超过27点")
    elif method == "rolled":
        if not rolled or sorted(scores.values()) != sorted(rolled):
            raise ValueError("掷骰属性必须使用服务器保存的6个值")
    else:
        raise ValueError("未知属性生成方式")
    allowed = cat.BACKGROUNDS[background]["abilities"]
    if boosts is None:
        order = sorted(allowed, key=lambda a: scores[a], reverse=True)
        boosts = {order[0]: 2, order[1]: 1}
    if set(boosts) - set(allowed) or sorted(boosts.values()) not in ([1, 2], [1, 1, 1]):
        raise ValueError("背景加值须在该背景三种属性中选择+2/+1或各+1")
    ability = {a: scores[a] + boosts.get(a, 0) for a in cat.ABILITIES}
    bg_skills = cat.BACKGROUNDS[background]["skills"]
    choices = (
        skill_choices
        if skill_choices is not None
        else [k for k in spec["skills"] if k not in bg_skills][: spec["skill_count"]]
    )
    if (
        len(choices) != spec["skill_count"]
        or len(set(choices)) != len(choices)
        or any(k not in spec["skills"] for k in choices)
    ):
        raise ValueError("职业技能选择数量或范围无效")
    skills = list(dict.fromkeys(bg_skills + choices))
    if any(k not in cat.SKILLS for k in skills):
        raise ValueError("未知技能")
    armor = (
        "chain-mail"
        if spec["armor"] == "heavy"
        else (
            "scale-mail"
            if spec["armor"] == "medium"
            else "leather" if spec["armor"] == "light" else "none"
        )
    )
    primary_weapon = (
        "longsword"
        if spec["martial"]
        else "shortsword" if cls in ("rogue", "monk") else "quarterstaff"
    )
    if cls == "ranger":
        primary_weapon = "longbow"
    if cls == "rogue":
        primary_weapon = "shortbow"
    prepared = {
        "wizard": [
            "fire-bolt",
            "magic-missile",
            "cure-wounds" if background == "acolyte" else "burning-hands",
            "mage-armor",
        ],
        "cleric": ["sacred-flame", "cure-wounds", "healing-word", "bless"],
        "druid": ["produce-flame", "cure-wounds", "healing-word"],
        "bard": ["vicious-mockery", "healing-word", "cure-wounds"],
        "sorcerer": ["fire-bolt", "magic-missile"],
        "warlock": ["eldritch-blast", "hex"],
        "ranger": ["cure-wounds", "hunter-s-mark"],
        "paladin": ["cure-wounds", "bless"],
    }.get(cls, [])
    valid = {x["id"] for x in cat.spells()}
    prepared = [x for x in prepared if x in valid]
    return dict(
        ruleset="2024",
        class_id=cls,
        species=species,
        creature_type="humanoid",
        background=background,
        level=1,
        xp=0,
        base_abilities=scores,
        boosts=boosts,
        abilities=ability,
        proficiency=2,
        saves=spec["saves"],
        skills=skills,
        expertise=[],
        hit_die=spec["hit_die"],
        hit_dice=1,
        temp_hp=0,
        exhaustion=0,
        heroic_inspiration=False,
        death={"successes": 0, "failures": 0, "stable": False, "dead": False},
        armor=armor,
        shield=False,
        weapons=list(dict.fromkeys([primary_weapon, "dagger"])),
        masteries=(
            [primary_weapon]
            if cls in ("fighter", "barbarian", "paladin", "ranger", "rogue")
            else []
        ),
        slots=slots(cls, 1),
        prepared=prepared,
        concentration=None,
        spellcasting=spec["primary"] if slots(cls, 1) else None,
        resources={
            "second_wind": 2 if cls == "fighter" else 0,
            "rage": 2 if cls == "barbarian" else 0,
            "focus": 0,
        },
        resistances=[],
        immunities=[],
        vulnerabilities=[],
        effects=[],
        inventory=[],
        currency_gp=0,
        attuned=[],
        speed=35 if species == "goliath" else 30,
        size=1 if species in ("halfling", "gnome") else 2,
        configured=False,
        round_slots={},
        pending_choices=[],
    )


def refresh(c):
    s = c["dnd"]
    if (
        s["class_id"] == "fighter"
        and s.get("subclass") == "eldritch-knight"
        and s["level"] >= 3
    ):
        s["spellcasting"] = "int"
    if (
        s["class_id"] == "rogue"
        and s.get("subclass") == "arcane-trickster"
        and s["level"] >= 3
    ):
        s["spellcasting"] = "int"
    s["proficiency"] = pb(s["level"])
    from .rule_projection import restore_base

    c["max_hp"] -= s.pop("fortitude_hp_bonus", 0)
    c["max_hp"] -= s.pop("background_tough_hp_bonus", 0)
    restore_base(c)
    if abilities.has(c, "Arcane Ward") and s.get("arcane_ward"):
        ward = s["arcane_ward"]
        ward["max_hp"] = max(0, 2 * s["level"] + modifier(s["abilities"]["int"]))
        ward["hp"] = min(ward["hp"], ward["max_hp"])
    dex = modifier(s["abilities"]["dex"])
    a = cat.ARMOR[s["armor"]]
    from .character_rules import background_feat, feat_ids
    from .feat_choices import skill_grants

    dex_cap = 3 if a["category"] == "medium" and "feat:medium-armor-master" in feat_ids(s) else a["dex"]
    ac = a["base"] + (
        dex if dex_cap is None else min(dex, dex_cap) if dex_cap else 0
    )
    if s["armor"] == "none" and not s.get("shield"):
        if s["class_id"] == "monk":
            ac = max(ac, 10 + dex + modifier(s["abilities"]["wis"]))
        if s["class_id"] == "barbarian":
            ac = max(ac, 10 + dex + modifier(s["abilities"]["con"]))
    if s["armor"] == "none" and any(
        e.get("type") == "mage-armor" for e in s.get("effects", [])
    ):
        ac = max(ac, 13 + dex)
    if s["armor"] != "none":
        s["effects"] = [
            e for e in s.get("effects", []) if e.get("type") != "mage-armor"
        ]
    from .character_rules import has

    if (
        s.get("detailed_rules")
        and s["armor"] != "none"
        and has(s, "defense")
        and not any(
            e.get("definition_id") == "feat.defense" for e in s.get("rule_derived", [])
        )
    ):
        ac += 1
    c["ac"] = s.get(
        "npc_ac",
        ac
        + (2 if s.get("shield") else 0)
        + s.get("equipment_bonuses", {}).get("ac", 0),
    )
    c["dex_mod"] = dex
    c["role"] = cat.CLASSES[s["class_id"]]["name"] + " · Lv." + str(s["level"])
    s["spell_dc"] = (
        8 + s["proficiency"] + modifier(s["abilities"][s["spellcasting"]])
        if s["spellcasting"]
        else None
    )
    s["spell_attack"] = s["spell_dc"] - 8 if s["spell_dc"] else None
    s["effective_speed"] = (
        0
        if set(c["conditions"])
        & {"grappled", "restrained", "paralyzed", "petrified", "unconscious"}
        else max(
            0,
            s["speed"]
            - 5 * s["exhaustion"]
            - (
                10
                if any(
                    e.get("type") in ("slow", "ray-of-frost")
                    for e in s.get("effects", [])
                )
                else 0
            ),
        )
    )
    if s.get("inventory_version") == 1:
        strength_min = {"chain-mail": 13, "splint": 15, "plate": 15}.get(s["armor"], 0)
        if s["abilities"]["str"] < strength_min:
            s["effective_speed"] = max(0, s["effective_speed"] - 10)

    from .rule_entities import refresh_form

    refresh_form(c)
    from .rule_projection import calculate

    if "feat:boon-of-fortitude" in feat_ids(s):
        # Preserve the derived-stat pipeline's base and last values without this bonus.
        hp_before_projection = c["hp"]
        calculate(c)
        s["fortitude_hp_bonus"] = 40
        c["max_hp"] += 40
        c["hp"] = min(hp_before_projection, c["max_hp"])
    else:
        calculate(c)
    if background_feat(s) == "feat:tough" and not any(
        row["definition_id"] == "feat.tough" for row in s.get("rule_derived", [])
    ):
        s["background_tough_hp_bonus"] = 2 * s["level"]
        c["max_hp"] += s["background_tough_hp_bonus"]
    for skill, expertise in skill_grants(s):
        if skill not in s["skills"]:
            s["skills"].append(skill)
        if expertise and skill not in s["expertise"]:
            s["expertise"].append(skill)
    from .character_training import apply_proficiencies

    apply_proficiencies(s)
    if s.get("rule_projection_last"):
        for field in ("skills", "expertise", "saves"):
            s["rule_projection_last"][field] = list(s[field])
    from .rule_control import restricted as control_restricted

    if control_restricted(c, "speed_zero") or set(c["conditions"]) & {
        "grappled",
        "restrained",
        "paralyzed",
        "petrified",
        "unconscious",
    }:
        s["effective_speed"] = 0
    from .story_rulings import refresh as refresh_story

    refresh_story(c)
    from .battle_maneuvers import ac_bonus

    c["ac"] += ac_bonus(c)


def _starting_stats(c, level):
    """Build a fresh sheet at its XP floor without emitting awards or level-ups."""
    sheet = c["dnd"]
    con = modifier(sheet["abilities"]["con"])
    die = sheet["hit_die"]
    sheet.update(level=level, xp=cat.XP[level - 1], hit_dice=level,
                 slots=slots(sheet["class_id"], level))
    for key in sheet["resources"]:
        sheet["resources"][key] = resource_max(sheet, key)
    c["max_hp"] = die + con + (level - 1) * max(1, die // 2 + 1 + con)
    c["hp"] = c["max_hp"]
    refresh(c)
    c["hp"] = c["max_hp"]


def _at_starting_level(room, sheet):
    level = room.get("starting_level", 1)
    return sheet["level"] == level and sheet["xp"] == cat.XP[level - 1]


def initialize(c, preserve_hp=False, *, starting_level=1):
    if c.get("dnd"):
        return
    hp, maxhp = c["hp"], c["max_hp"]
    c["dnd"] = make_sheet(c)
    if preserve_hp:
        c["hp"], c["max_hp"] = hp, maxhp
        refresh(c)
    else:
        _starting_stats(c, starting_level)


def actors(room):
    battle = room.get("combat") or {}
    legacy_enemies = [] if battle.get("kernel") else battle.get("enemies", [])
    return room["characters"] + legacy_enemies + room.get("rule_runtime", {}).get("entities", [])


def actor(room, key):
    c = next((c for c in actors(room) if c["id"] == key), None)
    if c is None:
        raise ValueError("找不到参战者")
    if not c.get("dnd"):
        initialize(c, preserve_hp=True)
    return c


def drop_concentration(room, c):
    from .scene_illusions import end_images

    end_images(room, c["id"])
    old = c["dnd"].get("concentration")
    c["dnd"]["concentration"] = None
    if old:
        from .psionic_powers import release

        release(room, c, old.get("cast_id"))
        from .rule_entities import entities, dismiss, end_form

        for summoned in list(entities(room)):
            if summoned["summon"].get("concentration_source") == c["id"]:
                dismiss(room, summoned["id"])
        for holder in list(actors(room)):
            if (
                holder["dnd"].get("rule_form", {}).get("concentration_source")
                == c["id"]
            ):
                end_form(room, holder)
        for other in actors(room):
            s = other.get("dnd", {})
            from .rule_effects import end

            for effect in list(s.get("effects", [])):
                if effect.get("concentration_source") == c["id"]:
                    if effect.get("id"):
                        end(room, effect["id"])
                    elif effect in s["effects"]:
                        s["effects"].remove(effect)
        if any(
            e.get("concentration_source") == c["id"]
            for field in ("zones", "perceptions")
            for e in room.get("rule_runtime", {}).get(field, [])
        ):
            from .rule_world import tick

            tick(room)
    return old


def add_condition(room, c, name, remove=False, *, _from_grant=False):
    if name not in cat.CONDITIONS:
        raise ValueError("未知状态")
    if name in c["dnd"].get("condition_immunities", []) and not remove:
        return False
    newly_added = not remove and name not in c["conditions"]
    c["conditions"] = sorted(
        (set(c["conditions"]) - {name}) if remove else set(c["conditions"]) | {name}
    )
    if name == "unconscious" and newly_added:
        add_condition(room, c, "prone")
        from .inventory import drop_held

        drop_held(room, c)
    if remove and not _from_grant:
        from . import rule_control

        dependent = [
            state
            for state in rule_control.states(c)
            if rule_control.profile(state).required_condition == name
        ]
        for state in dependent:
            state["control_preserved"][name] = False
        for state in dependent:
            rule_control.end(room, c, state)
    if name in INCAP and not remove:
        from .psionic_powers import end_bulwarks

        end_bulwarks(room, c)
        drop_concentration(room, c)
    refresh(c)
    return True


def d20(
    c,
    ability,
    kind="check",
    skill=None,
    dc=10,
    advantage=False,
    disadvantage=False,
    spell=False,
    initiative=False,
    tool=None,
    attack_target=None,
    spell_source=None,
):
    s = c["dnd"]
    if kind == "save" and spell:
        from .eldritch_knight import save_disadvantage

        disadvantage = save_disadvantage(c, spell_source) or disadvantage
    if kind == "save" and spell and abilities.has(c, "Spell Resistance"):
        advantage = True
    if (
        kind == "check"
        and skill == "stealth"
        and any(e.get("type") == "trickster-blessing" for e in s.get("effects", []))
    ):
        advantage = True
    if (
        kind == "check"
        and skill == "athletics"
        and ability == "str"
        and __import__(
            "app.martial_training", fromlist=["athletics_advantage"]
        ).athletics_advantage(c)
    ):
        advantage = True
    if ability not in cat.ABILITIES:
        raise ValueError("无效属性")
    bonus = modifier(s["abilities"][ability])
    if kind == "save":
        bonus += s.get("equipment_bonuses", {}).get("saves", 0)
    if kind == "save" and ability == "dex":
        from .psionic_powers import cover_bonus

        bonus += cover_bonus(c)
    if kind == "save" and ability in s["saves"]:
        bonus += s["proficiency"]
    if kind == "check" and skill:
        from .character_training import order_skill_bonus

        if skill not in cat.SKILLS:
            raise ValueError("未知技能")
        if skill in s["skills"]:
            bonus += s["proficiency"] * (2 if skill in s["expertise"] else 1)
        if s["class_id"] == "bard" and s["level"] >= 2 and skill not in s["skills"]:
            bonus += s["proficiency"] // 2
        if ability == "int":
            bonus += order_skill_bonus(s, skill)
    if kind == "check" and tool:
        from .battle_master_catalog import TOOLS
        from .feat_choices import INSTRUMENTS, tools_for

        proficient = tools_for(s)
        if tool not in TOOLS and tool not in INSTRUMENTS and tool != "poisoners-kit" and tool not in proficient:
            raise ValueError("未知工具检定")
        if tool in proficient:
            if skill in s["skills"]:
                advantage = True
            else:
                bonus += s["proficiency"]
    conditions = set(c["conditions"])
    if initiative and "invisible" in conditions:
        advantage = True
    from .rule_context import current_room as _maneuver_room
    from .battle_maneuvers import fear_disadvantage

    if "frightened" in conditions and not fear_disadvantage(_maneuver_room.get(), c):
        conditions.remove("frightened")
    if kind in ("check", "attack") and conditions & {"poisoned", "frightened"}:
        disadvantage = True
    if kind == "attack" and conditions & {"blinded", "prone", "restrained"}:
        disadvantage = True
    if kind == "attack" and any(e.get("type") == "sap" for e in s["effects"]):
        disadvantage = True
        s["effects"] = [
            e for e in s["effects"] if e.get("type") not in {"sap", "vicious-mockery"}
        ]
    if (
        kind == "save"
        and ability in ("str", "dex")
        and conditions & {"paralyzed", "unconscious", "stunned"}
    ):
        return dict(total=None, dc=dc, success=False, automatic=True, rolls=[])
    if kind == "save" and ability == "dex" and "restrained" in conditions:
        disadvantage = True
    if (
        kind == "save"
        and ability == "dex"
        and any(e.get("type") == "dodge" for e in s.get("effects", []))
        and not conditions & INCAP
        and s["effective_speed"] > 0
    ):
        advantage = True
    from .common_actions import assist
    from .rule_context import current_room

    room_for_help = current_room.get()
    if (
        kind == "check"
        and room_for_help
        and assist(room_for_help, c, "check", skill=skill)
    ):
        advantage = True
    from .rule_runtime import d20_modifiers

    rule_mods = d20_modifiers(c, ability, kind, skill)
    advantage = advantage or rule_mods["advantage"]
    disadvantage = disadvantage or rule_mods["disadvantage"]
    from .rule_ongoing import test_modifiers as ongoing_test_modifiers

    ongoing_mods = ongoing_test_modifiers(
        room_for_help, c, ability, kind, attack_target
    )
    advantage = advantage or ongoing_mods["advantage"]
    disadvantage = disadvantage or ongoing_mods["disadvantage"]
    bonus += rule_mods["bonus"]
    from .rule_constraints import penalty, blurred_attack

    if kind == "save":
        bonus -= penalty(c, "save_penalty")
    if kind == "attack" and attack_target is not None:
        bonus -= penalty(attack_target, "incoming_attack_penalty")
        disadvantage = blurred_attack(room_for_help, c, attack_target) or disadvantage
        from .rule_constraints import incoming_attack_disadvantage

        disadvantage = incoming_attack_disadvantage(attack_target, c) or disadvantage
    from .rule_entities import proficiency_bonus

    bonus = proficiency_bonus(c, ability, kind, skill, bonus)
    from .rule_projection import roll_bonus

    bonus += roll_bonus(c, ability, kind, skill)
    from .rule_runtime import dispatch_event
    from .rule_context import current_room

    room = current_room.get()
    pending = dict(handle="d20", purpose=kind, maximum_total=20, replacement=None)
    from . import story_checks

    story_check = story_checks.current.get() if room and kind in {"check", "save"} else None
    if story_check and (story_check.get("actor_id") != c["id"] or story_check.get("kind", "check") != kind):
        story_check = None
    if room:
        dispatch_event(
            room,
            c,
            "check_declared",
            dict(
                actor_id=c["id"],
                target_id=c["id"],
                roll=pending,
                kind=kind,
                ability=ability,
            ),
        )
    if kind == "check" and room:
        from .battle_maneuvers import check_bonus

        bonus += check_bonus(room, c, ability, skill, initiative=initiative)
    stealth_bonus = 0
    if story_check is not None:
        stealth_bonus = story_checks.stealth_bonus(room, c, story_check, skill)
        bonus += stealth_bonus
        power = room.get("story_power") or {}
        if power.get("dispel") and power["actor_id"] == c["id"]:
            bonus += power["breaker_bonus"]
        if pending["replacement"] is None:
            pending["replacement"], advantage = story_checks.before(room, c, story_check, advantage)
    raw = (
        dict(total=pending["replacement"], rolls=[], notation="d20")
        if pending["replacement"] is not None
        else rules.roll(
            "d20"
            + (
                " adv"
                if advantage and not disadvantage
                else " dis" if disadvantage and not advantage else ""
            )
        )
    )
    if story_check is not None:
        raw = story_checks.reroll(room, c, raw, advantage=advantage, disadvantage=disadvantage)
    total = raw["total"] + bonus - 2 * s["exhaustion"]
    effects = s.get("effects", [])
    if (
        kind in ("attack", "save")
        and "bless" not in rule_mods["suppressed_native"]
        and any(e.get("type") == "bless" for e in effects)
    ):
        total += rules.roll("d4")["total"]
    result = dict(
        rolls=raw["rolls"],
        natural=raw["total"],
        bonus=bonus,
        exhaustion_penalty=2 * s["exhaustion"],
        total=total,
        dc=dc,
        success=total >= dc,
        advantage=advantage and not disadvantage,
        disadvantage=disadvantage and not advantage,
    )
    if "original_natural" in raw:
        result.update(original_natural=raw["original_natural"], original_rolls=raw["original_rolls"],
                      heroic_inspiration_reroll=True)
    if rule_mods.get("guidance_bonus"):
        result["guidance_bonus"] = rule_mods["guidance_bonus"]
    if stealth_bonus:
        result["pass_without_trace_bonus"] = stealth_bonus
    if kind == "save" and not result["success"] and room:
        pending["replacement"] = None
        dispatch_event(
            room,
            c,
            "save_failed",
            dict(actor_id=c["id"], target_id=c["id"], result=result, roll=pending),
        )
        if pending["replacement"] is not None:
            result.update(
                total=pending["replacement"] + bonus - 2 * s["exhaustion"],
                natural=pending["replacement"],
            )
            if pending.get("rerolled"):
                result.update(
                    natural=pending["rerolled"]["natural"],
                    rolls=pending["rerolled"]["rolls"],
                    bonus=bonus + pending["rerolled"]["bonus_add"],
                    original_total=total,
                )
            result["success"] = result["total"] >= dc
    if kind == "check" and room and dc > 0:
        pending["replacement"] = None
        dispatch_event(
            room,
            c,
            "check_resolved",
            dict(actor_id=c["id"], target_id=c["id"], result=result, roll=pending),
        )
        if pending["replacement"] is not None:
            result["total"] = pending["replacement"]
            result["success"] = result["total"] >= dc
    if kind == "attack" and room:
        from .rule_conditions import activity

        activity(room, c, "attack_roll")
    if story_check is not None:
        story_checks.after(room, c, kind, result)
    return abilities.retry_save(c, result) if kind == "save" else result


def resisted_damage(c, amount, damage_type, *, spell=False):
    s = c["dnd"]
    from .rule_constraints import resistant as rule_resistant

    if damage_type in s["immunities"]:
        amount = 0
    else:
        resistant = (
            damage_type in s["resistances"]
            or rule_resistant(c, damage_type)
            or "petrified" in c["conditions"]
            or spell
            and abilities.has(c, "Spell Resistance")
            or abilities.has(c, "Avatar of Battle")
            and damage_type in {"bludgeoning", "piercing", "slashing"}
        )
        from .psionic_powers import psychic_resistant

        resistant = resistant or damage_type == "psychic" and psychic_resistant(c)
        if resistant:
            amount //= 2
        if damage_type in s["vulnerabilities"]:
            amount *= 2
    return amount


@with_room
def damage(
    room,
    c,
    amount,
    damage_type="untyped",
    critical=False,
    *,
    spell=False,
    _after_resistance=False,
    spell_id=None,
    attack_source=None,
    attack_frame=None,
    damage_source=None,
):
    if type(amount) is not int or amount < 0 or amount > 100000:
        raise ValueError("伤害值无效")
    s = c["dnd"]
    from .rule_runtime import dispatch_event
    from .combat_styles import interception

    original_incoming = amount
    from .rule_constraints import spell_immune

    if spell_immune(c, spell_id):
        amount = 0
    from .battle_maneuvers import reduce_damage

    amount = reduce_damage(room, c, attack_source, attack_frame, amount)
    amount, intercepted = (
        interception(room, attack_source, c, amount) if attack_source else (amount, 0)
    )

    pending = dict(
        damage=dict(amount=amount), target_id=c["id"], damage_type=damage_type
    )
    dispatch_event(room, c, "damage_incoming", pending)
    amount = max(0, int(pending["damage"]["amount"]))
    incoming = amount
    if not _after_resistance:
        amount = resisted_damage(c, amount, damage_type, spell=spell)
    ward = s.get("arcane_ward", {}) if abilities.has(c, "Arcane Ward") else {}
    ward_absorbed = min(ward.get("hp", 0), amount)
    if ward_absorbed:
        ward["hp"] -= ward_absorbed
        amount -= ward_absorbed
    amount, projected_absorbed = abilities.projected_ward(room, c, amount)
    temp = min(s["temp_hp"], amount)
    s["temp_hp"] -= temp
    loss = amount - temp
    before = c["hp"]
    c["hp"] = max(0, before - loss)
    from .rule_entities import after_damage

    after_damage(room, c, before, loss)
    concentration = None
    if amount and c["hp"] > 0 and s.get("concentration"):
        concentration = d20(c, "con", "save", dc=min(30, max(10, amount // 2)))
        if not concentration["success"]:
            drop_concentration(room, c)
    if c["hp"] == 0 and s.get("npc"):
        s["death"]["dead"] = True
    if loss and before == 0 and not s["death"]["dead"]:
        s["death"]["stable"] = False
        s["death"]["failures"] += 2 if critical else 1
    if loss and before > 0 and c["hp"] == 0:
        s["death"].update(successes=0, failures=0, stable=False)
        add_condition(room, c, "unconscious")
        add_condition(room, c, "prone")
    if loss >= before + c["max_hp"] and loss > 0:
        s["death"]["dead"] = True
    if s["death"]["failures"] >= 3:
        s["death"]["dead"] = True
    if c["hp"] == 0:
        drop_concentration(room, c)
    origin = damage_source or attack_source
    dispatch_event(
        room,
        c,
        "damage_applied",
        dict(
            damage=dict(amount=amount),
            target_id=c["id"],
            damage_source_id=origin["id"] if origin else None,
        ),
    )
    if amount > 0 and (damage_source or attack_source):
        from .rule_conditions import activity

        activity(room, damage_source or attack_source, "damage_dealt")
    return dict(
        incoming=incoming,
        original_incoming=original_incoming,
        intercepted=intercepted,
        applied=amount,
        ward_absorbed=ward_absorbed,
        projected_absorbed=projected_absorbed,
        temp_absorbed=temp,
        hp_before=before,
        hp_after=c["hp"],
        dead=s["death"]["dead"],
        concentration=concentration,
    )


def heal(room, c, amount):
    if type(amount) is not int or amount < 0:
        raise ValueError("治疗值无效")
    if c["dnd"]["death"]["dead"]:
        raise ValueError("死亡角色不能由普通治疗恢复")
    from .rule_constraints import blocked

    if blocked(c, "healing"):
        return dict(hp_before=c["hp"], hp_after=c["hp"], healed=0, blocked=True)
    before = c["hp"]
    c["hp"] = min(c["max_hp"], before + amount)
    if c["hp"] > 0:
        c["dnd"]["death"].update(successes=0, failures=0, stable=False)
        add_condition(room, c, "unconscious", True)
        from .rule_conditions import sync

        sync(room, c)
    return dict(hp_before=before, hp_after=c["hp"], healed=c["hp"] - before)


def death_save(room, c):
    s = c["dnd"]
    if c["hp"] > 0 or s["death"]["dead"] or s["death"]["stable"]:
        raise ValueError("当前不需要濒死豁免")
    from .martial_training import death_save_traits

    death_advantage, restore_threshold = death_save_traits(room, c)
    r = rules.roll("d20 adv" if death_advantage else "d20")
    natural = r["total"]
    total = natural - 2 * s["exhaustion"]
    from .martial_training import failed_death_save

    retry = failed_death_save(
        room,
        c,
        dict(
            natural=natural,
            rolls=r["rolls"],
            total=total,
            dc=10,
            success=(total >= 10 and natural != 1)
            or natural == 20
            or natural >= restore_threshold,
            advantage=death_advantage,
            disadvantage=False,
        ),
    )
    natural, total = retry["natural"], retry["total"]
    if natural >= restore_threshold:
        heal(room, c, 1)
    elif natural == 1:
        s["death"]["failures"] += 2
    elif total >= 10:
        s["death"]["successes"] += 1
    else:
        s["death"]["failures"] += 1
    if s["death"]["successes"] >= 3:
        s["death"]["stable"] = True
        s["death"]["successes"] = 0
        s["death"]["failures"] = 0
    if s["death"]["failures"] >= 3:
        s["death"]["dead"] = True
    return dict(
        natural=natural, total=total, death=copy.deepcopy(s["death"]), hp=c["hp"]
    )


def active(room):
    combat = room.get("combat")
    return bool(combat and combat.get("active"))


def turn_budget(room, c, cost="action", attack=False, magic=False, action_tag=None):
    from .eldritch_knight import replacing_cast
    from .rule_constraints import blocked

    if cost == "action" and magic and replacing_cast(c):
        return
    if c["hp"] <= 0 or c["dnd"]["death"]["dead"] or set(c["conditions"]) & INCAP:
        raise ValueError("该角色失能，不能执行动作")
    if cost == "reaction" and blocked(c, "no_reactions"):
        raise ValueError("当前状态不能执行反应")
    if cost == "action" and blocked(c, "no_actions"):
        raise ValueError("当前状态不能执行动作")
    if cost == "bonus" and blocked(c, "no_bonus"):
        raise ValueError("当前状态不能执行附赠动作")
    if not active(room):
        return
    combat = room["combat"]
    if combat["order"][combat["index"]] != c["id"] and cost != "reaction":
        raise ValueError("尚未轮到该角色")
    if c["hp"] <= 0 or c["dnd"]["death"]["dead"] or set(c["conditions"]) & INCAP:
        raise ValueError("该角色失能，不能执行动作")
    b = combat["budgets"][c["id"]]
    if cost in {"action", "bonus"} and blocked(c, "one_action_or_bonus"):
        other = "bonus" if cost == "action" else "action"
        if b[other] < 1:
            raise ValueError("迟缓状态下本回合只能执行动作或附赠动作之一")
    if attack and b["attacks"] > 0:
        b["attacks"] -= 1
        return
    if cost == "action" and not magic and b.get("nonmagic_actions", 0) > 0:
        if attack:
            b["attack_source_nonmagic"] = True
        b["nonmagic_actions"] -= 1
    elif b[cost] <= 0:
        from .rule_ongoing import consume_action

        if (
            cost == "action"
            and not magic
            and consume_action(room, c, "attack" if attack else action_tag)
        ):
            if attack:
                b["attack_source_nonmagic"] = True
                b["ek_replacements"] = []
                b["attacks"] = 0
            return
        raise ValueError("本回合该动作资源已用完")
    else:
        if attack:
            b["attack_source_nonmagic"] = False
        b[cost] -= 1
    if attack:
        from .martial_training import attacks_per_action

        b["ek_replacements"] = []
        b["attacks"] = attacks_per_action(room, c) - 1
        if blocked(c, "single_attack_action"):
            b["attacks"] = min(b["attacks"], 0)


def budget(c):
    movement = c["dnd"]["effective_speed"]
    from .rule_context import current_room
    from .psionic_powers import flight_speed

    room = current_room.get()
    if room:
        movement = max(movement, flight_speed(room, c))
    return dict(action=1, bonus=1, reaction=1, attacks=0, movement=movement)


def start_combat(room, enemies):
    if active(room):
        raise ValueError("战斗已经开始")
    if not isinstance(enemies, list) or not 1 <= len(enemies) <= 12:
        raise ValueError("添加1–12名敌人")
    party = room["characters"]
    opponents = []
    for raw in enemies:
        creature_type = creature_types.validate(raw.get("creature_type", "unknown"))
        if (
            type(raw.get("hp")) is not int
            or not 1 <= raw["hp"] <= 10000
            or not 1 <= raw.get("ac", 10) <= 30
        ):
            raise ValueError("敌人HP/AC无效")
        c = dict(
            id=uid(),
            name=str(raw.get("name", "敌人"))[:80],
            role="敌人",
            hp=raw["hp"],
            max_hp=raw["hp"],
            ac=raw.get("ac", 10),
            conditions=[],
            owner=None,
            mode="ai",
        )
        initialize(c, preserve_hp=True)
        c["ac"] = raw.get("ac", 10)
        c["dnd"]["abilities"]["dex"] = max(1, min(30, int(raw.get("dex", 10))))
        c["dnd"]["resistances"] = raw.get("resistances", [])
        c["dnd"]["immunities"] = raw.get("immunities", [])
        condition_immunities = raw.get("condition_immunities", [])
        if not isinstance(condition_immunities, list) or any(
            x not in cat.CONDITIONS and x != "exhaustion" for x in condition_immunities
        ):
            raise ValueError("状态免疫无效")
        c["dnd"]["condition_immunities"] = condition_immunities.copy()
        if "needs_sleep" in raw:
            if type(raw["needs_sleep"]) is not bool:
                raise ValueError("睡眠需求必须是布尔值")
            c["dnd"]["needs_sleep"] = raw["needs_sleep"]
        c["dnd"]["npc"] = True
        c["dnd"]["creature_type"] = creature_type
        c["dnd"]["npc_ac"] = raw.get("ac", 10)
        c["dnd"]["size"] = int(raw.get("size", 2))
        c["dnd"]["enemy_attack_bonus"] = int(raw.get("attack_bonus", 3))
        c["dnd"]["enemy_damage"] = str(raw.get("damage", "1d6+1"))
        c["dnd"]["enemy_damage_type"] = raw.get("damage_type", "slashing")
        if c["dnd"]["enemy_damage_type"] not in DAMAGE_TYPES:
            raise ValueError("敌人伤害类型无效")
        # Validate the damage expression without rolling it.
        n, s, *_ = rules.dice.parse_notation(c["dnd"]["enemy_damage"])
        if not 1 <= n <= 20 or not 2 <= s <= 100:
            raise ValueError("敌人伤害骰无效")
        opponents.append(c)
    results = []
    for c in party + opponents:
        if not c.get("dnd"):
            initialize(c, preserve_hp=True)
        r = d20(
            c,
            "dex",
            "check",
            dc=0,
            initiative=True,
            advantage=__import__(
                "app.martial_training", fromlist=["initiative_advantage"]
            ).initiative_advantage(room, c),
        )
        if c["dnd"]["background"] == "criminal":
            r["total"] += c["dnd"]["proficiency"]
        results.append(dict(id=c["id"], name=c["name"], initiative=r["total"]))
    results.sort(key=lambda r: r["initiative"], reverse=True)
    room["combat"] = dict(
        active=True,
        enemies=opponents,
        order=[r["id"] for r in results],
        index=0,
        round=1,
        serial=1,
        budgets={c["id"]: budget(c) for c in party + opponents},
    )
    room["initiative"] = results
    return dict(order=results, current=results[0]["name"])


@with_room
def next_turn(room):
    if not active(room):
        raise ValueError("当前不在战斗中")
    combat = room["combat"]
    previous = combat["order"][combat["index"]]
    from . import rule_runtime

    rule_runtime.on_turn(room, "turn_end", previous)
    for other in actors(room):
        other["dnd"]["effects"] = [
            e
            for e in other["dnd"].get("effects", [])
            if not (
                e.get("expires_at_end") == previous
                and e.get("created_serial", 0) < combat["serial"]
            )
        ]
    if previous in combat["order"]:
        combat["index"] = combat["order"].index(previous) + 1
    combat["serial"] += 1
    if combat["index"] >= len(combat["order"]):
        combat["index"] = 0
        combat["round"] += 1
        room["elapsed_hours"] = room.get("elapsed_hours", 0) + 1 / 600
    c = actor(room, combat["order"][combat["index"]])
    concentration = c["dnd"].get("concentration")
    if (
        concentration
        and not concentration.get("rule_runtime")
        and concentration.get("remaining_rounds") is not None
    ):
        concentration["remaining_rounds"] -= 1
        if concentration["remaining_rounds"] <= 0:
            drop_concentration(room, c)
    for other in actors(room):
        effects = other["dnd"].get("effects", [])
        other["dnd"]["effects"] = [
            e for e in effects if e.get("expires_at_start") != c["id"]
        ]
        refresh(other)
    combat["budgets"][c["id"]] = budget(c)
    for _ in range(33):
        started = c["id"]
        rule_runtime.on_turn(room, "turn_start", started)
        if any(a["id"] == started for a in actors(room)):
            break
        c = actor(room, combat["order"][combat["index"]])
        combat["budgets"][c["id"]] = budget(c)
    abilities.start_turn(room, c)
    return dict(
        current=c["name"],
        round=combat["round"],
        needs_death_save=c["hp"] == 0
        and not c["dnd"]["death"]["dead"]
        and not c["dnd"]["death"]["stable"],
    )


def resolve_unarmed(room, c, command):
    target = actor(room, command["target_id"])
    choice = command.get("choice", "damage")
    if choice not in ("damage", "grapple", "shove"):
        raise ValueError("无效徒手攻击选项")
    if int(command.get("distance", 5)) > 5:
        raise ValueError("徒手攻击需要近身")
    if (
        target["dnd"].get("size", 2) > c["dnd"].get("size", 2) + 1
        and choice != "damage"
    ):
        raise ValueError("目标体型过大，无法擒抱或推撞")
    turn_budget(room, c, attack=True, action_tag="attack")
    s = c["dnd"]
    martial = s["class_id"] == "monk" and s["armor"] == "none" and not s["shield"]
    ability = max(("str", "dex"), key=lambda a: s["abilities"][a]) if martial else "str"
    if choice == "damage":
        r = d20(c, ability, "attack", dc=target["ac"], attack_target=target)
        r["total"] += s["proficiency"]
        hit = r["natural"] == 20 or r["natural"] != 1 and r["total"] >= target["ac"]
        die = (
            12
            if s["level"] >= 17
            else 10 if s["level"] >= 11 else 8 if s["level"] >= 5 else 6
        )
        base = (
            rules.roll(f"{2 if r['natural']==20 else 1}d{die}")["total"]
            if martial and hit
            else 1
        )
        amount = max(0, base + modifier(s["abilities"][ability]))
        if martial and hit:
            from .rule_ongoing import damage_roll as modify_damage_roll

            amount = max(0, modify_damage_roll(room, c, amount)[0])
        result = (
            damage(room, target, amount, "bludgeoning", r["natural"] == 20)
            if hit
            else None
        )
        r = {"attack": r, "damage": result}
    else:
        save_ability = max(
            ("str", "dex"),
            key=lambda a: modifier(target["dnd"]["abilities"][a])
            + (target["dnd"]["proficiency"] if a in target["dnd"]["saves"] else 0),
        )
        dc = 8 + modifier(s["abilities"][ability]) + s["proficiency"]
        r = d20(target, save_ability, "save", dc=dc)
        if not r["success"]:
            if choice == "grapple":
                add_condition(room, target, "grappled")
                target["dnd"]["effects"].append(
                    dict(type="grapple", source=c["id"], dc=dc)
                )
            else:
                add_condition(room, target, "prone")
        r["ruling_required"] = (
            "确认目标体型不超过自身一个级别；擒抱需有空手，推撞可改为推离5英尺。"
        )
    return r


@with_room
def attack(
    room,
    c,
    target,
    weapon_id="longsword",
    distance=5,
    advantage=False,
    disadvantage=False,
    cover=0,
    mastery=False,
    versatile=False,
    reaction=False,
    *,
    light_extra=False,
    hand=None,
    attack_mode="auto",
    unarmed_damage="auto",
    mastery_choice=None,
    push_to=None,
    push_distance=10,
    separate_attack=False,
    maneuver_token=None,
    ability_override=None,
    damage_type_override=None,
    extra_damage_dice=None,
    extra_damage_sides=None,
    extra_damage_type=None,
    spell_attack=False,
):
    s = c["dnd"]
    from . import tactical

    martial_unarmed = (
        weapon_id == "unarmed"
        and s["class_id"] == "monk"
        and s["armor"] == "none"
        and not s.get("shield")
    )
    from .rule_runtime import dispatch_event

    dispatch_event(
        room, c, "attack_declared", dict(actor_id=c["id"], target_id=target["id"])
    )
    if target.get("summon"):
        target["summon"].setdefault("attacked_by", [])
        if c["id"] not in target["summon"]["attacked_by"]:
            target["summon"]["attacked_by"].append(c["id"])
    from .rule_entities import natural_weapon, natural_weapons

    natural = natural_weapon(c, weapon_id) if natural_weapons(c) is not None else None
    w = (
        dict(
            id=natural["id"],
            name=natural["name"],
            damage=natural["damage"],
            damage_type=natural["damage_type"],
            properties=["ranged"] if natural["range"][1] > 5 else [],
            range=natural["range"],
            martial=False,
        )
        if natural
        else cat.WEAPONS.get(weapon_id)
    )
    if weapon_id == "unarmed" and not s.get("npc"):
        w = dict(
            id="unarmed",
            name="徒手攻击",
            damage=(
                (
                    "1d"
                    + str(
                        12
                        if s["level"] >= 17
                        else 10 if s["level"] >= 11 else 8 if s["level"] >= 5 else 6
                    )
                )
                if martial_unarmed
                else "1"
            ),
            damage_type="bludgeoning",
            properties=[],
            range=[5, 5],
            martial=False,
            versatile=None,
        )
    if (
        not s.get("npc")
        and not natural
        and (not w or weapon_id not in s["weapons"] and weapon_id != "unarmed")
    ):
        raise ValueError("角色未装备此武器")
    from .psionic_powers import cover_bonus

    cover = max(cover, cover_bonus(target))
    if cover not in (0, 2, 5):
        raise ValueError("掩护只能是0、2或5；全掩护不能攻击")
    if distance < 0:
        raise ValueError("距离不能为负")
    if s.get("npc") and not natural:
        w = dict(
            id="npc",
            name="怪物攻击",
            damage=s["enemy_damage"],
            damage_type=s.get("enemy_damage_type", "slashing"),
            properties=["ranged"] if s.get("enemy_range", [5, 5])[1] > 5 else [],
            range=s.get("enemy_range", [5, 5]),
            martial=False,
        )
    if attack_mode not in {"auto", "melee", "ranged"}:
        raise ValueError("攻击方式无效")
    if attack_mode == "ranged" and not (
        "ranged" in w["properties"] or "thrown" in w["properties"]
    ):
        raise ValueError("该武器不能进行远程攻击")
    if attack_mode == "melee" and "ranged" in w["properties"]:
        raise ValueError("远程武器的临时近战用法尚需专门规则")
    ranged = (
        "ranged" in w["properties"]
        or "thrown" in w["properties"]
        and (distance > 5 or attack_mode == "ranged")
    )
    from . import combat_styles as styles

    styled_unarmed = False
    if weapon_id == "unarmed":
        die = styles.unarmed_die(room, c)
        native_die = int(w["damage"].split("d")[-1]) if "d" in w["damage"] else 0
        if unarmed_damage == "style" and not die:
            raise ValueError("未获得徒手战斗风格")
        if die and (
            unarmed_damage == "style" or unarmed_damage == "auto" and die > native_die
        ):
            w = dict(w, damage=f"1d{die}")
            styled_unarmed = True
    if distance > (
        w["range"][1] if ranged else 10 if "reach" in w["properties"] else w["range"][0]
    ):
        raise ValueError("目标超出武器射程")
    if ranged and distance > w["range"][0]:
        disadvantage = True
    if (
        ranged
        and distance <= 5
        and not set(target["conditions"]) & INCAP
        and target["hp"] > 0
    ):
        disadvantage = True
    cond = set(c["conditions"])
    tc = set(target["conditions"])
    if cond & {"blinded", "poisoned", "frightened", "prone", "restrained"}:
        disadvantage = True
    if "invisible" in cond and not tactical.can_see(room, target["id"], c["id"]):
        advantage = True
    if tc & {
        "blinded",
        "restrained",
        "paralyzed",
        "petrified",
        "stunned",
        "unconscious",
    }:
        advantage = True
    if (
        any(e.get("type") == "dodge" for e in target["dnd"]["effects"])
        and target["dnd"]["effective_speed"] > 0
        and not tc & INCAP
        and (
            not active(room)
            or not tactical.enabled(room)
            or tactical.can_see(room, target["id"], c["id"])
        )
    ):
        disadvantage = True
    if any(e.get("type") == "guiding-bolt" for e in target["dnd"]["effects"]):
        advantage = True
        target["dnd"]["effects"] = [
            e for e in target["dnd"]["effects"] if e.get("type") != "guiding-bolt"
        ]
    if "invisible" in tc and not tactical.can_see(room, c["id"], target["id"]):
        disadvantage = True
    if "prone" in tc:
        if distance <= 5:
            advantage = True
        else:
            disadvantage = True
    effects = s.get("effects", [])
    if any(e.get("type") in {"sap", "vicious-mockery"} for e in effects):
        disadvantage = True
        s["effects"] = [
            e for e in effects if e.get("type") not in {"sap", "vicious-mockery"}
        ]
    if any(e.get("type") == "vex" and e.get("target") == target["id"] for e in effects):
        advantage = True
        s["effects"] = [
            e
            for e in effects
            if not (e.get("type") == "vex" and e.get("target") == target["id"])
        ]
    ability = "dex" if ranged and "thrown" not in w["properties"] else "str"
    if "finesse" in w["properties"] or martial_unarmed:
        ability = max(("str", "dex"), key=lambda a: s["abilities"][a])
    if ability_override:
        if not spell_attack or ability_override not in {
            "str",
            "dex",
            "con",
            "int",
            "wis",
            "cha",
        }:
            raise ValueError("施法武器攻击属性无效")
        ability = ability_override
    if "heavy" in w["properties"] and s["abilities"]["dex" if ranged else "str"] < 13:
        disadvantage = True
    if versatile and not w.get("versatile"):
        raise ValueError("该武器没有双用属性")
    if ("two-handed" in w["properties"] or versatile) and s.get("shield"):
        raise ValueError("持盾时不能双手使用此武器")
    if (
        ("two-handed" in w["properties"] or versatile)
        and s.get("inventory_version") == 1
        and len(styles.held(room, c)) > 1
    ):
        raise ValueError("另一只手持有武器时不能双手攻击，请先调整装备")
    if versatile and ranged:
        raise ValueError("多用伤害骰只适用于双手近战攻击")
    from . import martial_training as training

    mastery_property = training.mastery_property(
        room, c, weapon_id, w, mastery, mastery_choice
    )
    style_values = styles.bonuses(
        room, c, dict(w, id=weapon_id), ranged, versatile, light_extra
    )
    identity = styles.light_budget(
        room, c, dict(w, id=weapon_id), hand, light_extra, reaction
    )
    if not light_extra and not separate_attack:
        turn_budget(
            room,
            c,
            "reaction" if reaction else "action",
            attack=not reaction,
            action_tag="attack" if not reaction else None,
        )
    disadvantage = styles.protection(room, c, target) or disadvantage
    disadvantage = disadvantage or abilities.warding_flare(room, c, target)
    from .common_actions import assist, break_hide

    advantage = (
        training.attack_advantage(room, c, target)
        or assist(room, c, "attack", target=target)
        or advantage
    )
    from . import battle_maneuvers as bm

    maneuver_frame = bm.new_attack(
        room,
        c,
        target,
        weapon=True,
        melee=not ranged,
        damage_type=w["damage_type"],
        attack_action=not reaction and not light_extra and not separate_attack,
        damage_floor=style_values["floor"],
        prepaid=maneuver_token,
    )
    maneuver_frame["reach"] = 10 if "reach" in w["properties"] else 5
    bm_adv, bm_dis = bm.before_attack(room, c, target, maneuver_frame)
    advantage = advantage or bm_adv
    disadvantage = disadvantage or bm_dis
    r = d20(
        c,
        ability,
        "attack",
        dc=target["ac"] + cover,
        attack_target=target,
        advantage=advantage,
        disadvantage=disadvantage,
    )
    break_hide(room, c, "进行了攻击检定")
    from .character_rules import weapon_proficient

    bonus = (
        (natural["bonus"] if natural else s["enemy_attack_bonus"])
        - modifier(s["abilities"][ability])
        if s.get("npc") or natural
        else (
            s["proficiency"]
            if weapon_proficient(s, w)
            else 0
        )
    )
    from .character_rules import has

    from .rule_constraints import weapon_bonus as spell_weapon_bonus

    bonus += w.get("magic_bonus", 0) + spell_weapon_bonus(c, weapon_id)
    if (
        ranged
        and "ranged" in w["properties"]
        and has(s, "archery")
        and not styles.installed(c, "archery")
    ):
        bonus += 2
    bonus += style_values["attack"]
    r["total"] += bonus
    r["bonus"] += bonus
    natural_critical = r["natural"] >= training.weapon_critical_threshold(room, c)
    hit = natural_critical or r["natural"] != 1 and r["total"] >= r["dc"]
    hit = bm.after_roll(room, c, target, maneuver_frame, r, hit)
    if hit:
        from .rule_reactions import before_hit

        hit = before_hit(
            room, c, target, r, natural_critical=natural_critical, melee=not ranged
        )
    maneuver_frame["natural_critical"] = natural_critical
    crit = hit and (
        natural_critical or distance <= 5 and bool(tc & {"paralyzed", "unconscious"})
    )
    if s.get("npc") or natural:
        notation = w["damage"]
    else:
        notation = (
            w["versatile"] if versatile else w["damage"]
        ) + f"{modifier(s['abilities'][ability]):+d}"
    if hit and weapon_id != "unarmed" and not natural and not s.get("npc"):
        from .eldritch_knight import weapon_hit

        weapon_hit(room, c, target)
    damage_result = None
    amount = 0
    maneuver_extra = bm.on_hit(room, c, target, maneuver_frame, crit) if hit else 0
    if hit:
        dispatch_event(
            room,
            c,
            "attack_hit",
            dict(
                actor_id=c["id"],
                target_id=target["id"],
                result=r,
                weapon_damage_floor=style_values["floor"],
            ),
        )
    if hit:
        amount = (
            1 + modifier(s["abilities"]["str"])
            if weapon_id == "unarmed" and not martial_unarmed and not styled_unarmed
            else rules.roll(notation, minimum_face=style_values["floor"])["total"]
        )
        if crit:
            base = w["damage"] if not versatile else w["versatile"]
            dice_only = re.match(r"\d*d\d+", base)
            if dice_only:
                amount += rules.roll(dice_only[0], minimum_face=style_values["floor"])[
                    "total"
                ]
        amount += w.get("magic_bonus", 0) + spell_weapon_bonus(c, weapon_id)
        if (
            has(s, "dueling")
            and not styles.installed(c, "dueling")
            and weapon_id != "unarmed"
            and not ranged
            and not versatile
            and "two-handed" not in w["properties"]
        ):
            other = [
                key
                for slot, key in s.get("equipment_slots", {}).items()
                if slot in ("main_hand", "off_hand")
            ]
            # A shield is allowed; a second weapon prevents the Dueling bonus.
            from . import inventory

            weapon_count = (
                sum(
                    inventory.definition(room, inventory.find(c, key)["definition_id"])[
                        "kind"
                    ]
                    == "weapon"
                    for key in other
                )
                if s.get("inventory_version") == 1
                else 1
            )
            if weapon_count == 1:
                amount += 2
        amount += style_values["damage"]
        if light_extra and not style_values["light_ability"]:
            amount -= max(0, modifier(s["abilities"][ability]))
        from .rule_ongoing import damage_roll as modify_damage_roll

        amount += maneuver_extra
        extra_amount = 0
        if extra_damage_dice:
            extra_amount = rules.roll(
                f"{extra_damage_dice * (2 if crit else 1)}d{extra_damage_sides}"
            )["total"]
        if (
            weapon_id != "unarmed"
            or martial_unarmed
            or styled_unarmed
            or maneuver_extra
        ):
            amount, _ = modify_damage_roll(room, c, amount)
        base_damage_type = damage_type_override or w["damage_type"]
        damage_parts = None
        if extra_amount:
            extra_type = extra_damage_type or "radiant"
            if extra_type == base_damage_type:
                amount += extra_amount
            else:
                damage_parts = [
                    dict(
                        damage_type=base_damage_type,
                        incoming=max(0, amount),
                        applied=resisted_damage(
                            target, max(0, amount), base_damage_type
                        ),
                    ),
                    dict(
                        damage_type=extra_type,
                        incoming=extra_amount,
                        applied=resisted_damage(target, extra_amount, extra_type),
                    ),
                ]
                amount = sum(part["applied"] for part in damage_parts)
        damage_result = damage(
            room,
            target,
            max(0, amount),
            base_damage_type,
            crit,
            attack_source=c,
            attack_frame=maneuver_frame,
            _after_resistance=damage_parts is not None,
        )
        if damage_parts is not None:
            damage_result["parts"] = damage_parts
    if (
        hit
        and damage_result["applied"] > 0
        and weapon_id != "unarmed"
        and not natural
        and not s.get("npc")
    ):
        dispatch_event(
            room,
            c,
            "weapon_damage_dealt",
            dict(actor_id=c["id"], target_id=target["id"], result=damage_result),
        )
    if not reaction and not light_extra and not separate_attack:
        styles.note_light(c, identity)
    if mastery and not styles.mastered_weapon(room, c, weapon_id):
        raise ValueError("角色未掌握该武器的精通")
    mastery_result = None
    if mastery:
        prop = mastery_property
        if prop == "graze" and not hit:
            mastery_result = damage(
                room,
                target,
                max(0, modifier(s["abilities"][ability])),
                w["damage_type"],
            )
        if hit and (prop == "sap" or prop == "slow" and damage_result["applied"] > 0):
            target["dnd"]["effects"].append(
                dict(type=prop, source=c["id"], expires_at_start=c["id"])
            )
        if hit and damage_result["applied"] > 0 and prop == "vex":
            s["effects"].append(
                dict(
                    type="vex",
                    target=target["id"],
                    expires_at_end=c["id"],
                    created_serial=room["combat"]["serial"] if active(room) else 0,
                )
            )
        if hit and prop in ("slow", "sap"):
            refresh(target)
        if hit and prop == "topple":
            mastery_result = d20(
                target,
                "con",
                "save",
                dc=8 + modifier(s["abilities"][ability]) + s["proficiency"],
            )
            if not mastery_result["success"]:
                add_condition(room, target, "prone")
        if hit and prop == "push":
            mastery_result = training.push(room, c, target, push_to, push_distance)
        if prop == "nick":
            mastery_result = dict(
                property="nick",
                light_extra_available=not c["dnd"]
                .get("light_attack_window", {})
                .get("used", False),
            )
        if prop == "cleave":
            mastery_result = {
                "ruling_required": "额外攻击的目标、武器与每回合次数需主持者确认；本次主攻击已结算。"
            }
    training.attack_result(room, c, target, hit)
    if not hit:
        bm.finish_miss(room, c, target, maneuver_frame)
    if crit:
        training.critical_hit(room, c, target, r)
    return dict(
        weapon=w["name"],
        attack=r,
        hit=hit,
        critical=crit,
        damage=damage_result,
        mastery=mastery_result,
    )


def abilities_owned_resource(c, key):
    from .rule_runtime import owned_resource

    return owned_resource(c, key)


def resource_max(s, key):
    lv = s["level"]
    if key == "second_wind":
        return (
            (4 if lv >= 10 else 3 if lv >= 4 else 2)
            if s["class_id"] == "fighter"
            else 0
        )
    if key == "rage":
        return (
            (
                6
                if lv >= 17
                else 5 if lv >= 12 else 4 if lv >= 6 else 3 if lv >= 3 else 2
            )
            if s["class_id"] == "barbarian"
            else 0
        )
    if key == "focus":
        return lv if s["class_id"] == "monk" and lv >= 2 else 0
    return 0


@with_room
def rest(room, c, kind, hit_dice=0, *, advance_clock=True, stop_at_full_hp=False, ignore_cooldown=False):
    if active(room):
        raise ValueError("战斗中不能休息")
    s = c["dnd"]
    if c["hp"] <= 0:
        raise ValueError("开始休息时必须至少1HP")
    if kind == "short":
        if type(hit_dice) is not int or not 0 <= hit_dice <= s["hit_dice"]:
            raise ValueError("可用生命骰不足")
        recovered = 0
        spent = 0
        for _ in range(hit_dice):
            if stop_at_full_hp and c["hp"] + recovered >= c["max_hp"]:
                break
            recovered += max(
                0,
                rules.roll("d" + str(s["hit_die"]))["total"]
                + modifier(s["abilities"]["con"]),
            )
            spent += 1
        if c["hp"] > 0:
            heal(room, c, recovered)
        elif hit_dice:
            raise ValueError("0HP时不能自行短休消耗生命骰恢复")
        s["hit_dice"] -= spent
        if s["class_id"] == "warlock":
            s["slots"] = slots("warlock", s["level"])
        if s["class_id"] == "ranger" and s["level"] >= 10:
            s["exhaustion"] = max(0, s["exhaustion"] - 1)
        if s["class_id"] == "fighter" and not abilities_owned_resource(
            c, "second_wind"
        ):
            s["resources"]["second_wind"] = min(
                resource_max(s, "second_wind"), s["resources"]["second_wind"] + 1
            )
        if s["class_id"] == "monk":
            s["resources"]["focus"] = s["level"] if s["level"] >= 2 else 0
        if s["class_id"] == "barbarian":
            s["resources"]["rage"] = min(
                resource_max(s, "rage"), s["resources"]["rage"] + 1
            )
        hours = 1
    elif kind == "long":
        if c["hp"] <= 0:
            raise ValueError("开始长休时必须至少1HP")
        elapsed = room.get("elapsed_hours", 0)
        if not ignore_cooldown and s.get("last_long_rest") is not None and elapsed - s["last_long_rest"] < 16:
            raise ValueError("上次长休完成后至少等待16小时，才可开始下一次长休")
        c["hp"] = c["max_hp"]
        s["hit_dice"] = s["level"]
        s.pop("prayer_of_healing_received", None)
        s["slots"] = slots(s["class_id"], s["level"], s.get("subclass"))
        s["temp_hp"] = 0
        s["exhaustion"] = max(0, s["exhaustion"] - 1)
        s["heroic_inspiration"] = s["heroic_inspiration"] or s["species"] == "human"
        if not abilities_owned_resource(c, "second_wind"):
            s["resources"]["second_wind"] = resource_max(s, "second_wind")
        s["resources"]["rage"] = resource_max(s, "rage")
        s["resources"]["focus"] = (
            s["level"] if s["class_id"] == "monk" and s["level"] >= 2 else 0
        )
        drop_concentration(room, c)
        hours = 8
        s["last_long_rest"] = elapsed + hours
    else:
        raise ValueError("请选择短休或长休")
    if (
        kind == "long"
        and s["class_id"] == "ranger"
        and s.get("subclass") == "beast-master"
    ):
        s.pop("ranger_companion_hp", None)
    if kind == "long" and s["class_id"] in {"barbarian", "fighter", "paladin", "ranger", "rogue"}:
        s["mastery_retrain_available"] = True
    if kind == "long":
        from .character_rules import feat_ids

        s["feat_retraining"] = sorted(feat_ids(s) & {
            "feat:weapon-master", "feat:boon-of-energy-resistance",
        })
    abilities.after_rest(room, c, kind)
    if advance_clock:
        room["elapsed_hours"] = room.get("elapsed_hours", 0) + hours
    refresh(c)
    return dict(
        rest=kind,
        hp=c["hp"],
        hit_dice=s["hit_dice"],
        slots=s["slots"],
        elapsed_hours=room.get("elapsed_hours", 0),
    )


@with_room
@spell_scope
def cast(
    room,
    c,
    spell_id,
    target_ids,
    slot_level=0,
    distance=5,
    *,
    source=None,
    sculpt_targets=None,
    target_point=None,
    parameters=None,
):
    from . import rule_runtime
    from .rule_entities import check_cast

    check_cast(c)

    identifier = rule_runtime.library().alias("cast", spell_id)
    definition = rule_runtime.library().definitions[identifier] if identifier else None
    continuation_programs = (
        {
            spec.continuation_program
            for spec in rule_runtime.library().mechanics.values()
            if getattr(spec, "source_definition_id", None) == identifier
            and getattr(spec, "continuation_program", None)
        }
        if definition
        else set()
    )
    legacy_area = (
        identifier
        and target_point is None
        and any(
            program.id not in continuation_programs
            and program.target.area
            and (
                program.target.area.point_parameter
                or program.target.area.direction_parameter
            )
            for program in definition.programs
        )
    )
    if source is None and identifier and not legacy_area:
        return rule_runtime.run_legacy(
            room,
            c,
            "cast",
            spell_id,
            dict(
                targets=target_ids,
                slot_level=slot_level,
                target_point=target_point,
                sculpt_targets=sculpt_targets,
                parameters=parameters or {},
            ),
        )
    s = c["dnd"]
    spell = next((x for x in cat.spells() if x["id"] == spell_id), None)
    from .character_loadout import ready_spells

    if not spell or (source is None and spell_id not in ready_spells(s)):
        raise ValueError("角色未准备此法术或戏法")
    if not s["spellcasting"] and source is None:
        raise ValueError("角色没有此施法能力")
    if "V" in spell["components"] and any(
        e.get("type") == "silence" for e in s["effects"]
    ):
        raise ValueError("无法满足言语成分")
    if spell["casting_time"].startswith("Reaction"):
        raise ValueError("反应法术需触发条件与时机裁定，请使用规则查询及主持者裁定")
    if spell["casting_time"].startswith(
        ("1 minute", "10 minute", "1 hour", "8 hour", "12 hour")
    ):
        raise ValueError("长时间施法需主持者处理持续动作与打断，不能作为瞬间施法")
    targets = [actor(room, k) for k in target_ids]
    if len(target_ids) != len(set(target_ids)) or not 1 <= len(targets) <= 20:
        raise ValueError("目标必须唯一，数量为1–20")
    range_match = re.search(r"(\d+) feet", spell["range"])
    if (
        range_match
        and distance > int(range_match[1])
        or spell["range"] == "Touch"
        and distance > 5
    ):
        raise ValueError("目标超过法术距离")
    if distance < 0:
        raise ValueError("距离不能为负")
    cost = "bonus" if spell["casting_time"].startswith("Bonus Action") else "action"
    if spell["level"] and source is None:
        if (
            type(slot_level) is not int
            or slot_level < spell["level"]
            or slot_level > 9
            or s["slots"].get(str(slot_level), {}).get("remaining", 0) <= 0
        ):
            raise ValueError("法术位等级或剩余数量不足")
        serial = room["combat"]["serial"] if active(room) else None
        if serial is not None and s.get("slot_serial") == serial:
            raise ValueError("2024规则：同一回合最多消耗一个法术位施法")
    elif slot_level and source is None:
        raise ValueError("戏法不消耗法术位")
    # Only common, unambiguous effects are automated; other SRD spells retain a source-backed ruling.
    single = {
        "cure-wounds",
        "healing-word",
        "magic-missile",
        "fire-bolt",
        "ray-of-frost",
        "eldritch-blast",
        "sacred-flame",
        "guiding-bolt",
        "poison-spray",
        "inflict-wounds",
        "vicious-mockery",
        "heal",
        "mage-armor",
    }
    if spell_id in single and len(targets) != 1:
        raise ValueError("此自动结算入口一次选择一个目标")
    if spell_id == "bless" and len(targets) > 3 + slot_level - 1:
        raise ValueError("祝福术目标数量超出法术位允许值")
    sculpt_targets = sculpt_targets or []
    school = abilities.spell_school(spell)
    from . import tactical

    if sculpt_targets:
        if (
            not isinstance(sculpt_targets, list)
            or "blinded" in c["conditions"]
            or not abilities.has(c, "Sculpt Spells")
            or school != "Evocation"
            or source is not None
            or spell_id not in {"fireball", "burning-hands"}
            or len(sculpt_targets) > 1 + slot_level
            or len(set(sculpt_targets)) != len(sculpt_targets)
            or any(
                key not in target_ids
                or key == c["id"]
                or "invisible" in actor(room, key)["conditions"]
                for key in sculpt_targets
            )
            or active(room)
            and tactical.enabled(room)
            and any(not tactical.can_see(room, c["id"], key) for key in sculpt_targets)
        ):
            raise ValueError("塑形法术的保护目标无效、不可见或数量超限")
    if spell_id == "mage-armor" and targets[0]["dnd"]["armor"] != "none":
        raise ValueError("法师护甲不能选择穿着护甲的目标")
    turn_budget(room, c, cost=cost, magic=True)
    from .common_actions import break_hide

    if "V" in spell.get("components", ""):
        break_hide(room, c, "施放带言语成分的法术")
    if spell["level"] and source is None:
        s["slots"][str(slot_level)]["remaining"] -= 1
        if active(room):
            s["slot_serial"] = room["combat"]["serial"]
    from .rule_runtime import dispatch_event
    from .store import uid

    pending_cast = dict(
        cast_id="legacy:" + uid(),
        actor_id=c["id"],
        target_id=c["id"],
        spell_target_ids=target_ids,
        source_kind="spell",
        spell_id="spell." + spell_id.replace("-", "_"),
        cast_has_components=any(
            component in spell.get("components", "") for component in ("V", "S", "M")
        ),
        slot_level=slot_level if source is None else 0,
        school=school,
        wizard_spell="wizard" in spell.get("classes", []),
    )
    dispatch_event(room, c, "spell_declared", pending_cast)
    if pending_cast.get("interrupted"):
        from .rule_conditions import activity

        activity(room, c, "spell_cast")
        if pending_cast.get("refund_slot") and spell["level"] and source is None:
            s["slots"][str(slot_level)]["remaining"] += 1
            s.pop("slot_serial", None)
        return dict(
            spell=spell["name"],
            slot_level=slot_level,
            effects=[],
            concentration=s.get("concentration"),
            ruling_required=False,
            interrupted=True,
        )
    if spell["concentration"]:
        drop_concentration(room, c)
        duration = re.search(r"(\d+) (minute|hour|day)", spell["duration"])
        rounds = (
            int(duration[1]) * ({"minute": 10, "hour": 600, "day": 14400}[duration[2]])
            if duration
            else None
        )
        s["concentration"] = {
            "spell": spell_id,
            "duration": spell["duration"],
            "remaining_rounds": rounds,
        }
    effects = []
    empowered_used = False

    def spell_damage(*args, **kw):
        return damage(
            *args,
            **kw,
            spell=True,
            spell_id="spell." + spell_id.replace("-", "_"),
            damage_source=c,
        )

    def damage_roll(notation):
        nonlocal empowered_used
        value = rules.roll(notation)["total"]
        from .rule_ongoing import damage_roll as modify_damage_roll

        value, _ = modify_damage_roll(room, c, value)
        if (
            not empowered_used
            and source is None
            and school == "Evocation"
            and "wizard" in spell.get("classes", [])
            and abilities.has(c, "Empowered Evocation")
        ):
            value += modifier(s["abilities"]["int"])
            empowered_used = True
        return max(0, value)

    def healing_amount(value):
        if source is None and slot_level and abilities.has(c, "Disciple of Life"):
            value += 2 + slot_level
        return max(0, value)

    casting_ability = s["spellcasting"] or cat.CLASSES[s["class_id"]]["primary"]
    mod = source["modifier"] if source else modifier(s["abilities"][casting_ability])
    tier = 1 + sum(s["level"] >= x for x in (5, 11, 17))
    if spell_id in ("cure-wounds", "healing-word"):
        die = 8 if spell_id == "cure-wounds" else 4
        amount = healing_amount(
            slot_level * 2 * die + mod
            if abilities.has(c, "Supreme Healing")
            else rules.roll(f"{slot_level*2}d{die}{mod:+d}")["total"]
        )
        effects = [heal(room, targets[0], amount)]
    elif spell_id == "mage-armor":
        target = targets[0]
        target["dnd"]["effects"] = [
            e for e in target["dnd"]["effects"] if e.get("type") != "mage-armor"
        ]
        target["dnd"]["effects"].append(
            dict(
                type="mage-armor",
                expires_hours=room.get("elapsed_hours", 0) + 8,
            )
        )
        refresh(target)
        effects = [dict(target=target["id"], ac=target["ac"], duration_hours=8)]
    elif spell_id == "heal":
        target = targets[0]
        effects = [heal(room, target, healing_amount(70 + 10 * (slot_level - 6)))]
        for condition in ("blinded", "deafened", "poisoned"):
            add_condition(room, target, condition, remove=True)
    elif spell_id in ("inflict-wounds", "vicious-mockery"):
        target = targets[0]
        save = d20(
            target,
            "con" if spell_id == "inflict-wounds" else "wis",
            "save",
            dc=source["save_dc"] if source else s["spell_dc"],
            spell=True,
        )
        notation = f"{slot_level+1}d10" if spell_id == "inflict-wounds" else f"{tier}d6"
        value = damage_roll(notation)
        value = (
            value // 2
            if save["success"] and spell_id == "inflict-wounds"
            else (
                value // 2
                if save["success"]
                and abilities.has(c, "Potent Cantrip")
                and spell["level"] == 0
                else 0 if save["success"] else value
            )
        )
        effects = [
            dict(
                target=target["id"],
                save=save,
                damage=spell_damage(
                    room,
                    target,
                    max(0, value),
                    "necrotic" if spell_id == "inflict-wounds" else "psychic",
                ),
            )
        ]
        if spell_id == "vicious-mockery" and not save["success"]:
            target["dnd"]["effects"].append(
                dict(
                    type="vicious-mockery",
                    expires_at_end=target["id"],
                    created_serial=room["combat"]["serial"] if active(room) else 0,
                )
            )
    elif spell_id == "magic-missile":
        dispatch_event(
            room, c, "spell_targeted", dict(pending_cast, target_id=targets[0]["id"])
        )
        amount = (damage_roll("d4") + 1) * (slot_level + 2)
        effects = [spell_damage(room, targets[0], amount, "force")]
    elif spell_id in (
        "fire-bolt",
        "ray-of-frost",
        "eldritch-blast",
        "guiding-bolt",
        "poison-spray",
    ):
        t = targets[0]
        count = tier if spell_id == "eldritch-blast" else 1
        for _ in range(count):
            tc = set(t["conditions"])
            ad = (
                bool(
                    tc
                    & {
                        "blinded",
                        "restrained",
                        "paralyzed",
                        "petrified",
                        "stunned",
                        "unconscious",
                    }
                )
                or "invisible" in c["conditions"]
                and not tactical.can_see(room, t["id"], c["id"])
            )
            dis = (
                distance <= 5
                and not tc & INCAP
                and t["hp"] > 0
                or "invisible" in tc
                and not tactical.can_see(room, c["id"], t["id"])
                or ("prone" in tc and distance > 5)
            )
            if "prone" in tc and distance <= 5:
                ad = True
            if any(e.get("type") in {"sap", "vicious-mockery"} for e in s["effects"]):
                dis = True
                s["effects"] = [
                    e
                    for e in s["effects"]
                    if e.get("type") not in {"sap", "vicious-mockery"}
                ]
            from .combat_styles import protection

            from . import martial_training as training

            ad = training.attack_advantage(room, c, t) or ad
            dis = protection(room, c, t) or dis
            dis = dis or abilities.warding_flare(room, c, t)
            from . import battle_maneuvers as bm

            maneuver_frame = bm.new_attack(room, c, t, weapon=False, melee=False)
            bm_adv, bm_dis = bm.before_attack(room, c, t, maneuver_frame)
            ad = ad or bm_adv
            dis = dis or bm_dis
            r = d20(
                c,
                casting_ability,
                "attack",
                dc=t["ac"]
                + __import__(
                    "app.psionic_powers", fromlist=["cover_bonus"]
                ).cover_bonus(t),
                advantage=ad,
                disadvantage=dis,
                attack_target=t,
            )
            correction = (
                (source["attack_bonus"] - r["bonus"]) if source else s["proficiency"]
            )
            r["total"] += correction
            r["bonus"] += correction
            hit = r["natural"] == 20 or r["natural"] != 1 and r["total"] >= r["dc"]
            hit = bm.after_roll(room, c, t, maneuver_frame, r, hit)
            if hit:
                from .rule_reactions import before_hit

                hit = before_hit(room, c, t, r, natural_critical=r["natural"] == 20)
            maneuver_frame["natural_critical"] = r["natural"] == 20
            training.attack_result(room, c, t, hit)
            effect = {"attack": r, "hit": hit}
            if hit or spell["level"] == 0 and abilities.has(c, "Potent Cantrip"):
                critical = hit and (
                    r["natural"] == 20
                    or distance <= 5
                    and bool(tc & {"paralyzed", "unconscious"})
                )
                dice_count = (
                    4 + slot_level - 1
                    if spell_id == "guiding-bolt"
                    else 1 if spell_id == "eldritch-blast" else tier
                ) * (2 if critical else 1)
                die = (
                    12
                    if spell_id == "poison-spray"
                    else (
                        8
                        if spell_id == "ray-of-frost"
                        else 6 if spell_id == "guiding-bolt" else 10
                    )
                )
                damage_type = (
                    "poison"
                    if spell_id == "poison-spray"
                    else (
                        "cold"
                        if spell_id == "ray-of-frost"
                        else (
                            "radiant"
                            if spell_id == "guiding-bolt"
                            else "force" if spell_id == "eldritch-blast" else "fire"
                        )
                    )
                )
                effect["damage"] = spell_damage(
                    room,
                    t,
                    (
                        damage_roll(f"{dice_count}d{die}")
                        + bm.on_hit(room, c, t, maneuver_frame, critical)
                        if hit
                        else damage_roll(f"{dice_count}d{die}")
                    )
                    // (1 if hit else 2),
                    damage_type,
                    critical,
                    attack_source=c if hit else None,
                    attack_frame=maneuver_frame if hit else None,
                )
            if hit and spell_id in ("ray-of-frost", "guiding-bolt"):
                t["dnd"]["effects"].append(
                    dict(
                        type=spell_id,
                        source=c["id"],
                        **(
                            {"expires_at_start": c["id"]}
                            if spell_id == "ray-of-frost"
                            else {
                                "expires_at_end": c["id"],
                                "created_serial": (
                                    room["combat"]["serial"] if active(room) else 0
                                ),
                            }
                        ),
                    )
                )
                refresh(t)
            if not hit:
                bm.finish_miss(room, c, t, maneuver_frame)
            if hit and critical:
                training.critical_hit(room, c, t, r)
            effects.append(effect)
    elif spell_id in ("fireball", "burning-hands", "sacred-flame"):
        dtype = "radiant" if spell_id == "sacred-flame" else "fire"
        notation = (
            f"{tier}d8"
            if spell_id == "sacred-flame"
            else (
                f"{8+slot_level-3}d6"
                if spell_id == "fireball"
                else f"{3+slot_level-1}d6"
            )
        )
        amount = damage_roll(notation)
        for t in targets:
            save = (
                dict(total=None, success=True, automatic=True, source="sculpt-spells")
                if t["id"] in sculpt_targets
                else d20(
                    t,
                    "dex",
                    "save",
                    dc=source["save_dc"] if source else s["spell_dc"],
                    spell=True,
                )
            )
            n = (
                amount // 2
                if save["success"]
                and spell_id == "sacred-flame"
                and abilities.has(c, "Potent Cantrip")
                else (
                    0
                    if save["success"] and spell_id == "sacred-flame"
                    else amount // 2 if save["success"] else amount
                )
            )
            if t["id"] in sculpt_targets:
                save = dict(
                    total=None, success=True, automatic=True, source="sculpt-spells"
                )
                n = 0
            effects.append(
                {
                    "target": t["id"],
                    "save": save,
                    "damage": spell_damage(room, t, n, dtype),
                }
            )
    elif spell_id == "bless":
        for t in targets:
            t["dnd"]["effects"].append(
                dict(type="bless", concentration_source=c["id"], duration=10)
            )
        effects = [{"bless": target_ids}]
    else:
        effects = [
            {
                "ruling_required": True,
                "page": spell["page"],
                "description": spell["text"],
            }
        ]
    if (
        source is None
        and slot_level
        and not any(e.get("ruling_required") for e in effects)
    ):
        abilities.ward_on_cast(c, spell, slot_level)
        if (
            abilities.has(c, "Blessed Healer")
            and spell_id in {"cure-wounds", "healing-word", "heal"}
            and any(t["id"] != c["id"] for t in targets)
        ):
            effects.append(dict(blessed_healer=heal(room, c, 2 + slot_level)))
    from .rule_conditions import activity

    activity(room, c, "spell_cast")
    return dict(
        spell=spell["name"],
        slot_level=slot_level,
        effects=effects,
        concentration=s["concentration"],
        ruling_required=any(e.get("ruling_required") for e in effects),
    )


def _execute(room, command):
    if room.get("ruleset") != RULESET:
        raise ValueError("请先启用 D&D 2024 规则")
    op = command.get("op")
    c = actor(room, command["actor_id"]) if command.get("actor_id") else None
    if (
        c
        and op not in {"move", "attack", "unarmed", "reaction"}
        and not (op == "action" and command.get("action") == "attack")
    ):
        c["dnd"].pop("bm_last_move", None)
    if op == "exploration_ruling":
        from .story_rulings import _apply

        return _apply(
            room, command["ruling"], publish_narration=command.get("publish_narration", True)
        )
    if op == "set_wind":
        from .rule_wind import set_wind

        r = set_wind(room, command.get("wind"))
        text = "战场风力已更新为" + ("强风" if r["wind"] == "strong" else "平静")
    elif op == "confirm_rule_growth":
        from .rule_actions import confirm_growth

        r = confirm_growth(room, c, command.get("confirmation_id"))
        text = "已确认数据规则成长内容"
    elif op in {"task_release", "task_cancel", "task_maintain", "task_observe"}:
        from .rule_workflows import command as task_command

        r = task_command(room, c, command)
        text = "持续任务已更新"
    elif op == "command_entity":
        from .rule_entities import command_entity

        r = command_entity(room, c, command.get("target_id"))
        text = "已向召唤物下达指令"
    elif op == "dismiss_form":
        from .rule_entities import end_form

        end_form(room, c)
        r = dict(dismissed=True)
        text = "已结束变形"
    elif op == "dismiss_entity":
        from .rule_entities import dismiss

        target = actor(room, command.get("target_id"))
        if target.get("summon", {}).get("source") != c["id"]:
            raise ValueError("只能遣散自己的召唤物")
        dismiss(room, target["id"])
        r = dict(dismissed=True)
        text = "已遣散召唤物"
    elif op == "check":
        skill = command.get("skill")
        ability = (
            cat.SKILLS[skill][0]
            if skill in cat.SKILLS
            else command.get("ability", "wis")
        )
        r = d20(
            c,
            ability,
            command.get("kind", "check"),
            skill,
            int(command.get("dc", 10)),
            bool(command.get("advantage")),
            bool(command.get("disadvantage")),
            tool=command.get("tool"),
        )
        label = (
            cat.SKILLS[skill][1] if skill in cat.SKILLS else cat.ABILITIES[ability]
        ) + ("豁免" if command.get("kind") == "save" else "检定")
        r["notation"] = label
        text = f"{c['name']} {label}：{r['total']} / DC {r['dc']} → {'成功' if r['success'] else '失败'}"
    elif op == "start_combat":
        r = start_combat(room, command.get("enemies", []))
        text = "战斗开始 · " + " → ".join(x["name"] for x in r["order"])
    elif op == "next_turn":
        r = next_turn(room)
        text = f"第{r['round']}轮 · 轮到 {r['current']}" + (
            "，需要濒死豁免" if r["needs_death_save"] else ""
        )
    elif op == "end_combat":
        if not active(room):
            raise ValueError("当前不在战斗中")
        from .common_actions import end_combat

        end_combat(room)
        room["combat"]["active"] = False
        for participant in actors(room):
            participant["dnd"]["effects"] = [
                e
                for e in participant["dnd"]["effects"]
                if not (e.get("expires_at_start") or e.get("expires_at_end"))
            ]
            refresh(participant)
        r = {"ended": True}
        text = "战斗结束。"
    elif op == "action":
        action = command.get("action")
        if action not in (
            "attack",
            "dash",
            "dodge",
            "disengage",
            "help",
            "hide",
            "ready",
            "search",
            "study",
            "influence",
            "utilize",
            "rouse",
            "stand",
            "move",
        ):
            raise ValueError("未知战斗动作")
        from .rule_constraints import blocked

        if blocked(c, "forced_dodge") and action != "dodge":
            raise ValueError("当前状态强制执行闪避动作")
        if not active(room):
            raise ValueError("此入口用于已开始的战斗")
        if room["combat"]["order"][room["combat"]["index"]] != c["id"]:
            raise ValueError("尚未轮到该角色")
        from . import rule_runtime

        if rule_runtime.library().alias("action", action):
            r = rule_runtime.run_legacy(room, c, "action", action, command)
            emit(
                room,
                "rules",
                c["name"]
                + " 执行 "
                + rule_runtime.library()
                .definitions[rule_runtime.library().alias("action", action)]
                .name,
                c["name"],
                result=r,
                operation=op,
                character_id=c["id"],
                ruleset="2024",
            )
            return r
        b = room["combat"]["budgets"][c["id"]]
        if action in ("stand", "move"):
            from .rule_control import restricted as control_restricted

            if action == "stand" and control_restricted(c, "prevent_self_stand"):
                raise ValueError("当前法术使目标不能自行结束倒地状态")
            if action == "stand" and "prone" not in c["conditions"]:
                raise ValueError("当前没有倒地，无需起立")
            amount = (
                math.floor(c["dnd"]["effective_speed"] / 2)
                if action == "stand"
                else int(command.get("feet", 5))
            )
            if amount < 0 or amount > b["movement"]:
                raise ValueError("剩余移动力不足")
            if action == "stand" and c["dnd"]["effective_speed"] == 0:
                raise ValueError("速度为0时无法起立")
            b["movement"] -= amount
            if action == "stand":
                add_condition(room, c, "prone", True)
            r = {"movement_remaining": b["movement"]}
        else:
            turn_budget(room, c, action_tag=action)
            if action == "dash":
                from .psionic_powers import flight_speed

                b["movement"] += max(c["dnd"]["effective_speed"], flight_speed(room, c))
            if action in ("dodge", "disengage"):
                c["dnd"]["effects"].append(dict(type=action, expires_at_start=c["id"]))
            r = {
                "action": action,
                "ruling_required": action
                in ("help", "hide", "ready", "search", "study", "influence", "utilize"),
            }
            if r["ruling_required"]:
                r["note"] = (
                    "动作已消耗；请主持确认触发、视线、目标和检定，再应用具体效果。"
                )
        text = f"{c['name']} 执行 {action}" + (
            " · 等待主持裁定" if r.get("ruling_required") else ""
        )
    elif op == "unarmed":
        from .rule_attacks import run_command
        from .rule_runtime import library

        target = actor(room, command["target_id"])
        choice = command.get("choice", "damage")
        r = (
            run_command(room, c, command)
            if library().alias("action", "attack")
            else resolve_unarmed(room, c, command)
        )
        text = f"{c['name']} 对 {target['name']} 使用徒手攻击：{choice}"
    elif op == "use_item":
        from . import inventory

        return inventory.command(room, command)
    elif op == "inventory":
        s = c["dnd"]
        if s.get("inventory_version") == 1:
            raise ValueError(
                "物品已统一管理，请使用grant_rewards按来源发放，不能直接覆盖数量"
            )
        item = str(command.get("item", "")).strip()[:120]
        quantity = int(command.get("quantity", 1))
        if not item or not 0 <= quantity <= 10000:
            raise ValueError("物品名称或数量无效")
        existing = next((x for x in s["inventory"] if x["name"] == item), None)
        if existing:
            existing["quantity"] = quantity
        else:
            s["inventory"].append(
                {"id": uid(), "name": item, "quantity": quantity, "attuned": False}
            )
        s["inventory"] = [x for x in s["inventory"] if x["quantity"] > 0]
        r = {"inventory": s["inventory"]}
        text = f"{c['name']} 物品：{item} ×{quantity}"
    elif op == "attune":
        if c["dnd"].get("inventory_version") == 1:
            raise ValueError("请使用背包的同调入口，以校验物品要求和所需时间")
        item = next(
            (x for x in c["dnd"]["inventory"] if x["id"] == command.get("item_id")),
            None,
        )
        if item is None:
            raise ValueError("未持有该物品")
        if (
            not command.get("remove")
            and sum(bool(x.get("attuned")) for x in c["dnd"]["inventory"]) >= 3
        ):
            raise ValueError("最多同调三件物品")
        item["attuned"] = not bool(command.get("remove"))
        r = {
            "item": item,
            "ruling_required": "同调需要短休与物品指定的前提；请主持者确认。",
        }
        text = f"{c['name']} {'结束' if command.get('remove') else '完成'}同调：{item['name']}"
    elif op == "attack":
        target = actor(room, command["target_id"])
        from .rule_attacks import run_command
        from .rule_runtime import library

        if library().alias("action", "attack"):
            r = run_command(room, c, command)
        else:
            r = attack(
                room,
                c,
                target,
                command.get("weapon", "longsword"),
                int(command.get("distance", 5)),
                bool(command.get("advantage")),
                bool(command.get("disadvantage")),
                int(command.get("cover", 0)),
                bool(command.get("mastery")),
                bool(command.get("versatile")),
            )
        if "weapon" in r and "attack" in r:
            text = (
                f"{c['name']} → {target['name']} · {r['weapon']}：{r['attack']['total']} → {'重击' if r['critical'] else '命中' if r['hit'] else '未命中'}"
                + (f"，造成 {r['damage']['applied']} 伤害" if r["damage"] else "")
            )
        else:
            text = f"{c['name']} 对 {target['name']} 执行攻击替代：{r.get('attack_kind','unarmed')}"
    elif op == "damage":
        r = damage(
            room,
            c,
            int(command.get("amount", 0)),
            command.get("damage_type", "untyped"),
            bool(command.get("critical")),
        )
        text = f"{c['name']} 承受 {r['applied']} 伤害 · HP {r['hp_before']} → {r['hp_after']}"
    elif op == "heal":
        r = heal(room, c, int(command.get("amount", 0)))
        text = f"{c['name']} 恢复 {r['healed']} HP"
    elif op == "death_save":
        r = death_save(room, c)
        text = (
            f"{c['name']} 濒死豁免：{r['natural']} · 成功{r['death']['successes']} / 失败{r['death']['failures']}"
            + (
                " · 死亡"
                if r["death"]["dead"]
                else " · 稳定" if r["death"]["stable"] else ""
            )
        )
    elif op == "condition":
        r = {
            "applied": add_condition(
                room, c, command["condition"], bool(command.get("remove"))
            )
        }
        text = f"{c['name']} {'移除' if command.get('remove') else '获得'}状态：{cat.CONDITION_NAMES.get(command['condition'],command['condition'])}"
    elif op == "rest":
        r = rest(room, c, command.get("kind", "short"), int(command.get("hit_dice", 0)))
        text = f"{c['name']} 完成{'长休' if r['rest']=='long' else '短休'} · HP {r['hp']} · 剩余生命骰 {r['hit_dice']}"
    elif op == "wait":
        if active(room):
            raise ValueError("不能在战斗中跳过时间")
        hours = int(command.get("hours", 1))
        if not 1 <= hours <= 720:
            raise ValueError("等待时间须为1–720小时")
        room["elapsed_hours"] = room.get("elapsed_hours", 0) + hours
        r = {"elapsed_hours": room["elapsed_hours"]}
        text = f"世界时间经过 {hours} 小时"
    elif op == "cast":
        r = cast(
            room,
            c,
            command["spell"],
            command.get("targets", []),
            int(command.get("slot_level", 0)),
            int(command.get("distance", 5)),
            sculpt_targets=command.get("sculpt_targets"),
            target_point=command.get("target_point"),
            parameters=command.get("parameters"),
        )
        text = f"{c['name']} 施放 {r['spell']}" + (
            " · 特殊效果等待主持裁定（已记录资源消耗）"
            if r["ruling_required"]
            else " · 已结算"
        )
    elif op == "roll_abilities":
        s = c["dnd"]
        if active(room) or s["configured"] or not _at_starting_level(room, s):
            raise ValueError("当前不能重新生成初始属性")
        values = [rules.roll("4d6kh3")["total"] for _ in range(6)]
        s["rolled_scores"] = values
        r = {"values": values}
        text = f"{c['name']} 生成属性（4d6取最高3颗）：{values}"
    elif op == "configure":
        if active(room):
            raise ValueError("战斗中不能重建角色卡")
        if not _at_starting_level(room, c["dnd"]):
            raise ValueError("已经获得经验的角色不能重新创建")
        if c["dnd"]["configured"]:
            raise ValueError("角色已完成创建，属性变更需主持者升级/奖励裁定")
        name = command.get("name", c["name"])
        persona = command.get("persona", c.get("persona", ""))
        if (
            not isinstance(name, str)
            or not 1 <= len(name.strip()) <= 50
            or not isinstance(persona, str)
            or len(persona) > 6000
        ):
            raise ValueError("角色姓名或扮演要点无效")
        sheet = make_sheet(
            c,
            command.get("class_id"),
            command.get("species", "human"),
            command.get("background"),
            command.get("scores"),
            command.get("boosts"),
            command.get("skills"),
            command.get("score_method", "standard"),
            c["dnd"].get("rolled_scores"),
        )
        retained = []
        removed_starter = set()
        for item in c["dnd"].get("inventory", []):
            saved = copy.deepcopy(item)
            if (
                saved.get("origin") == "starting"
                and saved.get("definition_id") not in removed_starter
            ):
                removed_starter.add(saved.get("definition_id"))
                saved["quantity"] -= 1
            saved.pop("origin", None)
            if saved["quantity"]:
                retained.append(saved)
        sheet["inventory"] = retained
        c["dnd"] = sheet
        c["name"], c["persona"] = name.strip(), persona
        sheet["configured"] = True
        sheet["detailed_rules"] = True
        if not room.get("battle_lab") and (
            room.get("party_setup") or c["id"] in room.get("character_creation_ids", [])
        ):
            sheet["creation_training"] = True
            sheet["prepared"] = []
            pending = room.setdefault("character_creation_ids", [])
            if c["id"] not in pending:
                pending.append(c["id"])
        else:
            room["character_creation_ids"] = [
                identifier for identifier in room.get("character_creation_ids", [])
                if identifier != c["id"]
            ]
        _starting_stats(c, room.get("starting_level", 1))
        r = {"character": c["id"]}
        text = (
            f"{c['name']} 已保存基础角色卡，请完成起始等级的规则选择 · {c['role']}"
            if sheet.get("creation_training")
            else f"{c['name']} 完成2024角色创建 · {c['role']}"
        )
    elif op == "equipment":
        s = c["dnd"]
        armor = command.get("armor", s["armor"])
        weapons = command.get("weapons", s["weapons"])
        masteries = command.get("masteries", s["masteries"])
        if (
            armor not in cat.ARMOR
            or not isinstance(weapons, list)
            or any(w not in cat.WEAPONS for w in weapons)
        ):
            raise ValueError("未知装备")
        category = cat.ARMOR[armor]["category"]
        from .character_rules import armor_training

        trained = armor_training(s)
        if category != "none" and category not in trained:
            raise ValueError("该职业未获得此护甲训练")
        from .martial_training import mastery_limit

        limit = mastery_limit(room, c)
        if (
            not isinstance(masteries, list)
            or len(set(masteries)) != len(masteries)
            or len(masteries) > limit
            or any(w not in cat.WEAPONS for w in masteries)
        ):
            raise ValueError("武器精通数量或选择无效")
        if (s["class_id"] == "fighter" or s.get("detailed_rules") and s["class_id"] in {
            "barbarian", "paladin", "ranger", "rogue",
        }) and masteries != s["masteries"]:
            raise ValueError("请在职业成长面板按长休／等级额度调整武器精通")
        if command.get("shield") and "shield" not in trained:
            raise ValueError("该职业没有盾牌训练")
        s.update(
            armor=armor,
            shield=bool(command.get("shield", s["shield"])),
            weapons=weapons,
            masteries=masteries,
        )
        refresh(c)
        r = {"ac": c["ac"]}
        text = f"{c['name']} 装备已更新 · AC {c['ac']}"
    elif op == "prepare":
        s = c["dnd"]
        from .eldritch_spellcasting import eligible

        if eligible(c):
            raise ValueError("请在职业成长面板按战士升级额度选择奥法骑士法术")
        ids = command.get("spells", [])
        available = {x["id"]: x for x in cat.spells()}
        if len(ids) > 50 or len(ids) != len(set(ids)):
            raise ValueError("法术选择数量无效")
        for id in ids:
            sp = available.get(id)
            if (
                not sp
                or s["class_id"] not in sp["classes"]
                or sp["level"] > max((int(x) for x in s["slots"]), default=0)
            ):
                raise ValueError("法术不在职业列表或超过可施放环阶")
        if s["class_id"] == "wizard":
            cantrips = sum(available[key]["level"] == 0 for key in ids)
            cantrip_limit = 5 if s["level"] >= 10 else 4 if s["level"] >= 4 else 3
            if cantrips > cantrip_limit or len(ids) - cantrips > prepared_limit(
                "wizard", s["level"]
            ):
                raise ValueError("法师戏法或准备法术数量超过本级额度")
        s["prepared"] = ids
        r = {
            "prepared": ids,
            "ruling_required": "准备数量、法术书来源和职业特性额外法术须按职业表确认。",
        }
        text = f"{c['name']} 更新准备法术 · {len(ids)} 项（职业数量由主持确认）"
    elif op == "apply_ruling":
        page = int(command.get("source_page", 0))
        reason = str(command.get("reason", "")).strip()
        if not 1 <= page <= 364 or not 3 <= len(reason) <= 2000:
            raise ValueError("主持裁定需填写SRD来源页与具体理由")
        s = c["dnd"]
        before_con = modifier(s["abilities"]["con"])
        changes = command.get("abilities", {})
        if (
            not isinstance(changes, dict)
            or set(changes) - set(cat.ABILITIES)
            or not all(type(v) is int and 1 <= v <= 30 for v in changes.values())
        ):
            raise ValueError("属性裁定值无效")
        s["abilities"].update(changes)
        hp_delta = (modifier(s["abilities"]["con"]) - before_con) * s["level"]
        c["max_hp"] = max(1, c["max_hp"] + hp_delta)
        c["hp"] = min(c["max_hp"], max(0, c["hp"] + hp_delta))
        for key in ("skills", "expertise"):
            additions = command.get(key, [])
            if not isinstance(additions, list) or any(
                x not in cat.SKILLS for x in additions
            ):
                raise ValueError("技能裁定无效")
            s[key] = list(dict.fromkeys(s[key] + additions))
        if not set(s["expertise"]) <= set(s["skills"]):
            raise ValueError("专精必须选择已熟练技能")
        for key in ("resistances", "immunities", "vulnerabilities"):
            additions = command.get(key, [])
            if not isinstance(additions, list) or any(
                x not in DAMAGE_TYPES for x in additions
            ):
                raise ValueError("伤害类型裁定无效")
            s[key] = list(dict.fromkeys(s[key] + additions))
        feature = str(command.get("feature", "")).strip()[:120]
        if feature:
            s.setdefault("rulings", []).append(
                dict(feature=feature, page=page, reason=reason)
            )
        resources = command.get("resources", {})
        if not isinstance(resources, dict) or any(
            not isinstance(k, str)
            or len(k) > 40
            or type(v) is not int
            or not 0 <= v <= 1000
            for k, v in resources.items()
        ):
            raise ValueError("职业资源裁定无效")
        s["resources"].update(resources)
        refresh(c)
        r = {
            "feature": feature,
            "source_page": page,
            "reason": reason,
            "ruling_required": False,
            "note": "数值按主持裁定应用，职业前提与特性文本并非自动验证",
        }
        text = f"{c['name']} · 主持裁定：{feature or reason}（SRD p.{page}）"
    elif op == "exhaustion":
        level = int(command.get("level", 0))
        if not 0 <= level <= 6:
            raise ValueError("疲乏等级为0–6")
        c["dnd"]["exhaustion"] = level
        if level == 6:
            c["dnd"]["death"]["dead"] = True
            drop_concentration(room, c)
        refresh(c)
        r = {"level": level, "dead": level == 6}
        text = f"{c['name']} 疲乏等级 {level}"
    elif op == "inspiration":
        c["dnd"]["heroic_inspiration"] = True
        r = {"heroic_inspiration": True}
        text = f"{c['name']} 获得英勇激励（不叠加）"
    elif op == "inspiration_reroll":
        if not c["dnd"]["heroic_inspiration"]:
            raise ValueError("没有可用英勇激励")
        sides = int(command.get("sides", 20))
        if not 2 <= sides <= 100:
            raise ValueError("骰子面数无效")
        c["dnd"]["heroic_inspiration"] = False
        r = rules.roll("d" + str(sides))
        r["ruling_required"] = (
            "必须在原骰掷出后立即使用，并采用新结果；主持者将其应用于对应裁定。"
        )
        text = f"{c['name']} 消耗英勇激励，重掷 d{sides} → {r['total']}"
    elif op == "xp":
        from . import progression

        return progression.apply_xp(room, c, command.get("amount"))
    elif op == "level_up":
        raise ValueError("等级已由服务器随经验自动结算，请确认升级摘要")
    elif op == "confirm_level_up":
        from . import progression

        return progression.confirm(room, c, command.get("confirmation_id"))
    elif op == "rule":
        from . import rule_runtime

        payload = copy.deepcopy(command.get("intent", {}))
        if payload.get("actor_id") != c["id"]:
            raise ValueError("规则意图与操作角色不一致")
        r = rule_runtime.execute(room, payload)
        text = (
            c["name"]
            + " 使用"
            + rule_runtime.library().definitions[payload["definition_id"]].name
        )
    elif op == "feature":
        r, text = abilities.execute(room, c, command)
    else:
        raise ValueError("未知规则操作")
    emit(
        room,
        "rules",
        text,
        c["name"] if c else "DM",
        result=r,
        operation=op,
        character_id=c["id"] if c else None,
        ruleset="2024",
    )
    return r


def validate_sheet(c):
    """Reject malformed imported structured state before it enters the scheduler."""
    s = c.get("dnd")
    if not isinstance(s, dict):
        raise ValueError("缺少规则角色卡")
    creature_types.validate(creature_types.category(c))
    if (
        s.get("class_id") not in cat.CLASSES
        or s.get("species") not in cat.SPECIES
        or s.get("background") not in cat.BACKGROUNDS
    ):
        raise ValueError("角色规则身份无效")
    if type(s.get("level")) is not int or not 1 <= s["level"] <= 20:
        raise ValueError("角色等级无效")
    if set(s.get("abilities", {})) != set(cat.ABILITIES) or not all(
        type(v) is int and 1 <= v <= 30 for v in s["abilities"].values()
    ):
        raise ValueError("角色属性无效")
    for key, low, high in [
        ("hit_dice", 0, s["level"]),
        ("exhaustion", 0, 6),
        ("temp_hp", 0, 100000),
        ("xp", 0, 10000000),
    ]:
        if type(s.get(key)) is not int or not low <= s[key] <= high:
            raise ValueError("角色资源无效：" + key)
    if (
        s.get("armor") not in cat.ARMOR
        or not isinstance(s.get("weapons"), list)
        or any(x not in cat.WEAPONS for x in s["weapons"])
    ):
        raise ValueError("角色装备无效")
    for key, values in [
        ("skills", cat.SKILLS),
        ("expertise", cat.SKILLS),
        ("saves", cat.ABILITIES),
        ("masteries", cat.WEAPONS),
    ]:
        if not isinstance(s.get(key), list) or any(x not in values for x in s[key]):
            raise ValueError("角色熟练项无效")
    if not isinstance(s.get("slots"), dict):
        raise ValueError("法术位无效")
    for k, v in s["slots"].items():
        if (
            k not in tuple(str(n) for n in range(1, 10))
            or not isinstance(v, dict)
            or type(v.get("max")) is not int
            or type(v.get("remaining")) is not int
            or not 0 <= v["remaining"] <= v["max"] <= 4
        ):
            raise ValueError("法术位无效")
    if (
        not isinstance(s.get("prepared"), list)
        or len(s["prepared"]) > 50
        or any(x not in {sp["id"] for sp in cat.spells()} for x in s["prepared"])
    ):
        raise ValueError("准备法术无效")
    from .eldritch_spellcasting import validate as validate_knight_casting

    validate_knight_casting(c)
    death = s.get("death")
    if not isinstance(death, dict) or not all(
        type(death.get(k)) is int and 0 <= death[k] <= 10
        for k in ("successes", "failures")
    ):
        raise ValueError("濒死状态无效")
    if not isinstance(s.get("effects"), list) or not all(
        isinstance(x, dict) for x in s["effects"]
    ):
        raise ValueError("持续效果无效")
    if not isinstance(s.get("resources"), dict) or not all(
        type(v) is int and 0 <= v <= 1000 for v in s["resources"].values()
    ):
        raise ValueError("职业资源无效")
    if "needs_sleep" in s and type(s["needs_sleep"]) is not bool:
        raise ValueError("睡眠需求必须是布尔值")
    if not isinstance(s.get("condition_immunities", []), list) or any(
        x not in cat.CONDITIONS and x != "exhaustion"
        for x in s.get("condition_immunities", [])
    ):
        raise ValueError("状态免疫无效")
    for k in ("resistances", "immunities", "vulnerabilities"):
        if not isinstance(s.get(k), list) or any(x not in DAMAGE_TYPES for x in s[k]):
            raise ValueError("伤害类型无效")
    if not isinstance(s.get("inventory"), list) or len(s["inventory"]) > 1000:
        raise ValueError("物品记录无效")

    policies = s.get("ability_policies", {})
    if not isinstance(policies, dict) or any(
        k not in {key for key, a in abilities.ABILITIES.items() if a.get("policy")}
        or type(v) is not bool
        for k, v in policies.items()
    ):
        raise ValueError("自动职业能力设置无效")
    resource_maxima = s.get("ability_resource_max", {})
    if not isinstance(resource_maxima, dict) or any(
        k
        not in abilities.POLICY_POOLS
        + (
            "second_wind",
            "psi_energy",
            "psi_movement",
            "psi_leap",
            "psi_bulwark",
            "psi_telekinesis",
            "superiority",
        )
        or type(v) is not int
        or not 0 <= v <= 1000
        for k, v in resource_maxima.items()
    ):
        raise ValueError("职业资源上限记录无效")
    if "arcane_recovery_window" in s and type(s["arcane_recovery_window"]) is not bool:
        raise ValueError("奥术回想窗口无效")
    if "arcane_ward" in s:
        ward = s["arcane_ward"]
        if (
            not abilities.has(c, "Arcane Ward")
            or not isinstance(ward, dict)
            or type(ward.get("hp")) is not int
            or type(ward.get("max_hp")) is not int
            or not 0
            <= ward["hp"]
            <= ward["max_hp"]
            <= 2 * s["level"] + modifier(s["abilities"]["int"])
        ):
            raise ValueError("奥术守御记录无效")
    if s.get("hit_die") not in (6, 8, 10, 12):
        raise ValueError("生命骰类型无效")
    if type(s.get("speed")) is not int or not 0 <= s["speed"] <= 1000:
        raise ValueError("速度无效")
    if type(death.get("dead")) is not bool or type(death.get("stable")) is not bool:
        raise ValueError("濒死标志无效")
    if s.get("spellcasting") is not None and s["spellcasting"] not in cat.ABILITIES:
        raise ValueError("施法属性无效")
    if not isinstance(s.get("base_abilities"), dict) or set(s["base_abilities"]) != set(
        cat.ABILITIES
    ):
        raise ValueError("基础属性无效")
    if not isinstance(s.get("pending_choices"), list) or not all(
        isinstance(x, str) for x in s["pending_choices"]
    ):
        raise ValueError("成长选择无效")
    if not isinstance(s.get("masteries"), list) or not set(s["masteries"]) <= set(
        s["weapons"]
    ):
        raise ValueError("精通武器未装备")
    if not all(
        isinstance(i, dict)
        and isinstance(i.get("id"), str)
        and isinstance(i.get("name"), str)
        and type(i.get("quantity")) is int
        and 0 <= i["quantity"] <= 10000
        for i in s["inventory"]
    ):
        raise ValueError("物品条目无效")


@with_room
@with_decisions
def execute(room, command):
    from . import tactical, progression

    if command.get("op") not in {"xp", "confirm_level_up", "confirm_rule_growth"}:
        progression.require_ready(room)
    from .rule_passives import sync

    for participant in actors(room):
        if participant.get("dnd") and (
            not participant["dnd"].get("npc")
            or participant["dnd"].get("rule_grants")
            or participant["dnd"].get("rule_passives")
        ):
            sync(room, participant)
    canonical = any(
        c.get("dnd", {}).get("inventory_version") == 1
        for c in room.get("characters", [])
    )
    if canonical and command.get("op") == "equipment":
        from . import inventory

        c = actor(room, command["actor_id"])
        requested = command.get("weapons", c["dnd"]["weapons"])
        for key in requested:
            if not any(i["definition_id"] == key for i in inventory.items(c)):
                raise ValueError("未持有所选武器")
        armor = command.get("armor", c["dnd"]["armor"])
        if armor != "none" and not any(
            i["definition_id"] == armor for i in inventory.items(c)
        ):
            raise ValueError("未持有所选护甲")
        if command.get("shield") and not any(
            i["definition_id"] == "shield" for i in inventory.items(c)
        ):
            raise ValueError("未持有盾牌")
        if active(room):
            raise ValueError("战斗中请从背包装备槽更换手持物品")
        requested_shield = command.get("shield", c["dnd"]["shield"])
        result = _execute(room, command)
        if "masteries" in command and c["dnd"]["class_id"] != "fighter":
            c["dnd"]["learned_masteries"] = list(command["masteries"])
        if armor == "none":
            c["dnd"]["equipment_slots"].pop("body", None)
        else:
            inventory.equip(
                room,
                c,
                next(
                    i["id"] for i in inventory.items(c) if i["definition_id"] == armor
                ),
                "body",
            )
        if requested:
            inventory.equip(
                room,
                c,
                next(
                    i["id"]
                    for i in inventory.items(c)
                    if i["definition_id"] == requested[0]
                ),
                "main_hand",
            )
        if requested_shield:
            inventory.equip(
                room,
                c,
                next(
                    i["id"]
                    for i in inventory.items(c)
                    if i["definition_id"] == "shield"
                ),
                "off_hand",
            )
        else:
            off = c["dnd"]["equipment_slots"].get("off_hand")
            if off and inventory.find(c, off)["definition_id"] == "shield":
                c["dnd"]["equipment_slots"].pop("off_hand")
        inventory.touch(c)
        inventory.sync(room, c)
        return result
    before_positions = copy.deepcopy((room.get("combat") or {}).get("positions", {}))
    before_hp = {a["id"]: a["hp"] for a in actors(room)}
    result = tactical.dispatch(room, command, _execute)
    from .common_actions import after_command

    after_command(room, command, result, before_hp, before_positions)
    from . import rule_runtime

    rule_runtime.expire(room)
    for participant in room["characters"]:
        sheet = participant.get("dnd", {})
        if command.get("op") != "rest" and (
            participant["id"] == command.get("actor_id") or command.get("op") == "wait"
        ):
            sheet.pop("arcane_recovery_window", None)
        sheet["effects"] = [
            e
            for e in sheet.get("effects", [])
            if e.get("expires_hours", float("inf")) > room.get("elapsed_hours", 0)
            or e.get("suppressed")
            and e.get("suppressed_clock") == "pauses"
        ]
        refresh(participant)

    if canonical and command.get("op") == "configure":
        from . import inventory

        inventory.ensure_room(room)
    return result
