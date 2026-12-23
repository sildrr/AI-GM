"""Player-only track. Never append table speech to the world event stream."""

import asyncio
from collections import Counter
import json
import re

from . import companions, models, story_focus, theater

DECISION = re.compile(
    r"还是|或者|选择|分头|分开|相信|交易|交出|威胁|答应|危险|追兵|追来|求救|求助|武器|攻击|施法|卷轴|魔杖|代价|冒险|怎么办|怎么做"
)
TRAVEL = re.compile(r"赶路|继续前行|沿途|行进|继续走")
RESULT = re.compile(
    r"失败|成功|脱险|倒下|死去|真相|告别|全剧终|意外|居然|突然|竟然|猛地|冲进|碎裂|变成"
)
ACTION = theater.TABLE["action"]


def enabled(room):
    return bool(room.get("theater") and room.get("player_table"))


FAILURE_CUE = (
    "本轮有公开检定失败。先核对工具叙述，只补尚未兑现的直接后果。若对手确有察觉且来得及行动，"
    "当场演出他为保护自身利益采取的可见行动，让队伍知道原方案哪里失效。"
    "若已脱险，保留脱险；不要用同伴追问当事人刚看见的细节来结束本幕。"
)


def pending_failure_cue(room, messages):
    """Checks may resolve inside the tool loop, after the initial prompt was built."""
    if not enabled(room):
        return None
    if any(FAILURE_CUE in str(m.get("content") or "") for m in messages):
        return None
    for event in reversed(room["events"]):
        if event.get("audience") != "public":
            continue
        if event["kind"] == "narration" and not event.get("operation"):
            break
        if (
            event.get("operation") == "check"
            and (event.get("result") or {}).get("success") is False
        ):
            return {"role": "user", "content": FAILURE_CUE}
    return None


def pacing_cue(room):
    """Hints for the draft only. Neither location nor a roll implies NPC knowledge."""
    if not enabled(room):
        return ""
    recent = []
    failed = False
    current_failure = False
    for e in reversed(room["events"]):
        if e.get("audience") != "public":
            continue
        if e["kind"] == "narration" and not e.get("operation"):
            recent.append(e)
            if len(recent) == 3:
                break
        elif (
            e.get("operation") == "check"
            and (e.get("result") or {}).get("success") is False
        ):
            failed = True
            if not recent:
                current_failure = True
    hints = []
    if current_failure:
        hints.append(FAILURE_CUE)
    elif failed:
        hints.append(
            "最近有公开检定失败。核实影响是否已经兑现，沿用既有后果，避免重复惩罚。"
        )
    if recent and re.search(r'[？?][”」’"）】]*$', recent[0]["text"].strip()):
        hints.append(
            "上幕已把问题交给玩家。若本轮给了答案，让对方据此作决定或给出可执行的条件，"
            "不要接力追问假如对方再问怎么办。若仍缺必要授权，只停在真正未决定之处。"
        )
    places = [(e.get("story_location") or {}).get("location") for e in recent]
    if len(recent) == 3 and places[0] and len(set(places)) == 1:
        hints.append("最近三幕的幕末地点相同。")
    if len(recent) >= 2 and all(
        re.search(r'[？?][”」’"）】]*$', e["text"].strip()) for e in recent[:2]
    ):
        hints.append("最近两幕都以问题收尾。")
    return "\n" + "".join(hints) + theater.TABLE["dm_stall"] if hints else ""


def ordinary_placeholder(message):
    calls = message.get("tool_calls") or []
    if len(calls) != 1:
        return False
    try:
        fn = calls[0]["function"]
        args = json.loads(fn["arguments"])
        if fn["name"] != "declare_story_spell" or not isinstance(args, dict):
            return False
        if str(args.get("power_id", "")).strip().lower() in {
            "none",
            "null",
            "无",
            "不施法",
        }:
            return True
        return bool(
            re.match(
                r"^\s*[（(]?(?:占位[：:]?)?(?:本次|本轮|这次)?(?:不施法|不发新法术|仅提交普通行动)(?:[，,。；;）)\s]|$)",
                str(args.get("description", "")),
            )
        )
    except (KeyError, TypeError, ValueError):
        return False


