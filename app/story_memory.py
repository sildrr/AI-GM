"""Durable, audience-scoped memory backed by references to the campaign event journal."""

import re
from collections import Counter
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from .rule_contract import Contract

STATUSES = {
    "npc": {"confirmed", "uncertain", "disproved"},
    "goal": {"active", "completed", "abandoned"},
    "clue": {"confirmed", "uncertain", "disproved"},
    "question": {"open", "resolved"},
    "milestone": {"confirmed"},
}
OBSERVED = {"narration", "world_fact", "rules", "battle_end"}
EVIDENCE = OBSERVED | {"action", "story_power", "scene_settlement"}
PROMPT = """
用可选 story_memory_updates 维护长期记忆，只提交发生变化的条目。key 使用稳定英文标识；更新沿用原 key 和 kind。text 用短句说明目标、现有结论或缺口。source_seqs 填实际可见的事件编号（例如 [42] 对应 42），不要用未发表的草稿作证据。
每条明确选择 visibility。队伍已共同获知的目标、重要 NPC、关键线索和转折写 party。只给特定角色的写 characters 并填 character_ids。秘密、推断、分队中归属不明的信息写 gm（默认）。party 只能引用公开事件，characters 的每个接收者都必须能看到全部来源。text 和 name 不得夹带模组秘密、未揭晓身份或来源中未公开的信息。改变受众请另建 key 并用新受众可见的证据。
npc 按人物用稳定 key 维护，name 填角色已知称呼，text 简记已知身份、和队伍的关系及最后状态（confirmed / uncertain / disproved）。证词保留说话人和不确定性。战斗亲历由服务器另记，不逐击抄录。
goal 记录队伍明确选择的目标（active / completed / abandoned），不要把备选路线写成队伍已决定。clue 记录证词或线索（confirmed / uncertain / disproved）；核实了有人说过某句话，也不能把话里的推测当作事实。question 记录待辨认的问题（open / resolved）。milestone 只在关键转折已发生时记 confirmed，保留推动整体走向的原因和结果。
队伍改主意或放弃旧目标时更新原条目。遇到关键新线索，可在主裁定中用 world_fact 留下有来源的事实，或在下幕引用已公开的叙述。玩家行动只能证明玩家做了什么，不能证明 NPC 已作答。若证据还只在本幕草稿中，可等叙述发布后在下幕补写。普通过渡和无关扮演不写长期记忆。不能把私密信息提前写进公开正文。
"""


class MemoryUpdate(Contract):
    key: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,79}$")]
    kind: Literal["npc", "goal", "clue", "question", "milestone"]
    visibility: Literal["gm", "party", "characters"] = "gm"
    character_ids: Annotated[list[str], Field(max_length=8)] = Field(default_factory=list)
    name: Annotated[str, StringConstraints(max_length=80, strip_whitespace=True)] = ""
    status: Literal["active", "completed", "abandoned", "confirmed", "uncertain", "disproved", "open", "resolved"]
    text: Annotated[str, StringConstraints(min_length=1, max_length=240, strip_whitespace=True)]
    source_seqs: Annotated[list[Annotated[int, Field(ge=1)]], Field(min_length=1, max_length=6)]


class InvalidMemoryUpdate(ValueError):
    pass


def validate(room, updates):
    existing = room.get("story_memory", {})
    event_index = {e["seq"]: e for e in room["events"]}
    keys = set()
    for update in updates:
        previous = existing.get(update.key)
        if update.key in keys or (previous and previous["kind"] != update.kind):
            raise InvalidMemoryUpdate("story_memory_updates 的 key 不可重复，也不能更改条目类别。")
        keys.add(update.key)
        recipients = set(update.character_ids)
        if (bool(recipients) != (update.visibility == "characters")
                or len(recipients) != len(update.character_ids)
                or recipients - {c["id"] for c in room.get("characters", [])}):
            raise InvalidMemoryUpdate("仅 characters 记忆需要有效且不重复的 character_ids。")
        if previous and (previous.get("visibility", "gm") != update.visibility
                         or set(previous.get("character_ids", [])) != recipients):
            raise InvalidMemoryUpdate("不可改变已有记忆的受众，请使用新 key 和对应受众可见的证据。")
        if update.kind == "npc" and not update.name:
            raise InvalidMemoryUpdate("NPC 记忆需要已知称呼 name。")
        audiences = {"public"}
        if update.visibility == "gm":
            audiences.add("gm")
        elif len(recipients) == 1:
            audiences.add("character:" + next(iter(recipients)))
        if update.status not in STATUSES[update.kind]:
            raise InvalidMemoryUpdate(f"story_memory_updates 中 {update.key} 的状态与类别不符。")
        if len(set(update.source_seqs)) != len(update.source_seqs):
            raise InvalidMemoryUpdate(f"story_memory_updates 中 {update.key} 引用了重复事件。")
        kinds = set()
        for seq in update.source_seqs:
            event = event_index.get(seq)
            if not event or event["audience"] not in audiences or event["kind"] not in EVIDENCE:
                raise InvalidMemoryUpdate(f"story_memory_updates 的来源 #{seq} 对所选受众不可见或不是剧情证据。")
            kinds.add(event["kind"])
        if update.kind == "goal" and update.status in {"active", "abandoned"} and "action" not in kinds:
            raise InvalidMemoryUpdate(f"story_memory_updates 中 {update.key} 需要玩家或队友的正式行动作依据。")
        if (update.status in {"confirmed", "disproved", "resolved", "completed"}
                and not (kinds & OBSERVED or "scene_settlement" in kinds)):
            raise InvalidMemoryUpdate(f"story_memory_updates 中 {update.key} 需要已经叙述或裁定的事实作依据。")


