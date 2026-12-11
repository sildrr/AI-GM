"""Authored Battle Master adapter. Integration testing is deferred by request.

One attack frame shares the roll, maneuver ownership, bonus dice and damage event.
"""

import copy
from .store import uid, emit
from .rule_eval import integer
from .battle_master_catalog import MANEUVERS, TOOLS


def eligible(c):
    s = c["dnd"]
    return (
        s["class_id"] == "fighter"
        and s.get("subclass") == "battle-master"
        and s["level"] >= 3
    )


def specs(room, c):
    from .rule_runtime import library, entitled, Execution

    lib = library()
    for d in lib.definitions.values():
        if not entitled(c, d, lib) or not lib.status[d.id]["execution_ready"]:
            continue
        if any(
            e.get("definition_id") == d.id
            and (e.get("suppressed") or e.get("suppressed_by"))
            for e in c["dnd"]["effects"]
        ):
            continue
        for key in d.mechanic_ids:
            s = lib.mechanics[key]
            if s.kind == "battle_maneuver":
                yield s, Execution(room, c, d, {}, lib)


def known(c, key):
    if not eligible(c) or key not in c["dnd"].get("battle_master", {}).get(
        "maneuvers", []
    ):
        return False
    from .rule_runtime import entitled, library

    lib = library()
    identifier = "feature.maneuver_" + key
    return identifier in lib.definitions and entitled(
        c, lib.definitions[identifier], lib
    )


def stamp(room):
    b = room.get("combat") or {}
    return [b.get("encounter_id", "story"), b.get("serial", 0)]


def free_available(room, c):
    from . import dnd2024 as dnd

    return (
        dnd.active(room)
        and any(s.relentless for s, _ in specs(room, c))
        and c["dnd"].get("battle_master", {}).get("relentless_turn") != stamp(room)
    )


def pool(room, c):
    from .rule_runtime import counter_info
    from .rule_runtime import library

    if "battle.superiority" not in library().resources:
        return (0, 0)
    return counter_info(room, c, "battle.superiority")[1:]


def affordable(room, c):
    return pool(room, c)[0] > 0 or free_available(room, c)


def definition(key):
    from .rule_runtime import library

    return library().definitions["feature.maneuver_" + key]


def offer_choice(room, c, key, choices, title=None, **kw):
    from .rule_decisions import offer

    return offer(
        room,
        c,
        definition(key),
        key=key + ":" + kw.pop("key_suffix", "use"),
        choices=choices,
        decline="decline",
        title=title or MANEUVERS[key][0],
        choice_labels={
            **{k: v[0] for k, v in MANEUVERS.items()},
            **{
                a["id"]: a["name"]
                for a in __import__("app.dnd2024", fromlist=["actors"]).actors(room)
            },
        },
        **kw,
    )


def spend(room, c, key, frame=None):
    from .rule_runtime import counter_info
    from .rule_decisions import offer

    if not known(c, key):
        raise ValueError("尚未习得该战技")
    if frame is not None and c["id"] in frame["used_by"]:
        raise ValueError("每次攻击每名战斗大师只能应用一项战技")
    left, top = pool(room, c)
    use_free = False
    if free_available(room, c):
        choices = ["relentless"] + (["superiority"] if left else []) + ["decline"]
        answer = offer(
            room,
            c,
            definition(key),
            key="relentless:" + key + ":" + (frame["id"] if frame else "active"),
            choices=choices,
            title=MANEUVERS[key][0] + "：选择坚韧的免费d8或消耗卓越骰",
        )
        if answer["choice"] == "decline":
            return None
        use_free = answer["choice"] == "relentless"
    if use_free:
        c["dnd"].setdefault("battle_master", {})["relentless_turn"] = stamp(room)
        sides = 8
    else:
        if left <= 0:
            raise ValueError("卓越骰已耗尽")
        resource, left, top = counter_info(room, c, "battle.superiority")
        c["dnd"]["resources"][resource] = left - 1
        c["dnd"].setdefault("ability_resource_max", {})[resource] = top
        sides = max(
            [8]
            + [
                integer(ex.ev(s.dice_sides))
                for s, ex in specs(room, c)
                if s.dice_sides is not None
            ]
        )
    if frame is not None:
        frame["used_by"].append(c["id"])
    return dict(sides=sides, source=c["id"], key=key, free=use_free)


def roll(token, frame=None, critical=False):
    from . import rules

    result = rules.roll(
        f"{2 if critical else 1}d{token['sides']}",
        minimum_face=(frame or {}).get("damage_floor", 0),
    )
    return result["total"]


def quota(level):
    return 9 if level >= 15 else 7 if level >= 10 else 5 if level >= 7 else 3


def selection_state(c):
    if not eligible(c):
        return None
    from . import dnd_catalog as cat

    data = c["dnd"].get("battle_master", {})
    old = data.get("maneuvers", [])
    limit = quota(c["dnd"]["level"]) - len(data.get("expansion_maneuvers", []))
    return dict(
        known=old,
        limit=limit,
        missing=max(0, limit - len(old)),
        student=(
            {
                **data["student"],
                "skill_name": cat.SKILLS[data["student"]["skill"]][1],
                "tool_name": TOOLS[data["student"]["tool"]],
            }
            if data.get("student")
            else None
        ),
        student_skills=[
            dict(
                id=k,
                name=(
                    cat.SKILLS[k][1]
                    if isinstance(cat.SKILLS[k], (list, tuple))
                    else str(cat.SKILLS[k])
                ),
            )
            for k in cat.CLASS_SKILLS["fighter"]
            if k not in c["dnd"]["skills"]
            or all(v in c["dnd"]["skills"] for v in cat.CLASS_SKILLS["fighter"])
        ],
        tools=[dict(id=k, name=v) for k, v in TOOLS.items()],
        options=[
            dict(id=k, name=v[0], entry_id="feature.maneuver_" + k)
            for k, v in MANEUVERS.items()
        ],
    )


