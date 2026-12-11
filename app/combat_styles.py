"""Typed weapon-style policies installed by passive templates, never client-authored."""

import copy
from .store import uid, emit


def install(ex, step):
    from .rule_library import pin

    spec = ex.lib.mechanics[step.spec_id]
    row = dict(
        id=uid(),
        type="combat_style",
        definition_id=ex.definition.id,
        library_digest=ex.lib.digest,
        spec=spec.model_dump(mode="json"),
        source=ex.actor["id"],
        target=ex.actor["id"],
        duration=dict(kind="permanent"),
        created_serial=(ex.room.get("combat") or {}).get("serial", 0),
    )
    rows = ex.actor["dnd"]["effects"]
    rows[:] = [
        r
        for r in rows
        if not (
            r.get("type") == "combat_style"
            and r.get("definition_id") == ex.definition.id
        )
    ]
    rows.append(row)
    pin(ex.lib)
    return dict(effect_id=row["id"])


def policies(c):
    from .rule_mechanics import CombatStyle
    from .rule_runtime import entitled
    from .rule_library import pinned

    for row in c["dnd"].get("effects", []):
        if (
            row.get("type") != "combat_style"
            or row.get("suppressed")
            or row.get("suppressed_by")
        ):
            continue
        lib = pinned(row["library_digest"])
        if not entitled(c, lib.definitions[row["definition_id"]], lib):
            continue
        yield row, CombatStyle.model_validate(row["spec"]), lib


def installed(c, key):
    return any(
        e.get("type") == "combat_style"
        and e.get("definition_id") == "feat." + key.replace("-", "_")
        for e in c["dnd"].get("effects", [])
    )


def held(room, c):
    from . import dnd_catalog as cat, inventory

    if c["dnd"].get("inventory_version") == 1:
        return [
            dict(hand=h, item_id=i, weapon_id=inventory.find(c, i)["definition_id"])
            for h, i in c["dnd"].get("equipment_slots", {}).items()
            if h in {"main_hand", "off_hand"}
            and inventory.definition(room, inventory.find(c, i)["definition_id"])[
                "kind"
            ]
            == "weapon"
        ]
    return [
        dict(hand=str(i), item_id=f"legacy:{i}:{w}", weapon_id=w)
        for i, w in enumerate(c["dnd"]["weapons"])
        if w in cat.WEAPONS
    ]


def matches(room, c, selector, weapon, ranged, versatile=False, light_extra=False):
    from . import dnd_catalog as cat

    unarmed = weapon["id"] == "unarmed"
    if (
        selector.category in {"ranged_weapon", "melee_weapon"}
        and weapon["id"] not in cat.WEAPONS
    ):
        return False
    melee_weapon = not unarmed and "ranged" not in weapon["properties"]
    if selector.category == "ranged_weapon" and (
        unarmed or "ranged" not in weapon["properties"]
    ):
        return False
    if selector.category == "melee_weapon" and not melee_weapon:
        return False
    if selector.category == "unarmed" and not unarmed:
        return False
    if selector.category == "light_extra" and not light_extra:
        return False
    if selector.ranged_attack is not None and selector.ranged_attack != ranged:
        return False
    if not set(selector.properties) <= set(weapon["properties"]):
        return False
    two = bool(versatile or "two-handed" in weapon["properties"])
    if selector.hands == "two" and not two:
        return False
    if selector.hands == "one" and two:
        return False
    weapons = held(room, c)
    if selector.hands == "empty" and (weapons or c["dnd"].get("shield")):
        return False
    if selector.no_other_weapon and len(weapons) != 1:
        return False
    return True


def bonuses(room, c, weapon, ranged, versatile=False, light_extra=False):
    from .rule_runtime import context
    from .rule_eval import evaluate, integer

    result = dict(attack=0, damage=0, floor=0, light_ability=False)
    for _, spec, _ in policies(c):
        if not matches(room, c, spec.selector, weapon, ranged, versatile, light_extra):
            continue
        for field, formula in [
            ("attack", spec.attack_bonus),
            ("damage", spec.damage_bonus),
        ]:
            if formula is not None:
                result[field] += integer(evaluate(formula, context(room, c)))
        result["floor"] = max(result["floor"], spec.damage_die_floor)
        result["light_ability"] |= spec.add_light_ability
    return result


def unarmed_die(room, c):
    sides = 0
    empty = not held(room, c) and not c["dnd"].get("shield")
    for _, spec, _ in policies(c):
        if spec.unarmed_die:
            sides = max(
                sides,
                (
                    spec.empty_hands_die
                    if empty and spec.empty_hands_die
                    else spec.unarmed_die
                ),
            )
    return sides


def close(room, a, b, feet):
    from . import dnd2024 as dnd, tactical

    return (
        dnd.active(room)
        and tactical.enabled(room)
        and tactical.distance(room, a, b) <= feet
    )


