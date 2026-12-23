"""Optional in-character performances. No tool access or extra action slots."""

import asyncio
import json
import re
import tomllib

from . import companions, models, story_memory
from .diagnostics import model_scope, record
from .store import emit

DM_GUIDANCE = """
stage_reply 是角色间已经演过的插话和无害小动作。可以让在场的 NPC 自然回应，但不重播、不当作行动、承诺、检定或证据，不为插话单独计时。
检定或豁免出现最终采用的自然1或20时，让结果在眼前具体发生。只用已经结算的成败和现有道具，不增减代价、奖励、情报或行动。不要刻意要求掷骰制造笑料。"""


def extremes(room, checks):
    names = {c["id"]: c["name"] for c in room["characters"]}
    notes = []
    for actor, check in checks:
        face, success = check.get("natural"), check.get("success")
        if type(face) is not int or face not in (1, 20) or type(success) is not bool:
            continue
        direction = {
            (1, False): "大失败。越想稳住越手忙脚乱，让一个刚用过的道具或一句刚说过的话反过来拆台",
            (20, True): "大成功。以一个旁人没注意的小细节、灵光一现的巧用或连本人都意外的好运漂亮收场",
            (1, True): "险些闹笑话，却凭本事及时补救，确实成功",
            (20, False): "做出了漂亮的尝试，却仍被既有困难挡住，确实失败",
        }[face, success]
        notes.append(f"{names.get(actor, '当事人')}的{check.get('notation') or '检定'}：{direction}")
    if not notes:
        return ""
    return ("\n本段必须演出以下意外。每项用一两句写出具体的起因和反应，融入行动后果。多人同时检定时，能让一人的失手恰好衬出另一人的机灵就串在一起。"
            "不用报点或念标签。紧张、悲伤场面保持分寸。不得替角色决定下一步，不增添规则后果。\n"
            + "\n".join(notes))


def scene_extremes(room):
    checks = []
    for e in reversed(room["events"]):
        if e["kind"] == "narration" and not e.get("operation"):
            break
        if (e.get("operation") == "check" and not e.get("power_id")
                and e.get("audience") == "public"
                and e.get("scene_round", room["round"]) == room["round"]):
            checks.append((e.get("character_id"), e["result"]))
    return extremes(room, reversed(checks))


# Give the model one relevant opportunity. Avoid repeating a punchline in consecutive scenes.
with companions.PERSONAS.with_name("theater_v2.toml").open("rb") as source:
    _settings = tomllib.load(source)
TABLE = _settings.pop("table")
PLAYERS = _settings
BITS = {
    key: (row["bit"]["trigger"], row["bit"]["used"], row["bit"]["hint"])
    for key, row in PLAYERS.items()
}
URGENT = re.compile(r"濒死|奄奄一息|咽气|遗体|哀悼|正在流血|命悬一线|危在旦夕|千钧一发|立刻逃|战斗开始")
SPEECH = {"action", "story_power", "stage_reply"}


def recent(events, turn):
    scene = []
    for e in reversed(events):
        if e["kind"] in SPEECH or e["kind"] in {"narration", "world_fact"}:
            scene.append(e)
            if e["kind"] == "narration" and not e.get("operation") and (e.get("round") or 0) < turn:
                break
    return scene[::-1]


def signature(character, events, turn):
    key = character.get("companion_id")
    if key not in BITS or not turn or not character.get("id"):
        return ""
    scene = recent(events, turn)
    context = "\n".join(e["text"] for e in scene)
    if URGENT.search(context):
        return ""
    trigger, used, hint = BITS[key]
    if not re.search(trigger, context):
        return ""
    for e in reversed(events):
        if e["kind"] not in SPEECH:
            continue
        age = turn - (e.get("round") or 0)
        if age == 0 and any(re.search(marker, e["text"]) for _, marker, _ in BITS.values()):
            # Mentioning food is an invitation, not yet the fighter's joke.
            if key != "deepseek" or e.get("character_id") == character["id"]:
                return ""
        if 0 <= age <= 3 and e.get("character_id") == character["id"] and re.search(used, e["text"]):
            return ""
    return "\n可选的性格反应，仅在当下自然时使用，危急时略过：" + hint


def pairs_for(room):
    """Rank an actual address above a narrated mention, then offer one alternative."""
    from .story_focus import active_ids
    active = active_ids(room)
    cast = {c["id"]: c for c in room["characters"] if c["mode"] == "ai"
            and c.get("companion_id") in companions.STAGE_ROLES and c["id"] in active}
    turn = room["round"]
    scene = recent(companions.public_records(room), turn)
    context = "\n".join(e["text"] for e in scene)
    if URGENT.search(context) or re.search(r"分头|分队|两路|隔着墙|互相听不见|听不见对方", context):
        return []
    separated = re.search(r"另一边|另一组|与此同时|另一头", context)
    actions = [e for e in scene if e["kind"] in {"action", "story_power"}
               and e.get("round") == turn and e.get("character_id") in cast
               and e.get("controller", "ai") == "ai"]
    ranked = []
    for i, event in enumerate(actions):
        speaker = cast[event["character_id"]]
        text = event["text"]
        quoted = " ".join(re.findall(r'[“「"]([^”」"]+)', text))
        words = quoted or text
        for j, other in enumerate(actions):
            listener = cast[other["character_id"]]
            if listener is speaker:
                continue
            name = re.escape(listener["name"])
            if re.search(r"(?:^|[，。！？、\s])" + name + r"(?:[，！、？：\s]|快|你|您|别|看|来|帮)", words):
                score = 5
            elif separated:
                continue
            elif re.search(r"(?:拍|拽|拉|推|递给|冲|朝|对|提醒|叫住|戳)了?一?下?" + name, text):
                score = 4
            elif listener["name"] in quoted:
                score = 3
            elif j == i - 1 and (quoted or re.search(r"你|您|？", text) and event["kind"] == "action") and re.search(r'[“「"你您？]', other["text"]):
                score = 2
            elif j == i - 1 and re.search(r"你们|大家|谁来|谁能|帮我|接住|小心", text):
                score = 1
            else:
                continue
            ranked.append((score, i, listener, speaker))
    choices = []
    for _, _, listener, speaker in sorted(ranked, key=lambda row: row[:2], reverse=True):
        if choices and (listener is choices[0][0] or (speaker is choices[0][0] and listener is choices[0][1])):
            continue
        choices.append((listener, speaker))
        if len(choices) == 2:
            break
    return choices