def requirements(c):
    state = selection_state(c)
    if not state or not c["dnd"].get("detailed_rules"):
        return []
    return (
        [
            dict(
                id="battle-master-training",
                kind="battle_master",
                level=c["dnd"]["level"],
                label="战斗大师战技与战争学徒",
            )
        ]
        if state["missing"] or not state["student"]
        else []
    )


def select_training(room, c, cmd):
    from . import dnd2024 as dnd, dnd_catalog as cat

    if not eligible(c) or dnd.active(room):
        raise ValueError("请在战斗外为战斗大师选择成长内容")
    data = c["dnd"].setdefault("battle_master", {})
    old = set(data.get("maneuvers", []))
    new = cmd.get("maneuvers")
    limit = quota(c["dnd"]["level"]) - len(data.get("expansion_maneuvers", []))
    if (
        not isinstance(new, list)
        or any(not isinstance(k, str) or k not in MANEUVERS for k in new)
        or len(new) != len(set(new))
        or len(new) != limit
    ):
        raise ValueError("请按当前额度选择不重复的正式战技")
    changed = set(new)
    stages = [
        n
        for n in (7, 10, 15)
        if data.get("trained_at_level", 3) < n <= c["dnd"]["level"]
    ]
    if old and len(changed - old) > len(new) - len(old) + len(stages):
        raise ValueError("仅在学会新战技时，每次可额外替换一项旧战技")
    if old and not stages and len(new) == len(old) and changed != old:
        raise ValueError("当前没有新增或替换战技的成长额度")
    student = data.get("student")
    if not student:
        skill = cmd.get("skill")
        tool = cmd.get("tool")
        if skill not in cat.CLASS_SKILLS["fighter"] or tool not in TOOLS:
            raise ValueError("战争学徒须选择战士技能和一种工匠工具")
        if skill in c["dnd"]["skills"] and any(
            v not in c["dnd"]["skills"] for v in cat.CLASS_SKILLS["fighter"]
        ):
            raise ValueError("请选择尚未熟练的战士技能")
        student = dict(skill=skill, tool=tool)
        if skill not in c["dnd"]["skills"]:
            c["dnd"]["skills"].append(skill)
        if tool not in c["dnd"].setdefault("tool_proficiencies", []):
            c["dnd"]["tool_proficiencies"].append(tool)
    data.update(
        maneuvers=list(new), student=student, trained_at_level=c["dnd"]["level"]
    )
    from .rule_passives import sync

    sync(room, c)
    emit(room, "system", c["name"] + " 更新战斗大师成长选择。", character_id=c["id"])
    from .character_rules import state

    return state(c)


def new_attack(
    room,
    c,
    target,
    *,
    weapon,
    melee,
    damage_type="untyped",
    attack_action=False,
    damage_floor=0,
    prepaid=None,
):
    from .rule_decisions import journal

    j = journal()
    frame = dict(
        id=j.event_id() if j else uid(),
        actor_id=c["id"],
        target_id=target["id"],
        weapon=weapon,
        melee=melee,
        damage_type=damage_type,
        attack_action=attack_action,
        damage_floor=damage_floor,
        used_by=[],
        pending=[],
        extra=0,
    )
    if prepaid:
        frame["pending"].append(prepaid)
        frame["used_by"].append(prepaid["source"])
    return frame


def before_attack(room, c, target, frame):
    from . import dnd2024 as dnd, tactical

    advantage = False
    disadvantage = False
    candidates = []
    for row in list(c["dnd"]["effects"]):
        if row.get("type") == "bm_goad" and row["source"] != target["id"]:
            disadvantage = True
        if row.get("type") == "bm_feint" and row.get("target") == target["id"]:
            candidates.append(row)
        if row.get("type") == "bm_lunge" and frame["melee"] and frame["attack_action"]:
            track = c["dnd"].get("bm_last_move") or {}
            if track.get("stamp") == stamp(room) and track.get("straight_ft", 0) >= 5:
                candidates.append(row)
    if candidates:
        chosen = candidates[0]
        if len(candidates) > 1:
            from .rule_decisions import offer

            answer = offer(
                room,
                c,
                definition(candidates[0]["token"]["key"]),
                key="prepared-maneuver:" + frame["id"],
                choices=list(dict.fromkeys(r["token"]["key"] for r in candidates)),
                title="本次攻击选择一项已准备战技",
                choice_labels={
                    r["token"]["key"]: MANEUVERS[r["token"]["key"]][0]
                    for r in candidates
                },
            )
            chosen = next(
                row for row in candidates if row["token"]["key"] == answer["choice"]
            )
        frame["pending"].append(chosen["token"])
        if chosen["type"] == "bm_feint":
            advantage = True
            frame["used_by"].append(chosen["source"])
            c["dnd"]["effects"].remove(chosen)
        else:
            frame["lunge"] = chosen
    for row in list(target["dnd"]["effects"]):
        if row.get("type") == "bm_distract" and row["source"] != c["id"]:
            advantage = True
            target["dnd"]["effects"].remove(row)
            break
    c["dnd"].pop("bm_last_move", None)
    return advantage, disadvantage


def after_roll(room, c, target, frame, result, hit):
    if (
        not hit
        and result["natural"] != 1
        and known(c, "precision_attack")
        and c["id"] not in frame["used_by"]
        and affordable(room, c)
    ):
        ans = offer_choice(
            room,
            c,
            "precision_attack",
            ["accept", "decline"],
            event=dict(result=result),
            information="after_result",
            key_suffix=frame["id"],
        )
        if ans["accepted"]:
            token = spend(room, c, "precision_attack", frame)
            if token:
                result["total"] += roll(token)
                result["success"] = result["total"] >= result["dc"]
                hit = result["success"]
    result["success"] = hit
    frame["roll"] = result
    frame["hit"] = hit
    return hit


