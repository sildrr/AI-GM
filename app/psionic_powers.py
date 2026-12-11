"""Server-owned psionic operations. Authored integration; validation is deferred."""

import copy, math
from .store import uid, emit
from .rule_eval import integer


def specs(room, c):
    from .rule_runtime import library, entitled, Execution

    lib = library()
    for d in lib.definitions.values():
        if not entitled(c, d, lib) or not lib.status[d.id]["execution_ready"]:
            continue
        if any(
            e.get("definition_id") == d.id
            and (e.get("suppressed") or e.get("suppressed_by"))
            for e in c["dnd"].get("effects", [])
        ):
            continue
        for key in d.mechanic_ids:
            s = lib.mechanics[key]
            if s.kind == "psionic_power":
                yield s, Execution(room, c, d, {}, lib)


def psychic_resistant(c):
    return any(s.psychic_resistance for s, _ in specs({}, c))


def cover_bonus(c):
    from .rule_context import current_room

    room = current_room.get()
    if not room:
        return 0
    from . import dnd2024 as dnd

    for e in c["dnd"].get("effects", []):
        if e.get("type") == "psi_bulwark" and not e.get("suppressed"):
            source = dnd.actor(room, e["source"])
            if (
                e.get("expires_hours", 0) > room.get("elapsed_hours", 0)
                and source["hp"] > 0
                and not set(source["conditions"]) & dnd.INCAP
            ):
                return 2
    return 0


def counter(ex, identifier):
    from .rule_runtime import counter_info

    return counter_info(ex.room, ex.actor, identifier, ex.lib)


def spend(ex, identifier, n=1):
    key, left, top = counter(ex, identifier)
    if left < n:
        raise ValueError("灵能资源不足")
    ex.actor["dnd"]["resources"][key] = left - n
    ex.actor["dnd"].setdefault("ability_resource_max", {})[key] = top


def use_charge(ex, spec):
    if not spec.recharge_id:
        return
    key, left, top = counter(ex, spec.recharge_id)
    if left:
        spend(ex, spec.recharge_id)
    else:
        spend(ex, spec.pool)  # A free reset does not waive the action/bonus action.


def die(ex):
    from . import rules

    sides = next(
        (
            integer(other.ev(s.dice_sides))
            for s, other in specs(ex.room, ex.actor)
            if s.dice_sides is not None
        ),
        None,
    )
    if sides is None:
        raise ValueError("缺少已授权的灵能骰规格")
    return rules.roll(f"d{sides}")


def intellect(c):
    from .dnd2024 import modifier

    return modifier(c["dnd"]["abilities"]["int"])


def require_map(room):
    from . import tactical

    if not tactical.enabled(room):
        raise ValueError("战斗位置结算需要地图；叙事场景请由DM提交结构化裁定")
    return room["combat"]


def elevation(room, c):
    from . import battlefield as grid

    ground = grid.elevation(room["combat"]["map"], room["combat"]["positions"][c["id"]])
    return c["dnd"].get("psi_air", {}).get("elevation_ft", ground)


def flight_speed(room, c):
    from . import dnd2024 as dnd
    from .rule_library import pinned
    from .rule_ongoing import live

    speed = max((e.get("speed_ft", 0) for e in c["dnd"].get("effects", [])
                 if e.get("type") == "psi_flight"), default=0)
    for effect in c["dnd"].get("effects", []):
        if effect.get("type") != "rule_ongoing":
            continue
        spec = pinned(effect["library_digest"]).mechanics[effect["spec_id"]]
        if spec.flight_speed_ft and live(room, effect):
            projected = copy.deepcopy(c)
            projected["dnd"]["speed"] = spec.flight_speed_ft
            dnd.refresh(projected)
            speed = max(speed, projected["dnd"]["effective_speed"])
    return speed


def hovering(room, c):
    from .rule_library import pinned
    from .rule_ongoing import live

    return any(effect.get("type") == "rule_ongoing"
               and pinned(effect["library_digest"]).mechanics[effect["spec_id"]].flight_speed_ft and live(room, effect)
               for effect in c["dnd"].get("effects", []))


def actor_xyz(room, c):
    from . import battlefield as grid

    p = grid.center(room["combat"]["positions"][c["id"]])
    return [p["x"], p["y"], elevation(room, c)]


def distance(room, a, b):
    return math.dist(actor_xyz(room, a), actor_xyz(room, b))


def line(room, a, b, za, zb, kind="vision"):
    from . import battlefield as grid

    terrain = room["combat"]["map"]
    eye = 5 if kind == "vision" else 0
    start, end = za + eye, zb + eye
    if grid.obstacle_blocks(terrain, grid.center(a), grid.center(b), start, end, kind):
        return False
    if a != b:
        for lo, hi, cell in grid.trace_cells(terrain, a, b):
            if cell in (a, b):
                continue
            threshold = min(start + (end - start) * lo, start + (end - start) * hi)
            ground = grid.elevation(terrain, cell)
            if (
                ground > threshold + grid.EPS
                if kind == "movement"
                else ground >= threshold - grid.EPS
            ):
                return False
    return True


def near(ex, target, feet=30, see=True):
    from . import tactical

    require_map(ex.room)
    if distance(ex.room, ex.actor, target) > feet:
        raise ValueError("目标超过能力距离")
    if (
        see
        and target["id"] != ex.actor["id"]
        and not tactical.can_see(ex.room, ex.actor["id"], target["id"])
    ):
        raise ValueError("无法看见能力目标")


