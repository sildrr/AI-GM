"""Experimental map combat. All intents use authoritative positions and budgets."""

import copy
import math
import re
from . import battlefield as grid, rules, battle_objectives
from .store import emit, uid
from .battle_text import localize_events
from .creature_types import category

SUPPORTED_SPELLS = {
    "cure-wounds",
    "healing-word",
    "magic-missile",
    "fire-bolt",
    "ray-of-frost",
    "eldritch-blast",
    "guiding-bolt",
    "fireball",
    "burning-hands",
    "sacred-flame",
    "bless",
    "poison-spray",
    "inflict-wounds",
    "vicious-mockery",
    "heal",
    "mage-armor",
}


def enabled(room):
    battle = room.get("combat") or {}
    return bool(battle.get("map") and not battle.get("kernel"))


def turn_id(room):
    b = room["combat"]
    return f"{b['encounter_id']}:{b['serial']}"


def current(room):
    return room["combat"]["order"][room["combat"]["index"]]


def team(room, key):
    summon = next(
        (c for c in room.get("rule_runtime", {}).get("entities", []) if c["id"] == key),
        None,
    )
    if summon:
        return summon["summon"]["team"]
    return "party" if any(c["id"] == key for c in room["characters"]) else "enemy"


def alive(c):
    return c["hp"] > 0 and not c["dnd"]["death"]["dead"]


def mobile(c):
    from . import dnd2024 as dnd

    return alive(c) and not set(c["conditions"]) & dnd.INCAP


def held_weapons(room, c):
    from .rule_entities import natural_weapons

    natural = natural_weapons(c)
    if natural is not None:
        return [a["id"] for a in natural]
    if c["dnd"].get("npc"):
        return ["npc"]
    if c["dnd"].get("inventory_version") != 1:
        return c["dnd"]["weapons"]
    from . import inventory

    return list(
        dict.fromkeys(
            inventory.find(c, key)["definition_id"]
            for slot, key in c["dnd"]["equipment_slots"].items()
            if slot in ("main_hand", "off_hand")
            and inventory.definition(room, inventory.find(c, key)["definition_id"])[
                "kind"
            ]
            == "weapon"
        )
    ) + ["unarmed"]


def weapon(room, c, identifier=None):
    from . import dnd_catalog as cat
    from .rule_entities import natural_weapons, natural_weapon

    if natural_weapons(c) is not None:
        w = natural_weapon(c, identifier or (held_weapons(room, c) or [""])[0])
        return dict(w, properties=["ranged"] if w["range"][1] > 5 else [])

    if c["dnd"].get("npc"):
        reach = c["dnd"].get("enemy_range", [5, 5])
        return dict(
            id="npc",
            range=reach,
            properties=["ranged"] if reach[1] > 5 else [],
            name="敌人攻击",
        )
    choices = held_weapons(room, c)
    key = identifier or (choices[0] if choices else "unarmed")
    if key == "unarmed":
        return dict(id="unarmed", range=[5, 5], properties=[], name="徒手攻击")
    if key not in choices or key not in cat.WEAPONS:
        raise ValueError("未装备此武器，请先从背包放入手持槽")
    return cat.WEAPONS[key] | dict(id=key)


def melee_weapon(room, c, identifier=None):
    choices = [identifier] if identifier else held_weapons(room, c)
    for key in choices:
        w = weapon(room, c, key)
        if "ranged" not in w["properties"]:
            return w
    return None


def distance(room, a, b):
    battle = room["combat"]
    from . import dnd2024 as dnd
    from .psionic_powers import distance as spatial_distance

    if dnd.actor(room, a)["dnd"].get("psi_air") or dnd.actor(room, b)["dnd"].get(
        "psi_air"
    ):
        return round(spatial_distance(room, dnd.actor(room, a), dnd.actor(room, b)), 6)
    return grid.distance(battle["map"], battle["positions"][a], battle["positions"][b])


def can_see(room, a, b):
    from .rule_world import visible

    return visible(room, a, b)


