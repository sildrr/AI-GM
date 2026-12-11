"""Authoritative SRD common-action operations, shared by humans, AI and templates."""

import copy
from .store import emit, uid

LABELS = dict(
    attack="攻击",
    dash="疾走",
    dodge="闪避",
    disengage="撤离",
    help="协助",
    hide="躲藏",
    search="搜索",
    study="研究",
    influence="影响",
    utilize="运用",
    ready="预备",
    rouse="摇醒生物",
)
SEARCH = ["insight", "medicine", "perception", "survival"]
STUDY = ["arcana", "history", "investigation", "nature", "religion"]


def effect(c, kind, **values):
    c["dnd"]["effects"] = [e for e in c["dnd"]["effects"] if e.get("type") != kind]
    row = dict(type=kind, source=c["id"], **values)
    c["dnd"]["effects"].append(row)
    return row


def break_hide(room, c, reason):
    rows = [e for e in c["dnd"].get("effects", []) if e.get("type") == "hiding"]
    if not rows:
        return
    c["dnd"]["effects"] = [e for e in c["dnd"]["effects"] if e.get("type") != "hiding"]
    if not any(e.get("preserve_invisible") for e in rows):
        from . import dnd2024 as dnd

        dnd.add_condition(room, c, "invisible", True)
    from .rule_conditions import sync

    sync(room, c)
    emit(
        room,
        "rules",
        c["name"] + " 不再处于躲藏状态：" + reason,
        operation="hide_end",
        character_id=c["id"],
    )


def assist(room, c, kind, skill=None, target=None, consume=True):
    """One ally's next qualifying roll only; marker lives on the aided target."""
    from . import dnd2024 as dnd, tactical

    holder = target if kind == "attack" else c
    if holder is None:
        return False
    for e in list(holder["dnd"].get("effects", [])):
        if (
            e.get("type") != "help_" + kind
            or kind == "check"
            and e.get("skill") != skill
        ):
            continue
        source = next((a for a in dnd.actors(room) if a["id"] == e.get("source")), None)
        if not source:
            continue
        if kind == "attack" and (
            c["id"] == source["id"]
            or tactical.team(room, c["id"]) != tactical.team(room, source["id"])
        ):
            continue
        if consume:
            holder["dnd"]["effects"].remove(e)
        return True
    return False


def adjudicate(ex, title, choices=None):
    from .rule_decisions import offer

    answer = offer(
        ex.room,
        ex.actor,
        ex.definition,
        key="common_action:" + title,
        authority="gm",
        title=title,
        choices=choices
        or [
            "dc_5",
            "dc_10",
            "dc_15",
            "dc_20",
            "dc_25",
            "dc_30",
            "automatic_success",
            "impossible",
        ],
        decline="impossible",
    )
    return answer["choice"]