def destination(ex):
    from . import battlefield as grid

    b = require_map(ex.room)
    p = grid.point(dict(x=ex.choices.get("x"), y=ex.choices.get("y")), b["map"])
    h = ex.choices.get("height", 0)
    if type(h) is not int or not 0 <= h <= 300:
        raise ValueError("离地高度须为0—300尺整数")
    return p, grid.elevation(b["map"], p) + h


def relocate(
    ex, target, p, z, maximum, *, caster_range=None, requires_sight=True, dry_run=False
):
    from . import battlefield as grid
    from .rule_world import moved

    b = require_map(ex.room)
    old = copy.deepcopy(b["positions"][target["id"]])
    oldz = elevation(ex.room, target)
    a = grid.center(old)
    v = grid.center(p)
    if math.dist([a["x"], a["y"], oldz], [v["x"], v["y"], z]) > maximum + 1e-5:
        raise ValueError("移动距离超过能力上限")
    if caster_range is not None:
        if (
            math.dist(actor_xyz(ex.room, ex.actor), [v["x"], v["y"], z])
            > caster_range + 1e-5
        ):
            raise ValueError("落点超出施法距离")
    if requires_sight and not line(
        ex.room, b["positions"][ex.actor["id"]], p, elevation(ex.room, ex.actor), z
    ):
        raise ValueError("施法者无法看见落点")
    if any(
        point == p
        and other != target["id"]
        and abs(
            elevation(
                ex.room,
                __import__("app.dnd2024", fromlist=["actor"]).actor(ex.room, other),
            )
            - z
        )
        < 5
        for other, point in b["positions"].items()
    ):
        raise ValueError("落点被单位占据")
    if not line(ex.room, old, p, oldz, z, "movement"):
        raise ValueError("移动被障碍物阻挡，不能穿墙或传送")
    if z < grid.elevation(b["map"], p):
        raise ValueError("落点不能低于地面")
    if dry_run:
        return dict(position=p, elevation_ft=z)
    # Forced levitation may cross region edges without requiring walking stairs.
    b["positions"][target["id"]] = p
    if z > grid.elevation(b["map"], p):
        target["dnd"]["psi_air"] = dict(
            source=ex.actor["id"], elevation_ft=z, cast_id=ex.cast_id
        )
    else:
        target["dnd"].pop("psi_air", None)
    moved(ex.room, target["id"], old, p, forced=True, from_elevation_ft=oldz, to_elevation_ft=z)
    return dict(
        origin=old,
        position=p,
        elevation_ft=z,
        distance_ft=math.dist([a["x"], a["y"], oldz], [v["x"], v["y"], z]),
    )


def mark(ex, target, kind, **data):
    from .rule_library import pin

    pin(ex.lib)
    row = dict(
        id=uid(),
        type=kind,
        source=ex.actor["id"],
        target=target["id"],
        definition_id=ex.definition.id,
        library_digest=ex.lib.digest,
        created_serial=(ex.room.get("combat") or {}).get("serial", 0),
        **data,
    )
    target["dnd"]["effects"].append(row)
    return row


def condition(ex, target, name, program):
    from .rule_conditions import apply_condition
    from .rule_contract import ConditionStep

    return apply_condition(
        ex,
        ConditionStep(
            id="psi_condition",
            type="condition",
            subject="target",
            condition=name,
            operation="add",
        ),
        program,
        target,
    )


def remove_mental_effects(room, c):
    from . import dnd2024 as dnd
    from .rule_effects import end

    rows = c["dnd"]["effects"]
    names = {"charmed", "frightened"}
    affected = [
        e
        for e in rows
        if e.get("condition") in names
        or e.get("type") in names
        or set(e.get("conditions", [])) & names
    ]
    casts = {e["cast_id"] for e in affected if e.get("cast_id")}
    for e in list(rows):
        if e in affected or e.get("cast_id") in casts:
            if e.get("id"):
                end(room, e["id"])
            elif e in rows:
                rows.remove(e)
    for name in names:
        dnd.add_condition(room, c, name, True)


