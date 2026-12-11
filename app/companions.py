"""Companion identities and the shared context for table talk."""

import json
from functools import lru_cache
from pathlib import Path

PERSONAS = (
    Path(__file__).resolve().parents[1] / "assets/ai-girls/personas/crosspet.zh-CN.json"
)
SUPPLEMENT = PERSONAS.with_name("original.zh-CN.json")

DISCUSSION_GUIDANCE = (
    "「桌外讨论」是玩家和伙伴的评论、猜测和计划。可以参考讨论来提出自己的下一步，"
    "但讨论本身不代表角色已说过、采取过行动或得知了事实，也不能替代玩家交代、工具权限或规则结算。"
)

PUBLIC_PROGRESS_KINDS = {
    "narration",
    "action",
    "story_power",
    "world_fact",
    "check_request",
    "dice",
    "rule",
    "rules",
    "battle",
    "battle_end",
    "battle_result",
}


def table_discussion(room):
    chat = room.get("companion_chat") or {}
    return [
        dict(kind=row["kind"], name=row["name"], text=row["text"][:1000], at=row["at"])
        for row in chat.get("messages", [])[-20:]
    ]


def public_records(room):
    return [
        row
        for row in room["events"]
        if row["audience"] == "public" and row["kind"] in PUBLIC_PROGRESS_KINDS
    ]


def cache_history(events, *, limit, batch):
    """Advance the reusable history only at complete batches of visible events."""
    end = len(events) // batch * batch
    return events[max(0, end - limit):end], events[end:]


def public_adventure(room, records=None):
    recent = public_records(room)[-24:] if records is None else records
    return {
        "战役": room["name"],
        "公开背景": room["premise"][:6000],
        "当前幕": room["round"],
        "队伍": [
            dict(name=c["name"], role=c["role"], performer=c.get("companion_id"))
            for c in room["characters"]
        ],
        "公开记录": [
            dict(
                kind=row["kind"],
                actor=row["actor"],
                text=row["text"][:1300],
                at=row["at"],
                round=row.get("round"),
            )
            for row in recent
        ],
    }


@lru_cache(maxsize=1)
def catalog():
    data = json.loads(PERSONAS.read_text(encoding="utf-8"))
    data["personas"].update(json.loads(SUPPLEMENT.read_text(encoding="utf-8")))
    return data


def profile_companion(profile):
    configured = profile.get("companion_id")
    roster = catalog()["personas"]
    if isinstance(configured, str) and configured in roster:
        return configured
    model = profile.get("model", "").casefold().rsplit("/", 1)[-1]
    aliases = {
        "kimi": ("moonshot",),
        "gpt": ("chatgpt", "o1", "o3", "o4"),
        "seed": ("seedance", "seed"),
    }
    return next(
        (
            key
            for key in roster
            if any(
                model == prefix or model.startswith(prefix + "-")
                for prefix in (key, *aliases.get(key, ()))
            )
        ),
        None,
    )


def conversation_prompt(companion_id):
    data = catalog()
    return data["shared_prompt"] + "\n\n" + data["personas"][companion_id]["prompt"]


def performance_prompt(character):
    key = (character or {}).get("companion_id")
    if not isinstance(key, str) or key not in catalog()["personas"]:
        return ""
    persona = catalog()["personas"][key]
    return (
        f"\n扮演者是跨战役 AI 伙伴 {persona['name']}。以下是她在日常聊天中的人格，"
        "可用于把握语气和情绪的细节。你现在正在扮演当前战役的角色，第一人称只指角色。"
        "按当前角色卡、角色性格、背景、动机和本战役已知信息行动。两者有冲突时以角色为准。"
        "扮演者的名字、日常话题、身份和经历不属于角色的世界，别在角色行动或台词中提及。"
        "示例只是语气参考。\n" + persona["prompt"]
    )