def resolve(ex, operation):
    from . import dnd2024 as dnd, tactical, rule_world, battlefield as grid

    c, room, q = ex.actor, ex.room, ex.choices
    b = room["combat"]
    if not b.get("map") and operation in {"hide", "ready"}:
        raise ValueError("此动作需要地图战场以验证位置与视线")
    target = dnd.actor(room, q["target"][0]) if q.get("target") else None
    if operation == "dodge":
        effect(c, "dodge", expires_at_start=c["id"])
        return dict(until="owner_next_turn_start")
    if operation == "disengage":
        effect(c, "disengage", expires_at_end=c["id"], created_serial=b["serial"])
        return dict(until="owner_turn_end")
    if operation == "help":
        mode = q["mode"]
        if not target or target["id"] == c["id"]:
            raise ValueError("协助需要其他目标")
        if mode == "attack":
            if tactical.team(room, c["id"]) == tactical.team(room, target["id"]):
                raise ValueError("协助攻击需要选择被分散注意力的敌人")
            if tactical.target_distance(room, c, target["id"]) > 5:
                raise ValueError("协助攻击需要敌人在5英尺内")
            row = dict(type="help_attack", source=c["id"], expires_at_start=c["id"])
        else:
            if tactical.team(room, c["id"]) != tactical.team(room, target["id"]):
                raise ValueError("协助检定需要同阵营目标")
            skill = q.get("skill", "")
            if skill not in c["dnd"]["skills"]:
                raise ValueError("只能协助自己具有熟练的技能")
            if (
                adjudicate(
                    ex,
                    f'{c["name"]}协助{target["name"]}进行{dnd.cat.SKILLS[skill][1]}：{q.get("request", "协作")}',
                    ["possible", "impossible"],
                )
                != "possible"
            ):
                from .rule_decisions import Cancelled

                raise Cancelled("当前情景不允许这次协助，未消耗动作")
            row = dict(
                type="help_check", source=c["id"], skill=skill, expires_at_start=c["id"]
            )
        target["dnd"]["effects"] = [
            e
            for e in target["dnd"]["effects"]
            if not (e.get("type") == row["type"] and e.get("source") == c["id"])
        ]
        target["dnd"]["effects"].append(row)
        return dict(target_id=target["id"], mode=mode, until="source_next_turn_start")
    if operation == "hide":
        enemies = [
            a
            for a in dnd.actors(room)
            if tactical.team(room, a["id"]) != tactical.team(room, c["id"])
            and tactical.alive(a)
        ]
        # Invisible alone does not establish the environmental prerequisites of Hide.
        terrain = b["map"]
        p = b["positions"][c["id"]]
        zones = room.get("rule_runtime", {}).get("zones", [])
        obscured = any(
            rule_world.active(z, room)
            and z["spec"]["sight"] in {"blocked", "heavily_obscured"}
            and rule_world.contains(
                z, rule_world.xyz(room, p), rule_world.origin(room, z)
            )
            for z in zones
        )
        blocked = all(
            not rule_world.line_of_effect(room, b["positions"][a["id"]], p)
            for a in enemies
        )
        if not (obscured or blocked) or any(
            tactical.can_see(room, a["id"], c["id"]) for a in enemies
        ):
            raise ValueError("躲藏需要重度遮蔽或足够掩护，并处于所有敌人的视线之外")
        check = dnd.d20(c, "dex", "check", skill="stealth", dc=15)
        if check["success"]:
            preserve = "invisible" in c["conditions"]
            magical = [e for e in c["dnd"]["effects"] if e.get("type") == "rule_condition" and e.get("condition") == "invisible"]
            if magical:
                preserve = any(e.get("preserve_condition") for e in magical)
            effect(c, "hiding", dc=check["total"], preserve_invisible=preserve)
            dnd.add_condition(room, c, "invisible")
        return dict(
            check=check,
            hidden=check["success"],
            detection_dc=check["total"] if check["success"] else None,
        )
    if operation in {"search", "study", "influence"}:
        skill = q["skill"]
        request = q["request"].strip()
        if len(request) < 2:
            raise ValueError("请说明要搜索、研究或提出的请求")
        if operation == "search" and skill == "perception" and target:
            hiding = next(
                (e for e in target["dnd"]["effects"] if e.get("type") == "hiding"), None
            )
            if hiding:
                if not rule_world.line_of_effect(
                    room, b["positions"][c["id"]], b["positions"][target["id"]]
                ):
                    raise ValueError("不能透过完全阻挡视线的障碍发现目标")
                check = dnd.d20(c, "wis", "check", skill=skill, dc=hiding["dc"])
                if check["success"]:
                    break_hide(room, target, "被搜索发现")
                return dict(check=check, found=check["success"], target_id=target["id"])
        if operation == "influence" and (not target or target["id"] == c["id"]):
            raise ValueError("影响动作需要另一个生物")
        choices = None
        advantage = disadvantage = False
        if operation == "influence":
            attitude = target["dnd"].get(
                "attitude",
                (
                    "hostile"
                    if tactical.team(room, c["id"]) != tactical.team(room, target["id"])
                    else "indifferent"
                ),
            )
            advantage = attitude == "friendly"
            disadvantage = attitude == "hostile"
            retry_key = target["id"] + ":" + skill
            if c["dnd"].get("influence_cooldowns", {}).get(retry_key, 0) > room.get(
                "elapsed_hours", 0
            ):
                raise ValueError("相同方式的影响检定失败后，需要等待24小时才能再次尝试")
            dc = max(15, target["dnd"]["abilities"]["int"])
            decision = adjudicate(
                ex,
                f'{c["name"]}向{target["name"]}提出请求：{request}。方式为{dnd.cat.SKILLS[skill][1]}；核验语言与交涉方式，驯兽限野兽或怪兽。判定其是否愿意、不愿意或犹豫；不以检定强制改变其意愿。',
                ["willing", "hesitant", "unwilling"],
            )
            if decision != "hesitant":
                return dict(
                    automatic=True,
                    success=decision == "willing",
                    request=request,
                    target_id=target["id"],
                )
        else:
            decision = adjudicate(
                ex,
                f'{c["name"]}{LABELS[operation]}：{request}；技能：{dnd.cat.SKILLS[skill][1]}。选择难度；不需要检定时选自动成功，不可能时选impossible。',
            )
            if decision in {"automatic_success", "impossible"}:
                return dict(
                    automatic=True,
                    success=decision == "automatic_success",
                    request=request,
                )
            dc = int(decision.split("_")[1])
        ability = (
            "wis"
            if operation == "search" or skill == "animal-handling"
            else "int" if operation == "study" else "cha"
        )
        check = dnd.d20(
            c,
            ability,
            "check",
            skill=skill,
            dc=dc,
            advantage=advantage,
            disadvantage=disadvantage,
        )
        if operation == "influence" and not check["success"]:
            c["dnd"].setdefault("influence_cooldowns", {})[retry_key] = (
                room.get("elapsed_hours", 0) + 24
            )
        return dict(
            check=check, request=request, target_id=target["id"] if target else None
        )
    if operation == "utilize":
        mode = q["mode"]
        if mode in {"door_open", "door_close"}:
            return tactical.dispatch(
                room,
                dict(
                    op="door",
                    actor_id=c["id"],
                    turn_id=tactical.turn_id(room),
                    obstacle_id=q["object_id"],
                    open=mode == "door_open",
                ),
                dnd._execute,
            )
        if mode == "item":
            from . import inventory

            # Canonical inventory handles item authorization, consumption and action costs.
            return inventory.command(
                room,
                dict(
                    op="use_item",
                    actor_id=c["id"],
                    turn_id=tactical.turn_id(room),
                    item_id=q["object_id"],
                    target_id=target["id"] if target else c["id"],
                ),
            )
        if len(q.get("request", "").strip()) < 2:
            raise ValueError("请描述要如何运用物件")
        dnd.turn_budget(room, c, action_tag=operation)
        decision = adjudicate(
            ex,
            f'{c["name"]}运用物件：{q.get("request","")}。仅裁定该交互是否可行，机械效果必须通过已有物件/物品操作执行。',
            ["possible", "impossible"],
        )
        return dict(
            success=decision == "possible",
            request=q.get("request", ""),
            interaction_only=True,
        )
    if operation == "ready":
        return prepare_ready(ex)
    raise ValueError("未知通用动作")