def handle(ex, step, program, targets):
    from . import dnd2024 as dnd, tactical, rules
    from .rule_runtime import dispatch_event
    from .rule_decisions import offer

    s = ex.lib.mechanics[step.spec_id]
    c = ex.actor
    room = ex.room
    q = ex.choices
    operation = s.operation
    if operation == "training":
        rows = c["dnd"]["effects"]
        rows[:] = [
            e
            for e in rows
            if not (
                e.get("type") == "psionic_training"
                and e.get("definition_id") == ex.definition.id
            )
        ]
        row = mark(
            ex,
            c,
            "psionic_training",
            spec=s.model_dump(mode="json"),
            duration=dict(kind="permanent"),
        )
        for spell in s.always_prepared:
            if spell not in c["dnd"]["prepared"]:
                c["dnd"]["prepared"].append(spell)
        return dict(operation=operation, effect_id=row["id"])
    if operation == "reset":
        key, left, top = counter(ex, s.recharge_id)
        if left >= top:
            raise ValueError("使用权尚未消耗，无需重置")
        spend(ex, s.pool)
        c["dnd"]["resources"][key] = top
        return dict(operation=operation, restored=key)
    if operation == "protective_field":
        target = dnd.actor(room, ex.event["target_id"])
        near(ex, target, s.range_ft)
        raw = die(ex)
        reduction = max(1, raw["total"] + intellect(c))
        before = ex.event["damage"]["amount"]
        ex.event["damage"]["amount"] = max(0, before - reduction)
        return dict(operation=operation, reduced=min(before, reduction), roll=raw)
    if operation == "guarded_mind":
        remove_mental_effects(room, c)
        return dict(operation=operation, removed=["charmed", "frightened"])
    if operation == "psionic_strike":
        target = dnd.actor(room, ex.event["target_id"])
        near(ex, target, s.range_ft, see=False)
        raw = die(ex)
        from .rule_ongoing import damage_roll as modify_damage_roll

        amount, _ = modify_damage_roll(room, c, raw["total"] + intellect(c))
        result = dnd.damage(room, target, max(0, amount), "force", damage_source=c)
        if result["applied"] > 0:
            dispatch_event(
                room,
                c,
                "psionic_strike_dealt",
                dict(actor_id=c["id"], target_id=target["id"], result=result),
            )
        return dict(operation=operation, roll=raw, damage=result)
    if operation == "telekinetic_thrust":
        target = dnd.actor(room, ex.event["target_id"])
        choice = q["effect"]
        result = dnd.d20(
            target, "str", "save", dc=8 + intellect(c) + c["dnd"]["proficiency"]
        )
        if result["success"]:
            return dict(operation=operation, save=result)
        if choice == "prone":
            condition(ex, target, "prone", program)
            return dict(operation=operation, save=result, prone=True)
        p, z = destination(ex)
        if abs(z - elevation(room, target)) > 1e-5:
            raise ValueError("念力突刺只能水平移动")
        return dict(
            operation=operation,
            save=result,
            move=relocate(ex, target, p, z, 10, requires_sight=False),
        )
    if operation == "psi_powered_leap":
        require_map(room)
        use_charge(ex, s)
        old = next(
            (e for e in c["dnd"]["effects"] if e.get("type") == "psi_flight"), None
        )
        if old:
            c["dnd"]["effects"].remove(old)
        speed = 2 * c["dnd"]["effective_speed"]
        mark(ex, c, "psi_flight", speed_ft=speed, expires_at_end=c["id"])
        b = room["combat"]["budgets"][c["id"]]
        # Existing movement spent counts against the new movement speed.
        spent = max(0, c["dnd"]["effective_speed"] - b["movement"])
        b["movement"] = max(0, speed - spent)
        return dict(operation=operation, flying_speed_ft=speed)
    if operation == "fly_move":
        p, z = destination(ex)
        return fly_move(ex, p, z)
    if operation == "bulwark_of_force":
        require_map(room)
        selected = q.get("recipients", [])
        if not 1 <= len(selected) <= max(1, intellect(c)):
            raise ValueError("壁垒目标数量超过智力调整值允许范围")
        for key in selected:
            near(ex, dnd.actor(room, key), s.range_ft, see=False)
        use_charge(ex, s)
        for key in selected:
            mark(
                ex,
                dnd.actor(room, key),
                "psi_bulwark",
                expires_hours=room.get("elapsed_hours", 0) + s.duration_rounds / 600,
                end_serial=room["combat"]["serial"]
                + s.duration_rounds * len(room["combat"]["order"]),
            )
        return dict(operation=operation, targets=selected, cover=2)
    if operation == "telekinetic_movement":
        require_map(room)
        if q.get("mode", "creature") == "object":
            result = move_object(ex, large_only=True)
        else:
            ids = q.get("recipient", [])
            if len(ids) != 1 or ids[0] == c["id"]:
                raise ValueError("请选择自己之外的一个自愿生物")
            target = dnd.actor(room, ids[0])
            near(ex, target, s.range_ft)
            consent = offer(
                room,
                target,
                ex.definition,
                key="psi_willing:" + target["id"],
                choices=["willing", "unwilling"],
                decline="unwilling",
                title=target["name"] + "：是否自愿接受念力移动？",
            )
            if consent["choice"] != "willing":
                from .rule_decisions import Cancelled

                raise Cancelled("目标不自愿接受移动，操作取消")
            p, z = destination(ex)
            result = relocate(ex, target, p, z, 30)
            # This power does not leave the creature suspended after the movement.
            fall(room, target)
        use_charge(ex, s)
        return dict(operation=operation, move=result)
    if operation in {"telekinetic_master", "telekinetic_control"}:
        require_map(room)
        if operation == "telekinetic_master":
            use_charge(ex, s)
            dnd.drop_concentration(room, c)
            c["dnd"]["concentration"] = dict(
                spell="telekinesis",
                cast_id=ex.cast_id,
                psionic=True,
                expires_hours=room.get("elapsed_hours", 0) + 1 / 6,
                end_serial=room["combat"]["serial"]
                + 100 * len(room["combat"]["order"]),
                started_serial=room["combat"]["serial"],
            )
        else:
            concentration = c["dnd"].get("concentration") or {}
            if concentration.get("spell") != "telekinesis" or not concentration.get(
                "psionic"
            ):
                raise ValueError("没有通过念力宗师维持心灵遥控")
            if concentration.get("started_serial") == room["combat"]["serial"]:
                raise ValueError("持续操纵须在施法之后的回合使用；施法回合已有一次操纵")
            ex.cast_id = concentration["cast_id"]
        # Switching targets ends only this caster's previous telekinetic restraint.
        selected = (q.get("recipient") or [None])[0]
        release_hold(room, c, except_target=selected)
        if q.get("mode", "creature") == "object":
            result = move_object(ex, large_only=False)
        else:
            if not selected:
                raise ValueError("请选择心灵遥控的生物目标")
            target = dnd.actor(room, selected)
            near(ex, target, 60)
            if target["dnd"].get("size", 2) > 4:
                raise ValueError("心灵遥控只能影响巨型及以下生物")
            preview_point, preview_z = destination(ex)
            relocate(
                ex, target, preview_point, preview_z, 30, caster_range=60, dry_run=True
            )
            save = dnd.d20(
                target,
                "str",
                "save",
                dc=8 + intellect(c) + c["dnd"]["proficiency"],
                spell=True,
            )
            if save["success"]:
                release_hold(room, c)
                result = dict(save=save)
            else:
                p, z = destination(ex)
                result = dict(
                    save=save, move=relocate(ex, target, p, z, 30, caster_range=60)
                )
                from .rule_contract import Duration

                held_program = program.model_copy(
                    update=dict(duration=Duration(kind="permanent"))
                )
                condition(ex, target, "restrained", held_program)
                for e in target["dnd"]["effects"]:
                    if (
                        e.get("type") == "rule_condition"
                        and e.get("condition") == "restrained"
                        and e.get("definition_id") == ex.definition.id
                        and e.get("source") == c["id"]
                    ):
                        e["concentration_source"] = c["id"]
                        e["cast_id"] = ex.cast_id
                held = next(
                    (
                        e
                        for e in target["dnd"]["effects"]
                        if e.get("type") == "psi_held" and e.get("source") == c["id"]
                    ),
                    None,
                )
                if held:
                    target["dnd"]["effects"].remove(held)
                mark(ex, target, "psi_held", cast_id=ex.cast_id, expires_at_end=c["id"])
        (
            dispatch_event(
                room,
                c,
                "spell_cast",
                dict(
                    actor_id=c["id"],
                    target_id=c["id"],
                    slot_level=5,
                    source_kind="feature",
                    school="transmutation",
                    wizard_spell=False,
                    healed_others=False,
                ),
            )
            if operation == "telekinetic_master"
            else None
        )
        return dict(
            operation=operation,
            result=result,
            concentration=copy.deepcopy(c["dnd"]["concentration"]),
        )
    if operation == "telekinetic_attack":
        concentration = c["dnd"].get("concentration") or {}
        if concentration.get("spell") != "telekinesis" or not concentration.get(
            "psionic"
        ):
            raise ValueError("必须正在以念力宗师维持专注")
        ids = q.get("recipient", [])
        if len(ids) != 1:
            raise ValueError("请选择武器攻击目标")
        target = dnd.actor(room, ids[0])
        w = tactical.weapon(room, c, q["weapon"])
        if w["id"] == "unarmed":
            raise ValueError("念力宗师的附赠攻击须使用武器")
        context = tactical.attack_context(room, c, target["id"], w["id"])
        return dict(
            operation=operation,
            attack=dnd.attack(
                room,
                c,
                target,
                w["id"],
                context["distance"],
                context["advantage"],
                context["disadvantage"],
                context["cover"],
                separate_attack=True,
            ),
        )
    raise ValueError("未注册的灵能操作")


