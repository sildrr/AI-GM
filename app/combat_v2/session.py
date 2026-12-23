"""Connect the tactical kernel to campaign storage and its narrative handoff."""

from copy import deepcopy
from math import ceil
from random import randint
import re

from app import battle_memory, battle_objectives, battlefield as grid, dnd2024 as dnd, encounter_xp, tactical
from app.creature_types import validate as creature_type
from app.rules import dice
from app.store import emit, uid

from . import party
from .engine import Act, Answer, CombatEngine, Outcome
from .state import BattleObject, BattleState, Creature, EnemyTactics, HexCell, Position, Weapon

VERSION = "combat-v2.1"
DM = "dm"


def controller(character):
    if character.get("owner") and character["mode"] == "human":
        return f"player:{character['owner']}"
    return f"ai:{character['id']}"


def load(room):
    state = BattleState.model_validate(room["combat_v2"]["state"])
    for character in room["characters"]:
        if unit := state.creatures.get(character["id"]):
            unit.controller = controller(character)
    for unit in state.creatures.values():
        if unit.summoner and (owner := state.creatures.get(unit.summoner)):
            unit.controller = state.controller_for(owner)
    pending = state.pending
    while pending:
        if pending.window:
            owner = state.creatures[pending.window.owner_id]
            pending.window.controller = state.controller_for(owner)
        pending = pending.parent
    if deferred := state.deferred_test:
        deferred.window.controller = state.controller_for(
            state.creatures[deferred.window.owner_id]
        )
        if deferred.operation == "act":
            original = state.creatures[deferred.arguments["actor_id"]]
            deferred.controller = state.controller_for(original)
        if deferred.operation == "end_turn":
            deferred.controller = state.controller_for(state.current)
        if deferred.operation == "answer" and state.pending and state.pending.window:
            deferred.controller = state.pending.window.controller
    return state


def engine():
    return CombatEngine(lambda sides: randint(1, sides))


def enemy(raw, position):
    def number(key, lower, upper, default):
        return grid.integer(raw.get(key, default), lower, upper, key)

    name = raw.get("name", "")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("敌人需要名称")
    count, sides, bonus, mode, _, adv, dis = dice.parse_notation(
        raw.get("damage", "1d6+1")
    )
    if (
        mode
        or adv
        or dis
        or not 1 <= count <= 20
        or not 2 <= sides <= 100
        or not -30 <= bonus <= 50
    ):
        raise ValueError("敌人伤害须为普通骰表达式，例如 1d6+1")
    kind = raw.get("damage_type", "slashing")
    if kind not in dnd.DAMAGE_TYPES:
        raise ValueError("敌人伤害类型无效")
    reach, long_range = raw.get("range", [5, 5])
    ranged = long_range > reach
    hp = number("hp", 1, 10000, 8)
    speed = number("speed", 0, 120, 30)
    weapons = {
        "strike": Weapon(
            id="strike",
            mode="ranged" if ranged else "melee",
            reach=long_range,
            normal_reach=reach if ranged else None,
            attack_bonus=number("attack_bonus", -10, 30, 3),
            damage_dice=count,
            damage_sides=sides,
            damage_bonus=bonus,
            damage_type=kind,
        )
    }
    if ranged:
        weapons["backup"] = Weapon(
            id="backup",
            reach=5,
            attack_bonus=number("attack_bonus", -10, 30, 3),
            damage_dice=1,
            damage_sides=4,
            damage_type="bludgeoning",
        )
    return Creature(
        id=raw["ref"],
        controller=DM,
        side="enemies",
        name=name.strip()[:80],
        location=Position.model_validate(position),
        model_controlled=raw.get("model_controlled", False),
        tactics=EnemyTactics.model_validate(raw.get("tactics", {})),
        hp=hp,
        max_hp=hp,
        ac=number("ac", 1, 30, 10),
        speed=speed,
        movement=speed,
        ability_scores={
            key: number(key, 1, 30, 10)
            for key in ("str", "dex", "con", "int", "wis", "cha")
        },
        creature_type=creature_type(raw.get("creature_type", "unknown")),
        size=number("size", 0, 5, 2),
        darkvision=number("darkvision", 0, 150, 0),
        weapons=weapons,
        damage_resistances=tags(raw, "resistances", dnd.DAMAGE_TYPES),
        damage_immunities=tags(raw, "immunities", dnd.DAMAGE_TYPES),
        condition_immunities=tags(
            raw, "condition_immunities", set(dnd.cat.CONDITIONS) | {"exhaustion"}
        ),
    )


