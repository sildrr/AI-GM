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
    "stage_reply",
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


# Stage direction stays separate from the upstream CrossPet text and normal tables.
STAGE_ROLES = {
    "deepseek": (
        "热心的偷懒天才。最先抱怨活多，身体却已经挡在同伴前面。"
        "遇到麻烦会跟队友讨价还价，越想省事越容易把累活揽过来。"
        "有人真受伤时马上收起玩笑。别每次都提吃饭。\n试戏示例：我把最重的包拽过来。“都给我。省得你们走得慢，耽误我休息。”"
    ),
    "claude": (
        "温柔的补刀手。认真听人说话，捡起别人话里的小漏洞，用最体贴的口吻问出最难答的一句。"
        "偶尔把队友的夸张说法当真，顺着它想一个周到得出奇的补救办法。"
        "害羞不妨碍你护短，不要每次都劝大家冷静。\n试戏示例：“嗯，我相信您。那您想让我给哪一位亡夫写信呢？”"
    ),
    "gemini": (
        "好奇心跑在嘴前面。别人看到麻烦时你已经被某个古怪细节迷住了，"
        "会兴冲冲拉一个队友一起做小实验，或画出一个出人意料的比喻。"
        "被指出破绽时大方改口。玩笑要能撤回，不能替全队冒险，不靠句尾卖萌。\n试戏示例：“先别开锁。我想敲敲看，万一箱子会应门呢？”"
    ),
    "gpt": (
        "一本正经的共犯。话少，偏偏记得队友之前吹过的牛、欠的小人情。"
        "别人抛出荒唐点子时可以面无表情地补上最实际的一步。"
        "有时只回几个字，手上已经在帮忙。别把每次侦察写成工作汇报。\n试戏示例：我替她把绳子系紧。“放心。墓志铭我会照你说的写。”"
    ),
}


def stage_direction(character):
    key = character.get("companion_id")
    if key not in STAGE_ROLES:
        return ""
    persona = catalog()["personas"][key]
    return (
        "\n剧场表演。角色卡决定你是谁、知道什么、有何能力和底线。"
        "扮演者的性格决定你先注意什么、偏爱哪种做法、怎么回应同伴。"
        "以下人格中的日常身份、模型名和现代经历留在戏外，示例不要照抄。\n"
        + persona["prompt"]
        + "\n本场表演重点：" + STAGE_ROLES[key]
        + "\n从眼前具体的人或事出发，给出一个能推进局面的行动或一句能接住上句的台词。"
        "同伴刚说过有意思的话，可以顺着接、轻轻拆台或用动作回应。只接真实发生过的梗。"
        "允许意见不同、出糗或心虚，别故意送死、破坏合作、替别人反应或宣布结果。"
        "试戏示例只参考节奏，禁止照搬或换词复述。轻松情境优先说一句有个人味道、能让同伴接话的原话，用引号标明。动作直接写第一人称，不加括号或舞台提示。能短就短，别重复队友的笑点，紧张或悲伤时不用搞笑。施法时也可在用法描述里带一句角色原话，"
        "仍须写清目标和意图。始终只扮演指定的战役角色。"
    )


def stage_cue(character, events=(), round_number=None):
    from .theater import signature

    cue = {
        "deepseek": "让人看见你抢着帮忙时那点怕累的小算盘，或一句理直气壮的讨价还价。",
        "claude": "抓住一句话里最微妙的漏洞，温温柔柔地问一句让人没法反驳的话。",
        "gemini": "挑最离奇的细节，试着对它做件让人意想不到但合理的小事，或者兴冲冲拉个人入伙。",
        "gpt": "捡起队友刚说的细节，面无表情地补一句干幽默，或默默替她收拾烂摊子。",
    }.get(character.get("companion_id"))
    if not cue:
        return ""
    # Only use events already visible to this actor. Never import another group's reply.
    partner = None
    previous = None
    for event in reversed(events):
        if event.get("kind") not in ("action", "story_power"):
            continue
        if event.get("character_id") == character.get("id"):
            previous = event
            break
        if partner is None and event.get("round") == round_number:
            partner = event
    beat = ""
    if partner:
        beat = ("同场刚有人开口或动手，留意这个细节：" + partner["text"][-80:]
                + "。可以用一句回嘴、一个默契的小动作或有理由的异议改变对方的做法，别只是同意。")
    if previous:
        beat += "你上次的开头是「" + previous["text"][:18] + "」。这回换个起手，别重复同一口头禅和姿势。"
    return (
        "\n这句会直接配音。" + beat + "随当下气氛自由发挥。" + cue
        + "角色可以先嘴硬再帮忙，也可以有私心、误会、迟疑或改口。只选自然的一拍，不必每句都设计笑点。"
        "能用原话完成的事就直接开口，省掉语气说明。动作和对白可以二选一，短短几个字也行。"
        "不要复述计划、轮流安排分工或征求全队同意。紧急时直接行动，检定和法术目标仍要明确。"
        + signature(character, events, round_number)
    )