def event_eligible(ex, programs):
    from . import dnd2024 as dnd, tactical

    operations = [
        ex.lib.mechanics[step.spec_id].operation
        for p in programs
        for step in p.steps
        if step.type == "psionic_power"
    ]
    if not operations:
        return True
    op = operations[0]
    if op == "guarded_mind":
        return bool(set(ex.actor["conditions"]) & {"charmed", "frightened"})
    if op in {"protective_field", "psionic_strike", "telekinetic_thrust"}:
        if not tactical.enabled(ex.room):
            return False
        try:
            target = dnd.actor(ex.room, ex.event["target_id"])
            near(ex, target, 30, see=op == "protective_field")
            if op == "protective_field":
                return ex.event.get("damage", {}).get("amount", 0) > 0
            if op == "psionic_strike":
                return (
                    tactical.current(ex.room) == ex.actor["id"]
                    and ex.event.get("result", {}).get("applied", 0) > 0
                )
            return True
        except (ValueError, KeyError):
            return False
    return True


def fly_move(ex, p, z):
    from . import dnd2024 as dnd, tactical, battlefield as grid
    from .rule_decisions import offer
    from .rule_world import moved

    c = ex.actor
    room = ex.room
    b = require_map(room)
    if type(z) not in (int, float) or not math.isfinite(z) or not 0 <= z <= 10000:
        raise ValueError("飞行高度必须为0至10000尺的有限数值")
    if (
        not flight_speed(room, c)
        or not tactical.mobile(c)
    ):
        raise ValueError("当前没有可用飞行速度")
    old = copy.deepcopy(b["positions"][c["id"]])
    oldz = elevation(room, c)
    a = grid.center(old)
    v = grid.center(p)
    # Hex travel counts adjacent horizontal steps; rising/descending also spends movement.
    length = max(5 * grid.hex_steps(old, p), abs(z - oldz))
    budget = b["budgets"][c["id"]]
    if length > budget["movement"]:
        raise ValueError("飞行移动力不足")
    if p == old and z == oldz:
        raise ValueError("没有发生移动")
    if z < grid.elevation(b["map"], p):
        raise ValueError("飞行落点低于地面")
    if any(
        point == p
        and key != c["id"]
        and abs(elevation(room, dnd.actor(room, key)) - z) < 5
        for key, point in b["positions"].items()
    ):
        raise ValueError("飞行落点被占据")
    if not line(room, old, p, oldz, z, "movement"):
        raise ValueError("飞行路线被墙壁或天花板阻挡")
    count = max(1, int(math.ceil(length / 5)))
    aq, ar = grid.axial(old)
    bq, br = grid.axial(p)
    route = []
    for i in range(1, count + 1):
        t = i / count
        point = grid.rounded_cell(aq + (bq - aq) * t, ar + (br - ar) * t)
        alt = oldz + (z - oldz) * t
        grid.point(point, b["map"])
        if alt < grid.elevation(b["map"], point):
            raise ValueError("飞行路线穿过高地，需要先上升")
        if any(
            point == otherp
            and key != c["id"]
            and abs(elevation(room, dnd.actor(room, key)) - alt) < 5
            for key, otherp in b["positions"].items()
        ):
            raise ValueError("飞行路线经过被占据的空间")
        route.append((point, alt))
    offered = set()
    previous = old
    previous_z = oldz
    path = []
    for point, alt in route:
        pc = grid.center(point)
        for enemy in dnd.actors(room):
            if (
                enemy["id"] in offered
                or tactical.team(room, enemy["id"]) == tactical.team(room, c["id"])
                or not tactical.mobile(enemy)
            ):
                continue
            from .rule_constraints import blocked
            if blocked(enemy, "no_reactions"):
                continue
            if not b["budgets"][enemy["id"]]["reaction"] or not tactical.can_see(
                room, enemy["id"], c["id"]
            ):
                continue
            w = tactical.melee_weapon(room, enemy)
            if not w:
                continue
            reach = 10 if "reach" in w["properties"] else 5
            if (
                distance(room, c, enemy) <= reach
                and math.dist(actor_xyz(room, enemy), [pc["x"], pc["y"], alt]) > reach
            ):
                if any(e.get("type") == "disengage" for e in c["dnd"]["effects"]):
                    continue
                offered.add(enemy["id"])
                response = offer(
                    room,
                    enemy,
                    ex.definition,
                    key="psi_flight_oa:" + enemy["id"],
                    title=enemy["name"] + "：是否进行借机攻击？",
                )
                if response["accepted"]:
                    dnd.attack(
                        room, enemy, c, w["id"], distance(room, enemy, c), reaction=True
                    )
                    if not tactical.mobile(c):
                        return dict(
                            interrupted=True,
                            position=b["positions"][c["id"]],
                            path=path,
                        )
        budget["movement"] -= length / count
        b["positions"][c["id"]] = point
        if alt > grid.elevation(b["map"], point):
            c["dnd"]["psi_air"] = dict(
                source=c["id"], elevation_ft=alt, cast_id=ex.cast_id
            )
        else:
            c["dnd"].pop("psi_air", None)
        moved(room, c["id"], previous, point, from_elevation_ft=previous_z, to_elevation_ft=alt)
        previous = point
        previous_z = alt
        path.append(dict(position=point, elevation_ft=alt))
        if not tactical.mobile(c):
            return dict(interrupted=True, position=point, path=path)
    budget["movement"] = int(round(budget["movement"]))
    return dict(
        operation="fly_move",
        origin=old,
        position=p,
        elevation_ft=z,
        path=path,
        spent_ft=length,
        movement_remaining=budget["movement"],
    )