def target_distance(room, c, target_id, allow_down=False):
    from . import dnd2024 as dnd

    target = dnd.actor(room, target_id)
    if c["id"] == target_id and not allow_down:
        raise ValueError("不能把自己作为武器攻击目标")
    if target["dnd"]["death"]["dead"] or (not allow_down and target["hp"] <= 0):
        raise ValueError("目标已经失去战斗能力")
    b = room["combat"]
    from .rule_world import line_of_effect

    airborne = c["dnd"].get("psi_air") or target["dnd"].get("psi_air")
    from .psionic_powers import line as air_line, elevation

    blocked = (
        not air_line(
            room,
            b["positions"][c["id"]],
            b["positions"][target_id],
            elevation(room, c),
            elevation(room, target),
        )
        if airborne
        else not line_of_effect(
            room, b["positions"][c["id"]], b["positions"][target_id]
        )
    )
    if blocked:
        raise ValueError("目标被地形边界或高地遮挡")
    return distance(room, c["id"], target_id)


def validate_start(room, command):
    from . import dnd2024 as dnd

    if room.get("ruleset") != dnd.RULESET:
        raise ValueError("地图战斗需要D&D 2024角色卡")
    if room.get("pending_trade", {}).get("status") == "open":
        raise ValueError("请先成交或关闭交易，再进入战斗")
    if room.get("pending_checks"):
        raise ValueError("请先完成待处理检定，再进入战斗")
    if dnd.active(room):
        raise ValueError("战斗已经开始")
    from .scene_illusions import battle_map

    terrain = battle_map(room, command.get("map"), command.get("scene_placements", []))
    enemies = command.get("enemies", [])
    if not isinstance(enemies, list) or not 1 <= len(enemies) <= 12:
        raise ValueError("需要1—12名敌人")
    if any(not isinstance(enemy, dict) for enemy in enemies):
        raise ValueError("敌人配置必须是对象")
    refs = [e.get("ref") for e in enemies]
    party_ids = {c["id"] for c in room["characters"]}
    if any(not isinstance(k, str) or not k or k in party_ids for k in refs) or len(
        set(refs)
    ) != len(refs):
        raise ValueError("敌人需要唯一ref，且不能与角色ID重复")
    placements = command.get("placements")
    if not isinstance(placements, list) or len(placements) != len(enemies) + len(
        party_ids
    ):
        raise ValueError("必须为每个队员和敌人配置唯一站位")
    parsed = {}
    occupied = set()
    for entry in placements:
        if not isinstance(entry, dict):
            raise ValueError("站位必须是对象")
        key = entry.get("actor")
        p = grid.point(entry, terrain)
        if not grid.standable(terrain, p):
            raise ValueError("站位在障碍物上")
        if (
            key not in party_ids | set(refs)
            or key in parsed
            or (p["x"], p["y"]) in occupied
        ):
            raise ValueError("站位引用无效、重复或重叠")
        parsed[key] = p
        occupied.add((p["x"], p["y"]))
    for e in enemies:
        reach = e.get("range", [5, 5])
        speed = e.get("speed", 30)
        if (
            not isinstance(reach, list)
            or len(reach) != 2
            or any(type(n) is not int for n in reach)
            or not 5 <= reach[0] <= reach[1] <= 600
        ):
            raise ValueError("敌人range须为[正常射程,最远射程]，单位英尺")
        grid.integer(speed, 0, 120, "敌人速度")
    end_conditions = battle_objectives.validate(
        command.get("end_conditions", []), party_ids | set(refs)
    )
    return terrain, enemies, parsed, end_conditions


def start(room, command, base):
    from . import dnd2024 as dnd

    terrain, enemies, parsed, end_conditions = validate_start(room, command)
    party_ids = {c["id"] for c in room["characters"]}
    result = base(room, command)
    battle = room["combat"]
    positions = {k: v for k, v in parsed.items() if k in party_ids}
    for raw, c in zip(enemies, battle["enemies"]):
        positions[c["id"]] = parsed[raw["ref"]]
        c["dnd"]["enemy_range"] = raw.get("range", [5, 5])
        c["dnd"]["speed"] = raw.get("speed", 30)
        # The existing core initializes simplified NPCs as fighters. Avoid giving
        # them player background or weapon mastery features.
        c["dnd"]["background"] = "soldier"
        c["dnd"]["masteries"] = []
        dnd.refresh(c)
        battle["budgets"][c["id"]] = dnd.budget(c)
    battle.update(
        map=terrain,
        positions=positions,
        encounter_id=uid(),
        auto=True,
        end_conditions=battle_objectives.remap(
            end_conditions,
            {raw["ref"]: c["id"] for raw, c in zip(enemies, battle["enemies"])},
        ),
    )
    from .rule_entities import attach_to_battle

    attach_to_battle(room)
    result["end_conditions"] = copy.deepcopy(battle["end_conditions"])
    result["turn_id"] = turn_id(room)
    if command.get("opening"):
        emit(room, "narration", str(command["opening"])[:2000], "DM")
    return result


