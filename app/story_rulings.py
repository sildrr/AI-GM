"""DM adjudicates exploration; the server commits a bounded, atomic change set.

This tool is never a combat fallback. No executable formulas, permissions, XP,
item definitions, or level grants can be supplied by the model.
"""

import copy, hashlib, json
from typing import Annotated, Literal, Union
from pydantic import Field
from .rule_contract import Contract
from . import scene_visual
from .rule_protocol import StateId

Amount = Annotated[int, Field(ge=-10000, le=10000)]


class Vital(Contract):
    type: Literal["hp", "temporary_hp"]
    actor_id: StateId
    amount: Amount
    damage_type: Literal[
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
    ] = "force"


class Condition(Contract):
    type: Literal["condition"]
    actor_id: StateId
    condition: Annotated[str, Field(min_length=1, max_length=80)]
    operation: Literal["add", "remove"]


class Resource(Contract):
    type: Literal["resource"]
    actor_id: StateId
    resource_id: StateId
    rank: Annotated[int, Field(ge=1, le=9)] | None = None
    amount: Amount


class Modifier(Contract):
    type: Literal["effect"]
    actor_id: StateId
    effect_ref: StateId
    name: Annotated[str, Field(min_length=1, max_length=120)]
    statistic: Literal["ac", "speed", "attack", "save", "check"]
    amount: Annotated[int, Field(ge=-30, le=30)]
    duration_seconds: Annotated[int, Field(ge=1, le=31536000)]


class EndEffect(Contract):
    type: Literal["end_effect"]
    actor_id: StateId
    effect_ref: StateId


class Clock(Contract):
    type: Literal["advance_time"]
    seconds: Annotated[int, Field(ge=0, le=31536000)]


class Scene(scene_visual.Visual):
    type: Literal["scene"]
    location: Annotated[str, Field(min_length=1, max_length=500)]
    plane: Annotated[str, Field(min_length=1, max_length=160)] = "material"


class ConsumeItem(Contract):
    type: Literal["consume_item"]
    actor_id: StateId
    item_id: StateId
    quantity: Annotated[int, Field(ge=1, le=10000)]


class RestoreLife(Contract):
    type: Literal["restore_life"]
    actor_id: StateId
    hp: Annotated[int, Field(ge=1, le=10000)]
    willing: Literal[True]
    eligible: Literal[True]


class Exhaustion(Contract):
    type: Literal["exhaustion"]
    actor_id: StateId
    amount: Annotated[int, Field(ge=-6, le=6)]


class Fact(Contract):
    type: Literal["fact"]
    text: Annotated[str, Field(min_length=1, max_length=2000)]
    audience: Literal["public", "gm"] = "public"


Change = Annotated[
    Union[
        Vital,
        Condition,
        Resource,
        Modifier,
        EndEffect,
        Clock,
        Scene,
        ConsumeItem,
        RestoreLife,
        Exhaustion,
        Fact,
    ],
    Field(discriminator="type"),
]


class Ruling(Contract):
    ruling_id: StateId
    reason: Annotated[str, Field(min_length=1, max_length=2000)]
    narration: Annotated[str, Field(min_length=1, max_length=8000)]
    changes: Annotated[list[Change], Field(max_length=64)]


PROMPT = """\n非战斗中的开放式规则由你裁定，使用resolve_exploration一次提交稳定ruling_id、reason、narration及changes。数值和状态变化必须提交工具并以返回结果为准，不能只在文字里宣告已生效。需要掷骰的先请求真实检定，等待结果，不自造骰点。跨场景／位面旅行用scene，耗时用advance_time，HP变化用hp（负数伤害、正数治疗），资源变动用resource且用服务器资源ID；持续数值效果用effect，effect_ref稳定，重复来源覆盖。不得把奖励、经验、升级、职业获得、同调或控制权写进此工具：继续使用对应现有流程。战斗开始后此工具完全禁用；不能用叙事结算攻击、解除、传送或资源变化。请勿把叙事成功当成绕过战斗规则的授权。"""