def finish_miss(room, c, target, frame):
    from . import tactical

    defender = target
    if (
        not frame["melee"]
        or not known(defender, "riposte")
        or not affordable(room, defender)
        or defender["id"] in frame["used_by"]
    ):
        return
    if (
        not tactical.enabled(room)
        or not tactical.mobile(defender)
        or room["combat"]["budgets"][defender["id"]]["reaction"] <= 0
    ):
        return
    weapon = tactical.melee_weapon(room, defender)
    if not weapon:
        return
    ans = offer_choice(
        room, defender, "riposte", ["accept", "decline"], key_suffix=frame["id"]
    )
    if ans["accepted"]:
        token = spend(room, defender, "riposte", frame)
        if token:
            reaction_attack(room, defender, c, token, require_melee=True)


def communicate(room, c, target):
    from . import tactical

    if "unconscious" in target["conditions"] or target["dnd"]["death"]["dead"]:
        return False
    if not tactical.enabled(room):
        return True
    return tactical.can_see(room, target["id"], c["id"]) or (
        "deafened" not in target["conditions"]
        and not any(
            e.get("type") == "silence"
            for e in c["dnd"]["effects"] + target["dnd"]["effects"]
        )
    )


def choose_actor(room, c, key, candidates, title, frame=None):
    if not candidates:
        return None
    answer = offer_choice(
        room,
        c,
        key,
        [a["id"] for a in candidates] + ["decline"],
        title,
        key_suffix=(frame or {}).get("id", "target"),
    )
    return next((a for a in candidates if a["id"] == answer["choice"]), None)


def save(room, c, target, ability, key="trip_attack"):
    from . import dnd2024 as dnd

    answer = offer_choice(
        room,
        c,
        key,
        ["str", "dex"],
        title="选择战技豁免DC使用力量或敏捷",
        key_suffix="save-ability",
    )
    dc = (
        8
        + c["dnd"]["proficiency"]
        + dnd.modifier(c["dnd"]["abilities"][answer["choice"]])
    )
    return dnd.d20(target, ability, "save", dc=dc)


def add_effect(room, c, holder, kind, *, end="start", **values):
    from . import dnd2024 as dnd

    row = dict(
        id=uid(),
        type=kind,
        source=c["id"],
        created_serial=(room.get("combat") or {}).get("serial", 0),
        **values,
    )
    from .rule_runtime import library
    from .rule_library import pin

    lib = library()
    key = (
        values.get("maneuver")
        or (values.get("token") or {}).get("key")
        or {
            "bm_goad": "goading_attack",
            "bm_fear": "menacing_attack",
            "bm_distract": "distracting_strike",
            "disengage": "evasive_footwork",
        }.get(kind)
    )
    if key:
        row.update(definition_id="feature.maneuver_" + key, library_digest=lib.digest)
        pin(lib)
    row["expires_at_" + end] = c["id"]
    holder["dnd"]["effects"].append(row)
    dnd.refresh(holder)
    return row


def ac_bonus(c):
    groups = {}
    for e in c["dnd"].get("effects", []):
        if e.get("type") == "bm_ac" and not e.get("suppressed"):
            group = e.get("maneuver", "bait_and_switch")
            groups[group] = max(groups.get(group, 0), e.get("bonus", 0))
    return sum(groups.values())


def hit_choices(room, c, target, frame):
    from . import tactical

    values = [k for k, v in MANEUVERS.items() if v[2] == "hit" and known(c, k)]
    if not frame["weapon"]:
        values = [
            k
            for k in values
            if k not in {"pushing_attack", "trip_attack", "sweeping_attack"}
        ]
    if not frame["melee"]:
        values = [k for k in values if k != "sweeping_attack"]
    if not held_items(room, target):
        values = [k for k in values if k != "disarming_attack"]
    if not tactical.enabled(room):
        values = [
            k
            for k in values
            if k not in {"sweeping_attack", "maneuvering_attack", "pushing_attack"}
        ]
    return values


