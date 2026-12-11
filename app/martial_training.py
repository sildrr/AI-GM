"""Trusted, source-scoped martial policies shared by attack and growth paths."""

import copy
from .store import uid
from .rule_eval import integer


def install(ex, step):
    from .rule_library import pin

    spec = ex.lib.mechanics[step.spec_id]
    effects = ex.actor["dnd"].setdefault("effects", [])
    effects[:] = [
        e
        for e in effects
        if not (
            e.get("type") == "martial_training"
            and e.get("definition_id") == ex.definition.id
        )
    ]
    row = dict(
        id=uid(),
        type="martial_training",
        definition_id=ex.definition.id,
        library_digest=ex.lib.digest,
        source=ex.actor["id"],
        target=ex.actor["id"],
        spec=spec.model_dump(mode="json"),
        duration=dict(kind="permanent"),
        created_serial=(ex.room.get("combat") or {}).get("serial", 0),
    )
    effects.append(row)
    pin(ex.lib)
    return dict(effect_id=row["id"])


def policies(room, c):
    from .rule_runtime import library, entitled, Execution

    # Definitions remain authoritative even for an old character not yet passively synced.
    lib = library()
    for d in lib.definitions.values():
        if not lib.status[d.id]["execution_ready"] or not entitled(c, d, lib):
            continue
        for key in d.mechanic_ids:
            spec = lib.mechanics[key]
            if spec.kind == "martial_training" and not any(
                row.get("type") == "martial_training"
                and row.get("definition_id") == d.id
                and (row.get("suppressed") or row.get("suppressed_by"))
                for row in c["dnd"].get("effects", [])
            ):
                yield spec, Execution(room, c, d, {}, lib)


def attacks_per_action(room, c):
    from .rule_runtime import library

    count = 1
    if (
        c["dnd"]["class_id"] == "fighter"
        and "feature.extra_attack" not in library().definitions
    ):
        lv = c["dnd"]["level"]
        count = 4 if lv >= 20 else 3 if lv >= 11 else 2 if lv >= 5 else 1
    if (
        c["dnd"]["class_id"] in ("barbarian", "monk", "paladin", "ranger")
        and c["dnd"]["level"] >= 5
    ):
        count = 2
    for spec, ex in policies(room, c):
        if spec.attack_count is not None:
            count = max(count, integer(ex.ev(spec.attack_count)))
    return count


def mastery_limit(room, c):
    from .rule_runtime import library

    if (
        c["dnd"]["class_id"] == "fighter"
        and "feature.weapon_mastery" not in library().definitions
    ):
        return 3
    cls = c["dnd"]["class_id"]
    if cls == "barbarian":
        from .combat_v2.barbarian import mastery_count

        count = mastery_count(c["dnd"]["level"])
    else:
        count = {"paladin": 2, "ranger": 2, "rogue": 2}.get(cls, 0)
    for spec, ex in policies(room, c):
        if spec.mastery_limit is not None:
            count = max(count, integer(ex.ev(spec.mastery_limit)))
    return count


def replacements(room, c):
    return sorted(
        {v for spec, _ in policies(room, c) for v in spec.mastery_replacements}
    )


def mastery_property(room, c, weapon_id, w, enabled, choice):
    from .combat_styles import mastered_weapon

    if not enabled:
        if choice:
            raise ValueError("选择精通替换前须启用武器精通")
        return None
    if not mastered_weapon(room, c, weapon_id) or not w.get("mastery"):
        raise ValueError("角色未掌握该武器的精通")
    if choice and choice not in replacements(room, c):
        raise ValueError("当前不能使用此战术主宰选项")
    return choice or w["mastery"]


def attack_advantage(room, c, target):
    rows = c["dnd"].get("effects", [])
    matched = [
        e
        for e in rows
        if e.get("type") == "studied_attack" and e.get("target") == target["id"]
    ]
    for row in matched:
        rows.remove(row)
    return bool(matched)


def attack_result(room, c, target, hit):
    if hit or not any(s.miss_advantage for s, _ in policies(room, c)):
        return
    rows = c["dnd"].setdefault("effects", [])
    rows[:] = [
        e
        for e in rows
        if not (e.get("type") == "studied_attack" and e.get("target") == target["id"])
    ]
    rows.append(
        dict(
            type="studied_attack",
            source=c["id"],
            target=target["id"],
            expires_at_end=c["id"],
            created_serial=(room.get("combat") or {}).get("serial", 0),
        )
    )


