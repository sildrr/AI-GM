"""Optional D20 choices for narrative checks, recorded by the rule journal."""

from contextvars import ContextVar
from types import SimpleNamespace

from . import party_resources, rule_decisions, rules

current = ContextVar("story_check_command", default=None)
BARD_DIE = "story_bardic_inspiration"
LUCKY = "feat.lucky"
WIND = "second_wind"


def inspiration_die(c):
    return 6 + 2 * sum(c["dnd"]["level"] >= level for level in (5, 10, 15))


def held_die(room, c):
    return next((effect for effect in c["dnd"]["effects"] if effect.get("type") == BARD_DIE
                 and effect["expires_hours"] > room.get("elapsed_hours", 0)), None)


def portent_owners(room, subject, command):
    observers = command.get("visible_to")
    visible = set(identifier for identifier in observers if isinstance(identifier, str)) if isinstance(observers, list) else set()
    for caster in room["characters"]:
        s = caster.get("dnd")
        can_observe = caster is subject or (caster["id"] in visible and "blinded" not in caster["conditions"])
        if (s and can_observe and caster["hp"] and not s["death"]["dead"]
                and "unconscious" not in caster["conditions"]
                and s["class_id"] == "wizard" and s["level"] >= 3
                and s.get("subclass") == "diviner" and s.get("wizard_portent")):
            yield caster


def has_choice(room, c, command):
    s = c["dnd"]
    return (
        bool(list(portent_owners(room, c, command)))
        or party_resources.left(c, LUCKY) > 0
        or s["heroic_inspiration"] or held_die(room, c) is not None
        or (command.get("kind", "check") == "check" and s["class_id"] == "fighter"
            and s["level"] >= 2 and s["resources"].get(WIND, 0) > 0)
    )


def choice(room, actor, key, name, *, values=None, labels=None, result=None, phase="before_roll"):
    return rule_decisions.offer(
        room, actor, SimpleNamespace(id="story-check." + key, name=name),
        key=key + ":" + actor["id"], choices=values, choice_labels=labels,
        information=phase, event={"result": result} if result is not None else None,
    )


def before(room, c, command, advantage):
    for caster in portent_owners(room, c, command):
        dice = caster["dnd"]["wizard_portent"]
        values = {str(index): f"使用预兆 {face}" for index, face in enumerate(dice)}
        answer = choice(room, caster, "portent", "预兆 · 替换 " + c["name"] + " 的 d20",
                        values=[*values, "decline"], labels=values)
        if answer["accepted"]:
            return dice.pop(int(answer["choice"])), advantage
    if not advantage and party_resources.left(c, LUCKY) and choice(
        room, c, "lucky", "幸运 · 消耗 1 点获得优势",
    )["accepted"]:
        party_resources.spend(c, LUCKY)
        advantage = True
    return None, advantage


def stealth_bonus(room, c, command, skill):
    if skill != "stealth" or command.get("kind", "check") != "check":
        return 0
    for caster in room["characters"]:
        concentration = (caster.get("dnd") or {}).get("concentration") or {}
        if (concentration.get("spell") == "pass-without-trace"
                and concentration.get("expires_hours", 0) > room.get("elapsed_hours", 0)
                and c["id"] in concentration.get("story_recipients", [])
                and (caster is c or command.get("pass_without_trace") is True)):
            return 10
    return 0


def reroll(room, c, raw, *, advantage, disadvantage):
    if not c["dnd"]["heroic_inspiration"] or not raw["rolls"]:
        return raw
    faces = [group[0] for group in raw["rolls"]]
    values = {str(index): f"重掷第 {index + 1} 枚 d20（{face}）" for index, face in enumerate(faces)}
    answer = choice(room, c, "heroic-inspiration", "英勇激励 · 重掷一枚 d20",
                    values=[*values, "decline"], labels=values,
                    result={"natural": raw["total"], "rolls": raw["rolls"]}, phase="after_roll")
    if not answer["accepted"]:
        return raw
    c["dnd"]["heroic_inspiration"] = False
    faces[int(answer["choice"])] = rules.roll("d20")["total"]
    return {**raw, "rolls": [[face] for face in faces],
            "total": min(faces) if disadvantage and not advantage else max(faces),
            "original_natural": raw["total"], "original_rolls": raw["rolls"]}


def after(room, c, kind, result):
    if result["success"]:
        return
    applied = []
    die = held_die(room, c)
    if die and choice(room, c, "bardic-inspiration", "诗人激励 · 加一枚激励骰",
                      result=result, phase="after_result")["accepted"]:
        c["dnd"]["effects"].remove(die)
        applied.append({"name": "诗人激励", "roll": rules.roll(f"d{die['die']}")})
    total = result["total"] + sum(row["roll"]["total"] for row in applied)
    s = c["dnd"]
    if (total < result["dc"] and kind == "check" and s["class_id"] == "fighter"
            and s["level"] >= 2 and s["resources"].get(WIND, 0) > 0 and choice(
                room, c, "tactical-mind", "战术思维 · 加 1d10（成功才消耗回气）",
                result=result | {"total": total}, phase="after_result",
            )["accepted"]):
        roll = rules.roll("d10")
        applied.append({"name": "战术思维", "roll": roll})
        total += roll["total"]
        if total >= result["dc"]:
            s["resources"][WIND] -= 1
    if applied:
        result.update(check_adjustments=applied, original_total=result["total"],
                      total=total, success=total >= result["dc"])