def on_hit(room, c, target, frame, critical):
    from . import dnd2024 as dnd, tactical

    for token in frame["pending"]:
        if token["key"] == "lunging_attack":
            if token["source"] in frame["used_by"]:
                continue
            frame["used_by"].append(token["source"])
        frame["extra"] += roll(token, frame, critical)
    if c["id"] in frame["used_by"] or not affordable(room, c):
        return frame["extra"]
    choices = hit_choices(room, c, target, frame)
    if not choices:
        return frame["extra"]
    from .rule_decisions import offer

    answer = offer(
        room,
        c,
        definition(choices[0]),
        key="hit-maneuver:" + frame["id"],
        choices=choices + ["decline"],
        title="命中：选择至多一项战技（或放弃）",
        choice_labels={k: MANEUVERS[k][0] for k in choices},
        event=dict(result=frame["roll"]),
    )
    key = answer["choice"]
    if key == "decline":
        return frame["extra"]
    token = spend(room, c, key, frame)
    if not token:
        return frame["extra"]
    if key == "sweeping_attack":
        candidates = [
            a
            for a in dnd.actors(room)
            if a["id"] not in {c["id"], target["id"]}
            and a["hp"] > 0
            and tactical.distance(room, target["id"], a["id"]) <= 5
            and tactical.distance(room, c["id"], a["id"]) <= frame.get("reach", 5)
        ]
        second = choose_actor(
            room, c, key, candidates, "横扫攻击：选择第二个目标", frame
        )
        if second:
            from .psionic_powers import cover_bonus

            if frame["natural_critical"] or frame["roll"]["total"] >= second[
                "ac"
            ] + cover_bonus(second):
                from .rule_ongoing import damage_roll as modify_damage_roll

                amount, _ = modify_damage_roll(room, c, roll(token, frame))
                dnd.damage(
                    room,
                    second,
                    max(0, amount),
                    frame["damage_type"],
                    attack_source=c,
                )
        return frame["extra"]
    frame["extra"] += roll(token, frame, critical)
    if key in {
        "goading_attack",
        "menacing_attack",
        "disarming_attack",
        "pushing_attack",
        "trip_attack",
    }:
        if (
            key in {"trip_attack", "pushing_attack"}
            and target["dnd"].get("size", 2) > 3
        ):
            return frame["extra"]
        result = save(
            room,
            c,
            target,
            "wis" if key in {"goading_attack", "menacing_attack"} else "str",
            key=key,
        )
        if not result["success"]:
            if key == "goading_attack":
                add_effect(room, c, target, "bm_goad", end="end")
            if key == "menacing_attack":
                fear(room, c, target)
            if key == "disarming_attack":
                disarm(room, c, target, frame)
            if key == "pushing_attack":
                push(room, c, target, 15)
            if key == "trip_attack":
                dnd.add_condition(room, target, "prone")
    if key == "distracting_strike":
        add_effect(room, c, target, "bm_distract")
    if key == "maneuvering_attack":
        allies = [
            a
            for a in dnd.actors(room)
            if a["id"] != c["id"]
            and a["hp"] > 0
            and tactical.team(room, c["id"]) == tactical.team(room, a["id"])
            and communicate(room, c, a)
        ]
        ally = choose_actor(room, c, key, allies, "灵动攻击：选择伙伴", frame)
        if ally:
            partner_move(room, c, ally, key, target["id"])
    return frame["extra"]


def held_items(room, c):
    from . import inventory

    if c["dnd"].get("inventory_version") == 1:
        return [
            (key, inventory.find(c, key)["definition_id"])
            for slot, key in c["dnd"]["equipment_slots"].items()
            if slot in {"main_hand", "off_hand"}
        ]
    return [("legacy:" + key, key) for key in c["dnd"].get("weapons", [])]


def disarm(room, c, target, frame):
    from . import inventory, tactical
    from .rule_decisions import offer

    from .eldritch_knight import disarmable

    held = [
        (key, name)
        for key, name in held_items(room, target)
        if disarmable(room, target, key)
    ]
    if not held:
        return
    response = offer(
        room,
        c,
        definition("disarming_attack"),
        key="disarm-item:" + frame["id"],
        choices=[v[0] for v in held] + ["decline"],
        title="缴械攻击：选择目标持握的物品",
        choice_labels={
            key: __import__("app.dnd_catalog", fromlist=["WEAPONS"])
            .WEAPONS.get(name, {})
            .get("name", name)
            for key, name in held
        },
    )
    item_id = response["choice"]
    if item_id == "decline":
        return
    point = copy.deepcopy(
        (room.get("combat") or {}).get("positions", {}).get(target["id"])
    )
    if item_id.startswith("legacy:"):
        key = item_id.split(":", 1)[1]
        target["dnd"]["weapons"].remove(key)
        room.setdefault("rule_runtime", {}).setdefault("ground_items", []).append(
            dict(
                id=uid(),
                source=target["id"],
                position=point,
                items=_legacy_drop(room, key),
            )
        )
    else:
        item = inventory.find(target, item_id)
        for slot, key in list(target["dnd"]["equipment_slots"].items()):
            if key == item_id:
                target["dnd"]["equipment_slots"].pop(slot)
        inventory.items(target).remove(item)
        inventory.touch(target)
        inventory.sync(room, target)
        room.setdefault("rule_runtime", {}).setdefault("ground_items", []).append(
            dict(
                id=uid(),
                source=target["id"],
                position=point,
                items=[copy.deepcopy(item)],
            )
        )


def _legacy_drop(room, key):
    from . import inventory

    bag = []
    inventory.add(room, bag, key, 1)
    return bag


def fear(room, c, target):
    from . import dnd2024 as dnd

    old = [e for e in target["dnd"]["effects"] if e.get("type") == "bm_fear"]
    preserve = ("frightened" in target["conditions"] and not old) or any(
        e.get("preserve_condition") for e in old
    )
    if dnd.add_condition(room, target, "frightened"):
        add_effect(
            room,
            c,
            target,
            "bm_fear",
            end="end",
            condition="frightened",
            preserve_condition=preserve,
        )


def push(room, c, target, maximum):
    from . import battlefield as grid, tactical
    from .rule_world import moved

    if not tactical.enabled(room):
        return
    b = room["combat"]
    old = copy.deepcopy(b["positions"][target["id"]])
    src = b["positions"][c["id"]]
    A, B = grid.center(old), grid.center(src)
    dx, dy = A["x"] - B["x"], A["y"] - B["y"]
    first = max(
        grid.neighbors(old),
        key=lambda p: (grid.center(p)["x"] - A["x"]) * dx
        + (grid.center(p)["y"] - A["y"]) * dy,
    )
    q, r = grid.axial(old)
    Q, R = grid.axial(first)
    dq, dr = Q - q, R - r
    from .rule_decisions import offer

    choices = ["ft" + str(n) for n in range(0, maximum + 1, 5)]
    response = offer(
        room,
        c,
        definition("pushing_attack"),
        key="push-distance",
        choices=choices,
        title="推撞攻击：选择推离距离",
        decline="ft0",
    )
    steps = int(response["choice"][2:]) // 5
    previous = old
    for i in range(1, steps + 1):
        point = grid.offset(q + dq * i, r + dr * i)
        try:
            grid.point(point, b["map"])
            cells, _ = grid.path(
                b["map"],
                previous,
                point,
                grid.occupied(room, target["id"]),
                room=room,
                actor_id=target["id"],
            )
            if len(cells) != 1 or any(
                p == point and k != target["id"] for k, p in b["positions"].items()
            ):
                break
        except ValueError:
            break
        b["positions"][target["id"]] = point
        moved(room, target["id"], previous, point, forced=True)
        previous = point


