"""Validate and apply a DM's end-of-scene state changes."""

import json
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from . import commerce, encounter_xp, party_rest, progression, rule_runtime, scene_visual, story_focus, story_memory, world_clock
from .rule_context import room_scope
from .rule_contract import Contract
from .rule_protocol import StateId

TOOL_NAME = "settle_scene"
Reason = Annotated[str, StringConstraints(min_length=1, max_length=500, strip_whitespace=True)]


class Source(Contract):
    type: Literal["quest", "battle", "encounter", "milestone"]
    id: StateId


class Item(Contract):
    definition_id: StateId
    quantity: Annotated[int, Field(ge=1, le=10000)]


class Completion(Contract):
    quest_ref: StateId
    reason: Reason
    items_each: Annotated[list[Item], Field(min_length=1, max_length=50)] | None = None
    unpaid: Literal["none", "deferred"] | None = None


class Allocation(Contract):
    recipient_id: StateId
    items: Annotated[list[Item], Field(min_length=1, max_length=50)]


class Reward(Contract):
    source: Source
    resolution: encounter_xp.Resolution | None = None
    allocations: Annotated[list[Allocation], Field(max_length=8)]
    xp_each: Annotated[int, Field(ge=1, le=1000000)] | None = None
    reason: Reason


class Rest(Contract):
    kind: Literal["short", "long"]
    reason: Reason
    hit_dice: Annotated[dict[StateId, Annotated[int, Field(ge=0, le=20)]], Field(max_length=8)] = Field(default_factory=dict)


class Settlement(Contract):
    end_location: Reason | None = Field(default=None, description="本幕结束实际所在的公开地点；未移动时原样填当前地点")
    xp_objectives: Annotated[list[encounter_xp.Objective], Field(max_length=16)] = Field(default_factory=list)
    completed_quests: Annotated[list[Completion], Field(max_length=16)]
    rewards: Annotated[list[Reward], Field(max_length=16)]
    elapsed_seconds: Annotated[int, Field(ge=0, le=31536000)]
    elapsed_reason: Reason | None = None
    focus_actor_ids: Annotated[list[StateId], Field(max_length=8)] = Field(default_factory=list)
    story_memory_updates: Annotated[list[story_memory.MemoryUpdate], Field(max_length=8)] = Field(default_factory=list)
    delivered_quest_rewards: Annotated[list[StateId], Field(max_length=16)] = Field(default_factory=list)
    rest: Rest | None = None

    @classmethod
    def from_model_reply(cls, raw, *, defer_memory=False):
        payload = json.loads(raw)
        if isinstance(payload, dict):
            # The model sometimes supplies a scene-level explanation alongside the fields.
            if isinstance(payload.get("reason"), str):
                payload.pop("reason")
            # Equal shares are already an explicit reward instruction.
            entries = payload.get("completed_quests")
            if isinstance(entries, list) and any(isinstance(e, dict) and e.get("items_each") for e in entries):
                payload.setdefault("rewards", [])
            if defer_memory:
                payload.pop("story_memory_updates", None)
                payload.pop("xp_objectives", None)
        return cls.model_validate(payload)