def prepare_ready(ex):
    from . import dnd2024 as dnd, tactical, battlefield as grid

    c, room, q = ex.actor, ex.room, ex.choices
    watch = dnd.actor(room, q["target"][0])
    mode = q["response"]
    if watch["id"] == c["id"]:
        raise ValueError("预备需要观察另一个生物")
    if not tactical.can_see(room, c["id"], watch["id"]):
        raise ValueError("无法感知所选触发生物")
    state = dict(
        id=uid(), watch=watch["id"], trigger=q["trigger"], response=mode, source=c["id"]
    )
    if mode == "attack":
        weapon = tactical.weapon(room, c, q.get("weapon") or None)
        if tactical.team(room, c["id"]) == tactical.team(room, watch["id"]):
            raise ValueError("预备攻击不能选择同阵营目标")
        state["weapon"] = weapon["id"]
        dnd.turn_budget(room, c)
    elif mode == "move":
        point = grid.point(
            dict(x=q.get("x", 0), y=q.get("y", 0)), room["combat"]["map"]
        )
        if point == room["combat"]["positions"][c["id"]]:
            raise ValueError("预备移动需要不同的目的地")
        if not grid.standable(room["combat"]["map"], point):
            raise ValueError("预备移动目的地不可通行")
        if not move_legal(room, c, point):
            raise ValueError("预备移动目的地超过速度或路线不可通行")
        state["to"] = point
        dnd.turn_budget(room, c)
    else:
        state.update(prepare_spell(ex, watch))
        if state.get("interrupted"):
            return dict(interrupted=True)
    c["dnd"]["readied_action"] = state
    return dict(readied=copy.deepcopy(state), until="owner_next_turn_start")