def objects(room):
    # These are DM/template-registered world objects, not arbitrary client-created objects.
    return [
        o
        for o in room.get("rule_runtime", {}).get("psi_objects", [])
        + room.get("rule_runtime", {}).get("objects", [])
        if (o.get("position") or o.get("origin"))
        and o.get("encounter_id", (room.get("combat") or {}).get("encounter_id"))
        == (room.get("combat") or {}).get("encounter_id")
    ]


def move_object(ex, large_only):
    from . import dnd2024 as dnd, battlefield as grid, inventory

    q = ex.choices
    room = ex.room
    b = require_map(room)
    key = q.get("object_id")
    obj = next((o for o in objects(room) if o["id"] == key), None)
    if obj is None:
        raise ValueError("请先由DM登记可操纵物件及其体型、固定状态和位置")
    interaction = q.get("object_interaction", "move")
    fine = not large_only and interaction in {"open", "close", "pour"}
    if (
        (obj.get("fixed", True) and not fine)
        or type(obj.get("size")) is not int
        or obj["size"] > (3 if large_only else 4)
    ):
        raise ValueError("目标物件被固定、体型未核验或超过能力体型上限")
    carrier = dnd.actor(room, obj["carried_by"]) if obj.get("carried_by") else None
    old = b["positions"][carrier["id"]] if carrier else obj.get("position")
    if old is None:
        raise ValueError("物件缺少已登记格坐标")
    oldz = (
        elevation(room, carrier)
        if carrier
        else obj.get("elevation_ft", grid.elevation(b["map"], old))
    )
    center = grid.center(old)
    limit = 30 if large_only else 60
    if math.dist(
        actor_xyz(room, ex.actor), [center["x"], center["y"], oldz]
    ) > limit or not line(
        room, b["positions"][ex.actor["id"]], old, elevation(room, ex.actor), oldz
    ):
        raise ValueError("物件超过范围或不可见")
    if fine:
        if interaction in {"open", "close"}:
            if obj.get("locked"):
                raise ValueError("心灵遥控不能自动解开锁具")
            obstacle_id = obj.get("obstacle_id")
            obstacle = next(
                (o for o in b["map"].get("obstacles", []) if o["id"] == obstacle_id),
                None,
            )
            if obstacle:
                if obstacle["kind"] != "door" or obstacle.get("locked"):
                    raise ValueError("该障碍不是可开关的未锁门")
                obstacle["is_open"] = interaction == "open"
            elif not obj.get("container"):
                raise ValueError("物件未登记为可开关容器或门")
            obj["is_open"] = interaction == "open"
        else:
            if not obj.get("container") or not obj.get("is_open"):
                raise ValueError("只能倾倒已登记的打开容器")
            obj["contents"] = []
            obj["poured"] = True
        return dict(object_id=obj["id"], interaction=interaction)
    if carrier:
        if large_only and not (
            q.get("object_interaction") == "give" and carrier["id"] == ex.actor["id"]
        ):
            raise ValueError("念力控物不能取走别人持有或穿戴的物件")
        if not large_only:
            from .eldritch_knight import disarmable

            if not disarmable(room, carrier, obj.get("item_id")):
                raise ValueError("战争联结阻止被缴械")
            save = dnd.d20(
                carrier,
                "str",
                "save",
                dc=8 + intellect(ex.actor) + ex.actor["dnd"]["proficiency"],
                spell=True,
            )
            if save["success"]:
                return dict(save=save, moved=False)
    interaction = q.get("object_interaction", "move")
    if interaction in {"take", "give"}:
        if obj["size"] != 0 or not large_only:
            raise ValueError("此入口仅供念力控物取回或送出微型物件")
        if interaction == "give" and obj.get("carried_by") != ex.actor["id"]:
            raise ValueError("只能送出自己手中的已登记微型物件")
    p, z = destination(ex)
    center2 = grid.center(p)
    if (
        math.dist([center["x"], center["y"], oldz], [center2["x"], center2["y"], z])
        > 30
    ):
        raise ValueError("物件单次移动超过30尺")
    if not line(room, old, p, oldz, z, "movement") or not line(
        room, b["positions"][ex.actor["id"]], p, elevation(room, ex.actor), z
    ):
        raise ValueError("物件移动被障碍或视线阻挡")
    if (
        not large_only
        and math.dist(actor_xyz(room, ex.actor), [center2["x"], center2["y"], z]) > 60
    ):
        raise ValueError("物件落点超出心灵遥控范围")
    if interaction == "take":
        p = copy.deepcopy(b["positions"][ex.actor["id"]])
        z = elevation(room, ex.actor)
    if carrier and obj.get("item_id"):
        item = inventory.find(carrier, obj["item_id"])
        for slot, item_id in list(carrier["dnd"]["equipment_slots"].items()):
            if item_id == item["id"]:
                carrier["dnd"]["equipment_slots"].pop(slot)
        carrier["dnd"]["inventory"].remove(item)
        obj["inventory_item"] = copy.deepcopy(item)
        inventory.sync(room, carrier)
    obj.pop("carried_by", None)
    if interaction == "take":
        if obj.get("inventory_item"):
            ex.actor["dnd"]["inventory"].append(obj.pop("inventory_item"))
            inventory.sync(room, ex.actor)
        obj["carried_by"] = ex.actor["id"]
    obj.update(position=p, elevation_ft=z)
    return dict(
        object_id=obj["id"], position=p, elevation_ft=z, interaction=interaction
    )