def save(room, updates):
    memory = room.get("story_memory", {})
    entries = []
    for update in updates:
        data = update.model_dump()
        previous = memory.get(update.key, {})
        if any(previous.get(key) != value for key, value in data.items()):
            entries.append(data | {"updated_round": room["round"]})
    if entries:
        room.setdefault("story_memory", {}).update({entry["key"]: entry for entry in entries})
    return entries


def for_gm(room):
    rows = sorted(room.get("story_memory", {}).values(), key=lambda row: (-row["updated_round"], row["key"]))
    groups = (
        ("已知人物", {"npc"}, {"confirmed", "uncertain", "disproved"}, 16),
        ("当前目标", {"goal"}, {"active"}, 8),
        ("已知及待核实线索", {"clue"}, {"confirmed", "uncertain", "disproved"}, 12),
        ("未解问题", {"question"}, {"open"}, 8),
        ("故事里程碑", {"milestone"}, {"confirmed"}, 10),
        ("最近结束的目标或问题", {"goal", "question"}, {"completed", "abandoned", "resolved"}, 4),
    )
    result = {}
    for name, kinds, statuses, limit in groups:
        selected = [row for row in rows if row["kind"] in kinds and row["status"] in statuses][:limit]
        if selected:
            result[name] = selected
    return result


def restore(room, memory):
    if not isinstance(memory, dict):
        raise ValueError("长期记忆格式无效。")
    if not memory:
        return
    entries = {}
    updates = []
    for key, entry in memory.items():
        if not isinstance(entry, dict):
            raise ValueError("长期记忆条目格式无效。")
        data = dict(entry)
        round_number = data.pop("updated_round", None)
        update = MemoryUpdate.model_validate(data)
        if key != update.key or type(round_number) is not int or not 1 <= round_number <= room["round"]:
            raise ValueError("长期记忆条目编号或幕数无效。")
        updates.append(update)
        entries[key] = update.model_dump() | {"updated_round": round_number}
    validate(room, updates)
    room["story_memory"] = entries


LABELS = {"goal": "目标", "clue": "线索", "question": "问题", "milestone": "经历", "npc": "人物"}
STATES = {"active": "进行中", "completed": "完成", "abandoned": "已放弃", "confirmed": "确认",
          "uncertain": "未核实", "disproved": "已否定", "open": "未解", "resolved": "已解决"}


def recall(room, events, actor_id=None, *, budget=1600, private=True):
    """No actor means the public channel. Do not promote old GM notes implicitly."""
    from . import battle_memory

    topic = "\n".join(e["text"][-500:] for e in events[-10:])
    visible = {e["seq"]: e for e in events}
    rows = []
    relevant = set()

    def add(priority, seq, text):
        rows.append((priority, seq, text))

    for entry in room.get("story_memory", {}).values():
        scope = entry.get("visibility", "gm")
        if scope != "party" and not (private and actor_id and scope == "characters" and actor_id in entry["character_ids"]):
            continue
        if not all(seq in visible for seq in entry["source_seqs"]):
            continue
        name, kind, status = entry.get("name", ""), entry["kind"], entry["status"]
        priority = 6 if name and name in topic else 5 if status == "active" else 2
        seq = max(entry["source_seqs"])
        title = LABELS[kind] + (f"·{name}" if name else "")
        add(priority, seq, f"#{seq} {title}（{STATES[status]}）{entry['text']}")
    if actor_id:
        battles = dict(room.get("battle_memories", {}))
        if previous := battle_memory.previous(room):
            battles[previous[0]] = previous[1]
        for key, battle in battles.items():
            seq = battle["seq"]
            end = visible.get(seq)
            if not end or end["kind"] != "battle_end" or end.get("encounter_id") != key:
                continue
            context = f"#{seq} 第{battle['scene']}幕 {battle['location']} {end['text'][:80]}"
            if moments := battle.get("incidents", {}).get(actor_id):
                add(6, seq, context + " 我看到的受伤与救援：" + "；".join(moments)[-500:])
            seen = battle["witnesses"].get(actor_id, {})
            priority = 3
            details = []
            for obs in seen.values():
                name = obs["name"]
                match = re.split(r"[（(·]", name)[0] in topic
                desc = [obs["status"], *obs["actions"]]
                if obs.get("finisher"):
                    desc.append(obs["finisher"] + "击倒")
                details.append((match, name + "（" + "、".join(desc) + "）"))
                if match:
                    priority = 6
                    relevant.add(key)
            if details:
                details.sort(key=lambda pair: not pair[0])
                counts = Counter(s for _, s in details)
                summary = context + " 亲历："
                for item, count in counts.items():
                    part = item + (f"×{count}" if count > 1 else "") + "；"
                    if len(summary) + len(part) > min(720, budget - 6):
                        summary += "…"
                        break
                    summary += part
                add(priority, seq, summary.rstrip("；"))
    # Use only published narration, never the GM's structured list of enemies.
    # This also preserves public revelations from older encounters without snapshots.
    for event in events:
        if (event["kind"] == "narration" and event.get("battle_result")
                and event["audience"] == "public"):
            excerpt = event["text"].strip()
            if excerpt:
                outcome = event["battle_result"]
                priority = 4 if isinstance(outcome, dict) and outcome.get("encounter_id") in relevant else 1
                add(priority, event["seq"], f"#{event['seq']} 战后所知 {excerpt[:180]}" + ("…" if len(excerpt) > 180 else ""))
    result = []
    for _, _, text in sorted(rows, key=lambda row: row[:2], reverse=True):
        if len(text) + 4 <= budget:
            result.append(text)
            budget -= len(text) + 4
    return result
