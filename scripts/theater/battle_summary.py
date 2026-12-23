"""Markdown highlights from committed, public theater frames only."""
from collections import Counter, defaultdict
import json
import zlib


def summaries(db):
    """Index by battle_end seq so a battle spanning two scenes stays together."""
    from app.combat_v2 import interface, session

    results = {}
    rounds = defaultdict(list)
    encounter = None
    for (payload,) in db.execute("SELECT payload FROM frames ORDER BY revision"):
        frame = json.loads(zlib.decompress(payload))
        board = frame.get("battle")
        if board:
            state = board["state"]
            if state["id"] != encounter:
                rounds.clear()
                encounter = state["id"]
            units = state["creatures"]
            counts = Counter(u["name"] for u in units.values())
            names = {}
            indices = Counter()
            for key, unit in units.items():
                name = unit["name"]
                indices[name] += 1
                names[key] = name if counts[name] == 1 else f"{name}（{indices[name]}）"
            number = state["round"]
            for event in board.get("events", []):
                kind = event["kind"]
                actor = event.get("actor_id")
                target = event.get("target")
                who = names.get(actor, "战场")
                whom = names.get(target, "目标")
                if kind == "turn_started":
                    number = event["round"]
                elif kind == "action_used" and event["action_id"] != "core.move":
                    action = interface.rule_name(session.engine().registry, event["action_id"], fallback="行动")
                    add(rounds[number], who, action)
                elif kind == "decision" and event.get("accepted"):
                    key = event["rule_id"]
                    if key.endswith((".choose", ".hit_maneuver")):
                        continue
                    ability = interface.rule_name(session.engine().registry, key, fallback="")
                    if ability:
                        add(rounds[number], names.get(event.get("owner"), who), ability.split(" · ")[0])
                elif kind == "final_miss":
                    add(rounds[number], who, f"未命中{whom}")
                elif kind == "final_hit" and event.get("critical"):
                    add(rounds[number], who, f"重击{whom}")
                elif kind == "damage":
                    note = f"对{whom}造成 {event['amount']} 点伤害"
                    if units.get(target, {}).get("hp") == 0 and event.get("hp_lost", 0):
                        note += "（倒下）"
                    add(rounds[number], who, note)
                elif kind == "prone":
                    add(rounds[number], who, f"{whom}倒地")
                elif kind in ("heal", "healing") and "amount" in event:
                    add(rounds[number], who, f"{whom}恢复 {event['amount']} HP")
        for e in frame["events"]:
            if e["kind"] != "battle_end" or not rounds:
                continue
            lines = ["### 战斗过程摘要", ""]
            for n, actions in rounds.items():
                lines.extend([f"**第 {n} 轮**", ""])
                for who, parts in actions:
                    lines.append(f"- **{who}**　" + "，".join(parts) + "。")
                lines.append("")
            results[e["seq"]] = "\n".join(lines) + "\n"
            rounds.clear()
    return results


def add(actions, actor, text):
    # The attacker's damage may arrive in a later response to a reaction window.
    if not actions or actions[-1][0] != actor:
        actions.append([actor, []])
    actions[-1][1].append(text)