def fall(room, c):
    from . import dnd2024 as dnd, battlefield as grid, rules

    air = c["dnd"].pop("psi_air", None)
    if not air or c["id"] not in (room.get("combat") or {}).get("positions", {}):
        return
    ground = grid.elevation(room["combat"]["map"], room["combat"]["positions"][c["id"]])
    height = max(0, air["elevation_ft"] - ground)
    if height >= 10:
        from .rule_runtime import dispatch_event

        event = dispatch_event(room, c, "falling", dict(target_id=c["id"], height_ft=height))
        prevented = any(
            effect.get("type") == "fall_prevented"
            or any(nested.get("type") == "fall_prevented" for nested in effect.get("effects", []))
            for effect in event.get("effects", [])
        )
        if prevented:
            return
        damage = dnd.damage(
            room, c, rules.roll(f"{min(20,int(height//10))}d6")["total"], "bludgeoning"
        )
        dnd.add_condition(room, c, "prone")
        emit(
            room,
            "rules",
            f"{c['name']} 坠落 {height:g} 尺。",
            character_id=c["id"],
            operation="fall",
            result=damage,
        )


def release_hold(room, c, except_target=None):
    from . import dnd2024 as dnd
    from .rule_effects import end

    for target in dnd.actors(room):
        if target["id"] == except_target:
            continue
        held = [
            e
            for e in target["dnd"]["effects"]
            if e.get("type") == "psi_held" and e.get("source") == c["id"]
        ]
        for row in held:
            for e in list(target["dnd"]["effects"]):
                if (
                    e.get("source") == c["id"]
                    and e.get("cast_id") == row["cast_id"]
                    and e.get("type") in {"psi_held", "rule_condition"}
                ):
                    end(room, e["id"])
            if held and target["dnd"].get("psi_air", {}).get("source") == c["id"] and not hovering(room, target):
                fall(room, target)


def release(room, c, cast_id):
    release_hold(room, c)