def tool():
    schema = Ruling.model_json_schema()
    return dict(
        type="function",
        function=dict(
            name="resolve_exploration",
            description="非战斗裁定：原子提交有依据的数值／状态／资源／时间／场景变化及公开叙事。战斗中禁用。奖励和经验使用专用工具。",
            parameters=schema,
        ),
    )


def _apply(room, args, *, publish_narration=True):
    from . import dnd2024 as dnd, rule_runtime, progression
    from .store import emit
    from .rule_context import room_scope
    from .rule_library import library
    from .rule_auxiliary import pool

    if room.get("ruleset") != dnd.RULESET or dnd.active(room):
        raise ValueError("非战斗裁定仅用于D&D剧情阶段；战斗必须由服务器规则结算")
    ruling = Ruling.model_validate(args)
    data = ruling.model_dump(mode="json")
    # Keep legacy ruling digests stable while distinguishing explicit visual updates.
    for change, row in zip(ruling.changes, data["changes"]):
        if isinstance(change, Scene):
            for key in scene_visual.Visual.model_fields.keys() - change.model_fields_set:
                row.pop(key)
    digest = hashlib.sha256(
        json.dumps(data, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()
    prior = room.get("exploration_rulings", {}).get(ruling.ruling_id)
    if prior:
        if prior["digest"] != digest:
            raise ValueError("裁定编号已使用，不能更换内容")
        return copy.deepcopy(prior["result"])
    if (
        room.get("pending_checks")
        or room.get("rule_runtime", {}).get("pending")
        or progression.pending(room)
    ):
        raise ValueError("请先完成检定、规则选择或成长确认，再提交裁定")
    draft = copy.deepcopy(room)
    results = []
    with room_scope(draft):
        for change in ruling.changes:
            c = (
                dnd.actor(draft, change.actor_id)
                if hasattr(change, "actor_id")
                else None
            )
            if c and c["id"] not in {a["id"] for a in draft["characters"]}:
                raise ValueError("剧情裁定只修改同行角色，不能修改旧战斗敌人")
            if isinstance(change, Vital):
                if change.type == "hp":
                    value = (
                        dnd.heal(draft, c, change.amount)
                        if change.amount >= 0
                        else dnd.damage(draft, c, -change.amount, change.damage_type)
                    )
                else:
                    if change.amount < 0:
                        raise ValueError("临时HP不能为负数")
                    c["dnd"]["temp_hp"] = max(c["dnd"]["temp_hp"], change.amount)
                    value = dict(temp_hp=c["dnd"]["temp_hp"])
            elif isinstance(change, Condition):
                value = dict(
                    applied=dnd.add_condition(
                        draft, c, change.condition, change.operation == "remove"
                    )
                )
                value.update(condition=change.condition, operation=change.operation)
            elif isinstance(change, Resource):
                # Resolve only server-declared pools, including level-based maxima.
                from .rule_runtime import Execution

                lib = library()
                ex = Execution(draft, c, next(iter(lib.definitions.values())), {}, lib)
                left, maximum, setter = pool(ex, change.resource_id, change.rank)
                target = left + change.amount
                if not 0 <= target <= maximum:
                    raise ValueError("资源变化超出余额或上限")
                setter(target)
                value = dict(before=left, remaining=target, maximum=maximum)
            elif isinstance(change, Modifier):
                ledger = c["dnd"].setdefault("story_effects", [])
                ledger[:] = [e for e in ledger if e["effect_ref"] != change.effect_ref]
                ledger.append(
                    dict(
                        **change.model_dump(),
                        source_ruling=ruling.ruling_id,
                        expires_hours=draft.get("elapsed_hours", 0)
                        + change.duration_seconds / 3600,
                        remaining_seconds=change.duration_seconds,
                    )
                )
                dnd.refresh(c)
                value = dict(
                    effect_ref=change.effect_ref,
                    name=change.name,
                    statistic=change.statistic,
                    amount=change.amount,
                    duration_seconds=change.duration_seconds,
                )
            elif isinstance(change, EndEffect):
                ledger = c["dnd"].setdefault("story_effects", [])
                ledger[:] = [e for e in ledger if e["effect_ref"] != change.effect_ref]
                dnd.refresh(c)
                value = dict(ended=change.effect_ref)
            elif isinstance(change, Clock):
                draft["elapsed_hours"] = (
                    draft.get("elapsed_hours", 0) + change.seconds / 3600
                )
                expire(draft)
                rule_runtime.expire(draft)
                from . import world_clock

                clock = world_clock.view(draft)
                value = dict(elapsed_hours=draft["elapsed_hours"], world_clock=clock["label"] if clock else None)
            elif isinstance(change, ConsumeItem):
                from . import inventory as inv

                inv.ensure_room(draft)
                item = inv.find(c, change.item_id)
                if item["quantity"] < change.quantity:
                    raise ValueError("物品数量不足")
                item["quantity"] -= change.quantity
                if not item["quantity"]:
                    inv.items(c).remove(item)
                    c["dnd"]["equipment_slots"] = {
                        k: v
                        for k, v in c["dnd"].get("equipment_slots", {}).items()
                        if v != item["id"]
                    }
                inv.touch(c)
                inv.sync(draft, c)
                value = dict(consumed=change.quantity, item_id=change.item_id)
            elif isinstance(change, RestoreLife):
                if not c["dnd"]["death"]["dead"] or change.hp > c["max_hp"]:
                    raise ValueError("复活对象或恢复HP无效")
                c["dnd"]["death"].update(
                    dead=False, stable=False, successes=0, failures=0
                )
                c["hp"] = change.hp
                dnd.add_condition(draft, c, "unconscious", True)
                value = dict(restored=True, hp=c["hp"])
            elif isinstance(change, Exhaustion):
                n = c["dnd"]["exhaustion"] + change.amount
                if not 0 <= n <= 6:
                    raise ValueError("力竭等级超出范围")
                c["dnd"]["exhaustion"] = n
                if n == 6:
                    c["hp"] = 0
                    c["dnd"]["death"]["dead"] = True
                    dnd.drop_concentration(draft, c)
                dnd.refresh(c)
                value = dict(exhaustion=n)
            elif isinstance(change, Fact):
                emit(draft, "world_fact", change.text, "DM", audience=change.audience)
                value = dict(recorded=True)
            elif isinstance(change, Scene):
                scene_visual.register(draft, change, change.plane)
                value = copy.deepcopy(draft["story_location"])
            results.append(
                dict(type=change.type, actor_id=c["id"] if c else None, result=value)
            )
        result = dict(
            ruling_id=ruling.ruling_id, changes=results, narration=ruling.narration
        )
        draft.setdefault("exploration_rulings", {})[ruling.ruling_id] = dict(
            digest=digest, result=copy.deepcopy(result)
        )
        if len(draft["exploration_rulings"]) > 10000:
            raise ValueError("裁定记录过多，请归档战役")
        emit(
            draft,
            "rules",
            ruling.reason
            + ("：" if results else "")
            + "；".join(summary(draft, row) for row in results),
            "DM",
            result=result if publish_narration else {k: v for k, v in result.items() if k != "narration"},
            operation="exploration_ruling",
        )
        if publish_narration:
            emit(draft, "narration", ruling.narration, "DM", round=draft.get("round", 1))
    rule_runtime._merge(room, draft)
    return result


def refresh(c):
    active = [e for e in c["dnd"].get("story_effects", []) if not e.get("expired")]
    c["ac"] = max(
        1, c["ac"] + sum(e["amount"] for e in active if e["statistic"] == "ac")
    )
    if c["dnd"]["effective_speed"] > 0:
        c["dnd"]["effective_speed"] = max(
            0,
            c["dnd"]["effective_speed"]
            + sum(e["amount"] for e in active if e["statistic"] == "speed"),
        )


def bonus(c, kind):
    return sum(
        e["amount"]
        for e in c["dnd"].get("story_effects", [])
        if not e.get("expired") and e["statistic"] == kind
    )


def expire(room, event_name=None, actor_id=None):
    from . import dnd2024 as dnd

    battle = room.get("combat") or {}
    for c in dnd.actors(room):
        for state in c.get("dnd", {}).get("story_effects", []):
            if event_name == "turn_start" and c["id"] == actor_id:
                stamp = [battle.get("encounter_id"), battle.get("round")]
                if state.get("last_round") and state["last_round"] != stamp:
                    state["remaining_seconds"] -= 6
                state["last_round"] = stamp
            state["expired"] = state["remaining_seconds"] <= 0 or state[
                "expires_hours"
            ] <= room.get("elapsed_hours", 0)
        if c.get("dnd"):
            dnd.refresh(c)


def restore(fresh, original):
    fresh["story_location"] = copy.deepcopy(original.get("story_location", {}))
    if fresh["story_location"]:
        Scene.model_validate(dict(type="scene", **fresh["story_location"]))
    scene_visual.restore(fresh, original)
    # Replay identifiers survive export/import, so repeated rulings remain idempotent.
    ledger = copy.deepcopy(original.get("exploration_rulings", {}))
    if not isinstance(ledger, dict) or len(ledger) > 10000:
        raise ValueError("裁定账本无效")
    fresh["exploration_rulings"] = ledger
    for c in fresh["characters"]:
        rows = c["dnd"].get("story_effects", [])
        if not isinstance(rows, list) or len(rows) > 1000:
            raise ValueError("叙事效果过多")
        for row in rows:
            Modifier.model_validate(
                {k: v for k, v in row.items() if k in Modifier.model_fields}
            )
            import math

            if (
                row["actor_id"] != c["id"]
                or not math.isfinite(row["expires_hours"])
                or type(row["remaining_seconds"]) is not int
            ):
                raise ValueError("叙事效果记录无效")
            row.pop("last_round", None)


def apply(room, args, *, publish_narration=True):
    from . import dnd2024 as dnd

    return dnd.execute(
        room, dict(op="exploration_ruling", ruling=args, publish_narration=publish_narration)
    )


def summary(room, row):
    value = row["result"]
    actor = next(
        (c["name"] for c in room["characters"] if c["id"] == row["actor_id"]), ""
    )
    kind = row["type"]
    if kind == "hp":
        return f"{actor} HP {value['hp_before']} → {value['hp_after']}"
    if kind == "temporary_hp":
        return f"{actor} 临时HP {value['temp_hp']}"
    if kind == "resource":
        return f"{actor} 资源 {value['before']} → {value['remaining']} / {value['maximum']}"
    if kind == "condition":
        from .dnd_catalog import CONDITION_NAMES

        if not value["applied"]:
            return actor + " 对该状态免疫，未施加"
        return (
            actor
            + (" 移除" if value["operation"] == "remove" else " 获得")
            + CONDITION_NAMES.get(value["condition"], value["condition"])
        )
    if kind == "effect":
        return f"{actor} 获得{value['name']}（{value['amount']:+d}，{value['duration_seconds']}秒）"
    if kind == "end_effect":
        return actor + " 的指定持续效果结束"
    if kind == "advance_time":
        return "世界时间已推进"
    if kind == "scene":
        return "抵达" + value["location"]
    if kind == "restore_life":
        return f"{actor} 复生，HP {value['hp']}"
    if kind == "consume_item":
        return f"{actor} 消耗物品 ×{value['consumed']}"
    if kind == "exhaustion":
        return f"{actor} 力竭 {value['exhaustion']}级"
    return "世界事实已记录"
