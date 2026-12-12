"""Optional presentation cues on public dialogue, never separate game events."""
import hashlib
import re

from . import module_portraits

ROLES = {
    "innkeeper": "中年胡须男店主",
    "guard": "年轻男卫兵",
    "scholar": "白须老学者",
    "server": "女侍者",
    "merchant": "红发女商人",
    "healer": "金发女草药师",
}

GUIDANCE = (
    "\n在场且外观相符的 NPC 直接说话时，将对白独占一行，行首加 [[npc:立绘ID|公开称呼]]，"
    "例如 [[npc:guard|城门卫兵]]“请出示通行证。” 同一人沿用同一立绘。仅使用玩家已知称呼，"
    "不暴露秘密身份。旁白、转述、队员、无匹配的临时路人不加标记，不为展示立绘改变剧情。可选 ID："
    + "、".join(f"{key}={label}" for key, label in ROLES.items())
)
GENERATION_GUIDANCE = (
    "\n重要且预计反复登场的具名 NPC 在场直接发言时，优先用 [[npc:unique|公开姓名|可见外貌]]“对白”。"
    "首次用简短的中文描述可见年龄、种族、面容、发型和日常衣着，限 100 字。不得写秘密身份、剧情、背景或指令。"
    "以后同一人沿用首次姓名，简写 [[npc:unique|公开姓名]]。每幕至多新画两人。"
    "临时路人仍用通用立绘。仅被提起、书信、回忆、尚未露面或没有公开姓名的角色不用专属立绘。"
)

# Public visual details only. Different translations share an identity.
MINE = [
    (("甘德伦", "甘德伦寻岩者", "gundren", "gundrenrockseeker"),
     "成年男性矮人矿工，敦实宽肩，浓密的栗色编辫胡须，神情热忱，厚呢旅行斗篷和旧皮马甲"),
    (("西尔达", "修达", "修达霍温特", "西尔达霍温特", "西尔达霍尔温特", "西尔达霍温特尔", "sildar", "sildarhallwinter"),
     "约五十岁人类男性老兵，鬓发灰白，短须，面容坚毅和善，蓝灰色旅行披肩和皮质束带"),
    (("巴森", "艾尔玛巴森", "埃尔玛巴森", "埃尔马巴森", "barthen", "elmarbarthen"),
     "五十多岁的瘦削秃顶人类男店主，两鬓稀疏，笑纹明显，友善温和，亚麻衬衫和棕色围裙"),
]


def identity(room, name):
    key = re.sub(r"[ ·•’'\-]", "", name.casefold())
    module = (room.get("adventure") or {}).get("collection_id", "")
    if module == "lost-mine-of-phandelver":
        for aliases, look in MINE:
            if key in aliases:
                return aliases[0], look
    return key, ""


def portraits(room):
    registry = {}
    for event in room.get("events", []):
        if event.get("kind") != "narration" or event.get("audience") != "public":
            continue
        rows = event.get("npc_lines")
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            name, look, digest = (row.get(k) for k in ("name", "appearance", "art_key"))
            if (isinstance(name, str) and isinstance(look, str) and isinstance(digest, str)
                    and 4 <= len(look) <= 120 and len(name) <= 40
                    and re.fullmatch(r"[0-9a-f]{32}", digest)):
                registry.setdefault(identity(room, name)[0], row)
    return registry


def guidance(room):
    generic = COC_GUIDANCE if room.get("ruleset") == "coc7" else GUIDANCE
    people = module_portraits.catalog(room)
    if people:
        return generic + module_portraits.guidance(people)
    if room.get("ruleset") == "coc7":
        return generic
    names = [row["name"] for row in portraits(room).values()]
    text = GUIDANCE + GENERATION_GUIDANCE
    if (room.get("adventure") or {}).get("collection_id") == "lost-mine-of-phandelver":
        text += "甘德伦、修达（西尔达）、巴森已有外貌模板，首次说话也可用 unique 简写。"
    if names:
        text += "已登记的公开姓名：" + "、".join(names[-40:])
    return text


COC_ROLES = {
    "bartender": "中年男酒保", "porter": "年轻男旅馆门童", "priest": "年长神父",
    "nurse": "女护士", "librarian": "中年女图书管理员", "waitress": "餐厅女侍者",
    "sailor": "老水手", "constable": "中年男警官", "butler": "年长男管家",
    "landlady": "年长女房东", "socialite": "金发社交名媛", "secretary": "女秘书",
}
COC_GUIDANCE = (
    "\n仅在最终公开叙述里，在场且外观相符的 NPC 直接说话时，将对白独占一行，行首加 [[npc:立绘ID|公开称呼]]。"
    "例如 [[npc:librarian|管理员]]“闭馆前请把书还到柜台。” 同一人沿用同一立绘。"
    "称呼和立绘均限全队已知的外表与身份，不泄露伪装或秘密。旁白、转述、调查员、私有线索、"
    "工具参数及无匹配人物不加标记，不为展示立绘改变剧情。可选 ID："
    + "、".join(f"{key}={label}" for key, label in COC_ROLES.items())
)

CUE = re.compile(r"\[\[npc:([^\]\n]*)\]\]", re.I)


def dialogue(text, roles=ROLES, *, room=None):
    lines, cues = [], []
    people = module_portraits.catalog(room) if room and CUE.search(text) else {}
    custom = not people and room and room.get("ruleset") == "dnd2024" and roles is ROLES and not room.get("battle_lab")
    registry = portraits(room) if custom and CUE.search(text) else {}
    remaining = 2
    for line in text.split("\n"):
        match = CUE.match(line.lstrip())
        clean = CUE.sub("", line)
        if match:
            clean = clean.strip()
            role, _, name = match[1].partition("|")
            role = role.strip()
            name, _, look = name.partition("|")
            name = name.strip()
            if clean and re.fullmatch(r"[\w .·•’'\-]{1,40}", name):
                cue = dict(line=len(lines), portrait=role, name=name)
                if people and (role in roles or role == "unique" or role.startswith("cast-")):
                    hit = module_portraits.match(people, role, name)
                    if hit:
                        # Keep the actual identity and alternative names out of the player view.
                        cue.update(portrait=role if role in roles else "unique",
                                   art_key=hit[0], module_art=room["adventure"]["collection_id"])
                        cues.append(cue)
                        lines.append(clean)
                        continue
                if custom and (role == "unique" or role in roles):
                    key, preset = identity(room, name)
                    old = registry.get(key)
                    if old:
                        cue.update(art_key=old["art_key"], appearance=old.get("appearance", ""))
                    elif key and remaining and (preset or role == "unique" and 4 <= len(look.strip()) <= 120):
                        appearance = preset or look.strip()
                        digest = hashlib.sha256(f"npc-v1:{key}:{appearance}".encode()).hexdigest()[:32]
                        cue.update(art_key=digest, appearance=appearance)
                        registry[key] = cue
                        remaining -= 1
                if role in roles or (custom and role == "unique"):
                    cues.append(cue)
        lines.append(clean)
    return "\n".join(lines), ({"npc_lines": cues} if cues else {})