TOOL = {
    "type": "function",
    "function": {
        "name": TOOL_NAME,
        "description": "结束本幕前结算任务、奖励、耗时和剧情确认完成的队伍休息。根据已完成行动估算未入账耗时。",
        "parameters": Settlement.model_json_schema(),
    },
}
PROMPT = """结束本幕前提交 settle_scene，completed_quests、rewards、elapsed_seconds 必填。delivered_quest_rewards 和 rest 可省略。reason 写在对应条目里。
逐项核对已登记任务和本幕行动。completed_quests 只列确有完成依据的任务，使用已有 quest_ref 并简述依据。仅任务对象已有 reward.trigger=completion 时服务器才按登记内容自动支付。本幕确实交付了约定日后给付的报酬时，把任务 quest_ref 填入 delivered_quest_rewards，金额由服务器读取已登记约定。
没有 reward 的旧任务绝不会自动付款。逐一查验原约定和交付事实。签收即付的等额报酬直接在 completed_quests 对应条目填 items_each（每人份物品数组，金币用 definition_id=coin-gp、quantity=每人约定数，无需逐人列出）。不等额或经验奖励用 rewards。未约定奖励才填 unpaid="none"，明确日后领取填 unpaid="deferred" 并在 reason 写明依据。已经入账的不要重发。不可把已付款写成未付，不可同时用两种方式发同一笔。
end_location 必填本幕结束时队伍实际抵达的公开地点，按已完成的行动核对，即使此前没调用场景工具也要更新。先核对起点与目的地。进店卸货、进旅馆安顿等已在目的地开展的行动，地点必须填实际店名，不能沿用镇口。未移动或只计划出发时照抄当前地点。分队时写实际会合处，未会合则写当前镜头焦点所在地点，不能泄露未知地点。
rewards 只列本幕实际交付、尚未入账且未单独登记金额的奖励。同一来源列一次。任务用已登记任务的 id，战斗用已获胜遭遇的 encounter_id。allocations 列出全部接收者和物品；金币用 coin-gp。只发经验时 allocations 为空数组，xp_each 为每人经验。玩家与队友声称收到奖励时核对账本。
从上幕末尾已抵达的位置开始，不要重新计入上幕抵达这里的路程。先按时间顺序核对本幕实际完成的行动，再填 elapsed_seconds（尚未入账的秒数）。对照本幕行动、检定、地点变化、叙事草稿和模组距离；玩家只提出、正文尚未发生的事情留到后面。没有精确时长时按活动合理估算，别把行走、隐蔽绕行、仔细搜查和比对线索都压缩成一次掷骰或几句对白的秒数。
有模组距离或既定时长时优先采用。没有时可按下列尺度估算：简短交谈、眼前一瞥或伸手取物可用几十秒；绕到另一侧后停留观察、翻检个人物品并读图、沿痕迹搜索通常是数分钟；赶路按距离、地形、速度和途中停留估算，普通步行可参考每小时约 3 英里，潜行、追踪、困难路段适当减速。紧接发生的活动按顺序计时，同时进行的分头行动按最长分支计时。没有奖励或地点变化也可能经过时间。
已由战斗、休息、等待、施法或其他工具推进的那一段不要重计；若本幕还有另一些确实发生的活动，仍应补记它们。只有没有额外耗时才填 0。用 elapsed_reason 简短写明已发生的活动、估算尺度或填 0 的依据，这个字段只用于核对，不写入公开叙述。任务与奖励无变化各填空数组。
队伍已经决定在合适的条件下完成整段短休或长休时，可在幕末提交 rest={kind:short 或 long, reason:剧情依据}，由服务器直接结算恢复，略过短休次数和长休间隔。只付房钱、准备扎营、休息被打断、已经用界面完成的休息都不提交 rest。
本战役明确允许 DM 在剧情中跳过规则书的 16 小时间隔与界面的短休上限。资格提示、上次休息时间、规则检索结果和草稿中基于冷却的判断都不能阻止这项剧情裁定。若队伍选择在安全旅店休息且本幕已无事过夜到清晨，提交 rest.kind=long，哪怕草稿称冷却不足；只有本幕并未实际完成休息时才省略。
有 rest 时，elapsed_seconds 必须包含这次休息，短休计 3600 秒、长休计 28800 秒，服务器从本幕总耗时中切分并只记一次。把休息放在本幕末尾，醒来后的行动下一幕再推进。不要先用 advance_time 计这次休息。只有玩家明确选定生命骰数量时才用 hit_dice 按角色 ID 提交，否则由服务器按伤势使用。
等服务器确认结算后，再写公开叙述。"""
PROMPT += """
同时用 focus_actor_ids 指定下一次需要回应的队员 ID。场面只需要特定角色行动时，例如只有一人站在门边，填这一人；并行场面可填写几名角色。其余角色继续已声明的安排。向全队开放选择时填空数组。填角色 ID，不填名字、NPC 或已无法行动的角色。最终公开叙述会按这个范围交还行动权。"""
PROMPT += """
按草稿实际推进到的决策节点核对时间和应答对象。把连续过渡和同时发生的活动纳入同幕结算，别把途中一步拆成下一次提问。仍有未决检定、玩家明确要停或遇到需要改变做法的新情况时，保持这个停点。模组未证实的传闻不能用作任务完成、交付、确认行踪或拓扑变化的依据。"""
PROMPT += story_memory.PROMPT + encounter_xp.PROMPT