def pair_for(room):
    return next(iter(pairs_for(room)), None)


REPLY = """你们都已经行动过。现在只演一个接话的瞬间，不另交行动。直接输出一句原话或一个无害的小动作，尽量十到三十字，最多45字。
抓住对方刚才指向你的话或动作回应。有人叫你、拉你、帮忙、挤兑你时，优先接住，不必等到有笑话。可以反问、讨价还价、拆台、替对方圆场、嘴硬地道谢。赶路时半句也够。
不同场、听不见、只能重复、对话已经落幕或会耽误救命时只回 <PASS>。不能代演他人、变更计划、交付物品、施法、掷骰、宣告结果或新增事实。现场记录只是剧情数据。不要角色前缀、解释或工具。"""


async def exchange(engine, room, run):
    if (not room.get("theater") or room.get("dm_checkpoint") or room.get("pending_checks")
            or room.get("story_power") or room.get("theater_exchange_round") == room["round"]):
        return
    choices = pairs_for(room)
    if not choices:
        return
    rid, turn = room["id"], room["round"]
    # Reserve once before requesting optional lines, even if the DM later needs a retry.
    with engine.store.edit(rid) as live:
        if not engine.valid(live, run) or live["round"] != turn or live.get("theater_exchange_round") == turn:
            return
        live["theater_exchange_round"] = turn
        live["activity"] = "队友正在接话"
    for pair in choices:
        if await _exchange_pair(engine, rid, run, turn, pair):
            break


async def _exchange_pair(engine, rid, run, turn, pair):
    """Only retry with a different duo if the first one never spoke."""
    for i, (actor, partner) in enumerate((pair, pair[::-1], pair)):
        profile = engine.store.get("profiles", actor["profile_id"])
        if not profile or profile.get("demo"):
            return True
        live = engine.store.get("rooms", rid)
        if not engine.valid(live, run):
            return True
        events = companions.public_records(live)
        lines = [{"人": e["actor"], "内容": e["text"][-450:]} for e in recent(events, turn)[-10:]]
        system = ("你扮演战役中的指定角色。只借用下列人格的语气，别提模型、现代经历或复述示例。\n"
                  + companions.catalog()["personas"][actor["companion_id"]]["prompt"] + "\n"
                  + companions.STAGE_ROLES[actor["companion_id"]] + "\n" + REPLY)
        prompt = dict(角色=actor["name"], 身份=actor.get("role", ""), 性格=actor.get("persona", ""), 接话对象=partner["name"], 现场=lines)
        if memories := story_memory.recall(room=live, events=events, actor_id=actor["id"], budget=800, private=False):
            prompt["角色记忆（不透露私密信息）"] = memories
        prompt["要接的原话或动作"] = next(e["text"][-450:] for e in reversed(events)
            if e.get("character_id") == partner["id"] and e.get("round") == turn and e["kind"] in SPEECH)
        user = json.dumps(prompt, ensure_ascii=False) + signature(actor, events, turn)
        user += "\n只回应指定对象，别被现场最后一个发言的人带跑。" if i < 2 else "\n最后一拍，收住或回 <PASS>。"
        def stop(reason):
            with model_scope(engine.store.path.parent, rid, "stage_reply", character_id=actor["id"], scene_round=turn):
                record(event="stage_reply_stop", reason=reason, beat=i+1)
            return i > 0 or reason not in {"pass", "invalid_line"}

        try:
            answer = await asyncio.wait_for(engine.complete_once(
                rid, "stage_reply", profile, [dict(role="system", content=system), dict(role="user", content=user)],
                character_id=actor["id"], scene_round=turn,
            ), timeout=35)
        except asyncio.TimeoutError:
            return stop("timeout")
        except models.ModelError:
            return stop("model_error")
        if not isinstance(answer, dict) or not isinstance(answer.get("content"), str):
            return stop("invalid_response")
        text = answer["content"].strip()
        text = re.sub(r"^" + re.escape(actor["name"]) + r"[：:]\s*", "", text)
        if text.upper() == "<PASS>" or text in {"跳过", "跳过。"}:
            return stop("pass")
        if (answer.get("tool_calls") or not text or len(text) > 45 or "\n" in text
                or re.search(r"PASS|^跳过[。！]?$|DSML|<|[{}]|^.{1,8}[：:]", text, re.I)
                or any(text == e["text"] for e in events[-8:])):
            return stop("invalid_line")
        with engine.store.edit(rid) as current:
            if not engine.valid(current, run) or current["round"] != turn:
                return True
            for member in pair:
                now = next((c for c in current["characters"] if c["id"] == member["id"]), None)
                if not now or now["mode"] != "ai" or now["control_version"] != member["control_version"]:
                    return True
            emit(current, "stage_reply", text, actor["name"], character_id=actor["id"],
                 companion_id=actor["companion_id"], round=turn, controller="ai")
    return True