def feature_options(room, actor_id):
    from . import dnd2024 as dnd, class_abilities

    return class_abilities.options(room, dnd.actor(room, actor_id))


def dying(room):
    return [
        c
        for c in room["characters"]
        if c["hp"] == 0
        and not c["dnd"]["death"]["dead"]
        and not c["dnd"]["death"]["stable"]
    ]


def prepare_turn(room, base):
    from . import dnd2024 as dnd

    if finish_if_needed(room, base):
        return

    battle = room["combat"]
    if battle.get("prepared_serial") == battle["serial"]:
        return
    battle["prepared_serial"] = battle["serial"]
    from .scene_illusions import expire_map

    expire_map(room)
    c = dnd.actor(room, current(room))
    from . import class_abilities

    class_abilities.start_turn(room, c)
    if c in dying(room):
        with rules.capture_rolls() as rolls:
            result = base(room, dict(op="death_save", actor_id=c["id"]))
            result["rolls"] = rolls


def finish_if_needed(room, base):
    from . import dnd2024 as dnd

    if not dnd.active(room):
        return True
    battle = room["combat"]
    condition = battle_objectives.triggered(room)
    if condition:
        return battle_objectives.finish(room, base, condition)
    enemies_alive = any(alive(c) for c in battle["enemies"])
    party_alive = any(alive(c) for c in room["characters"])
    pending = dying(room)
    if (
        battle.get("care_mode")
        and party_alive
        and not enemies_alive
        and any(
            c["hp"] == 0 and not c["dnd"]["death"]["dead"] for c in room["characters"]
        )
    ):
        battle["phase"] = "rescue"
        return False
    phase = (
        "combat"
        if enemies_alive and party_alive
        else (
            "rescue"
            if not enemies_alive and pending
            else "dying" if not party_alive and pending else "combat"
        )
    )
    if phase != battle.get("phase", "combat"):
        battle["phase"] = phase
        emit(
            room,
            "narration",
            (
                "敌方已失去战斗能力，请救援倒地队友；濒死豁免仍按回合进行。"
                if phase == "rescue"
                else (
                    "队伍无人清醒，服务器继续处理濒死豁免；不会将倒地直接判为死亡。"
                    if phase == "dying"
                    else "已有队员恢复意识，继续行动。"
                )
            ),
            "服务器",
        )
    if pending and (not enemies_alive or not party_alive):
        return False
    outcome = (
        "victory"
        if not enemies_alive
        and not all(c["dnd"]["death"]["dead"] for c in room["characters"])
        else "defeat" if not party_alive else None
    )
    if outcome:
        battle.pop("reaction", None)
        base(room, dict(op="end_combat"))
        battle["outcome"] = outcome
        emit(
            room,
            "battle_end",
            (
                "战斗结束：队伍胜利，濒死队友已稳定或完成判定。"
                if outcome == "victory"
                else "队伍已无清醒成员，濒死判定已完成；稳定者仍可等待后续救援。"
            ),
            "服务器",
            outcome=outcome,
        )
        return True
    return False


def advance(room, base):
    from . import dnd2024 as dnd

    if finish_if_needed(room, base):
        return dict(ended=True)
    for _ in room["combat"]["order"]:
        result = base(room, dict(op="next_turn"))
        if finish_if_needed(room, base):
            return dict(ended=True)
        prepare_turn(room, base)
        if finish_if_needed(room, base):
            return dict(ended=True)
        c = dnd.actor(room, current(room))
        if not mobile(c):
            continue
        # Enemies have no meaningful target while everyone is unconscious.
        if c["dnd"].get("npc") and not any(alive(p) for p in room["characters"]):
            continue
        return result | dict(turn_id=turn_id(room), needs_death_save=False)
    if dying(room):
        return dict(waiting_for_death_saves=True, turn_id=turn_id(room))
    raise ValueError("本轮无可行动成员，请处理失能状态或结束战斗")


