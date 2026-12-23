"""Merge player speech into the public reading copy only."""

from collections import defaultdict
from app.theater_table import name, seat


def write(store, room, status):
    path = store.path.with_name("transcript.md")
    actors = {c["id"]: name(c) for c in room["characters"]}
    lines = [
        "# " + (room.get("adventure") or {}).get("title", "剧场"),
        "",
        f"DM · {room['cast_models']['dm']}",
        "",
        " / ".join(seat(c) for c in room["characters"]),
        "",
    ]
    from .show import program

    rows = program(room)
    if rows:
        lines.extend(["## 嘉宾自我介绍", ""])
        for row in rows:
            if row["phase"] == "自我介绍":
                lines.extend([f'**{row["actor"]}**　{row["text"]}', ""])
        if any(row["phase"] == "任务卡" for row in rows):
            lines.extend(["### 秘密任务 · 观众可见，玩家各自只知道自己的任务", ""])
            lines.extend(
                f'- **{row["actor"]}**　{row["text"]}'
                for row in rows
                if row["phase"] == "任务卡"
            )
            lines.append("")
    speech = defaultdict(list)
    for t in room.get("table_talk", []):
        speech[t["after_seq"]].append(t)
    scene = None

    def section(n):
        nonlocal scene
        if n and n != scene:
            scene = n
            lines.extend([f"## 第 {n} 幕", ""])

    summaries = (
        store.battle_summaries()
        if any(e["kind"] == "battle_end" for e in room["events"])
        else {}
    )
    for e in room["events"]:
        k = e["kind"]
        check = e.get("operation") == "check"
        if (
            e["audience"] == "public"
            and e.get("operation") == "story_power_ruling"
            and e["result"].get("allowed") is False
        ):
            lines.extend([f"> **裁定理由**　{e['result']['reason']}", ""])
        if e["audience"] == "public" and (
            check
            or k
            in (
                "narration",
                "action",
                "stage_reply",
                "story_power",
                "battle",
                "battle_end",
                "battle_result",
                "reward",
                "experience",
            )
        ):
            section(e.get("round") or e.get("scene_round") or scene or 1)
            if e["seq"] in summaries:
                lines.extend([summaries[e["seq"]], ""])
            who = e["actor"]
            text = e["text"]
            if k in ("action", "story_power"):
                who = (
                    actors.get(e.get("character_id"), who)
                    + " · "
                    + ("行动" if k == "action" else "施法或能力")
                )
            elif check:
                face = (e.get("result") or {}).get("natural")
                who = "检定" + (f" · 自然 {face}" if face else "")
            rp = e.get("roleplay")
            if rp:
                text = text.removesuffix(f"\n角色台词：「{rp}」")
            lines.extend([f"**{who}**　{text}", ""])
            if rp:
                lines.extend([f"**{e['actor']} · 角色台词**　「{rp}」", ""])
        for row in speech[e["seq"]]:
            if row["phase"] not in ("结果反应", "战术讨论"):
                section(row["round"])
            lines.extend([f"**{row['player']} · {row['phase']}**　{row['text']}", ""])
    last = None
    for row in rows:
        if row["phase"] in ("自我介绍", "任务卡"):
            continue
        if last != row["phase"]:
            last = row["phase"]
            lines.extend(["## " + last, ""])
        label = f'第 {row["scene"]} 幕 · ' if last == "任务裁定" else ""
        subject = " 猜 " + row["subject"] if row.get("subject") else ""
        lines.extend([f'**{label}{row["actor"]}{subject}**　{row["text"]}', ""])
        for i in row["evidence"]:
            t = room["table_talk"][i - 1]
            lines.extend([f'> {t["player"]}　{t["text"]}', ""])
    lines.extend(
        [
            "---",
            "",
            dict(paused="本次试跑结束。", finished="全剧终。", running="试跑中。").get(
                status, "已保存断点。"
            ),
            "",
        ]
    )
    draft = path.with_suffix(".md.tmp")
    draft.write_text("\n".join(lines))
    draft.replace(path)