def tick(room, event_name=None, actor_id=None):
    from . import dnd2024 as dnd

    b = room.get("combat") or {}
    serial = b.get("serial", 0)
    for c in list(dnd.actors(room)):
        concentration = c.get("dnd", {}).get("concentration") or {}
        if concentration.get("psionic") and (
            concentration.get("expires_hours", 0) <= room.get("elapsed_hours", 0)
            or serial >= concentration.get("end_serial", float("inf"))
        ):
            dnd.drop_concentration(room, c)
        for e in list(c.get("dnd", {}).get("effects", [])):
            kind = e.get("type")
            if kind == "psi_flight" and (
                not dnd.active(room) or event_name == "turn_end" and actor_id == c["id"]
            ):
                c["dnd"]["effects"].remove(e)
                if not any(
                    row.get("type") == "psi_held" for row in c["dnd"]["effects"]
                ):
                    if not hovering(room, c):
                        fall(room, c)
            elif kind == "psi_bulwark":
                source = dnd.actor(room, e["source"])
                if (
                    source["hp"] <= 0
                    or set(source["conditions"]) & dnd.INCAP
                    or serial >= e["end_serial"]
                    or room.get("elapsed_hours", 0) >= e["expires_hours"]
                ):
                    c["dnd"]["effects"].remove(e)
            elif (
                kind == "psi_held"
                and event_name == "turn_end"
                and actor_id == e["source"]
                and e["created_serial"] < serial
            ):
                release_hold(room, dnd.actor(room, e["source"]))
        if (
            c.get("dnd", {}).get("psi_air")
            and not any(e.get("type") == "psi_held" for e in c["dnd"]["effects"])
            and not hovering(room, c)
            and c["dnd"].get("psi_air", {}).get("source")
            and (not flight_speed(room, c) or c["hp"] <= 0
                 or set(c["conditions"]) & (dnd.INCAP | {"prone"}))
        ):
            fall(room, c)


def decorate_option(room, c, definition, lib, row):
    from . import dnd2024 as dnd, tactical

    operations = [
        lib.mechanics[key]
        for key in definition.mechanic_ids
        if lib.mechanics[key].kind == "psionic_power"
    ]
    if not operations:
        return row
    spec = operations[0]
    from .rule_runtime import Execution

    ex = Execution(room, c, definition, {}, lib)
    for parameter in row["parameters"]:
        if parameter["id"] == "weapon":
            from . import dnd_catalog as cat

            keys = tactical.held_weapons(room, c)
            parameter.update(
                options=[k for k in keys if k != "unarmed"],
                option_labels={k: cat.WEAPONS.get(k, {}).get("name", k) for k in keys},
            )
        elif parameter["id"] == "object_id":
            registered = objects(room)
            parameter.update(
                options=[o["id"] for o in registered],
                option_labels={o["id"]: o.get("name", "场景物件") for o in registered},
            )
    if spec.recharge_id:
        _, left, top = counter(ex, spec.recharge_id)
        _, psi, _ = counter(ex, spec.pool)
        row.update(
            remaining=left,
            maximum=top,
            description=row["description"]
            + f"；灵能骰剩余 {psi}，使用权耗尽可耗一骰重置（原动作成本仍需支付）。",
        )
        if not left and not psi:
            row.update(available=False, unavailable_reason="使用权与灵能骰均已耗尽")
    if spec.operation == "reset":
        _, left, top = counter(ex, spec.recharge_id)
        if left == top:
            row.update(available=False, unavailable_reason="使用权未消耗，无需重置")
    if spec.operation in {"telekinetic_control", "telekinetic_attack"} and not (
        (c["dnd"].get("concentration") or {}).get("psionic")
    ):
        row.update(available=False, unavailable_reason="未维持念力宗师的心灵遥控")
    if spec.operation == "fly_move" and not any(
        e.get("type") == "psi_flight" for e in c["dnd"]["effects"]
    ):
        row.update(available=False, unavailable_reason="本回合尚未获得灵力跃动飞行速度")
    if row.get("target") == "optional" and tactical.enabled(room):
        row["targets"] = [
            dict(id=t["id"], name=t["name"], hp=t["hp"], max_hp=t["max_hp"])
            for t in dnd.actors(room)
            if distance(room, c, t) <= spec.range_ft
            and tactical.can_see(room, c["id"], t["id"])
        ]
    return row


def validate_state(room, c):
    from .rule_state_validation import trusted
    from .rule_mechanics import PsionicPower
    from . import dnd2024 as dnd

    ids = {a["id"] for a in dnd.actors(room)}
    for e in c.get("dnd", {}).get("effects", []):
        if e.get("type") not in {
            "psionic_training",
            "psi_flight",
            "psi_held",
            "psi_bulwark",
        }:
            continue
        lib = trusted(e["library_digest"])
        if (
            e.get("source") not in ids
            or e.get("target") != c["id"]
            or e.get("definition_id") not in lib.definitions
        ):
            raise ValueError("灵能效果来源无效")
        expected = {
            "psi_flight": "psi_powered_leap",
            "psi_bulwark": "bulwark_of_force",
            "psi_held": "telekinetic_master",
        }
        if e["type"] in expected:
            allowed = {expected[e["type"]]}
            if e["type"] == "psi_held":
                allowed.add("telekinetic_control")
            definition = lib.definitions[e["definition_id"]]
            if not any(
                lib.mechanics[key].kind == "psionic_power"
                and lib.mechanics[key].operation in allowed
                for key in definition.mechanic_ids
            ):
                raise ValueError("灵能效果与注册能力不符")
        if e["type"] == "psionic_training":
            if e["source"] != c["id"] or e.get("duration") != {"kind": "permanent"}:
                raise ValueError("灵能训练来源或期限无效")
            spec = PsionicPower.model_validate(e["spec"])
            if (
                spec != lib.mechanics.get(spec.id)
                or e["definition_id"] not in spec.applies_to
                or spec.operation != "training"
            ):
                raise ValueError("灵能规格与受信规则不符")
        elif e["type"] == "psi_flight" and (
            type(e.get("speed_ft")) is not int or not 0 <= e["speed_ft"] <= 1000
        ):
            raise ValueError("飞行速度记录无效")
        elif e["type"] == "psi_bulwark" and (
            type(e.get("end_serial")) is not int
            or type(e.get("expires_hours")) not in (int, float)
        ):
            raise ValueError("壁垒期限无效")
    air = c.get("dnd", {}).get("psi_air")
    if air and (
        air.get("source") not in ids
        or type(air.get("elevation_ft")) not in (int, float)
        or not math.isfinite(air["elevation_ft"])
        or not 0 <= air["elevation_ft"] <= 10000
    ):
        raise ValueError("灵能高度记录无效")