def stabilize(room, c, target_id):
    from . import dnd2024 as dnd

    target = dnd.actor(room, target_id)
    if (
        team(room, c["id"]) != "party"
        or team(room, target_id) != "party"
        or c["id"] == target_id
    ):
        raise ValueError("急救只能作用于其他我方队友")
    if (
        target["hp"] != 0
        or target["dnd"]["death"]["dead"]
        or target["dnd"]["death"]["stable"]
    ):
        raise ValueError("目标不需要稳定，或已经死亡")
    if target_distance(room, c, target_id, allow_down=True) > 5:
        raise ValueError("急救需要在5英尺内")
    dnd.turn_budget(room, c)
    check = dnd.d20(c, "wis", "check", skill="medicine", dc=10)
    if check["success"]:
        target["dnd"]["death"].update(successes=0, failures=0, stable=True)
    result = dict(
        check=check,
        target_id=target_id,
        stable=target["dnd"]["death"]["stable"],
        hp=target["hp"],
    )
    emit(
        room,
        "rules",
        f"{c['name']} 对 {target['name']} 急救（协助动作）：医药检定 {check['total']} / DC 10 → {'稳定，仍为0 HP' if check['success'] else '失败，仍需救援'}",
        c["name"],
        operation="stabilize",
        character_id=c["id"],
        result=result,
    )
    return result


def reaction_candidates(room, c, source, destination, offered):
    from . import dnd2024 as dnd

    if any(
        e.get("type") == "disengage" for e in c["dnd"]["effects"]
    ):
        return []
    terrain = room["combat"]["map"]
    out = []
    for other in dnd.actors(room):
        from .rule_constraints import blocked

        if (
            team(room, other["id"]) == team(room, c["id"])
            or blocked(other, "opportunity_attacks")
            or other["id"] in offered
            or not mobile(other)
            or not can_see(room, other["id"], c["id"])
        ):
            continue
        p = room["combat"]["positions"][other["id"]]
        if room["combat"]["budgets"][other["id"]]["reaction"] <= 0:
            continue
        from .rule_constraints import blocked
        if blocked(other, "no_reactions"):
            continue
        w = melee_weapon(room, other)
        if not w:
            continue
        reach = 10 if "reach" in w["properties"] else 5
        if (
            grid.distance(terrain, p, source) <= reach
            and grid.distance(terrain, p, destination) > reach
            and grid.visible(terrain, p, source)
        ):
            out.append(other["id"])
    return out


def move(room, c, to, offered=(), elevation_ft=None):
    battle = room["combat"]
    terrain = battle["map"]
    key = c["id"]
    budget = battle["budgets"][key]
    from .psionic_powers import flight_speed
    if flight_speed(room, c):
        from .psionic_powers import normal_fly_move

        return normal_fly_move(room, c, to, elevation_ft)
    if elevation_ft is not None:
        raise ValueError("当前没有可用飞行速度，不能指定高度")
    if not mobile(c) or c["dnd"]["effective_speed"] == 0:
        raise ValueError("角色当前无法移动")
    if any(p == to for other, p in battle["positions"].items() if other != key):
        raise ValueError("目标格已被单位占据：可以经过倒地单位，但不能停留在其格子")
    origin = copy.deepcopy(battle["positions"][key])
    cells, cost = grid.path(
        terrain, origin, to, grid.occupied(room, key), room=room, actor_id=key
    )
    if not cells:
        raise ValueError("角色已经在该坐标，无需移动")
    multiplier = 2 if "prone" in c["conditions"] else 1
    if cost * multiplier > budget["movement"]:
        raise ValueError("剩余移动距离不足")
    traversed = []
    spent = 0
    for p in cells:
        if not mobile(c):
            break
        source = battle["positions"][key]
        reactors = reaction_candidates(room, c, source, p, offered)
        if reactors:
            battle["reaction"] = dict(
                id=uid(),
                mover=key,
                reactor=reactors[0],
                destination=to,
                offered=list(offered),
                turn_id=turn_id(room),
            )
            emit(
                room,
                "reaction_request",
                f"{c['name']} 即将离开威胁范围，等待借机攻击决定。",
                "服务器",
                reaction_id=battle["reaction"]["id"],
            )
            break
        from .rule_world import movement_cost, moved

        n = (
            grid.step_cost(terrain, source, p)
            * multiplier
            * movement_cost(room, source, p, key)
        )
        if n > budget["movement"]:
            break
        budget["movement"] -= n
        spent += n
        battle["positions"][key] = p
        traversed.append(p)
        moved(room, key, source, p)
    result = dict(
        path=traversed,
        origin=origin,
        spent_ft=spent,
        movement_remaining=budget["movement"],
        position=battle["positions"][key],
        waiting_for_reaction=bool(battle.get("reaction")),
    )
    emit(
        room,
        "rules",
        f"{c['name']} 移动 {spent} 英尺，剩余 {budget['movement']} 英尺。",
        c["name"],
        operation="move",
        character_id=key,
        result=result,
    )
    return result


