"""Public recording frames only. Never inspect private room state or model logs."""

import json
import sqlite3
import zlib
from collections import defaultdict
from contextlib import closing

from ..recording import fields


def frames(directory):
    path = directory.resolve() / "game.sqlite3"
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        for revision, blob in db.execute(
            "SELECT revision,payload FROM frames ORDER BY revision"
        ):
            yield dict(json.loads(zlib.decompress(blob)), revision=revision)


def extract(stream):
    rows, battles, casts = [], [], []
    people = {}
    scene, active = 1, None
    seen = set()
    speeches = []
    for f in stream:
        rev = f["revision"]
        if f.get("cast"):
            casts.append(dict(revision=rev, models=f["cast"], module=f.get("module")))
        for c in f["party"]:
            people[c["id"]] = fields(c, "id name role companion_id")
            if cls := (c.get("sheet") or {}).get("class_id"):
                people[c["id"]]["class_id"] = cls
        for entry in f.get("program", []):
            refs = [
                speeches[i - 1]
                for i in entry.get("evidence", [])
                if 1 <= i <= len(speeches)
            ]
            rows.append(dict(entry, revision=rev, refs=refs))
        talk = defaultdict(list)
        for i, t in enumerate(f.get("table_talk", [])):
            speeches.append(f"T{rev}.{i}")
            talk[t["after_seq"]].append(
                dict(
                    id=f"T{rev}.{i}",
                    revision=rev,
                    kind="table",
                    scene=(
                        active if active and t["phase"] == "战术讨论" else t["round"]
                    ),
                    recorded_scene=t["round"],
                    actor=t["player"],
                    **fields(t, "character_id phase text after_seq"),
                )
            )
        board = f.get("battle")
        fallback = any(e.get("operation") == "fallback" for e in f["events"])

        def flush_board():
            nonlocal board, active
            if not board:
                return
            state = board["state"]
            key = (state["id"], state["revision"])
            if key not in seen:
                seen.add(key)
                if board["active"] and not active:
                    active = scene
                battle = dict(
                    id=f"B{rev}",
                    scene=active or scene,
                    revision=rev,
                    encounter=state["id"],
                    round=state["round"],
                    fallback=fallback,
                    units={
                        k: fields(u, "name hp max_hp side location")
                        for k, u in state["creatures"].items()
                    },
                    events=board.get("events", []),
                    command=board.get("command"),
                )
                battles.append(battle)
                rows.append(
                    dict(
                        kind="battle_frame",
                        text=describe(battle),
                        **fields(battle, "id scene revision encounter round fallback"),
                    )
                )
            board = None

        events = f["events"]
        anchors = {e["seq"] for e in events}
        for anchor in sorted(talk.keys() - anchors):
            rows.extend(talk.pop(anchor))
        for e in events:
            if e["kind"] == "battle_end":
                flush_board()
                active = None
            scene = e.get("round") or e.get("scene_round") or scene
            seq = e["seq"]
            if e["kind"] not in {"rule_choice", "system", "error"}:
                row = dict(
                    id=f"E{seq}",
                    revision=rev,
                    scene=scene,
                    **fields(
                        e,
                        "seq kind actor text character_id companion_id operation story_location npc_lines npc_dialogue outcome encounter_id end_reason at",
                    ),
                )
                if e.get("operation") in ("check", "story_power_ruling"):
                    row["result"] = fields(
                        e.get("result") or {},
                        "natural total dc success allowed reason rolls",
                    )
                text, sep, rp = e.get("text", "").rpartition("\n角色台词：「")
                if sep and rp.endswith("」") and e["kind"] in ("action", "story_power"):
                    row.update(text=text, roleplay=rp[:-1])
                rows.append(row)
            rows.extend(talk.pop(seq, []))
        flush_board()
    if not casts:
        raise ValueError("未找到剧场嘉宾记录")
    return dict(casts=casts, players=people), rows, battles


def describe(b):
    def name(key):
        return b["units"].get(key, {}).get("name", "未知单位")

    lines = []
    for e in b["events"]:
        k = e["kind"]
        who, target = name(e.get("actor_id")), name(e.get("target"))
        if k == "action_used":
            lines.append(who + " " + e["action_id"])
        elif k == "damage":
            lines.append(f"{who}→{target} 伤害{e['amount']} 实扣{e.get('hp_lost',0)}HP")
        elif k in ("heal", "healing"):
            lines.append(f"{who}治疗{target} {e.get('amount',0)}HP")
        elif k == "decision" and e.get("accepted"):
            lines.append(name(e.get("owner")) + " " + e["rule_id"])
        elif k in ("final_hit", "final_miss"):
            lines.append(
                f"{who}对{target} 自然{e.get('natural')} "
                + ("命中" if k == "final_hit" else "未命中")
            )
    return ("服务器接管 " if b["fallback"] else "") + "，".join(lines)