def prepare_spell(ex, target):
    from . import rule_runtime as rt, dnd2024 as dnd
    from .rule_protocol import RuleIntent

    spell = ex.choices.get("spell", "")
    key = ex.lib.alias("cast", spell)
    if not key:
        raise ValueError("预备施法需要已经模板化的法术")
    definition = ex.lib.require(key)
    if not all(
        any(cost.kind == "action" for cost in p.costs) for p in definition.programs
    ):
        raise ValueError("只能预备施法时间为一个动作的法术")
    command = dict(
        spell=spell,
        slot_level=ex.choices.get("slot", 0),
        targets=[target["id"]],
        target_point=dict(x=ex.choices.get("x", 0), y=ex.choices.get("y", 0)),
    )
    import json

    extra = ex.choices.get("spell_parameters")
    if extra:
        command["parameters"] = json.loads(extra)
    intent = RuleIntent.model_validate(
        rt.legacy_intent(ex.room, ex.actor, key, command, ex.lib)
    )
    nested = rt.Execution(
        ex.room, ex.actor, definition, rt.selection_values(intent.selections), ex.lib
    )
    nested.preflight("use")
    for p, targets in nested.plans:
        nested._costs(p, ex.room, ex.actor)
        for step in rt.core.walk_steps(p.steps):
            if step.type == "consume_components":
                nested.steps(
                    [step], p, targets, targets[0] if targets else ex.actor["id"], {}
                )
    # Record the prepared spell, including its paid slot; release never pays it again.
    rt.dispatch_event(ex.room, ex.actor, "spell_declared", nested.event, lib=ex.lib)
    from .rule_conditions import activity

    activity(ex.room, ex.actor, "spell_cast", cast_id=nested.cast_id)
    if nested.event.get("interrupted"):
        if nested.event.get("refund_slot") and nested.event["slot_level"]:
            ex.actor["dnd"]["slots"][str(nested.event["slot_level"])]["remaining"] += 1
            ex.actor["dnd"].pop("slot_serial", None)
        return dict(interrupted=True)
    if definition.components.verbal:
        break_hide(ex.room, ex.actor, "预备带言语成分的法术")
    dnd.drop_concentration(ex.room, ex.actor)
    identifier = uid()
    ex.actor["dnd"]["concentration"] = dict(spell=spell, readied_id=identifier)
    from .rule_library import pin

    pin(ex.lib)
    return dict(
        spell_definition=key,
        choices=nested.choices,
        library_digest=ex.lib.digest,
        concentration_id=identifier,
    )


def on_turn(room, event, actor_id):
    from . import dnd2024 as dnd

    for actor in dnd.actors(room):
        actor["dnd"]["effects"] = [
            e
            for e in actor["dnd"]["effects"]
            if not (
                e.get("type") in {"dodge", "help_attack", "help_check"}
                and event == "turn_start"
                and e.get("expires_at_start") == actor_id
                or e.get("type") == "disengage"
                and event == "turn_end"
                and e.get("expires_at_end") == actor_id
            )
        ]
    if event != "turn_start":
        return
    c = dnd.actor(room, actor_id)
    if c["dnd"].pop("readied_action", None) and (
        c["dnd"].get("concentration") or {}
    ).get("readied_id"):
        dnd.drop_concentration(room, c)