def tags(raw, name, choices):
    values = raw.get(name, [])
    if not isinstance(values, list) or any(
        not isinstance(v, str) or v not in choices for v in values
    ):
        raise ValueError(f"敌人{name}字段含无效标签")
    return list(dict.fromkeys(values))


def board(terrain, state):
    for wall in terrain["obstacles"]:
        if wall["kind"] != "door":
            continue
        midpoint = {
            axis: (wall["from"][axis] + wall["to"][axis]) / 2 for axis in ("x", "y")
        }
        location = min(
            state.cells,
            key=lambda cell: grid.segment_distance(
                grid.center(cell.location.model_dump()), midpoint, midpoint
            ),
        ).location
        key = f"map:{wall['id']}"
        if key in state.creatures or key in state.objects:
            raise ValueError("门与生物的 ID 冲突")
        state.objects[key] = BattleObject(
            id=key,
            name=wall["name"],
            kind="door",
            location=location,
            condition=(
                "locked" if wall["locked"] else "open" if wall["is_open"] else "closed"
            ),
            map_obstacle_id=wall["id"],
            height=ceil(wall["height_ft"]),
            anchored=True,
        )
    for item in terrain.get("scene_entities", []):
        if item["id"] in state.creatures or item["id"] in state.objects:
            raise ValueError("场景实体的 ID 冲突")
        cells = [Position.model_validate(point) for point in item["cells"]]
        passage = item["kind"] == "passage"
        state.objects[item["id"]] = BattleObject(
            id=item["id"],
            name=item["name"],
            location=cells[0],
            cells=cells,
            kind="door" if passage else "object",
            condition=(
                ("open" if item["is_open"] else "closed") if passage else "intact"
            ),
            blocks_movement=item["kind"] == "barrier" or passage,
            blocks_sight=item["kind"] == "barrier" or passage,
            supports_ground=item["kind"] in {"bridge", "passage"},
            expires_round=state.round + item["rounds"],
        )


def validate_tactics(actor, terrain, party_ids):
    tactics = actor.tactics
    if not set(tactics.priority_targets) <= party_ids:
        raise ValueError("敌人的优先目标须引用现有队员ID")
    if tactics.retreat:
        if tactics.retreat.hp_at_most > actor.max_hp:
            raise ValueError("撤退阈值不能高于敌人生命值上限")
        for position in tactics.retreat.cells:
            cell = grid.point(position.model_dump(), terrain)
            if not grid.standable(terrain, cell):
                raise ValueError("撤离格必须可立足")