def push(room, c, target, destination=None, distance=10):
    from . import tactical, battlefield as grid
    from .rule_world import moved

    if target["dnd"].get("size", 2) > 3:
        return dict(pushed=False, reason="推离仅适用于大型及以下生物")
    if not tactical.enabled(room):
        return dict(pushed=False, reason="没有地图，未自动推离")
    battle = room["combat"]
    terrain = battle["map"]
    origin = copy.deepcopy(battle["positions"][target["id"]])
    source = battle["positions"][c["id"]]
    occupied = grid.occupied(room, target["id"])
    if type(distance) is not int or distance not in (0, 5, 10):
        raise ValueError("推离距离只能选择0、5或10尺")
    start = grid.center(origin)
    attacker = grid.center(source)
    dx, dy = start["x"] - attacker["x"], start["y"] - attacker["y"]
    direction = max(
        grid.neighbors(origin),
        key=lambda p: (grid.center(p)["x"] - start["x"]) * dx
        + (grid.center(p)["y"] - start["y"]) * dy,
    )
    q, r = grid.axial(origin)
    nq, nr = grid.axial(direction)
    dq, dr = nq - q, nr - r
    chosen = []
    last = origin
    for n in range(1, distance // 5 + 1):
        point = grid.offset(q + n * dq, r + n * dr)
        try:
            grid.point(point, terrain)
            cells, _ = grid.path(
                terrain, last, point, occupied, room=room, actor_id=target["id"]
            )
            if len(cells) != 1 or point in [
                p for key, p in battle["positions"].items() if key != target["id"]
            ]:
                break
        except ValueError:
            break
        chosen.append(point)
        last = point
    if destination is not None:
        if destination == origin:
            chosen = []
        elif destination in chosen:
            chosen = chosen[: chosen.index(destination) + 1]
        else:
            raise ValueError("推离落点须沿远离攻击者的直线，且最多10尺")
    previous = origin
    for point in chosen:
        battle["positions"][target["id"]] = point
        moved(room, target["id"], previous, point, forced=True)
        previous = point
    return dict(
        pushed=bool(chosen),
        origin=origin,
        position=previous,
        path=chosen,
        distance_ft=5 * len(chosen),
    )


def validate_state(room, c):
    from .rule_state_validation import trusted
    from .rule_mechanics import MartialTraining

    ids = {a["id"] for a in __import__("app.dnd2024", fromlist=["actors"]).actors(room)}
    for row in c["dnd"].get("effects", []):
        if row.get("type") == "martial_training":
            lib = trusted(row["library_digest"])
            spec = MartialTraining.model_validate(row["spec"])
            if (
                lib.mechanics.get(spec.id) != spec
                or row.get("definition_id") not in spec.applies_to
                or row.get("source") != c["id"]
                or row.get("target") != c["id"]
                or row.get("duration") != {"kind": "permanent"}
            ):
                raise ValueError("武艺训练与受信规则不符")
        if row.get("type") == "studied_attack":
            if (
                row.get("source") != c["id"]
                or row.get("target") not in ids
                or row.get("expires_at_end") != c["id"]
                or type(row.get("created_serial")) is not int
            ):
                raise ValueError("究明攻击记录无效")
    if c["dnd"]["class_id"] in {"barbarian", "fighter", "paladin", "ranger", "rogue"} and "learned_masteries" in c["dnd"]:
        from . import dnd_catalog as cat

        learned = c["dnd"]["learned_masteries"]
        if (
            not isinstance(learned, list)
            or any(not isinstance(k, str) or k not in cat.WEAPONS for k in learned)
            or len(set(learned)) != len(learned)
            or len(learned) > mastery_limit(room, c)
        ):
            raise ValueError("已学武器精通数量或种类无效")
    if (
        "mastery_retrain_available" in c["dnd"]
        and type(c["dnd"]["mastery_retrain_available"]) is not bool
    ):
        raise ValueError("武器精通重练记录无效")


def movement_options(ex, programs, parameter):
    from . import battlefield as grid, tactical
    from .rule_contract import walk_steps

    if not tactical.enabled(ex.room):
        return []
    step = next(
        (
            s
            for p in programs
            for s in walk_steps(p.steps)
            if s.type == "move"
            and s.destination_parameter == parameter
            and s.mode == "walk"
        ),
        None,
    )
    if not step or not tactical.mobile(ex.actor):
        return []
    b = ex.room["combat"]
    terrain = b["map"]
    origin = b["positions"][ex.actor["id"]]
    maximum = ex.ev(step.distance_ft)
    out = []
    occupied = grid.occupied(ex.room, ex.actor["id"])
    for y in range(terrain["height"]):
        for x in range(terrain["width"]):
            point = dict(x=x, y=y)
            if point == origin or point in b["positions"].values():
                continue
            try:
                cells, cost = grid.path(
                    terrain,
                    origin,
                    point,
                    occupied,
                    room=ex.room,
                    actor_id=ex.actor["id"],
                )
                cost *= 2 if "prone" in ex.actor["conditions"] else 1
                if cost > maximum:
                    continue
            except ValueError:
                continue
            center = grid.center(point)
            out.append(
                dict(
                    label=f"格 {x}, {y}（{cost:g}尺）",
                    position=dict(
                        plane_id="material",
                        map_id=b["encounter_id"],
                        x_ft=center["x"],
                        y_ft=center["y"],
                        z_ft=grid.elevation(terrain, point),
                    ),
                )
            )
    return out


def failed_death_save(room, c, result):
    from .rule_runtime import dispatch_event
    from .class_abilities import retry_save

    if result["success"]:
        return result
    pending = dict(handle=uid(), replacement=None)
    dispatch_event(
        room,
        c,
        "save_failed",
        dict(actor_id=c["id"], target_id=c["id"], result=result, roll=pending),
    )
    if pending["replacement"] is not None:
        before = copy.deepcopy(result)
        extra = pending.get("rerolled", {})
        natural = extra.get("natural", pending["replacement"])
        total = result["total"] - result["natural"] + pending["replacement"]
        result.update(
            original=before,
            natural=natural,
            total=total,
            rolls=extra.get("rolls", []),
            success=(total >= 10 and natural != 1) or natural == 20,
        )
    return retry_save(c, result)


# Champion policies share the same entitlement/form/suppression rules as fighter core.
def _legacy_champion(c, level):
    from . import class_abilities

    return class_abilities.eligible(c, "fighter", level, "champion")


def weapon_critical_threshold(room, c):
    from .rule_runtime import library

    if "feature.improved_critical" not in library().definitions:
        return 18 if _legacy_champion(c, 15) else 19 if _legacy_champion(c, 3) else 20
    return min([20] + [s.weapon_critical_threshold for s, _ in policies(room, c)])


def initiative_advantage(room, c):
    from .rule_runtime import library

    if "feature.remarkable_athlete" not in library().definitions:
        return _legacy_champion(c, 3)
    return any(s.initiative_advantage for s, _ in policies(room, c))


def athletics_advantage(c):
    from .rule_context import current_room
    from .rule_runtime import library

    if "feature.remarkable_athlete" not in library().definitions:
        return _legacy_champion(c, 3)
    return any(
        s.strength_athletics_advantage for s, _ in policies(current_room.get() or {}, c)
    )


def additional_style_count(c):
    from .rule_runtime import library

    if "feature.additional_fighting_style" not in library().definitions:
        return int(_legacy_champion(c, 7))
    return max([0] + [s.additional_fighting_styles for s, _ in policies({}, c)])


def death_save_traits(room, c):
    from .rule_runtime import library

    if "feature.survivor" not in library().definitions:
        return (_legacy_champion(c, 18), 18 if _legacy_champion(c, 18) else 20)
    traits = [s for s, _ in policies(room, c)]
    return (
        any(s.death_save_advantage for s in traits),
        min([20] + [s.death_save_restore_threshold for s in traits]),
    )


def start_turn(room, c):
    from . import dnd2024 as dnd
    from .rule_runtime import library
    from .store import emit

    if not dnd.active(room) or c["dnd"]["death"]["dead"]:
        return
    rows = list(policies(room, c))
    inspire = any(s.turn_start_inspiration for s, _ in rows)
    if "feature.heroic_warrior" not in library().definitions:
        inspire = _legacy_champion(c, 10)
    if inspire and not c["dnd"].get("heroic_inspiration"):
        c["dnd"]["heroic_inspiration"] = True
        emit(
            room,
            "rules",
            c["name"] + " 通过英勇战士获得英雄激励。",
            character_id=c["id"],
            operation="heroic_warrior",
        )
    if not 0 < c["hp"] <= c["max_hp"] / 2:
        return
    amounts = [
        integer(ex.ev(s.bloodied_turn_start_healing))
        for s, ex in rows
        if s.bloodied_turn_start_healing is not None
    ]
    if "feature.survivor" not in library().definitions and _legacy_champion(c, 18):
        amounts.append(max(0, 5 + dnd.modifier(c["dnd"]["abilities"]["con"])))
    if amounts:
        result = dnd.heal(room, c, max(amounts))
        emit(
            room,
            "rules",
            f"{c['name']} 通过生还者恢复 {result['healed']} HP。",
            character_id=c["id"],
            operation="survivor",
            result=result,
        )


def critical_hit(room, c, target, result, **metadata):
    from .rule_runtime import dispatch_event
    from . import dnd2024 as dnd

    metadata["map_combat"] = bool(dnd.active(room) and room["combat"].get("map"))
    # This is a per-attack event: repeated criticals each offer their own immediate move.
    return dispatch_event(
        room,
        c,
        "critical_hit",
        dict(actor_id=c["id"], target_id=target["id"], result=result, **metadata),
    )