def reaction_attack(room, ally, target, token, require_melee=False):
    from . import dnd2024 as dnd, tactical
    from .rule_decisions import offer

    weapons = tactical.held_weapons(room, ally)
    if "unarmed" not in weapons:
        weapons.append("unarmed")
    legal = []
    for key in weapons:
        try:
            ctx = tactical.attack_context(
                room, ally, target["id"], key, unarmed=key == "unarmed"
            )
            if (
                require_melee
                and "ranged" in tactical.weapon(room, ally, key)["properties"]
            ):
                continue
            if require_melee and ctx["distance"] > (
                10 if "reach" in tactical.weapon(room, ally, key)["properties"] else 5
            ):
                continue
            legal.append(key)
        except ValueError:
            continue
    if not legal:
        return dict(unavailable="没有合法攻击手段")
    response = offer(
        room,
        ally,
        definition(token["key"]),
        key="reaction-weapon:" + target["id"],
        choices=legal if require_melee else legal + ["decline"],
        title=ally["name"] + "：选择反应攻击手段",
        choice_labels={
            key: (
                "徒手打击"
                if key == "unarmed"
                else __import__("app.dnd_catalog", fromlist=["WEAPONS"])
                .WEAPONS.get(key, {})
                .get("name", key)
            )
            for key in legal
        },
    )
    if response["choice"] == "decline":
        return dict(declined=True)
    weapon = response["choice"]
    ctx = tactical.attack_context(
        room, ally, target["id"], weapon, unarmed=weapon == "unarmed"
    )
    return dnd.attack(
        room,
        ally,
        target,
        weapon,
        ctx["distance"],
        ctx["advantage"],
        ctx["disadvantage"],
        ctx["cover"],
        reaction=True,
        maneuver_token=token,
    )


def partner_move(room, c, ally, key, excluded_enemy):
    from . import tactical, dnd2024 as dnd, rule_contract as core
    from .rule_runtime import Execution, library
    from .rule_decisions import offer
    from .rule_movement import move
    from .martial_training import movement_options

    if (
        not tactical.mobile(ally)
        or room["combat"]["budgets"][ally["id"]]["reaction"] <= 0
    ):
        return
    ex = Execution(room, ally, definition(key), {}, library())
    step = core.MoveStep(
        id="partner_move",
        type="move",
        subject="actor",
        mode="walk",
        distance_ft=core.Constant(
            type="constant", value=ally["dnd"]["effective_speed"] / 2
        ),
        destination_parameter="destination",
        provokes_opportunity=True,
        uses_movement_budget=False,
    )
    program = ex.definition.programs[0].model_copy(update=dict(steps=[step]))
    points = movement_options(ex, [program], "destination")
    if not points:
        return
    response = offer(
        room,
        ally,
        ex.definition,
        key="partner-move:" + ally["id"],
        parameters=[
            dict(
                id="destination",
                kind="point",
                label="伙伴移动落点",
                required=True,
                points=points,
            )
        ],
        title=ally["name"] + "：是否用反应移动？",
    )
    if not response["accepted"]:
        return
    # Dynamic reaction parameters are validated against the generated offered values.
    selections = response["selections"]
    position = next(
        (v["value"].get("position") for v in selections if v["id"] == "destination"),
        None,
    )
    if not any(p["position"] == position for p in points):
        raise ValueError("请选择窗口中提供的合法落点")
    ex.choices["destination"] = position
    ex._movement_reactors = {excluded_enemy}
    dnd.turn_budget(room, ally, "reaction")
    move(ex, step, ally)


def reduce_damage(room, target, source, frame, amount):
    from . import dnd2024 as dnd, tactical

    if (
        not source
        or source["id"] == target["id"]
        or not frame
        or not frame["melee"]
        or not known(target, "parry")
        or target["id"] in frame["used_by"]
        or not affordable(room, target)
    ):
        return amount
    if (
        not tactical.enabled(room)
        or not tactical.mobile(target)
        or room["combat"]["budgets"][target["id"]]["reaction"] <= 0
    ):
        return amount
    ans = offer_choice(
        room,
        target,
        "parry",
        ["str", "dex", "decline"],
        title="格挡：选择力量或敏捷调整值",
        key_suffix=frame["id"],
    )
    if ans["choice"] == "decline":
        return amount
    token = spend(room, target, "parry", frame)
    if not token:
        return amount
    dnd.turn_budget(room, target, "reaction")
    return max(
        0,
        amount
        - max(0, roll(token) + dnd.modifier(target["dnd"]["abilities"][ans["choice"]])),
    )


def check_bonus(room, c, ability, skill, initiative=False):
    from . import tactical

    keys = []
    if initiative or ability == "dex" and skill == "stealth":
        keys.append("ambush")
    if ability == "cha" and skill in {"intimidation", "performance", "persuasion"}:
        keys.append("commanding_presence")
    if (
        (ability == "int" and skill in {"history", "investigation"})
        or ability == "wis"
        and skill == "insight"
    ):
        keys.append("tactical_assessment")
    keys = [k for k in keys if known(c, k)]
    if not keys or not affordable(room, c) or not tactical.mobile(c):
        return 0
    key = keys[0]
    response = offer_choice(room, c, key, ["accept", "decline"])
    if not response["accepted"]:
        return 0
    token = spend(room, c, key)
    return roll(token) if token else 0