def start(room, command):
    from .equipment import inventory_projection

    if party.active(room) or room.get("rest_vote") or room.get("story_power"):
        raise ValueError("当前状态不能开始新战斗")
    if "challenge_id" in command:
        encounter_xp.challenge(room, command["challenge_id"])
    terrain, enemies, placements, objectives = tactical.validate_start(room, command)
    if not room["characters"]:
        raise ValueError("需要至少一名冒险者")
    roster = {}
    for character in room["characters"]:
        unit = party.creature_from_sheet(
            character, Position.model_validate(placements[character["id"]])
        )
        unit.controller = controller(character)
        unit.items = inventory_projection(room, character)
        roster[unit.id] = unit
    if not any(unit.hp and not unit.dead for unit in roster.values()):
        raise ValueError("队伍没有可进入战斗的角色")
    party_ids = set(roster)
    for raw in enemies:
        if not re.fullmatch(r"[\w-]{1,60}", raw["ref"], flags=re.ASCII):
            raise ValueError("敌人 ref 须为 1–60 位英文字母、数字、下划线或连字符")
        unit = enemy(raw, placements[raw["ref"]])
        validate_tactics(unit, terrain, party_ids)
        roster[unit.id] = unit
    gaps = {(p["x"], p["y"]) for p in terrain.get("blocked_ground", [])}
    brightness = {"bright": "bright", "dim": "dim", "darkness": "dark"}[
        terrain.get("illumination", "bright")
    ]
    cells = [
        HexCell(
            location=Position(x=x, y=y),
            height=grid.elevation(terrain, {"x": x, "y": y}),
            brightness=brightness,
            surface="gap" if (x, y) in gaps else "normal",
        )
        for y in range(terrain["height"])
        for x in range(terrain["width"])
    ]
    encounter = uid()
    state = BattleState(
        id=encounter, order=list(roster), creatures=roster, cells=cells, terrain=terrain
    )
    board(terrain, state)
    outcome = engine().roll_initiative(state, state.revision, surprised=command.get("surprised", ()))
    room["initiative"] = []
    if previous := battle_memory.previous(room):
        room.setdefault("battle_memories", {})[previous[0]] = previous[1]
    room["combat_v2"] = dict(
        active=True, state={}, events=[], enemies=[e["ref"] for e in enemies]
    )
    room["combat"] = dict(
        kernel=VERSION,
        active=True,
        encounter_id=encounter,
        challenge_id=command.get("challenge_id"),
        map=deepcopy(terrain),
        end_conditions=objectives,
        story_status="pending",
    )
    emit(room, "rule", "战斗开始，服务器结算先攻。", "服务器", operation="start_combat")
    if command.get("opening"):
        emit(room, "narration", str(command["opening"])[:2000], "DM")
    record(room, outcome, check_end=False)
    state = outcome.state
    return dict(
        kernel=VERSION,
        encounter_id=encounter,
        revision=state.revision,
        order=room["initiative"],
        end_conditions=objectives,
    )


def focus(state):
    return state.creatures[state.decision.owner_id] if state.decision else state.current


def host_controls(room, state, unit):
    if not party.active(room) or state.controller_for(unit).startswith("player:"):
        return False
    data = room["combat_v2"]
    return (
        data.get("host_turn") == unit.id == state.current.id
        or state.decision is not None
        and state.decision.owner_id == unit.id
        and data.get("host_window") == state.decision.id
    )


def reserve_controller(state, room=None):
    unit = focus(state)
    if room is not None and host_controls(room, state, unit):
        return f"player:{room['host']}"
    return state.controller_for(unit)


def hand_to_host(room, state):
    data = room["combat_v2"]
    unit = focus(state)
    if state.current.id == unit.id:
        data["host_turn"] = unit.id
        data.pop("turn_plan", None)
    else:
        data["host_window"] = state.decision.id


def fixed_enemy(room, state):
    source = state.command_source(focus(state))
    return (
        source.controller == DM
        and source.id in room["combat_v2"]["enemies"]
        and not source.model_controlled
    )


def retreat_plan(state, actor):
    from .effects import disabled

    retreat = actor.tactics.retreat
    if (
        retreat and actor.hp <= retreat.hp_at_most and not disabled(actor)
        and state.command_source(actor) is actor
    ):
        return retreat
    return None


def enemy_row(unit):
    return dict(
        id=unit.id,
        name=unit.name,
        hp=unit.hp,
        max_hp=unit.max_hp,
        ac=unit.ac,
        banished=unit.banished,
        retreated=unit.retreated,
        dnd=dict(death=dict(dead=unit.dead, stable=unit.stable)),
    )


