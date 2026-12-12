"""Optional presentation cues on public D&D dialogue, never separate game events."""
import re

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
    "不暴露秘密身份。旁白、转述、队员、无匹配人物不加标记，不为展示立绘改变剧情。可选 ID："
    + "、".join(f"{key}={label}" for key, label in ROLES.items())
)
CUE = re.compile(r"\[\[npc:([^\]\n]*)\]\]", re.I)


def dialogue(text):
    lines, cues = [], []
    for line in text.split("\n"):
        match = CUE.match(line.lstrip())
        clean = CUE.sub("", line)
        if match:
            clean = clean.strip()
            role, _, name = match[1].partition("|")
            name = name.strip()
            if clean and role.strip() in ROLES and re.fullmatch(r"[\w ·•’'\-]{1,24}", name):
                cues.append(dict(line=len(lines), portrait=role.strip(), name=name))
        lines.append(clean)
    return "\n".join(lines), ({"npc_lines": cues} if cues else {})