def react(room, command, base):
    from . import dnd2024 as dnd

    battle = room["combat"]
    pending = battle.get("reaction")
    if (
        not pending
        or command.get("reaction_id") != pending["id"]
        or command.get("actor_id") != pending["reactor"]
    ):
        raise ValueError("反应窗口已失效或不属于该角色")
    if type(command.get("accept")) is not bool:
        raise ValueError("反应必须明确accept:true/false")
    c = dnd.actor(room, pending["reactor"])
    mover = dnd.actor(room, pending["mover"])
    if command["accept"]:
        w = melee_weapon(room, c, command.get("weapon"))
        if not w:
            raise ValueError("借机攻击必须使用近战武器")
        result = dnd.attack(
            room,
            c,
            mover,
            w["id"],
            target_distance(room, c, mover["id"]),
            reaction=True,
        )
    else:
        result = dict(declined=True)
    emit(
        room,
        "rules",
        f"{c['name']} {'执行借机攻击' if command['accept'] else '放弃借机攻击'}。",
        c["name"],
        operation="reaction",
        character_id=c["id"],
        result=result,
    )
    battle.pop("reaction")
    if finish_if_needed(room, base) or not mobile(mover):
        return result
    move(room, mover, pending["destination"], pending["offered"] + [c["id"]])
    if "ready_movement_restore" in pending:
        if battle.get("reaction"):
            battle["reaction"]["ready_movement_restore"] = pending[
                "ready_movement_restore"
            ]
        else:
            battle["budgets"][mover["id"]]["movement"] = pending[
                "ready_movement_restore"
            ]
    return result


def cast_command(room, c, cmd):
    from . import dnd_catalog as cat, dnd2024 as dnd

    spell = next((s for s in cat.spells() if s["id"] == cmd.get("spell")), None)
    from .rule_spell_bridge import entry

    compiled = entry(room, c, cmd.get("spell")) if not cmd.get("item_id") else None
    if compiled:
        from .rule_runtime import Execution, legacy_intent, selection_values
        from .rule_protocol import RuleIntent

        lib, definition = compiled
        intent = RuleIntent.model_validate(
            legacy_intent(room, c, definition.id, cmd, lib)
        )
        execution = Execution(
            room, c, definition, selection_values(intent.selections), lib
        )
        programs = execution.entry_programs("use")
        targets = list(
            dict.fromkeys(
                key for program in programs for key in execution.target_ids(program)
            )
        )
        return cmd | dict(
            targets=targets,
            distance=0,
            slot_level=cmd.get("slot_level") or definition.level,
        )
    if not spell or spell["id"] not in SUPPORTED_SPELLS:
        raise ValueError("地图测试版暂只自动执行已实现的15个法术；其它法术需明确裁定")
    terrain = room["combat"]["map"]
    positions = room["combat"]["positions"]
    origin = positions[c["id"]]
    if spell["id"] in ("fireball", "burning-hands"):
        from .battle_preview import preview

        geometry = preview(
            room,
            c["id"],
            turn_id(room),
            "use_item" if cmd.get("item_id") else "cast",
            to=cmd.get("target_point"),
            spell=spell["id"],
            slot_level=cmd.get("slot_level", 0),
            item_id=cmd.get("item_id"),
        )
        if cmd.get("target_point") is None:
            raise ValueError("范围法术需要目标中心或方向坐标")
        targets = geometry["targets"]
        if not targets:
            raise ValueError("范围内没有可作用目标")
        cast_distance = (
            grid.distance(terrain, origin, grid.point(cmd["target_point"], terrain))
            if spell["id"] == "fireball"
            else 0
        )
    else:
        targets = cmd.get("targets") or (
            [cmd["target_id"]] if cmd.get("target_id") else []
        )
        if (
            not isinstance(targets, list)
            or not targets
            or len(set(targets)) != len(targets)
        ):
            raise ValueError("需要唯一的合法目标")
        if spell["id"] != "bless" and len(targets) != 1:
            raise ValueError("此测试版法术入口只接受一个单位目标")
        if spell["id"] == "bless" and len(targets) > 3 + max(
            0, int(cmd.get("slot_level", 1)) - 1
        ):
            raise ValueError("祝福术目标过多")
        cast_distance = max(
            target_distance(room, c, key, allow_down=True) for key in targets
        )
    return cmd | dict(targets=targets, distance=cast_distance)