def record(room, outcome, *, check_end=True):
    from app import inventory

    state = outcome.state
    data = room["combat_v2"]
    battle = room["combat"]
    if data["active"]:
        battle_memory.party_events(room, state, outcome.events)
    data["state"] = state.model_dump(mode="json")
    for event in outcome.events:
        if event["kind"] == "turn_started":
            data.pop("turn_plan", None)
            data.pop("repair", None)
            data.pop("host_turn", None)
            data.pop("host_window", None)
        if event["kind"] == "kit_used":
            character = inventory.character(room, event["owner"])
            item = inventory.find(character, event["item_id"])
            if event["remaining"]:
                item["charges"] = event["remaining"]
            else:
                inventory.remove(character, event["item_id"], 1)
            inventory.touch(character)
        if event["kind"] == "item_consumed":
            character = inventory.character(room, event["owner"])
            inventory.remove(character, event["item_id"], event["quantity"])
            inventory.touch(character)
        data["events"].append({**event, "revision": state.revision})
    if room.get("theater"):
        # Preserve the complete action before the live UI truncates its log.
        data["recorded_step"] = dict(events=outcome.events, revision=state.revision)
    if data["active"]:
        battle_memory.observe(room, state, outcome.events)
    del data["events"][:-250]
    battle.update(
        enemies=[enemy_row(state.creatures[k]) for k in data["enemies"]],
        order=state.order.copy(),
        index=state.turn_index,
        round=state.round,
        serial=state.revision,
        positions={k: u.location.model_dump() for k, u in state.creatures.items()},
    )
    if state.initiative_rolled:
        room["initiative"] = [
            dict(
                id=k,
                name=state.creatures[k].name,
                initiative=state.creatures[k].initiative,
            )
            for k in state.order
        ]
    if (
        check_end
        and state.initiative_rolled
        and not state.pending
        and not state.decision
    ):
        finish_if_ready(room, state)


def finish_if_ready(room, state):
    battle = room["combat"]
    for result in battle_objectives.OUTCOME_PRIORITY:
        for rule in battle["end_conditions"]:
            if rule["outcome"] != result:
                continue
            if rule["trigger"] == "rounds_completed":
                reached = state.round - 1 >= rule["rounds"]
            else:
                evaluate = (
                    (lambda unit: unit.dead)
                    if rule["trigger"] == "dead"
                    else (lambda unit: unit.hp <= rule["hp"])
                )
                matcher = any if rule["match"] == "any" else all
                reached = matcher(evaluate(state.creatures[k]) for k in rule["actors"])
            if reached:
                finish(room, state, result, rule)
                return
    party_units = [state.creatures[c["id"]] for c in room["characters"]]
    if not any(unit.hp and not unit.dead and not unit.banished for unit in party_units):
        finish(room, state, "defeat")
    elif not any(
        (unit := state.creatures[k]).hp and not unit.dead and not unit.banished
        for k in room["combat_v2"]["enemies"]
    ):
        dying = any(
            unit.hp == 0 and not unit.dead and not unit.stable for unit in party_units
        )
        if not dying:
            finish(room, state, "victory")
        elif not battle.get("care_mode"):
            battle["care_mode"] = True
            emit(room, "battle", "敌方已失去战斗能力，可以援助濒死队友。", "服务器")


def finish(room, state, result, rule=None):
    if not party.active(room):
        return
    state.pending = state.deferred_test = None
    state.reaction_moves.clear()
    state.reaction_attacks.clear()
    room["combat_v2"]["state"] = state.model_dump(mode="json")
    room["combat_v2"].pop("turn_plan", None)
    room["combat_v2"].pop("host_turn", None)
    room["combat_v2"].pop("host_window", None)
    party.settle_party(room, state)
    for character in room["characters"]:
        unit = state.creatures[character["id"]]
        retained = set(character["conditions"]) - {"unconscious", "prone"}
        if unit.hp == 0 and not unit.dead or unit.unconscious:
            retained.add("unconscious")
        if unit.prone:
            retained.add("prone")
        if any(
            e.definition_id == "condition.petrified" and not e.concentration_id
            for e in unit.buff
        ):
            retained.add("petrified")
        character["conditions"] = sorted(retained)
    reason = dict(
        type="condition" if rule else "default",
        round=state.round,
        completed_rounds=state.round - 1,
    )
    if rule:
        reason["condition"] = deepcopy(rule)
    room["combat_v2"].update(active=False)
    battle = room["combat"]
    battle.update(
        active=False,
        outcome=result,
        end_reason=reason,
        care_mode=False,
        story_status="pending",
    )
    label = (
        rule["description"]
        if rule
        else dict(
            victory="队伍获胜", defeat="队伍失去战斗能力", aborted="主持者结束交战"
        )[result]
    )
    end = emit(
        room,
        "battle_end",
        f"战斗结束，{label}。",
        "服务器",
        encounter_id=state.id,
        outcome=result,
        end_reason=reason,
    )
    battle_memory.remember(room, state, end)
    for character in room["characters"]:
        death = character["dnd"]["death"]
        if character["hp"] == 0 and death["stable"] and not death["dead"]:
            character["hp"] = 1
            death.update(stable=False, successes=0, failures=0)
            character["conditions"] = [name for name in character["conditions"] if name != "unconscious"]
            emit(
                room, "rules", f"{character['name']} 战后恢复意识，回复至 1 HP。", "服务器",
                operation="post_battle_recovery", character_id=character["id"],
                result={"hp_before": 0, "hp_after": 1, "healed": 1},
            )