def after_command(room, command, result, before_hp, before_positions):
    from . import dnd2024 as dnd, tactical, rule_runtime as rt
    from .rule_decisions import offer

    if dnd.active(room):
        reveal_in_plain_sight(room)
    if not dnd.active(room) or room["combat"].get("reaction"):
        return
    source_actor = command.get("actor_id")
    op = command.get("op")
    events = set()
    if op == "move" and result.get("path"):
        events.add("move")
    if (
        op in {"attack", "unarmed"}
        or op == "action"
        and command.get("action") == "attack"
        or op == "rule"
        and command.get("intent", {}).get("definition_id") == "action.attack"
    ):
        events.add("attack")
    for c in list(dnd.actors(room)):
        state = c.get("dnd", {}).get("readied_action")
        if not state:
            continue
        watch = dnd.actor(room, state["watch"])
        triggered = (
            (
                state["watch"] == source_actor
                and state["trigger"] == "attack"
                and "attack" in events
            )
            or (
                state["trigger"] == "move"
                and before_positions.get(state["watch"])
                != room["combat"]["positions"].get(state["watch"])
            )
            or (
                state["trigger"] == "damage"
                and watch["hp"] < before_hp.get(watch["id"], watch["hp"])
            )
        )
        if not triggered:
            continue
        watched = state["watch"]
        if not tactical.mobile(c) or room["combat"]["budgets"][c["id"]]["reaction"] < 1:
            continue
        if not tactical.can_see(room, c["id"], watched):
            continue
        if state["response"] == "spell" and (c["dnd"].get("concentration") or {}).get(
            "readied_id"
        ) != state.get("concentration_id"):
            c["dnd"].pop("readied_action", None)
            continue
        if state["response"] == "spell":
            from .rule_library import pinned

            saved = pinned(state["library_digest"])
            trial = rt.Execution(
                room,
                c,
                saved.require(state["spell_definition"]),
                state["choices"],
                saved,
            )
            trial.readied_release = True
            try:
                trial.preflight("use")
            except ValueError:
                continue
        if state["response"] == "attack" and not attack_legal(
            room, c, dnd.actor(room, watched), state["weapon"]
        ):
            continue
        if state["response"] == "move" and not move_legal(room, c, state["to"]):
            continue
        definition = rt.library().definitions["action.ready"]
        answer = offer(
            room,
            c,
            definition,
            key="ready:" + state["id"],
            title=c["name"] + " 的预备条件已发生，是否消耗反应执行？",
        )
        if not answer["accepted"]:
            continue
        c["dnd"].pop("readied_action", None)
        from . import rules

        with rules.capture_rolls(propagate=True) as release_rolls:
            if state["response"] == "attack":
                release_result = dnd.attack(
                    room,
                    c,
                    dnd.actor(room, watched),
                    state["weapon"],
                    tactical.distance(room, c["id"], watched),
                    reaction=True,
                )
            elif state["response"] == "move":
                dnd.turn_budget(room, c, "reaction")
                budget = room["combat"]["budgets"][c["id"]]
                old = budget["movement"]
                budget["movement"] = c["dnd"]["effective_speed"]
                try:
                    release_result = tactical.move(room, c, state["to"])
                    if room["combat"].get("reaction"):
                        room["combat"]["reaction"]["ready_movement_restore"] = old
                    else:
                        budget["movement"] = old
                except ValueError:
                    budget["movement"] = old
                    raise
            else:
                from .rule_library import pinned

                lib = pinned(state["library_digest"])
                definition = lib.require(state["spell_definition"])
                nested = rt.Execution(room, c, definition, state["choices"], lib)
                nested.readied_release = True
                nested.event["slot_level"] = state["choices"].get("slot", 0)
                dnd.turn_budget(room, c, "reaction")
                dnd.drop_concentration(room, c)
                release_result = nested.run("use")
        release_result["rolls"] = list(release_rolls)
        emit(
            room,
            "rules",
            c["name"] + " 执行预备反应",
            operation="ready_release",
            character_id=c["id"],
            result=release_result,
        )