def active_reactors(room, attacker, target, kind):
    from . import dnd2024 as dnd, tactical

    for source in dnd.actors(room):
        if source["id"] == target["id"] or not tactical.mobile(source):
            continue
        if room["combat"]["budgets"][source["id"]]["reaction"] < 1:
            continue
        for row, spec, lib in policies(source):
            if spec.reaction != kind or not close(
                room, source["id"], target["id"], spec.reaction_range_ft
            ):
                continue
            if not tactical.can_see(room, source["id"], attacker["id"]):
                continue
            shield = bool(source["dnd"].get("shield"))
            if spec.reaction_requires == "shield" and not shield:
                continue
            if (
                spec.reaction_requires == "shield_or_weapon"
                and not shield
                and not held(room, source)
            ):
                continue
            yield source, row, spec, lib


def expire_protection(room):
    from . import dnd2024 as dnd

    ids = {a["id"] for a in dnd.actors(room)}
    for target in dnd.actors(room):
        target["dnd"]["effects"] = [
            e
            for e in target["dnd"]["effects"]
            if not (
                e.get("type") == "style_protection"
                and (
                    e["source"] not in ids
                    or not close(room, e["source"], target["id"], e["range_ft"])
                )
            )
        ]


def protection(room, attacker, target):
    from . import dnd2024 as dnd, tactical
    from .rule_decisions import offer

    if not dnd.active(room) or not tactical.enabled(room):
        return False
    expire_protection(room)
    if any(e.get("type") == "style_protection" for e in target["dnd"]["effects"]):
        return True
    for source, row, spec, lib in active_reactors(room, attacker, target, "protection"):
        answer = offer(
            room,
            source,
            lib.definitions[row["definition_id"]],
            key="style:protection:" + source["id"],
            title=source["name"]
            + "：是否用盾牌守护"
            + target["name"]
            + "？（消耗反应）",
        )
        if not answer["accepted"]:
            continue
        dnd.turn_budget(room, source, "reaction")
        target["dnd"]["effects"].append(
            dict(
                id=uid(),
                type="style_protection",
                definition_id=row["definition_id"],
                library_digest=lib.digest,
                source=source["id"],
                target=target["id"],
                range_ft=spec.reaction_range_ft,
                expires_at_start=source["id"],
                duration=dict(kind="until_event", end_events=["turn_start"]),
                created_serial=room["combat"]["serial"],
            )
        )
        emit(
            room,
            "rules",
            source["name"]
            + " 守护 "
            + target["name"]
            + "，攻击者具有劣势，持续至守护者下回合开始或离开5英尺。",
            character_id=source["id"],
            operation="style_protection",
        )
        return True
    return False


def interception(room, attacker, target, amount):
    from . import dnd2024 as dnd, tactical, rules
    from .rule_decisions import offer
    from .rule_runtime import context
    from .rule_eval import evaluate, integer

    if (
        not dnd.active(room)
        or not tactical.enabled(room)
        or not attacker
        or amount <= 0
    ):
        return amount, 0
    original = amount
    for source, row, spec, lib in active_reactors(
        room, attacker, target, "interception"
    ):
        answer = offer(
            room,
            source,
            lib.definitions[row["definition_id"]],
            key="style:interception:" + source["id"],
            title=f'{source["name"]}：是否拦截对{target["name"]}的{amount}点伤害？（消耗反应）',
        )
        if not answer["accepted"]:
            continue
        dnd.turn_budget(room, source, "reaction")
        bonus = (
            integer(evaluate(spec.reduction_bonus, context(room, source)))
            if spec.reduction_bonus is not None
            else 0
        )
        roll = rules.roll(f"1d{spec.reduction_sides}+{bonus}")
        reduction = min(amount, roll["total"])
        amount -= reduction
        emit(
            room,
            "rules",
            f'{source["name"]} 拦截，为{target["name"]}减少{reduction}点伤害。',
            character_id=source["id"],
            operation="style_interception",
            result=dict(reduction=reduction, check=roll),
        )
        if not amount:
            break
    return amount, original - amount


def weapon_identity(room, c, weapon_id, hand=None, exclude=None):
    entries = [
        e
        for e in held(room, c)
        if e["weapon_id"] == weapon_id and (hand is None or e["hand"] == hand)
    ]
    if exclude:
        entries = [e for e in entries if e["item_id"] != exclude]
    if not entries:
        raise ValueError("未持握所选武器，或额外攻击未使用另一把轻型武器")
    return entries[0]["item_id"]