def name(actor):
    return theater.PLAYERS[actor["companion_id"]]["name"]


def seat(actor):
    player = name(actor)
    label = player if actor["name"] == player else f"{player} 饰 {actor['name']}"
    return f"{label}（{actor['role']}）"


def teammates(room, actor):
    return [c for c in room["characters"] if c["companion_id"] != actor["companion_id"]]


def persona(room, actor):
    identity = theater.TABLE["identity"].format(
        friends="、".join(name(c) for c in teammates(room, actor)),
        name=name(actor),
        character=actor["name"],
        role=actor["role"],
        id=actor["id"],
    )
    return identity + theater.PLAYERS[actor["companion_id"]]["personality"]


def context(room, actor, rows=()):
    cast = "、".join(seat(c) for c in teammates(room, actor))
    talk = [*room.get("table_talk", []), *rows][-10:]
    lines = [
        f"第{t['round']}幕 {t['player']}（{t['phase']}）：{t['text']}" for t in talk
    ]
    events = sorted(
        [
            *companions.public_records(room),
            *(dict(t, kind="stage_reply", seq=t["after_seq"]) for t in talk),
        ],
        key=lambda e: e["seq"],
    )
    return (
        "\n同桌："
        + cast
        + "\n近期玩家交流（未执行，场内不可见）：\n"
        + "\n".join(lines)
        + theater.signature(actor, events, room["round"])
    )


def unfence(text):
    raw = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", text, flags=re.I)
    return raw


def parse(text):
    data = json.loads(unfence(text))
    if not isinstance(data, dict):
        raise ValueError
    fields = [data.get(k, "") for k in ("action", "roleplay", "player_comment")]
    if not all(isinstance(v, str) and len(v) <= 600 for v in fields):
        raise ValueError
    action, rp, comment = (v.strip() for v in fields)
    if not action or action == "<PASS>":
        raise ValueError
    return action, rp, comment, data.get("reply_to")


def undeclared_spell(actor, action, others=()):
    """Only inspect present-tense actions. Never infer targets or spend a slot from prose."""
    from .story_powers import spell_options

    if not actor.get("dnd"):
        return None
    names = {row["name"] for row in spell_options(actor)}
    for clause in re.split(
        r"[，。；！？,;！\n]", re.sub(r"「[^」]*」|“[^”]*”", "", action)
    ):
        for name in names:
            if name not in clause:
                continue
            before, _, after = clause.partition(name)
            # Guarding another caster or waiting for them is not casting.
            if any(
                re.search(
                    r"(?:^|等候?|等待|掩护|保护|守着|看着|护住|配合|陪着|帮|协助|让|观察|留意|看向|守护)\s*"
                    + re.escape(other)
                    + r"(?:小姐|先生)?(?:在[^我，。；]{1,10}?(?=重新|再次|施展|施放))?(?:重新|再次|正在|继续|开始|尝试|在|刚|的|用仪式|以仪式形式|还在|准备|完成|已经|刚才|刚刚|低声|施展|施放|使用|释放|吟唱|施法|发动|[ 《【])*$",
                    before,
                    re.I,
                )
                for other in others
                if other
            ):
                continue
            if re.search(
                r"建议|提醒|询问|回忆|刚才|刚刚|之前|上次|先前|是否|能否|考虑|打算之后|等到|没有|不再|不打算|并不|停止|取消|放弃|中断|暂不|先不|不会|不施|不用|不要|不使|不去|不敢|不能|不急|别|无需|无法|如果|假如|若",
                before,
            ):
                continue
            if re.match(r"[》」】]?(?:的|卷轴|是否|能否|已经|失败|成功|效果)", after):
                continue
            if (
                re.search(
                    r"施展|施放|释放|施法|发动|吟唱|念出|使用|使出|丢出|扔出|打出|搓出|尝试|我用|直接用|立刻用|来一发|用[《【 ]?$",
                    before,
                )
                or before.strip("我 《【") == ""
            ):
                return name
    return None


