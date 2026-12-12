"""GM-only objective evidence and shared XP identity for combat and story solutions."""

import json
import re
from pathlib import Path
from typing import Annotated, Literal, get_args

from pydantic import Field

from .rule_contract import Contract

PLANS = json.loads(
    Path(__file__).with_name("xp_plans.json").read_text(encoding="utf-8")
)
ID = r"^[a-z][a-z0-9_.-]{0,99}$"
Resolution = Literal[
    "negotiation", "stealth", "bypass", "disarm", "surrender", "other", "objective"
]


class InvalidEvidence(ValueError):
    """Optional objective evidence can be retried next scene without blocking play."""


class Objective(Contract):
    id: Annotated[str, Field(pattern=ID)]
    quote: Annotated[str, Field(min_length=4, max_length=200)]
    event_seq: Annotated[int, Field(ge=1)] | None = None


PROMPT = """
逐幕核对挑战经验，包括此前已化解但尚未登记的条件。战斗、交涉、潜行、解除陷阱或巧妙绕行等效解决同一挑战，按同一标准给全额经验。仅发现敌人、撤退、暂时躲避、未完成目标或重复通过不发经验。不得为每次检定发经验。旧存档先核对既往经验账本的原因，已经结算过的旧战斗不得换编号或以里程碑再次补发。
优先遵守主持专用经验计划。milestones 组内战斗和障碍不单发经验。将已满足的 conditions 逐项填入 xp_objectives=[{id,quote,event_seq}]，quote 摘录证明结果的连续原文（4至200字），已发表的叙述填事件编号，本幕草稿省略 event_seq。可跨幕补记。不要用意图、路线说明或传闻证明抵达。服务器自动在条件齐全后发放，勿重复填 rewards。includes 只表示被覆盖的挑战。
独立挑战使用 rewards，source.type=encounter，id 用与 create_battle.challenge_id 相同的稳定地点.挑战英文短标识，resolution 选择 negotiation/stealth/bypass/disarm/surrender/other，reason 写已解决的目标和经验依据。独立战斗胜利用 battle 及服务器 encounter_id。计划 pools 格式为[队伍总经验,目标,页码]，按其键提交，服务器自动均分，可省 xp_each。其余先核对模组原文，未列入计划的明确模组里程碑用 milestone 和 resolution=objective，reason 写出处及完成依据。两类新来源 allocations=[]，未预设金额必须给每人 xp_each，队伍总额先平分向下取整。无明确奖励时独立遭遇可参照实际克服的敌人经验平分。已有任务经验或里程碑覆盖时不另发。不可公开未达成的目标。"""


def plan(room):
    return PLANS.get((room.get("adventure") or {}).get("collection_id"), {})


def covered(room, ref):
    for key, group in plan(room).get("milestones", {}).items():
        if ref in group["conditions"] or ref in group["includes"] or ref == key:
            return key
    return None


def challenge(room, ref):
    if not isinstance(ref, str) or not re.fullmatch(ID, ref):
        raise ValueError("challenge_id 需要稳定的英文小写地点.挑战标识，最长100字符")
    if ref in plan(room).get("milestones", {}):
        raise ValueError("请使用具体挑战 ID，不能用整个里程碑作为战斗")
    return ref


def status(room):
    done = room.get("xp_objectives", {})
    return {
        key: {
            "已确认": [k for k in group["conditions"] if k in done],
            "待核实": [k for k in group["conditions"] if k not in done],
        }
        for key, group in plan(room).get("milestones", {}).items()
        if "milestone:" + key not in room.get("experience_ledger", {})
    }


def settle(room, updates, proposal, rewards):
    from .progression import grant_experience

    groups = plan(room).get("milestones", {})
    done = dict(room.get("xp_objectives", {}))
    for item in updates:
        if not any(item.id in group["conditions"] for group in groups.values()):
            raise InvalidEvidence(
                "xp_objectives 只能使用经验计划 conditions 中的条件 ID"
            )
        if item.id in done:
            continue
        text = proposal or ""
        if item.event_seq is not None:
            text = next(
                (
                    e["text"]
                    for e in room["events"]
                    if e["seq"] == item.event_seq
                    and e["kind"] in {"narration", "battle_end", "world_fact"}
                    and e.get("audience") in {"public", "gm"}
                ),
                "",
            )
        if len(item.quote.strip()) < 4 or item.quote not in text:
            raise InvalidEvidence(f"{item.id} 缺少准确的叙事引文，请核对来源或暂缓提交")
        done[item.id] = item.model_dump() | {"round": room["round"]}
    if updates:
        room["xp_objectives"] = done
    ledger = room.get("experience_ledger", {})
    for key, group in groups.items():
        if "milestone:" + key in ledger or not group["conditions"].keys() <= done.keys():
            continue
        source = dict(type="milestone", id=key)
        result = grant_experience(
            room,
            dict(
                source=source,
                reason=group["label"],
                resolution="objective",
                xp_each=group["xp_each"],
            ),
        )
        rewards["milestone:" + key] = dict(source=source, experience=result)


def restore(fresh, source):
    rows = source.get("xp_objectives", {})
    if not isinstance(rows, dict):
        raise ValueError("经验目标记录无效")
    for key, row in rows.items():
        if not isinstance(row, dict) or not any(
            key in g["conditions"] for g in plan(fresh).get("milestones", {}).values()
        ):
            raise ValueError("未知经验目标")
        data = dict(row)
        stamp = data.pop("round", None)
        if (
            Objective.model_validate(data).id != key
            or type(stamp) is not int
            or stamp < 0
        ):
            raise ValueError("经验目标记录无效")
        fresh.setdefault("xp_objectives", {})[key] = dict(row)


def identity(room, source):
    """Validate source before looking up any previous payment."""
    from .commerce import reward_source

    if isinstance(source, dict) and source.get("type") in ("encounter", "milestone"):
        ref = source.get("id")
        if not isinstance(ref, str) or not re.fullmatch(ID, ref):
            raise ValueError("挑战或里程碑 ID 请使用稳定的英文小写地点.目标标识")
        return source["type"] + ":" + ref, ref
    key = reward_source(room, source)
    return key, (
        room["combat"].get("challenge_id") if source["type"] == "battle" else None
    )


def terms(room, args, ref, party_size):
    """Return an authoritative amount or a non-paying receipt for covered challenges."""
    kind = args["source"]["type"]
    method = args.get("resolution")
    if kind == "encounter" and (
        method not in get_args(Resolution) or method == "objective"
    ):
        raise ValueError("独立遭遇须说明实际解决方式 resolution")
    if kind == "milestone" and method != "objective":
        raise ValueError("里程碑须确认目标已完成 resolution=objective")
    group_id = covered(room, ref)
    if group_id:
        group = plan(room)["milestones"][group_id]
        if kind != "milestone" or ref != group_id:
            return dict(covered_by=group_id, awarded=False)
        if not group["conditions"].keys() <= room.get("xp_objectives", {}).keys():
            raise ValueError(
                "里程碑条件尚未齐全，请用 xp_objectives 登记实际达成的条件"
            )
        return group["xp_each"]
    pool = plan(room).get("pools", {}).get(ref)
    if pool:
        return pool[0] // party_size
    return args.get("xp_each")