def _dispatch(room, command, base):
    from . import dnd2024 as dnd

    if command.get("op") == "start_combat" and (
        "map" in command or room.get("battle_lab")
    ):
        with rules.capture_rolls() as rolls:
            result = start(room, command, base)
            result["rolls"] = rolls
        return result
    if not enabled(room):
        return base(room, command)
    cmd = copy.deepcopy(command)
    op = cmd.get("op")
    if op == "end_combat":
        result = base(room, cmd)
        room["combat"].setdefault("outcome", "aborted")
        return result
    if not dnd.active(room):
        if op in {
            "move",
            "end_turn",
            "reaction",
            "attack",
            "cast",
            "action",
            "death_save",
            "unarmed",
            "use_item",
        }:
            raise ValueError("战斗已经结束")
        return base(room, cmd)
    if op in {"next_turn", "start_combat"}:
        raise ValueError("地图战斗由结束回合指令自动推进")
    if op in {"command_entity", "dismiss_entity", "dismiss_form", "task_maintain"}:
        if cmd.get("turn_id") != turn_id(room) or current(room) != cmd.get("actor_id"):
            raise ValueError("回合已变化或未轮到该角色")
    from .rule_entities import validate_action

    if cmd.get("actor_id"):
        validate_action(room, dnd.actor(room, cmd["actor_id"]), cmd)
    if op not in {
        "move",
        "end_turn",
        "reaction",
        "attack",
        "cast",
        "action",
        "death_save",
        "unarmed",
        "feature",
        "rule",
        "inspiration_reroll",
        "stabilize",
        "door",
        "use_item",
        "equip_item",
        "unequip_item",
    }:
        result = base(room, cmd)
        finish_if_needed(room, base)
        return result
    if cmd.get("turn_id") != turn_id(room):
        raise ValueError("回合已变化，请刷新后操作")
    if room["combat"].get("reaction") and op != "reaction":
        raise ValueError("请先完成借机攻击反应窗口")
    c = dnd.actor(room, cmd.get("actor_id"))
    if op != "reaction" and current(room) != c["id"]:
        raise ValueError("尚未轮到该角色")
    if op == "death_save":
        raise ValueError("濒死豁免由服务器在我方单位回合开始时执行，不能重复手动掷骰")
    if (
        cmd.get("preview_revision") is not None
        and cmd["preview_revision"] != room["revision"]
    ):
        raise ValueError("战场已变化，请重新预览路线和目标")
    with rules.capture_rolls() as rolls:
        if op in {"use_item", "equip_item", "unequip_item"}:
            from . import inventory

            result = inventory.command(room, cmd)
        elif op == "door":
            terrain = room["combat"]["map"]
            wall = next(
                (
                    w
                    for w in terrain["obstacles"]
                    if w["id"] == cmd.get("obstacle_id") and w["kind"] == "door"
                ),
                None,
            )
            opened = cmd.get("open")
            scene = next(
                (obj for obj in terrain.get("scene_entities", [])
                 if obj["id"] == cmd.get("obstacle_id") and obj["kind"] == "passage"),
                None,
            )
            if (not wall and not scene) or type(opened) is not bool:
                raise ValueError("需要门或场景通道ID及open布尔值")
            passage = wall or scene
            position = room["combat"]["positions"][c["id"]]
            gap = (
                grid.interaction_distance(terrain, position, wall) if wall
                else min(grid.distance(terrain, position, p) for p in scene["cells"])
            )
            if not mobile(c) or gap > 5:
                raise ValueError("需要在门或通道旁5英尺内且能够行动")
            if passage["is_open"] == opened:
                raise ValueError("已经处于目标状态")
            if opened and passage.get("locked"):
                raise ValueError("门已锁定")
            proposed = copy.deepcopy(terrain)
            collection = "obstacles" if wall else "scene_entities"
            next(obj for obj in proposed[collection] if obj["id"] == passage["id"])["is_open"] = opened
            if any(
                grid.standable(terrain, p) and not grid.standable(proposed, p)
                for p in room["combat"]["positions"].values()
            ):
                raise ValueError("关闭会夹住单位")
            dnd.turn_budget(room, c)
            passage["is_open"] = opened
            result = dict(obstacle_id=passage["id"], open=opened)
            emit(
                room,
                "rules",
                operation="door",
                character_id=c["id"],
                text=c["name"] + ("打开" if opened else "关闭") + passage["name"],
                result=result,
            )
        elif op == "stabilize":
            result = stabilize(room, c, cmd.get("target_id"))
        elif op == "reaction":
            result = react(room, cmd, base)
        elif op == "move":
            result = move(room, c, grid.point(cmd.get("to"), room["combat"]["map"]),
                          elevation_ft=cmd.get("elevation_ft"))
        elif op == "end_turn":
            result = advance(room, base)
        else:
            if op in {"attack", "unarmed"}:
                cmd.update(
                    attack_context(
                        room,
                        c,
                        cmd.get("target_id"),
                        cmd.get("weapon"),
                        unarmed=op == "unarmed",
                        attack_mode=cmd.get("parameters", {}).get(
                            "attack_mode", cmd.get("attack_mode", "auto")
                        ),
                    )
                )
            if op == "cast":
                cmd = cast_command(room, c, cmd)
            if op == "action" and cmd.get("action") == "move":
                raise ValueError("地图移动必须提供to坐标")
            result = base(room, cmd)
        result["rolls"] = (
            result.get("rolls", [])
            if op in {"use_item", "equip_item", "unequip_item"}
            else list(rolls)
        )
        if op != "end_turn":
            finish_if_needed(room, base)
    return result