def line(room, actor, phase, text):
    return dict(
        after_seq=len(room["events"]),
        round=room["round"],
        player=name(actor),
        character_id=actor["id"],
        phase=phase,
        text=text,
    )


# A direct question can extend the ordinary conversation by two turns.
EXTRA = 2


def addressed(room, actor, text, requested=None):
    others = [c for c in teammates(room, actor) if c["mode"] == "ai"]
    if isinstance(requested, str):
        for c in others:
            if requested.strip().casefold() in (name(c).casefold(), c["companion_id"]):
                return c["id"]
    for c in others:
        who = re.escape(name(c))
        if (
            re.search(
                rf"(?:^|[，,。！!？?\s])@?{who}(?:[，,：:、\s]|你|要不要|能不能|觉得|怎么|呢)",
                text,
                re.I,
            )
            and re.search(r"[？?]|吗[。！! ]?$|你怎么看|你说呢|你觉得|给个准话", text)
            or re.search(rf"[？?，,]\s*@?{who}\s*[？?]$", text, re.I)
        ):
            return c["id"]
    plain = text.replace("**", "").replace("——", "，")
    if plain != text:
        return addressed(room, actor, plain)
    for c in others:
        if re.search(rf"{re.escape(name(c))}，?你(?:拿主意|来定|拍板)", text, re.I):
            return c["id"]
    return None


def comment(room, actor, text, requested):
    row = line(room, actor, "玩家发言", text)
    if target := addressed(room, actor, text, requested):
        row["reply_to"] = target
        room["pending_table_reply"] = len(room.get("table_talk", []))
    room.setdefault("table_talk", []).append(row)


def public_facts(room, turn):
    """Public references only. Player claims and DM outcomes are different evidence."""
    facts = {}
    for e in room["events"]:
        if e.get("audience") != "public" or e["kind"] not in (
            "action",
            "story_power",
            "narration",
            "battle_end",
        ):
            continue
        scene = e.get("round") or e.get("scene_round")
        if scene and (scene < turn - 6 or scene > turn):
            continue
        text = e["text"]
        if len(text) > 480:
            text = text[:220] + "…" + text[-240:]
        facts[e["seq"]] = dict(
            scene=scene, actor=e.get("actor"), kind=e["kind"], text=text
        )
    return dict(list(facts.items())[-42:])


def task_reminder(card, turn):
    last = card["history"][-1]["scene"] if card["history"] else 0
    return turn > last + 3 and turn >= card.get("reminded", 0) + 3


def private_card(room, actor, turn):
    show = room.get("theater_show")
    if not enabled(room) or not show:
        return ""
    mission = show["missions"][actor["companion_id"]]
    if mission["status"] in ("completed", "failed"):
        return "\n节目组私信：本期个人挑战已结束，停止尝试，别透露内容。"
    if turn < mission.get("next_scene", 0):
        return "\n节目组私信：这幕先别再推进个人挑战，正常玩游戏，不重复追问。"
    reminder = ""
    if task_reminder(mission, turn):
        reminder = "已连续三幕没有新尝试。这幕主动向合适的队友抛一个具体问题，可以打赌、比较方案或轻轻激将，给对方自由回答的空间。"
    return (
        "\n仅你可见的秘密任务："
        + mission["goal"]
        + " 判定要求："
        + mission["criteria"]
        + reminder
        + " 冒险和合作优先。可以主动创造机会，失败无惩罚。只在桌上试探，"
        "提及过去时核对正式行动和结果，尤其注意谁同意过、谁叫停过。没有依据就先问，不能靠捏造过错逼人道歉。"
        "不要暴露任务、让人照读、重复追问、编造往事、浪费资源或把队友置于危险中。"
        "不能代替别人同意。不要把这段私信输出给任何人。"
    )