def moved(room, actor_id, a, b, forced=False, teleport=False):
    from . import dnd2024 as dnd, battlefield as grid

    c = dnd.actor(room, actor_id)
    if forced or teleport:
        c["dnd"].pop("bm_last_move", None)
        return
    A, B = grid.axial(a), grid.axial(b)
    direction = (B[0] - A[0], B[1] - A[1])
    for row in c["dnd"]["effects"]:
        if row.get("type") == "bm_fear":
            point = room["combat"]["positions"].get(row["source"])
            if (
                point
                and grid.distance(room["combat"]["map"], point, b)
                < grid.distance(room["combat"]["map"], point, a) - 1e-5
            ):
                raise ValueError("恐慌期间不能主动靠近恐惧来源")
    old = c["dnd"].get("bm_last_move") or {}
    straight = (
        old.get("straight_ft", 0)
        if old.get("stamp") == stamp(room) and old.get("direction") == list(direction)
        else 0
    )
    c["dnd"]["bm_last_move"] = dict(
        stamp=stamp(room),
        direction=list(direction),
        straight_ft=straight + 5 * grid.hex_steps(a, b),
    )


def tick(room, event_name=None, actor_id=None):
    from . import dnd2024 as dnd

    serial = (room.get("combat") or {}).get("serial", 0)
    for c in dnd.actors(room):
        if not any(e.get("type", "").startswith("bm_") for e in c["dnd"]["effects"]):
            continue
        for row in list(c["dnd"]["effects"]):
            kind = row.get("type", "")
            if not kind.startswith("bm_"):
                continue
            expired = (
                event_name == "turn_start" and row.get("expires_at_start") == actor_id
            ) or (
                event_name == "turn_end"
                and row.get("expires_at_end") == actor_id
                and row.get("created_serial", 0) < serial
            )
            if (
                kind in {"bm_feint", "bm_lunge"}
                and event_name == "turn_end"
                and row["source"] == actor_id
            ):
                expired = True
            if expired:
                c["dnd"]["effects"].remove(row)
                if (
                    kind == "bm_fear"
                    and not row.get("preserve_condition")
                    and not any(
                        e.get("type") == "bm_fear" or e.get("condition") == "frightened"
                        for e in c["dnd"]["effects"]
                    )
                ):
                    dnd.add_condition(room, c, "frightened", True)
        dnd.refresh(c)


