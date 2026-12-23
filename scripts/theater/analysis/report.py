"""Reading copies link every candidate to the unabridged evidence."""

import json
from pathlib import Path
from tempfile import NamedTemporaryFile


def write(path, text):
    with NamedTemporaryFile(
        "w", dir=path.parent, encoding="utf-8", delete=False
    ) as tmp:
        tmp.write(text)
    Path(tmp.name).replace(path)


def dump(path, data):
    if path.suffix == ".jsonl":
        write(path, "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in data))
    else:
        write(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def report(rows, story, stats, clips, dropped, editor):
    by_id = {r["id"]: r for r in rows}
    kinds = dict(
        action="行动",
        narration="DM",
        battle_frame="战斗",
        story_power="能力声明",
        rules="裁定",
        stage_reply="即兴发言",
        battle_end="战果",
        experience="经验",
    )
    labels = dict(callback="跨幕呼应", interaction="互动", turn="转折", contrast="反差")
    talks = sum(sum(s["phases"].values()) for s in stats.values())
    automatic = [c for c in clips if c["origin"] == "server" and c["type"] != "mission"]
    picks = [c for c in clips if c["origin"] == "editor"]

    def link(key):
        return f"[{key}](evidence.md#{key.lower()})"

    def who(r):
        return r.get("phase") or kinds.get(r["kind"], r["kind"])

    evidence = [
        "# 公开素材索引",
        "",
        "E 为公开事件，T 为桌上发言，B 为战斗帧。战斗行是结算摘要，原始坐标、数值和指令保存在 battles.jsonl。",
        "",
    ]
    for r in rows:
        evidence += [
            f'<a id="{r["id"].lower()}"></a>',
            "",
            f'### {r["id"]} · 第 {r["scene"]} 幕 · {who(r)} {r.get("actor","")} · 修订 {r["revision"]}',
            "",
            r.get("text") or "战场状态更新",
            "",
        ]
        if r.get("roleplay"):
            evidence += [f'角色台词　「{r["roleplay"]}」', ""]
    lines = [
        "# 剧场素材审片单",
        "",
        f"{len(story)} 幕 · {talks} 条桌上发言 · {len(picks)} 组编辑候选 · {len(automatic)} 条规则标记",
        "",
        "点击编号查看原文或战斗摘要。编辑判断仅供选材，规则标记来自实际结算。",
        "",
    ]
    program = [r for r in rows if r["kind"] == "program"]
    if program:
        lines += ["## 嘉宾与个人挑战", ""]
        for r in program:
            text = r["text"]
            subject = " 猜 " + r["subject"] if r.get("subject") else ""
            lines.append(
                f'- {link(r["id"])} **{r["actor"]}{subject} · {r["phase"]}**　{text}　'
                + " ".join(link(ref) for ref in r["refs"])
            )
        lines.append("")
    if not talks and not program:
        lines += [
            "旧版记录没有独立的桌上交流，保留角色名。发言和采纳次数不作比较。",
            "",
        ]
    if editor:
        lines += [f"编辑模型　{editor}　·　未通过引用或格式检查 {len(dropped)} 条", ""]
    steps = [r for r in rows if r.get("fallback")]
    if steps:
        lines += [
            "**接管提示**　下列战斗帧由服务器代操作，已从自主表现统计中排除。 "
            + " ".join(link(r["id"]) for r in steps),
            "",
        ]
    lines += [
        "## 嘉宾表现",
        "",
        "| 玩家 | 桌上发言 | 提议 | 接话 | 结果反应 | 正式行动 | 叙事检定成功/次数 | 对敌扣血 | 承伤 | 治疗 | 击倒 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for s in stats.values():
        p, c = s["phases"], s["counters"]
        talk = (
            [sum(p.values()), p["提议"], p["接话"], p["结果反应"]]
            if talks
            else ["—"] * 4
        )
        values = [
            s["name"],
            *talk,
            c["action"] + c["story_power"],
            f'{c["success"]}/{c["checks"]}' if c["checks"] else "—",
            c["damage"],
            c["taken"],
            c["healing"],
            c["downs"],
        ]
        lines.append("| " + " | ".join(map(str, values)) + " |")
    lines += [
        "",
        "正式行动含剧情能力声明，未通过也计一次。对敌扣血按实际损失 HP 计算，治疗取结算量。桌上发言总数还包括玩家发言和战术讨论。",
        "",
    ]
    for s in stats.values():
        if s["adopted"]:
            lines += [
                f'**{s["name"]}** 的建议被队友采纳的候选证据　'
                + "　".join(link(a) + " → " + link(b) for a, b in s["adopted"]),
                "",
            ]
    if picks:
        lines += ["## 值得剪在一起的片段", ""]
        for c in sorted(picks, key=lambda x: -x["importance"]):
            lines += [
                f'### {c["title"]}',
                "",
                f'第 {c["start"]} 至 {c["end"]} 幕 · {labels[c["type"]]} · 推荐度 {c["importance"]}/5',
                "",
                c["why"],
                "",
            ]
            for ref in c["refs"]:
                r = by_id[ref]
                text = r.get("text", "").replace("\n", " ")
                excerpt = text if len(text) <= 100 else text[:98] + "…"
                lines.append(
                    f'- {link(ref)} 第 {r["scene"]} 幕 · {r.get("actor","")} {who(r)}　{excerpt}'
                )
            lines.append("")
    lines += ["## 服务器记录的候选片段", ""]
    for c in automatic:
        span = (
            str(c["start"]) if c["start"] == c["end"] else f'{c["start"]} 至 {c["end"]}'
        )
        lines.append(
            f'- 第 {span} 幕 · **{c["title"]}**　{c["why"]}　'
            + " ".join(map(link, c["refs"]))
        )
    return "\n".join(lines) + "\n", "\n".join(evidence)