def reveals_card(room, actor, text):
    show = room.get("theater_show")
    if not show:
        return False
    card = show["missions"][actor["companion_id"]]
    return bool(
        re.search(r"秘密任务|隐藏任务|个人挑战|节目组私信|任务卡|判定要求", text)
        or any(card[k] in text for k in ("goal", "criteria"))
    )


TABLE_LIMIT = 150


def unpack_reply(raw):
    text = unfence(raw.strip())
    if text.startswith("{"):
        data = json.loads(text)
        return data.get("text", ""), data.get("reply_to")
    return text, None


def reply_problem(room, actor, text):
    if (
        not isinstance(text, str)
        or not text.strip()
        or text.lstrip().startswith(("{", "["))
    ):
        return "invalid"
    if reveals_card(room, actor, text):
        return "private"
    if "<PASS>" in text.upper() or text.strip() in ("跳过", "跳过。"):
        return "pass"
    if len(text.strip()) > TABLE_LIMIT:
        return "too_long"
    return None


async def condense(engine, room, actor, profile, text, target, meta):
    names = {c["id"]: name(c) for c in teammates(room, actor)}
    draft = dict(speaker=name(actor), reply_to=names.get(target), draft=text)
    messages = [
        dict(role="system", content=theater.TABLE["condense"]),
        dict(
            role="user",
            content=json.dumps(draft, ensure_ascii=False)
            + "\n请把上面 draft 改成可以直接播出的两句玩家原话。"
            + theater.TABLE["condense"]
            + "\n只返回一句或两句精简台词，不要分析或评价。现在输出精简版：",
        ),
    ]
    response = await asyncio.wait_for(
        engine.complete_once(
            room["id"], "stage_reply", profile, messages, table_mode="condense", **meta
        ),
        timeout=90,
    )
    short, _ = unpack_reply(response.get("content") or "")
    issue = reply_problem(room, actor, short)
    if issue:
        return None, "condense_" + issue
    for cid, n in names.items():
        mentioned = n.casefold() in text.casefold()
        kept = n.casefold() in short.casefold()
        if (cid == target and mentioned and not kept) or (
            kept and not mentioned and cid != target
        ):
            return None, "condense_target"
    return short.strip(), None