def light_budget(room, c, w, hand, extra, reaction):
    from . import dnd2024 as dnd

    if not dnd.active(room):
        if extra:
            raise ValueError("轻型武器额外攻击需要当前回合")
        return None
    if reaction:
        if extra:
            raise ValueError("反应攻击不能再触发轻型武器额外攻击")
        return None
    stamp = [
        room["combat"].get("encounter_id", "legacy"),
        room["combat"].get("serial", 0),
    ]
    window = c["dnd"].get("light_attack_window")
    if not window or window["stamp"] != stamp:
        window = dict(stamp=stamp, sources=[], used=False)
    if hand is not None and w["id"] != "unarmed":
        weapon_identity(room, c, w["id"], hand)
    identity = (
        weapon_identity(room, c, w["id"], hand) if "light" in w["properties"] else None
    )
    if extra:
        from . import tactical

        if (
            not tactical.mobile(c)
            or room["combat"]["order"][room["combat"]["index"]] != c["id"]
        ):
            raise ValueError("轻型额外攻击需要自己的回合且能行动")
        if window["used"] or not window["sources"] or identity is None:
            raise ValueError("本回合没有可用的轻型武器额外攻击")
        if not any(source != identity for source in window["sources"]):
            identity = weapon_identity(room, c, w["id"], hand, exclude=identity)
        nick = w.get("mastery") == "nick" and mastered_weapon(room, c, w["id"])
        if not nick:
            dnd.turn_budget(room, c, "bonus")
        elif room["combat"]["order"][room["combat"]["index"]] != c["id"]:
            raise ValueError("迅击额外攻击必须在自己的回合执行")
        window["used"] = True
    c["dnd"]["light_attack_window"] = window
    return identity


def note_light(c, identity):
    if identity and identity not in c["dnd"]["light_attack_window"]["sources"]:
        c["dnd"]["light_attack_window"]["sources"].append(identity)


def validate_state(room, c):
    from .rule_state_validation import trusted
    from .rule_mechanics import CombatStyle
    from .rule_entities import validate_instance

    from . import dnd2024 as dnd

    ids = {a["id"] for a in dnd.actors(room)}
    window = c["dnd"].get("light_attack_window")
    if window is not None:
        if (
            not isinstance(window, dict)
            or set(window) != {"stamp", "sources", "used"}
            or not isinstance(window["stamp"], list)
            or len(window["stamp"]) != 2
            or not isinstance(window["stamp"][0], str)
            or type(window["stamp"][1]) is not int
            or window["stamp"][1] < 0
            or type(window["used"]) is not bool
            or not isinstance(window["sources"], list)
            or len(window["sources"]) > 30
            or any(
                not isinstance(v, str) or not 1 <= len(v) <= 160
                for v in window["sources"]
            )
        ):
            raise ValueError("轻型武器额外攻击记录无效")
    for row in c["dnd"].get("effects", []):
        if row.get("type") not in {"combat_style", "style_protection"}:
            continue
        validate_instance(row)
        lib = trusted(row["library_digest"])
        if (
            row.get("source") not in ids
            or row.get("target") != c["id"]
            or row.get("definition_id") not in lib.definitions
        ):
            raise ValueError("战斗风格效果来源无效")
        if row["type"] == "combat_style":
            spec = CombatStyle.model_validate(row["spec"])
            if (
                lib.mechanics.get(spec.id) != spec
                or row["definition_id"] not in spec.applies_to
                or row["source"] != c["id"]
                or row["duration"]["kind"] != "permanent"
            ):
                raise ValueError("战斗风格规格与受信规则不符")
        elif not any(
            spec.kind == "combat_style"
            and spec.reaction == "protection"
            and spec.reaction_range_ft == row.get("range_ft")
            and row["definition_id"] in spec.applies_to
            for spec in lib.mechanics.values()
        ):
            raise ValueError("守护距离无效")


def grappled_targets(c):
    from . import dnd2024 as dnd
    from .rule_context import current_room

    room = current_room.get()
    if not room:
        return []
    return [
        a["id"]
        for a in dnd.actors(room)
        if "grappled" in a["conditions"]
        and any(
            e.get("type") == "grapple" and e.get("source") == c["id"]
            for e in a["dnd"]["effects"]
        )
        and (
            not (room.get("combat") or {}).get("map")
            or close(room, c["id"], a["id"], 5)
        )
    ]


def mastered_weapon(room, c, weapon_id):
    from . import inventory

    if weapon_id in c["dnd"]["masteries"]:
        return True
    try:
        base = inventory.definition(room, weapon_id).get("weapon_id")
    except ValueError:
        return False
    return base in c["dnd"]["masteries"]


def can_light_extra(room, c):
    from . import dnd2024 as dnd, tactical, dnd_catalog as cat

    if not dnd.active(room) or not tactical.mobile(c):
        return False
    window = c["dnd"].get("light_attack_window") or {}
    stamp = [
        room["combat"].get("encounter_id", "legacy"),
        room["combat"].get("serial", 0),
    ]
    if window.get("stamp") != stamp or window.get("used") or not window.get("sources"):
        return False
    for item in held(room, c):
        w = cat.WEAPONS.get(item["weapon_id"], {})
        if "light" in w.get("properties", []) and any(
            source != item["item_id"] for source in window["sources"]
        ):
            if (
                room["combat"]["budgets"][c["id"]]["bonus"] > 0
                or w.get("mastery") == "nick"
                and mastered_weapon(room, c, item["weapon_id"])
            ):
                return True
    return False