def normal_fly_move(room, c, to, height=None):
    from .rule_runtime import library, Execution
    from . import battlefield as grid

    lib = library()
    definition = lib.definitions["feature.psi_fly_move"]
    ex = Execution(room, c, definition, {}, lib)
    point = grid.point(to, room["combat"]["map"])
    return fly_move(ex, point, elevation(room, c) if height is None else height)


def end_bulwarks(room, source):
    from . import dnd2024 as dnd

    for c in dnd.actors(room):
        c["dnd"]["effects"][:] = [
            e
            for e in c["dnd"]["effects"]
            if not (e.get("type") == "psi_bulwark" and e.get("source") == source["id"])
        ]


def register_object(room, cmd):
    """Host-authorized scene registration, separate from typed spell-object ledgers."""
    from . import battlefield as grid, dnd2024 as dnd, inventory

    b = require_map(room)
    name = cmd.get("name")
    size = cmd.get("size")
    fixed = cmd.get("fixed")
    if (
        not isinstance(name, str)
        or not 1 <= len(name.strip()) <= 80
        or type(size) is not int
        or not 0 <= size <= 4
        or type(fixed) is not bool
    ):
        raise ValueError("请提供物件名称、微型至巨型的体型和固定状态")
    rows = room.setdefault("rule_runtime", {}).setdefault("psi_objects", [])
    if len(rows) >= 64:
        raise ValueError("场景物件最多64个")
    point = grid.point(dict(x=cmd.get("x"), y=cmd.get("y")), b["map"])
    row = dict(
        id=uid(),
        name=name.strip(),
        size=size,
        fixed=fixed,
        position=point,
        elevation_ft=grid.elevation(b["map"], point),
        encounter_id=b["encounter_id"],
    )
    if cmd.get("dimensions_ft") is not None:
        from .scene_objects import Dimensions

        row["dimensions_ft"] = Dimensions.model_validate(cmd["dimensions_ft"]).model_dump()
    if cmd.get("carried_by"):
        carrier = dnd.actor(room, cmd["carried_by"])
        item = inventory.find(carrier, cmd.get("item_id"))
        row.update(
            carried_by=carrier["id"],
            item_id=item["id"],
            position=copy.deepcopy(b["positions"][carrier["id"]]),
        )
    rows.append(row)
    emit(
        room,
        "rules",
        "主持者登记可操纵物件：" + row["name"],
        operation="register_psionic_object",
        object_id=row["id"],
    )
    return dict(object_id=row["id"], name=row["name"])


def restore_objects(fresh, original):
    """Preserve registered scene objects, never executable commands from an export."""
    from . import dnd2024 as dnd, battlefield as grid, inventory

    rows = original.get("rule_runtime", {}).get("psi_objects", [])
    if not isinstance(rows, list) or len(rows) > 64:
        raise ValueError("登记物件记录无效")
    b = fresh.get("combat") or {}
    actors = {a["id"]: a for a in dnd.actors(fresh)}
    checked = []
    seen = set()
    for obj in rows:
        if (
            not isinstance(obj, dict)
            or not isinstance(obj.get("id"), str)
            or not 1 <= len(obj["id"]) <= 100
            or obj["id"] in seen
        ):
            raise ValueError("登记物件ID无效")
        seen.add(obj["id"])
        if (
            not isinstance(obj.get("name"), str)
            or not 1 <= len(obj["name"]) <= 80
            or type(obj.get("size")) is not int
            or not 0 <= obj["size"] <= 4
            or type(obj.get("fixed")) is not bool
        ):
            raise ValueError("登记物件属性无效")
        if obj.get("encounter_id") != b.get("encounter_id"):
            continue
        if obj.get("dimensions_ft") is not None:
            from .scene_objects import Dimensions

            Dimensions.model_validate(obj["dimensions_ft"])
        grid.point(obj.get("position"), b["map"])
        z = obj.get("elevation_ft")
        if (
            type(z) not in (int, float)
            or not math.isfinite(z)
            or not -10000 <= z <= 10000
        ):
            raise ValueError("登记物件高度无效")
        if obj.get("carried_by"):
            holder = actors.get(obj["carried_by"])
            if not holder:
                raise ValueError("物件持有者无效")
            if obj.get("item_id"):
                inventory.find(holder, obj["item_id"])
        if obj.get("inventory_item"):
            item = obj["inventory_item"]
            definition = inventory.definition(fresh, item.get("definition_id"))
            inventory.integer(item.get("quantity"), 1, definition["stack_max"])
            if not isinstance(item.get("id"), str):
                raise ValueError("物件实例无效")
        checked.append(copy.deepcopy(obj))
    if checked:
        fresh.setdefault("rule_runtime", {})["psi_objects"] = checked