def execute(room, actor_controller, command):
    if not party.active(room) or room["busy"] or room["paused"]:
        raise ValueError("战斗尚未就绪，或战役已暂停")
    state = load(room)
    if state.revision != command.revision or state.id != command.encounter_id:
        raise ValueError("战场已更新，请按当前回合操作")
    if actor_controller != reserve_controller(state, room):
        raise PermissionError("当前行动或选择由其他角色控制")
    # The session grants temporary access. The kernel still resolves using the
    # original controller, including any in-flight reaction continuation.
    acting_id = focus(state).id
    actor_controller = reserve_controller(state)
    core = engine()
    if command.op == "answer" and state.decision:
        outcome = core.answer(
            state,
            actor_controller,
            Answer(
                window_id=command.window_id,
                revision=state.revision,
                accept=command.accept,
                target_id=command.target_id,
                radiant=command.radiant,
                lunar_bonus=command.lunar_bonus,
            ),
        )
        if room["combat_v2"].get("host_window") == command.window_id:
            room["combat_v2"].pop("host_window")
    elif not state.decision and command.op == "end_turn":
        outcome = core.end_turn(state, actor_controller, state.revision)
        room["combat_v2"].pop("turn_plan", None)
    elif not state.decision and command.op == "retreat":
        actor = state.current
        plan = retreat_plan(state, actor)
        if (
            not fixed_enemy(room, state) or not plan
            or actor.altitude or actor.location not in plan.cells
        ):
            raise ValueError("敌人尚不能撤离")
        actor.retreated = actor.banished = True
        state.revision += 1
        outcome = Outcome(state, [dict(kind="retreated", actor_id=actor.id, round=state.round)])
    elif not state.decision and command.op == "act":
        supplied = command.intent.model_dump(exclude_unset=True)
        if supplied.get("actor_id", state.current.id) != state.current.id:
            raise PermissionError("只能提交当前行动单位的动作")
        outcome = core.act(
            state,
            actor_controller,
            Act.model_validate(
                {
                    **supplied,
                    "actor_id": state.current.id,
                    "revision": state.revision,
                }
            ),
        )
    else:
        raise ValueError("请先结算当前选择窗口")
    record(room, outcome)
    if room.get("theater"):
        room["combat_v2"]["recorded_step"].update(
            actor=acting_id,
            command=command.model_dump(mode="json", exclude_none=True),
        )
    return outcome