def attack_legal(room, c, target, weapon_id):
    from . import tactical, rule_world

    try:
        weapon = tactical.weapon(room, c, weapon_id)
    except ValueError:
        return False
    distance = tactical.distance(room, c["id"], target["id"])
    limit = (
        weapon["range"][1]
        if "ranged" in weapon["properties"] or "thrown" in weapon["properties"]
        else 10 if "reach" in weapon["properties"] else 5
    )
    return distance <= limit and rule_world.line_of_effect(
        room,
        room["combat"]["positions"][c["id"]],
        room["combat"]["positions"][target["id"]],
    )


def options(room, c):
    from .rule_library import library
    from . import dnd2024 as dnd, tactical, inventory, rule_spell_bridge, combat_styles

    lib = library()
    out = []
    for definition in lib.definitions.values():
        binding = lib.bindings[definition.id]
        if (
            binding.get("op") != "action"
            or not lib.status[definition.id]["execution_ready"]
        ):
            continue
        budget = room["combat"]["budgets"][c["id"]]
        attack_modes = (
            ["weapon", "unarmed", "grapple", "shove"]
            if budget["action"]
            or budget.get("nonmagic_actions", 0)
            or budget["attacks"]
            else []
        ) + (["light_extra"] if combat_styles.can_light_extra(room, c) else [])
        out.append(
            dict(
                id=binding["key"],
                attack_modes=attack_modes if binding["key"] == "attack" else [],
                mastery_replacements=__import__(
                    "app.martial_training", fromlist=["replacements"]
                ).replacements(room, c),
                actor_id=c["id"],
                map_based=bool(room["combat"].get("map")),
                hand_slots=c["dnd"].get("inventory_version") == 1,
                name=definition.name,
                description=binding.get("description", definition.name),
                parameters=[p.model_dump(mode="json") for p in definition.parameters],
                targets=[
                    dict(
                        id=a["id"],
                        name=a["name"],
                        relation=(
                            "ally"
                            if tactical.team(room, a["id"])
                            == tactical.team(room, c["id"])
                            else "enemy"
                        ),
                    )
                    for a in dnd.actors(room)
                    if binding["key"] != "rouse" or __import__(
                        "app.rule_control", fromlist=["rousable"]
                    ).rousable(room, c, a)
                ],
                spells=(
                    rule_spell_bridge.specifications(room, c)
                    if binding["key"] == "ready"
                    else {}
                ),
                weapons=(
                    [
                        dict(id=w, name=dnd.cat.WEAPONS.get(w, {}).get("name", w))
                        for w in tactical.held_weapons(room, c)
                    ]
                    if binding["key"] in {"attack", "ready"}
                    else []
                ),
                objects=(
                    [
                        dict(id=w["id"], name=w["name"])
                        for w in room["combat"].get("map", {}).get("obstacles", [])
                        if w["kind"] == "door"
                    ]
                    if binding["key"] == "utilize"
                    else []
                ),
                items=(
                    inventory.usable(room, c)
                    if binding["key"] == "utilize"
                    and c["dnd"].get("inventory_version") == 1
                    else []
                ),
                available=c["hp"] > 0
                and not set(c["conditions"]) & dnd.INCAP
                and bool(
                    room["combat"]["budgets"][c["id"]]["action"]
                    or room["combat"]["budgets"][c["id"]].get("nonmagic_actions", 0)
                    or binding["key"] == "attack"
                    and (
                        room["combat"]["budgets"][c["id"]]["attacks"] > 0
                        or __import__(
                            "app.combat_styles", fromlist=["can_light_extra"]
                        ).can_light_extra(room, c)
                    )
                    or binding["key"] == "utilize"
                    and room["combat"]["budgets"][c["id"]]["bonus"] > 0
                ),
            )
        )
    for row in out:
        if row["id"] == "rouse":
            row["available"] = row["available"] and bool(row["targets"])
    return out


def move_legal(room, c, point):
    from . import battlefield as grid

    try:
        if any(
            p == point
            for key, p in room["combat"]["positions"].items()
            if key != c["id"]
        ):
            return False
        cells, cost = grid.path(
            room["combat"]["map"],
            room["combat"]["positions"][c["id"]],
            point,
            grid.occupied(room, c["id"]),
            room=room,
            actor_id=c["id"],
        )
        return (
            bool(cells)
            and cost * (2 if "prone" in c["conditions"] else 1)
            <= c["dnd"]["effective_speed"]
        )
    except ValueError:
        return False