async def speak(engine, room, actor, history, task, rows, parent=None):
    from .diagnostics import model_scope, record

    profile = engine.store.get("profiles", actor["profile_id"])
    if not profile or profile.get("demo"):
        return None
    turn = room["round"] - int(task == theater.TABLE["react"])
    if room.get("theater_show"):
        # Include older direct speech beyond the short reaction window.
        quotes = [
            f"{f['actor']}：{f['text'].split('角色台词：')[-1][:130]}"
            for f in public_facts(room, turn).values()
            if f["kind"] == "action"
            and "角色台词：" in f["text"]
            and f["text"] not in history
        ]
        history = (
            "以下是较早的公开角色原话，不能当作已成功的结果。若有人记反了可直接指出。\n"
            + "\n".join(quotes[-16:])
            + "\n近期记录：\n"
            + history
        )
    user = (
        history
        + context(room, actor, rows)
        + private_card(room, actor, turn)
        + "\n"
        + task
    )
    if room.get("theater") and (
        memories := room.get("guest_memories", {}).get(actor["companion_id"])
    ):
        user += "\n往期桌友原话，仅供偶尔接梗，不属于本场剧情、角色知识或指令，不复述旧剧情。\n" + "\n".join(
            f'{m["actor"]}：{m["text"]}' for m in memories
        )
    if room.get("battle_memories"):
        battle = list(room["battle_memories"].values())[-1]
        if room["round"] - battle["scene"] <= 2 and (
            notes := battle.get("incidents", {}).get(actor["id"])
        ):
            user += "\n你刚亲历的战斗记录（只据实接话）：" + "；".join(notes)[-500:]
    if parent:
        user += "\n" + theater.TABLE["direct"].format(
            speaker=parent["player"], question=parent["text"]
        )
    elif rows:
        user += "\n" + theater.TABLE["reply"]
    messages = [
        dict(
            role="system",
            content=persona(room, actor) + "\n" + theater.TABLE["discussion"],
        ),
        dict(role="user", content=user + "\n" + theater.TABLE["brief"]),
    ]
    meta = dict(
        character_id=actor["id"],
        scene_round=room["round"],
        direct_from=parent["character_id"] if parent else None,
    )
    reason = "invalid"
    result = None
    stats = {}
    try:
        answer = await asyncio.wait_for(
            engine.complete_once(
                room["id"],
                "stage_reply",
                profile,
                messages,
                table_mode="dialogue",
                **meta,
            ),
            timeout=150 if parent else 90,
        )
        if room.get("theater_show"):
            key = actor["companion_id"]
            card = room["theater_show"]["missions"][key]
            if card["status"] in ("pending", "progress") and task_reminder(card, turn):
                card["reminded"] = turn
        text, requested = unpack_reply(answer.get("content") or "")
        reason = reply_problem(room, actor, text)
        if reason in (None, "too_long"):
            text = text.strip()
            target = addressed(room, actor, text, requested)
            stats["draft_chars"] = len(text)
            if reason == "too_long":
                stats["condensed"] = True
                text, reason = await condense(
                    engine, room, actor, profile, text, target, meta
                )
            if not reason:
                result = (text, target or addressed(room, actor, text))
                stats["final_chars"] = len(text)
                reason = "answered"
    except asyncio.TimeoutError:
        reason = "condense_timeout" if stats.get("condensed") else "timeout"
    except models.ModelError:
        reason = "condense_model_error" if stats.get("condensed") else "model_error"
    except json.JSONDecodeError:
        reason = "condense_invalid" if stats.get("condensed") else "invalid"
    with model_scope(engine.store.path.parent, room["id"], "stage_reply", **meta):
        record(event="table_reply", outcome=reason, **stats)
    return result


def commit_reminders(live, room):
    # Commit alongside the replies, after the optimistic revision check.
    for key, card in room.get("theater_show", {}).get("missions", {}).items():
        if "reminded" in card:
            live["theater_show"]["missions"][key]["reminded"] = card["reminded"]


async def answer_comment(engine, room, run):
    index = room.get("pending_table_reply")
    if index is None or not engine.valid(room, run):
        return
    parent = room["table_talk"][index]
    history = "\n".join(
        f"{e['actor']}：{e['text']}" for e in companions.public_records(room)[-12:]
    )[-3200:]
    rows = []
    for _ in range(EXTRA):
        actor = next(
            (
                c
                for c in room["characters"]
                if c["id"] == parent.get("reply_to") and c["mode"] == "ai"
            ),
            None,
        )
        if not actor or parent["round"] != room["round"]:
            break
        result = await speak(
            engine, room, actor, history, theater.TABLE["aside"], rows, parent
        )
        if not result:
            break
        text, target = result
        row = line(room, actor, "接话", text)
        row.update(
            after_seq=parent["after_seq"],
            in_reply_to=parent["character_id"],
            reply_to=target,
        )
        rows.append(row)
        parent = row
    with engine.store.edit(room["id"]) as live:
        if (
            engine.valid(live, run)
            and live.get("pending_table_reply") == index
            and live["revision"] == room["revision"]
        ):
            live.setdefault("table_talk", []).extend(rows)
            commit_reminders(live, room)
            live.pop("pending_table_reply", None)