def restore(fresh, original):
    """Restore kernel state and rebind controllers to the restored party accounts."""
    saved = original["combat_v2"]
    summary = original["combat"]
    state = BattleState.model_validate(saved["state"])
    if (
        summary["kernel"] != VERSION
        or state.id != summary["encounter_id"]
        or type(saved.get("active")) is not bool
    ):
        raise ValueError("新版战斗存档身份无效")
    state.terrain = grid.validate(state.terrain)
    tiles = {
        (x, y)
        for y in range(state.terrain["height"])
        for x in range(state.terrain["width"])
    }
    if tiles != {c.location.key() for c in state.cells} or any(
        c.height != grid.elevation(state.terrain, c.location.model_dump())
        for c in state.cells
    ):
        raise ValueError("新版战斗地格与地图不符")
    characters = {c["id"] for c in fresh["characters"]}
    enemies = saved["enemies"]
    if (
        not isinstance(enemies, list)
        or not 1 <= len(enemies) <= 12
        or len(set(enemies)) != len(enemies)
    ):
        raise ValueError("新版战斗敌人列表无效")
    if (
        characters.intersection(enemies)
        or not characters.union(enemies) <= state.creatures.keys()
        or len(state.creatures) > 150
    ):
        raise ValueError("新版战斗单位列表无效")
    for unit in state.creatures.values():
        if (
            unit.id in characters
            and unit.side != "party"
            or unit.id in enemies
            and unit.side != "enemies"
        ):
            raise ValueError("新版战斗阵营无效")
        if unit.id not in characters:
            unit.controller = DM
        if unit.id in enemies:
            validate_tactics(unit, state.terrain, characters)
    core = engine()
    pending = state.pending
    while pending:
        if (
            pending.action_id not in core.registry.actions
            or pending.frame.actor_id not in state.creatures
            or (pending.window and pending.window.owner_id not in state.creatures)
        ):
            raise ValueError("新版战斗未完成动作无效")
        pending = pending.parent
    if (
        state.deferred_test
        and state.deferred_test.window.owner_id not in state.creatures
    ):
        raise ValueError("新版战斗选择窗口无效")
    objectives = battle_objectives.validate(
        summary.get("end_conditions", []), characters.union(enemies)
    )
    outcome = summary.get("outcome")
    if not saved["active"] and outcome not in (*battle_objectives.OUTCOMES, "aborted"):
        raise ValueError("新版战斗存档缺少战果")
    reason = summary.get("end_reason")
    if reason is not None and (
        not isinstance(reason, dict)
        or reason.get("type") not in ("default", "condition")
        or type(reason.get("round")) is not int
        or not 1 <= reason["round"] <= state.round
        or type(reason.get("completed_rounds")) is not int
        or reason["completed_rounds"] != reason["round"] - 1
        or (reason["type"] == "condition" and reason.get("condition") not in objectives)
    ):
        raise ValueError("新版战斗结束原因无效")
    fresh["combat_v2"] = dict(
        active=saved["active"],
        enemies=enemies,
        state=state.model_dump(mode="json"),
        events=[],
    )
    if saved["active"] and saved.get("host_turn") == state.current.id:
        fresh["combat_v2"]["host_turn"] = state.current.id
    if saved["active"] and state.decision and saved.get("host_window") == state.decision.id:
        fresh["combat_v2"]["host_window"] = state.decision.id
    events = saved.get("events", [])
    if (
        not isinstance(events, list)
        or len(events) > 250
        or any(not isinstance(e, dict) for e in events)
    ):
        raise ValueError("新版战斗日志无效")
    fresh["combat_v2"]["events"] = events
    if saved["active"] and saved.get("incidents"):
        from pydantic import TypeAdapter
        incidents = TypeAdapter(battle_memory.PartyIncidents).validate_python(saved["incidents"])
        if set(incidents) - set(characters):
            raise ValueError("战斗经历格式无效")
        fresh["combat_v2"]["incidents"] = incidents
    if saved["active"] and saved.get("observations"):
        fresh["combat_v2"]["observations"] = battle_memory.restore_observations(
            saved["observations"], characters, set(enemies))
    fresh["combat"] = dict(
        kernel=VERSION,
        encounter_id=state.id,
        map=state.terrain,
        active=saved["active"],
        end_conditions=objectives,
        outcome=outcome,
        story_status="done" if summary.get("story_status") == "done" else "pending",
        end_reason=reason,
        care_mode=bool(summary.get("care_mode")),
    )

    if summary.get("challenge_id") is not None:
        fresh["combat"]["challenge_id"] = encounter_xp.challenge(fresh, summary["challenge_id"])
    record(fresh, Outcome(load(fresh)), check_end=False)
