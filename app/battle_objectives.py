"""Declarative, bounded encounter ending rules; no model-generated code is executed."""

import copy
import re
from .store import emit

OUTCOMES = ("victory", "defeat", "ended")
OUTCOME_PRIORITY = ("defeat", "ended", "victory")
RULE_SCHEMA = dict(
    type="array",
    maxItems=12,
    items=dict(
        type="object",
        properties=dict(
            id=dict(type="string", maxLength=60),
            description=dict(type="string", minLength=1, maxLength=300),
            outcome=dict(type="string", enum=list(OUTCOMES)),
            trigger=dict(
                type="string", enum=["hp_at_most", "dead", "rounds_completed"]
            ),
            actors=dict(
                type="array", items=dict(type="string"), minItems=1, maxItems=20
            ),
            match=dict(type="string", enum=["any", "all"]),
            hp=dict(type="integer", minimum=0, maximum=10000),
            rounds=dict(type="integer", minimum=1, maximum=1000),
        ),
        required=["description", "outcome", "trigger"],
        additionalProperties=False,
    ),
)
PROMPT = """可选end_conditions用于特殊叙事战斗，最多12条，任一触发即结束。每条含description（公开目标）、outcome（victory我方胜利/defeat我方失败/ended仅结束交战）、trigger。单位条件actors用队员真实ID或敌人ref，match为any或all（默认all）；trigger:hp_at_most配hp表示HP<=该绝对值，hp:0表示倒地；trigger:dead表示实际死亡（我方HP归零不等于死亡）。trigger:rounds_completed配rounds:N表示完整经过N轮，最后一名结束回合后触发，不是在第N轮开始时触发；回合条件不传actors/match/hp。多个条件同次触发按defeat、ended、victory优先，再按配置顺序。原有全灭/失能及濒死救援结算仍保留为兜底。条件触发即把真实战况交回DM，不编造死亡或复活；描述中说明目标，以便玩家理解。普通战斗可省略end_conditions。"""


def validate(raw, actor_ids):
    if not isinstance(raw, list) or len(raw) > 12:
        raise ValueError("end_conditions必须为最多12条条件的数组")
    result, seen = [], set()
    for index, rule in enumerate(raw):
        if not isinstance(rule, dict):
            raise ValueError("战斗结束条件必须为对象")
        key = rule.get("id", f"condition-{index+1}")
        if (
            not isinstance(key, str)
            or not re.fullmatch(r"[a-zA-Z0-9_-]{1,60}", key)
            or key in seen
        ):
            raise ValueError(
                "战斗结束条件id需唯一，使用1—60位字母、数字、下划线或连字符"
            )
        seen.add(key)
        trigger, outcome = rule.get("trigger"), rule.get("outcome")
        description = rule.get("description")
        if (
            trigger not in ("hp_at_most", "dead", "rounds_completed")
            or outcome not in OUTCOMES
        ):
            raise ValueError("战斗结束条件trigger或outcome无效")
        if (
            not isinstance(description, str)
            or not description.strip()
            or len(description) > 300
        ):
            raise ValueError("战斗结束条件需要1—300字公开描述")
        normalized = dict(
            id=key, description=description.strip(), outcome=outcome, trigger=trigger
        )
        allowed = {"id", "description", "outcome", "trigger"}
        if trigger == "rounds_completed":
            rounds = rule.get("rounds")
            if type(rounds) is not int or not 1 <= rounds <= 1000:
                raise ValueError("rounds必须为1—1000的整数，表示完整经过的轮数")
            normalized["rounds"] = rounds
            allowed.add("rounds")
        else:
            actors, match = rule.get("actors"), rule.get("match", "all")
            if (
                not isinstance(actors, list)
                or not 1 <= len(actors) <= 20
                or any(not isinstance(a, str) or a not in actor_ids for a in actors)
                or len(set(actors)) != len(actors)
                or match not in ("any", "all")
            ):
                raise ValueError(
                    "结束条件actors须引用现有队员ID或敌人ref且不重复，match为any/all"
                )
            normalized.update(actors=actors.copy(), match=match)
            allowed.update(("actors", "match"))
            if trigger == "hp_at_most":
                hp = rule.get("hp")
                if type(hp) is not int or not 0 <= hp <= 10000:
                    raise ValueError("HP阈值必须为0—10000的整数")
                normalized["hp"] = hp
                allowed.add("hp")
        if set(rule) - allowed:
            raise ValueError("战斗结束条件含当前trigger不支持的字段")
        result.append(normalized)
    return result


def remap(rules, references):
    mapped = copy.deepcopy(rules)
    for rule in mapped:
        if "actors" in rule:
            rule["actors"] = [references.get(a, a) for a in rule["actors"]]
    return mapped


def triggered(room):
    from . import dnd2024 as dnd

    battle = room["combat"]
    if battle.get("care_mode"):
        return None  # Explicit post-battle rescue must not immediately retrigger the same rule.
    actors = {a["id"]: a for a in dnd.actors(room)}
    rules = battle.get("end_conditions", [])
    for outcome in OUTCOME_PRIORITY:
        for rule in rules:
            if rule["outcome"] != outcome:
                continue
            if rule["trigger"] == "rounds_completed":
                matched = battle["round"] - 1 >= rule["rounds"]
            else:
                values = [
                    (
                        actors[a]["dnd"]["death"]["dead"]
                        if rule["trigger"] == "dead"
                        else actors[a]["hp"] <= rule["hp"]
                    )
                    for a in rule["actors"]
                ]
                matched = any(values) if rule["match"] == "any" else all(values)
            if matched:
                return rule
    return None


def finish(room, base, rule):
    battle = room["combat"]
    battle.pop("reaction", None)
    base(room, dict(op="end_combat"))
    battle["outcome"] = rule["outcome"]
    battle["end_reason"] = dict(
        type="condition",
        condition=copy.deepcopy(rule),
        round=battle["round"],
        completed_rounds=battle["round"] - 1,
    )
    emit(
        room,
        "battle_end",
        f"战斗结束：{rule['description']}。",
        "服务器",
        encounter_id=battle.get("encounter_id"),
        outcome=rule["outcome"],
        end_reason=copy.deepcopy(battle["end_reason"]),
    )
    return True


def rounds_played(battle):
    reason = battle.get("end_reason") or {}
    if reason.get("condition", {}).get("trigger") == "rounds_completed":
        return reason["completed_rounds"]
    return battle["round"]