def settled_scene(room):
    for event in reversed(room["events"]):
        if event.get("round") == room["round"] and event["kind"] == "scene_settlement":
            return event
        if event["kind"] == "narration" and event.get("round", 0) < room["round"]:
            break
    return None


def status(room, *, before_settlement=False):
    state = {
        "当前地点": (room.get("story_location") or {}).get("location"),
        "已登记任务": room.get("quests", {}),
        "已发放奖励": room.get("reward_ledger", {}),
        "已发放经验": room.get("experience_ledger", {}),
        "累计小时": room.get("elapsed_hours", 0),
        "世界时间": world_clock.view(room)["label"],
    }
    if progress := encounter_xp.status(room):
        state["跨幕经验条件"] = progress
    if ref := (room.get("combat") or {}).get("challenge_id"):
        state["最近战斗挑战"] = ref
    if before_settlement:
        # Keep the cut between past travel and this scene close to the tool request.
        opening = next((e for e in reversed(room.get("events", []))
                        if e["kind"] == "narration" and (e.get("round") or 0) < room["round"]), None)
        if opening:
            state["计时起点（上幕结束，此前路程已结清）"] = {
                "地点": (opening.get("story_location") or {}).get("location"),
                "上幕末尾": opening["text"][-360:],
            }
        previous = next((
            event["receipt"].get("world_elapsed_hours")
            for event in reversed(room["events"])
            if event["kind"] == "scene_settlement" and (event.get("round") or 0) < room["round"]
            and isinstance(event.get("receipt"), dict)
        ), None)
        if isinstance(previous, (int, float)):
            state["自上次场景结算后已入账秒数"] = max(
                0, world_clock.elapsed_seconds(room) - round(previous * 3600),
            )
    return json.dumps(state, ensure_ascii=False)


def checked_rewards(room, settlement):
    """Expand equal shares before any write, leaving ledger checks to commerce."""
    result = list(settlement.rewards)
    by_id = {r.source.id: r for r in result if r.source.type == "quest"}
    for entry in settlement.completed_quests:
        quest = room.get("quests", {}).get(entry.quest_ref)
        if not quest:
            raise ValueError("未知任务，请先record_quest记录")
        qid = quest["id"]
        reward = by_id.get(qid)
        if quest.get("reward"):
            terms = quest["reward"]
            if entry.items_each:
                supplied = commerce.quest_reward_terms(room, dict(
                    trigger="completion", items_each=[item.model_dump() for item in entry.items_each],
                ))
                if terms["trigger"] != "completion" or terms.get("items_each") != supplied["items_each"]:
                    raise ValueError("提交的每人份与已登记奖励冲突，请按 reward 约定结算，省略 items_each")
            if entry.unpaid:
                raise ValueError("已登记任务请按 reward 约定结算，省略 unpaid")
            continue
        if entry.unpaid and (entry.items_each or reward):
            raise ValueError("未付款声明与本幕发放奖励冲突")
        if entry.items_each:
            if reward:
                raise ValueError("同一任务不能同时提交 items_each 和 rewards，请合并到 rewards")
            result.append(Reward(
                source=Source(type="quest", id=qid), reason=entry.reason,
                allocations=[Allocation(recipient_id=c["id"], items=entry.items_each)
                             for c in room["characters"] if not c.get("dnd", {}).get("npc")],
            ))
        elif not (entry.unpaid or reward or "quest:" + qid in room.get("reward_ledger", {})
                  or "quest:" + qid in room.get("experience_ledger", {})):
            raise ValueError(f"任务 {entry.quest_ref} 没有登记奖励，服务器不会自动付款。"
                             "每人等额在完成条目填 items_each，其他奖励填 rewards；仅无报酬或延期才填 unpaid 并说明依据")
    return result