def handle(ex, step, program, targets):
    from . import dnd2024 as dnd, tactical, inventory
    from .rule_decisions import offer, Cancelled

    spec = ex.lib.mechanics[step.spec_id]
    c = ex.actor
    room = ex.room
    q = ex.choices
    if spec.operation == "training":
        from .rule_library import pin

        c["dnd"]["effects"][:] = [
            e
            for e in c["dnd"]["effects"]
            if not (
                e.get("type") == "bm_training"
                and e.get("definition_id") == ex.definition.id
            )
        ]
        row = dict(
            id=uid(),
            type="bm_training",
            source=c["id"],
            target=c["id"],
            definition_id=ex.definition.id,
            library_digest=ex.lib.digest,
            spec=spec.model_dump(mode="json"),
            duration=dict(kind="permanent"),
        )
        c["dnd"]["effects"].append(row)
        pin(ex.lib)
        return dict(operation="training", effect_id=row["id"])
    if spec.operation in {"know_your_enemy", "reset_know_your_enemy"}:
        from .rule_runtime import counter_info

        key, left, top = counter_info(room, c, "battle.knowledge", ex.lib)
        if spec.operation == "reset_know_your_enemy":
            if left >= top:
                raise ValueError("料敌机先尚有使用权，无需重置")
            superior, remaining, maximum = counter_info(
                room, c, "battle.superiority", ex.lib
            )
            if remaining <= 0:
                raise ValueError("卓越骰不足")
            c["dnd"]["resources"][superior] = remaining - 1
            c["dnd"]["resources"][key] = top
            return dict(operation="reset_know_your_enemy")
        if not left:
            raise ValueError("料敌机先已使用，可消耗一枚卓越骰重置")
        target = dnd.actor(room, q["recipient"][0])
        if (
            not tactical.can_see(room, c["id"], target["id"])
            or tactical.distance(room, c["id"], target["id"]) > 30
        ):
            raise ValueError("目标必须可见且在30尺内")
        c["dnd"]["resources"][key] = left - 1
        data = {
            k: list(target["dnd"][k])
            for k in ("resistances", "immunities", "vulnerabilities")
        }
        from .psionic_powers import psychic_resistant

        if psychic_resistant(target) and "psychic" not in data["resistances"]:
            data["resistances"].append("psychic")
        from . import dnd_catalog as cat

        names = {
            "acid": "强酸",
            "bludgeoning": "钝击",
            "cold": "冷冻",
            "fire": "火焰",
            "force": "力场",
            "lightning": "闪电",
            "necrotic": "黯蚀",
            "piercing": "穿刺",
            "poison": "毒素",
            "psychic": "心灵",
            "radiant": "光耀",
            "slashing": "挥砍",
            "thunder": "雷鸣",
            "untyped": "未分类",
        }

        def damage_names(values):
            return (
                "、".join(
                    (names.get(v, v) if isinstance(names, dict) else v) for v in values
                )
                or "无"
            )

        emit(
            room,
            "rules",
            f"{c['name']} 料敌机先：{target['name']} 的抗性：{damage_names(data['resistances'])}；免疫：{damage_names(data['immunities'])}；易伤：{damage_names(data['vulnerabilities'])}。",
            character_id=c["id"],
            operation="know_your_enemy",
            result=data,
        )
        return dict(operation="know_your_enemy", target=target["id"], **data)
    key = spec.maneuver
    if not known(c, key):
        raise ValueError("未习得所选战技")
    if key in {"bait_and_switch", "commanders_strike", "rally", "feinting_attack"}:
        ids = q.get("recipient", [])
        if len(ids) != 1:
            raise ValueError("请选择一个生物目标")
        target = dnd.actor(room, ids[0])
    if key == "bait_and_switch":
        if (
            target["id"] == c["id"]
            or not tactical.mobile(target)
            or tactical.distance(room, c["id"], target["id"]) > 5
        ):
            raise ValueError("换位目标须在5尺内且未失能")
        response = offer(
            room,
            target,
            ex.definition,
            key="swap-consent",
            choices=["willing", "unwilling"],
            decline="unwilling",
            title=target["name"] + "：是否自愿交换站位？",
        )
        if response["choice"] != "willing":
            raise Cancelled("目标不愿换位")
        if room["combat"]["budgets"][c["id"]]["movement"] < 5:
            raise ValueError("换位需要至少5尺移动力")
    if key == "rally" and (
        target["id"] == c["id"]
        or tactical.team(room, c["id"]) != tactical.team(room, target["id"])
        or tactical.distance(room, c["id"], target["id"]) > 30
        or not communicate(room, c, target)
    ):
        raise ValueError("目标须为30尺内能看见你或听到你的伙伴")
    if key == "feinting_attack" and (
        target["id"] == c["id"] or tactical.distance(room, c["id"], target["id"]) > 5
    ):
        raise ValueError("虚晃目标须在5尺内且不是自己")
    token = spend(room, c, key)
    if token is None:
        raise Cancelled("放弃使用战技")
    if key == "evasive_footwork":
        value = roll(token)
        add_effect(room, c, c, "bm_ac", bonus=value, maneuver="evasive_footwork")
        add_effect(room, c, c, "disengage", end="start")
    elif key == "lunging_attack":
        c["dnd"]["effects"][:] = [
            e for e in c["dnd"]["effects"] if e.get("type") != "bm_lunge"
        ]
        room["combat"]["budgets"][c["id"]]["movement"] += c["dnd"]["effective_speed"]
        add_effect(room, c, c, "bm_lunge", end="end", token=token)
    elif key == "feinting_attack":
        c["dnd"]["effects"][:] = [
            e
            for e in c["dnd"]["effects"]
            if not (e.get("type") == "bm_feint" and e.get("target") == target["id"])
        ]
        add_effect(room, c, c, "bm_feint", end="end", target=target["id"], token=token)
    elif key == "rally":
        cvalue = roll(token) + c["dnd"]["level"] // 2
        target["dnd"]["temp_hp"] = max(target["dnd"]["temp_hp"], cvalue)
    elif key == "bait_and_switch":
        b = room["combat"]
        a, bpoint = copy.deepcopy(b["positions"][c["id"]]), copy.deepcopy(
            b["positions"][target["id"]]
        )
        from . import battlefield as grid

        if not grid.edge(b["map"], a, bpoint, "movement") or not grid.edge(
            b["map"], bpoint, a, "movement"
        ):
            raise ValueError("障碍物阻止换位")
        b["budgets"][c["id"]]["movement"] -= 5
        b["positions"][c["id"]], b["positions"][target["id"]] = bpoint, a
        from .rule_world import moved as world_moved

        world_moved(room, c["id"], a, bpoint, forced=True)
        world_moved(room, target["id"], bpoint, a, forced=True)
        response = offer(
            room,
            c,
            ex.definition,
            key="swap-ac",
            choices=[c["id"], target["id"]],
            title="选择获得换位AC加值的单位",
        )
        add_effect(
            room,
            c,
            dnd.actor(room, response["choice"]),
            "bm_ac",
            bonus=roll(token),
            maneuver="bait_and_switch",
        )
    elif key == "commanders_strike":
        if tactical.team(room, c["id"]) != tactical.team(room, target["id"]):
            raise ValueError("指挥官奇袭只能指挥伙伴")
        if (
            target["id"] == c["id"]
            or tactical.team(room, c["id"]) != tactical.team(room, target["id"])
            or not communicate(room, c, target)
            or not tactical.mobile(target)
        ):
            raise ValueError("伙伴须能够看见你或听到你，且未失能")
        dnd.turn_budget(room, c, "action", attack=True)
        if room["combat"]["budgets"][target["id"]]["reaction"] <= 0:
            return dict(operation=key, declined=True)
        enemies = [
            a
            for a in dnd.actors(room)
            if tactical.team(room, target["id"]) != tactical.team(room, a["id"])
            and a["hp"] > 0
        ]
        chosen = choose_actor(room, target, key, enemies, "伙伴：选择反应攻击目标")
        if chosen:
            reaction_attack(room, target, chosen, token)
    else:
        raise ValueError("此战技由攻击或检定时机触发，不能主动执行")
    return dict(
        operation=key, superiority_sides=token["sides"], relentless=token["free"]
    )