def example(room):
    terrain = dict(
        width=12,
        height=8,
        cell_size_ft=5,
        regions=[
            dict(
                id="yard",
                name="庭院",
                runs=[[y, 0, 6] for y in range(8)],
                elevation_ft=0,
            ),
            dict(
                id="balcony",
                name="射击高台",
                runs=[[y, 6, 6] for y in range(4)],
                elevation_ft=5,
            ),
            dict(
                id="stairs",
                name="楼梯入口",
                runs=[[y, 6, 2] for y in range(4, 8)],
                elevation_ft=0,
            ),
            dict(
                id="landing",
                name="高台通道",
                runs=[[y, 8, 4] for y in range(4, 8)],
                elevation_ft=5,
            ),
        ],
        transitions=[dict(regions=["stairs", "landing"], kind="stairs")],
        obstacles=[
            dict(
                id="railing",
                kind="window",
                name="高台直线护栏",
                **{"from": dict(x=31.25, y=0), "to": dict(x=31.25, y=18)},
            ),
            dict(
                id="wall-left",
                kind="wall",
                **{"from": dict(x=35, y=18.5), "to": dict(x=45, y=18.5)},
            ),
            dict(
                id="gate",
                kind="door",
                name="通道门",
                is_open=True,
                **{"from": dict(x=45, y=18.5), "to": dict(x=50, y=18.5)},
            ),
            dict(
                id="wall-right",
                kind="wall",
                **{"from": dict(x=50, y=18.5), "to": dict(x=62.5, y=18.5)},
            ),
        ],
    )
    enemies = [
        dict(
            ref="archer",
            creature_type="humanoid",
            name="高台弓手",
            hp=15,
            ac=12,
            dex=12,
            attack_bonus=3,
            damage="1d6+1",
            range=[80, 320],
            speed=30,
        ),
        dict(
            ref="guard",
            creature_type="humanoid",
            name="通道守卫",
            hp=18,
            ac=14,
            dex=10,
            attack_bonus=3,
            damage="1d6+1",
            range=[5, 5],
            speed=30,
        ),
    ]
    placements = [
        dict(actor=c["id"], x=1 + (i // 6), y=1 + i % 6)
        for i, c in enumerate(room["characters"])
    ]
    placements += [dict(actor="archer", x=9, y=2), dict(actor="guard", x=9, y=6)]
    return dict(
        op="start_combat",
        map=terrain,
        enemies=enemies,
        placements=placements,
        opening="守卫从楼梯通道逼近，弓手在高台上张弓。",
    )


def legacy_example(room):
    """Prepare an explicit new rehearsal, never pretend to recover absent positions."""
    old = room.get("combat") or {}
    if not old.get("enemies"):
        raise ValueError("存档没有可用于重新演练的敌人配置")
    command = example(room)
    enemies, placements = [], [
        p
        for p in command["placements"]
        if p["actor"] in {c["id"] for c in room["characters"]}
    ]
    for i, c in enumerate(old["enemies"]):
        sheet = c["dnd"]
        ref = "rehearsal-" + str(i + 1)
        enemies.append(
            dict(
                ref=ref,
                name=c["name"],
                creature_type=category(c),
                hp=c["max_hp"],
                ac=c["ac"],
                dex=sheet["abilities"]["dex"],
                attack_bonus=sheet.get("enemy_attack_bonus", 3),
                damage=sheet.get("enemy_damage", "1d6+1"),
                damage_type=sheet.get("enemy_damage_type", "slashing"),
                range=sheet.get("enemy_range", [5, 5]),
                speed=min(120, max(0, sheet.get("speed", 30))),
                resistances=sheet.get("resistances", []),
                immunities=sheet.get("immunities", []),
                condition_immunities=sheet.get("condition_immunities", []),
                **({"needs_sleep": sheet["needs_sleep"]} if "needs_sleep" in sheet else {}),
            )
        )
        placements.append(dict(actor=ref, x=9 + i // 6, y=1 + i % 6))
    command.update(
        enemies=enemies,
        placements=placements,
        opening="这是基于旧敌人配置的新演练：敌人恢复最大HP，重新配置地图、站位和先攻；队伍沿用导入时的资源。原战斗过程没有被还原。",
    )
    return command


def dispatch(room, command, base):
    first = len(room.get("events", []))
    result = _dispatch(room, command, base)
    if enabled(room):
        localize_events(room["events"][first:])
    return result


def attack_context(
    room, c, target_id, weapon_id=None, *, unarmed=False, attack_mode="auto"
):
    from . import dnd2024 as dnd

    amount = target_distance(room, c, target_id)
    ranged = False
    if unarmed:
        if amount > 5:
            raise ValueError("徒手攻击需要近身")
    else:
        w = weapon(room, c, weapon_id)
        ranged = (
            "ranged" in w["properties"]
            or "thrown" in w["properties"]
            and (amount > 5 or attack_mode == "ranged")
        )
        reach = w["range"][1] if ranged else 10 if "reach" in w["properties"] else 5
        if amount > reach:
            raise ValueError("目标超出武器射程／触及范围")
    disadvantaged = not can_see(room, c["id"], target_id)
    if ranged:
        disadvantaged = disadvantaged or any(
            team(room, a["id"]) != team(room, c["id"])
            and mobile(a)
            and distance(room, c["id"], a["id"]) <= 5
            and can_see(room, c["id"], a["id"])
            for a in dnd.actors(room)
        )
    return dict(
        distance=amount,
        cover=0,
        disadvantage=disadvantaged,
        advantage=not can_see(room, target_id, c["id"]),
    )