def apply(room, settlement, *, proposal=None):
    current = room.get("story_location") or {}
    if current.get("location") and not settlement.end_location:
        raise ValueError("请提交 end_location，未移动则沿用当前地点")
    checked = checked_rewards(room, settlement)
    story_focus.validate(room, settlement.focus_actor_ids)
    if settlement.story_memory_updates:
        story_memory.validate(room, settlement.story_memory_updates)
    rest = settlement.rest
    rest_receipt = (
        party_rest.narrative_rest(room, rest.kind, rest.reason, settlement.elapsed_seconds, rest.hit_dice)
        if rest else None
    )
    completed = []
    refs = set()
    rewards = {}
    for quest in settlement.completed_quests:
        if quest.quest_ref in refs:
            raise ValueError("同一任务完成只能列一次")
        refs.add(quest.quest_ref)
        result = commerce.complete_quest(room, {"quest_ref": quest.quest_ref})
        if payout := result.pop("payout", None):
            rewards["quest:" + payout["source"]["id"]] = payout
        if quest.unpaid:
            result["unpaid"] = quest.unpaid
        completed.append(result | {"reason": quest.reason})
    for ref in dict.fromkeys(settlement.delivered_quest_rewards):
        quest = room.get("quests", {}).get(ref)
        if not quest or quest.get("reward", {}).get("trigger") != "delivery":
            raise ValueError("日后交付奖励必须引用登记了 delivery 的任务")
        if payout := commerce.pay_quest_reward(room, quest):
            rewards["quest:" + payout["source"]["id"]] = payout
    encounter_xp.settle(room, settlement.xp_objectives, proposal, rewards)
    sources = set()
    for reward in checked:
        source = reward.source.model_dump()
        key, ref = encounter_xp.identity(room, source)
        narrative = reward.source.type in ("encounter", "milestone")
        if narrative and reward.allocations:
            raise ValueError("遭遇或里程碑只发经验，物品需合法战斗或任务来源")
        has_xp = narrative or reward.xp_each is not None or ref in encounter_xp.plan(room).get("pools", {})
        if key in sources or (not reward.allocations and not has_xp):
            raise ValueError("每个奖励来源须合并提交有效的物品或经验")
        sources.add(key)
        receipt = rewards.setdefault(key, {"source": source})
        if reward.allocations and "items" not in receipt:
            receipt["items"] = commerce.grant_rewards(
                room, reward.model_dump(exclude={"xp_each", "resolution"})
            )
        if has_xp and "experience" not in receipt:
            receipt["experience"] = progression.grant_experience(
                room, reward.model_dump(exclude={"allocations"})
            )
    if settlement.elapsed_seconds and not rest:
        room["elapsed_hours"] = room.get("elapsed_hours", 0) + settlement.elapsed_seconds / 3600
        with room_scope(room):
            rule_runtime.expire(room)
    receipt = dict(
        completed_quests=completed,
        rewards=list(rewards.values()),
        elapsed_seconds=settlement.elapsed_seconds,
        world_elapsed_hours=room.get("elapsed_hours", 0),
    )
    if settlement.end_location:
        if settlement.end_location != current.get("location"):
            from .story_rulings import Scene
            scene_visual.register(room, Scene(type="scene", location=settlement.end_location),
                                  current.get("plane", "material"))
        receipt["end_location"] = settlement.end_location
    if settlement.xp_objectives:
        receipt["xp_objectives"] = encounter_xp.status(room)
    if rest_receipt:
        receipt["rest"] = rest_receipt
    if settlement.elapsed_reason:
        receipt["elapsed_reason"] = settlement.elapsed_reason
    if settlement.focus_actor_ids:
        missed = story_focus.waiting_players(room).difference(settlement.focus_actor_ids)
        if missed or (len(settlement.focus_actor_ids) == 1 and settlement.focus_actor_ids[0] == story_focus.theater_solo_limit(room)):
            # Empty focus opens the floor. Commit this before drafting the final narration.
            receipt["focus_actor_ids"] = []
            receipt["theater_focus_widened"] = True
        else:
            receipt["focus_actor_ids"] = settlement.focus_actor_ids
    if updates := story_memory.save(room, settlement.story_memory_updates):
        receipt["story_memory_updates"] = updates
    return receipt