def decorate_option(room, c, definition, lib, row):
    specs_ = [
        lib.mechanics[k]
        for k in definition.mechanic_ids
        if lib.mechanics[k].kind == "battle_maneuver"
    ]
    if not specs_:
        return row
    spec = specs_[0]
    if spec.operation in {"know_your_enemy", "reset_know_your_enemy"}:
        from .rule_runtime import counter_info

        _, left, top = counter_info(room, c, "battle.knowledge", lib)
        row.update(remaining=left, maximum=top)
        if spec.operation == "know_your_enemy" and not left:
            row.update(
                available=False,
                unavailable_reason="本次长休前已使用，可耗一枚卓越骰重置",
            )
        if spec.operation == "reset_know_your_enemy" and (
            left == top or pool(room, c)[0] <= 0
        ):
            row.update(
                available=False,
                unavailable_reason="无需重置或卓越骰不足；坚韧不能代付重置消耗",
            )
    if spec.operation == "maneuver":
        from . import dnd2024 as dnd, tactical

        key = spec.maneuver
        if key == "commanders_strike":
            row["cost_name"] = "替换一次攻击"
        if key == "bait_and_switch":
            row["cost_name"] = "至少5尺移动力"
        if key in {
            "bait_and_switch",
            "commanders_strike",
            "rally",
            "feinting_attack",
        } and tactical.enabled(room):
            legal = []
            for target in dnd.actors(room):
                if target["id"] == c["id"] or target["dnd"]["death"]["dead"]:
                    continue
                dist = tactical.distance(room, c["id"], target["id"])
                if key in {"bait_and_switch", "feinting_attack"} and dist > 5:
                    continue
                if key in {"rally", "commanders_strike"} and (
                    tactical.team(room, c["id"]) != tactical.team(room, target["id"])
                    or not communicate(room, c, target)
                ):
                    continue
                if key == "rally" and dist > 30:
                    continue
                if key in {
                    "bait_and_switch",
                    "commanders_strike",
                } and not tactical.mobile(target):
                    continue
                legal.append(
                    dict(
                        id=target["id"],
                        name=target["name"],
                        hp=target["hp"],
                        max_hp=target["max_hp"],
                    )
                )
            row.update(target="single", targets=legal)
            if not legal:
                row.update(available=False, unavailable_reason="没有合法战技目标")
        if (
            key == "bait_and_switch"
            and tactical.enabled(room)
            and room["combat"]["budgets"][c["id"]]["movement"] < 5
        ):
            row.update(available=False, unavailable_reason="换位至少需要5尺移动力")
        if key == "commanders_strike" and tactical.enabled(room):
            b = room["combat"]["budgets"][c["id"]]
            if not (b["action"] or b["attacks"] or b.get("nonmagic_actions")):
                row.update(
                    available=False, unavailable_reason="没有可替换的攻击动作攻击次数"
                )
        if not affordable(room, c):
            row.update(
                available=False, unavailable_reason="卓越骰耗尽且本回合坚韧已使用"
            )
        left, top = pool(room, c)
        row.update(
            remaining=left,
            maximum=top,
            description=row["description"]
            + "；每次攻击仅一项战技。"
            + ("本回合可选择坚韧免费d8。" if free_available(room, c) else ""),
        )
    return row


def validate_state(room, c):
    from .rule_state_validation import trusted
    from .rule_mechanics import BattleManeuver

    state = c["dnd"].get("battle_master")
    if state:
        chosen = state.get("maneuvers", [])
        expansion = state.get("expansion_maneuvers", [])
        from .combat_v2.fighter_expansion_maneuvers import NAMES

        if (
            not isinstance(expansion, list)
            or any(not isinstance(k, str) or k not in NAMES for k in expansion)
            or len(set(expansion)) != len(expansion)
        ):
            raise ValueError("扩展战技选择记录无效")
        if (
            not isinstance(chosen, list)
            or any(k not in MANEUVERS for k in chosen)
            or len(set(chosen)) != len(chosen)
            or len(chosen) + len(expansion) > quota(c["dnd"]["level"])
        ):
            raise ValueError("战技选择记录无效")
        student = state.get("student")
        from . import dnd_catalog as cat

        if student and (
            student.get("skill") not in cat.CLASS_SKILLS["fighter"]
            or student.get("tool") not in TOOLS
        ):
            raise ValueError("战争学徒选择记录无效")
    if state and state.get("student"):
        student = state["student"]
        if student["skill"] not in c["dnd"]["skills"] or student["tool"] not in c[
            "dnd"
        ].get("tool_proficiencies", []):
            raise ValueError("战争学徒熟练与成长记录不符")
    ids = {a["id"] for a in __import__("app.dnd2024", fromlist=["actors"]).actors(room)}
    for e in c["dnd"].get("effects", []):
        if e.get("type", "").startswith("bm_") and e.get("type") != "bm_training":
            if e.get("source") not in ids or type(e.get("created_serial")) is not int:
                raise ValueError("战技持续效果来源无效")
            lib = trusted(e["library_digest"])
            definition = lib.definitions.get(e.get("definition_id"))
            if not definition or not any(
                lib.mechanics[m].kind == "battle_maneuver"
                and lib.mechanics[m].operation == "maneuver"
                for m in definition.mechanic_ids
            ):
                raise ValueError("战技效果未绑定已注册战技")
            if e["type"] == "bm_ac" and (
                type(e.get("bonus")) is not int or not 0 <= e["bonus"] <= 12
            ):
                raise ValueError("战技AC加值无效")
            token = e.get("token")
            if token and (
                token.get("key") not in MANEUVERS
                or token.get("sides") not in (8, 10, 12)
                or token.get("source") not in ids
            ):
                raise ValueError("预备战技骰无效")
        if e.get("type") == "bm_training":
            lib = trusted(e["library_digest"])
            spec = BattleManeuver.model_validate(e["spec"])
            if (
                lib.mechanics.get(spec.id) != spec
                or e.get("definition_id") not in spec.applies_to
                or e.get("source") != c["id"]
            ):
                raise ValueError("卓越战技规格与受信规则不符")


def fear_disadvantage(room, c):
    from . import tactical

    rows = [e for e in c["dnd"]["effects"] if e.get("type") == "bm_fear"]
    if not rows or any(e.get("preserve_condition") for e in rows):
        return True
    if not room or not tactical.enabled(room):
        return True
    return any(tactical.can_see(room, c["id"], e["source"]) for e in rows)