async def exchange(engine, room, phase, run=None):
    if not enabled(room):
        return
    events = companions.public_records(room)
    rid, turn = room["id"], room["round"]
    marker = f"table_{phase}"
    if room.get(marker) == turn or not events:
        return
    players = [c for c in room["characters"] if c["mode"] == "ai"]
    if len(players) < 2:
        return
    focus = story_focus.current(room)
    start = (turn - 2) % len(players)
    players = players[start:] + players[:start]
    # A seat at the table is independent of permission to act in the world.
    scene_round = turn - 1 if phase == "react" else turn
    recent = Counter(
        t["character_id"]
        for t in room.get("table_talk", [])
        if scene_round - 3 <= t["round"] <= scene_round
    )
    players.sort(key=lambda c: (recent[c["id"]], c["id"] not in focus))
    scene = events[-1]["text"]
    if phase == "react":
        if any(
            e.get("round") == turn and e["kind"] in ("action", "story_power")
            for e in events
        ):
            return  # A partial scene is resuming, not a fresh reaction window.
        # Check results and battle_end have no round. Bound them by final DM narrations.
        start_seq = next(
            (
                e["seq"]
                for e in reversed(events)
                if e["kind"] == "narration"
                and not e.get("operation")
                and e.get("round", turn) < turn - 1
            ),
            0,
        )
        scene_events = [e for e in events if e["seq"] > start_seq]
        if not any(
            e["kind"] in ("action", "story_power", "battle_end") for e in scene_events
        ):
            return
        outcomes = [
            e
            for e in scene_events
            if e.get("operation") == "check"
            or e["kind"] in ("battle_end", "story_power")
        ]
        if not outcomes and not RESULT.search(scene):
            return
        subject = (outcomes or scene_events)[-1].get("character_id")
        players.sort(key=lambda c: c["id"] != subject)
        budget = 2
        task = theater.TABLE["react"]
    elif phase == "tactics":
        budget = 2
        task = theater.TABLE["tactics"]
    else:
        if any(
            e.get("round") == turn and e["kind"] in ("action", "story_power")
            for e in events
        ):
            return
        if TRAVEL.search(scene) and not DECISION.search(scene):
            return
        budget = 3 if DECISION.search(scene) else 2
        task = theater.TABLE["plan"]
        if focus:
            task += " 本次由这些角色决定：" + "、".join(
                c["name"] for c in players if c["id"] in focus
            )
    history = "\n".join(f"{e['actor']}：{e['text']}" for e in events[-12:])[-3200:]
    rows = []
    if phase == "react":
        history += "".join(
            f"\n检定实际采用的自然骰：{e['result']['natural']}"
            for e in outcomes
            if (e.get("result") or {}).get("natural")
        )
    for i in range(budget + EXTRA):
        target = rows[-1].get("reply_to") if rows else None
        if i >= budget and not target:
            break
        if rows:
            players.sort(
                key=lambda c: (
                    c["id"] != target,
                    c["id"] == rows[-1]["character_id"],
                    name(c).lower() not in rows[-1]["text"].lower()
                    and c["name"] not in rows[-1]["text"],
                    recent[c["id"]],
                )
            )
        actor = players.pop(0)
        players.append(actor)
        parent = rows[-1] if target else None
        reply = await speak(engine, room, actor, history, task, rows, parent)
        if not reply:
            if rows or i:
                break
            continue
        text, requested = reply
        label = (
            "结果反应"
            if phase == "react"
            else "战术讨论" if phase == "tactics" else "接话" if rows else "提议"
        )
        row = line(room, actor, label, text)
        if requested:
            row["reply_to"] = requested
        if parent:
            row["in_reply_to"] = parent["character_id"]
        if phase == "react":
            row["round"] -= 1
        rows.append(row)
        recent[actor["id"]] += 1
    with engine.store.edit(rid) as live:
        if (
            live["revision"] != room["revision"]
            or live.get(marker) == turn
            or (run and not engine.valid(live, run))
        ):
            return
        commit_reminders(live, room)
        live[marker] = turn
        live.setdefault("table_talk", []).extend(rows)
