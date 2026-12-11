"""Durable GM memory backed by references to the campaign event journal."""

from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from .rule_contract import Contract

STATUSES = {
    "goal": {"active", "completed", "abandoned"},
    "clue": {"confirmed", "uncertain", "disproved"},
    "question": {"open", "resolved"},
    "milestone": {"confirmed"},
}
OBSERVED = {"narration", "world_fact", "rules", "battle_end"}
EVIDENCE = OBSERVED | {"action", "story_power", "scene_settlement"}
PROMPT = """
用可选 story_memory_updates 维护主持专用的长期记忆，只提交发生变化的条目。key 使用稳定英文标识；更新沿用原 key 和 kind。text 用短句说明目标、现有结论或缺口。source_seqs 填实际可见的事件编号（例如 [42] 对应 42），不要用未发表的草稿作证据。
goal 记录队伍明确选择的目标（active / completed / abandoned），不要把备选路线写成队伍已决定。clue 记录证词或线索（confirmed / uncertain / disproved）；核实了有人说过某句话，也不能把话里的推测当作事实。question 记录待辨认的问题（open / resolved）。milestone 只在关键转折已发生时记 confirmed，保留推动整体走向的原因和结果。
队伍改主意或放弃旧目标时更新原条目。遇到关键新线索，可在主裁定中用 world_fact 留下有来源的事实，或在下幕引用已公开的叙述。玩家行动只能证明玩家做了什么，不能证明 NPC 已作答。若证据还只在本幕草稿中，可等叙述发布后在下幕补写。普通过渡和无关扮演不写长期记忆。长期记忆供主持接续逻辑，不能把私密信息提前写进公开正文。
"""


class MemoryUpdate(Contract):
    key: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,79}$")]
    kind: Literal["goal", "clue", "question", "milestone"]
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
        if update.status not in STATUSES[update.kind]:
            raise InvalidMemoryUpdate(f"story_memory_updates 中 {update.key} 的状态与类别不符。")
        if len(set(update.source_seqs)) != len(update.source_seqs):
            raise InvalidMemoryUpdate(f"story_memory_updates 中 {update.key} 引用了重复事件。")
        kinds = set()
        for seq in update.source_seqs:
            event = event_index.get(seq)
            if not event or event["audience"] not in {"public", "gm"} or event["kind"] not in EVIDENCE:
                raise InvalidMemoryUpdate(f"story_memory_updates 的来源 #{seq} 对 DM 不可见或不是剧情证据。")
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