def reveal_in_plain_sight(room):
    from . import dnd2024 as dnd, tactical

    for c in dnd.actors(room):
        state = next(
            (e for e in c["dnd"]["effects"] if e.get("type") == "hiding"), None
        )
        if not state or state.get("preserve_invisible"):
            continue
        magical = [e for e in c["dnd"]["effects"] if e.get("type") == "rule_condition"
                   and e.get("condition") == "invisible" and not e.get("suppressed")
                   and not e.get("suppressed_by") and not e.get("stack_suppressed")]
        if magical:
            continue
        original = c["conditions"]
        c["conditions"] = [x for x in original if x != "invisible"]
        try:
            seen = any(
                tactical.team(room, c["id"]) != tactical.team(room, a["id"])
                and tactical.alive(a)
                and tactical.can_see(room, a["id"], c["id"])
                for a in dnd.actors(room)
            )
        finally:
            c["conditions"] = original
        if seen:
            break_hide(room, c, "进入敌人可见的位置")


def end_combat(room):
    from . import dnd2024 as dnd

    for c in dnd.actors(room):
        c["dnd"].pop("readied_action", None)
        if (c["dnd"].get("concentration") or {}).get("readied_id"):
            dnd.drop_concentration(room, c)


def validate_state(room, c):
    """Imported action state can reference trusted rules, never supply executable code."""
    from . import dnd2024 as dnd, battlefield as grid
    from .rule_state_validation import trusted
    from .rule_protocol import Selection
    from .rule_contract_v2 import validate_selections

    ids = {a["id"] for a in dnd.actors(room)}
    for e in c["dnd"].get("effects", []):
        if e.get("type") == "hiding":
            if (
                type(e.get("dc")) is not int
                or not 0 <= e["dc"] <= 1000
                or type(e.get("preserve_invisible")) is not bool
            ):
                raise ValueError("躲藏记录无效")
        if e.get("type") in {"help_attack", "help_check"}:
            if e.get("source") not in ids or e.get("expires_at_start") != e["source"]:
                raise ValueError("协助记录无效")
            if e["type"] == "help_check" and e.get("skill") not in dnd.cat.SKILLS:
                raise ValueError("协助技能无效")
    state = c["dnd"].get("readied_action")
    if not state:
        return
    allowed = {
        "id",
        "watch",
        "trigger",
        "response",
        "source",
        "weapon",
        "to",
        "spell_definition",
        "choices",
        "library_digest",
        "concentration_id",
    }
    if (
        not isinstance(state, dict)
        or set(state) - allowed
        or state.get("watch") not in ids
        or state.get("source") != c["id"]
        or state.get("trigger") not in {"move", "attack", "damage"}
        or state.get("response") not in {"attack", "move", "spell"}
        or not isinstance(state.get("id"), str)
        or not 1 <= len(state["id"]) <= 160
    ):
        raise ValueError("预备动作记录无效")
    if state["response"] == "move":
        grid.point(state.get("to"), room["combat"]["map"])
    if state["response"] == "spell":
        lib = trusted(state["library_digest"])
        definition = lib.require(state["spell_definition"])
        if definition.kind != "spell" or not isinstance(state.get("choices"), dict):
            raise ValueError("预备法术记录无效")
        params = {p.id: p for p in definition.parameters}
        selections = []
        for key, value in state["choices"].items():
            if key not in params:
                raise ValueError("预备法术选择未注册")
            p = params[key]
            typed = (
                dict(kind=p.kind, actor_ids=value)
                if p.kind == "actor"
                else (
                    dict(kind=p.kind, position=value)
                    if p.kind == "point"
                    else (
                        dict(kind=p.kind, **value)
                        if p.kind == "direction"
                        else dict(kind=p.kind, value=value)
                    )
                )
            )
            selections.append(Selection.model_validate(dict(id=key, value=typed)))
        validate_selections(definition, "use", selections)
        if not isinstance(state.get("concentration_id"), str):
            raise ValueError("预备法术专注记录无效")
