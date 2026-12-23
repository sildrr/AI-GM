"""Private battle recollections, separate from the GM's combat state and public feed."""
from typing import Annotated, Literal
from pydantic import Field
from .rule_contract import Contract


class Observation(Contract):
    name: str = Field(max_length=100)
    status: Literal["死亡", "撤退", "倒下", "仍在场", "曾交战"]
    actions: list[Literal["我反击", "我攻击未中", "我攻击命中", "我造成伤害"]] = Field(default_factory=list, max_length=4)
    finisher: str = Field(default="", max_length=100)


Incident = Annotated[str, Field(max_length=220)]
PartyIncidents = dict[str, Annotated[list[Incident], Field(max_length=10)]]


class Recollection(Contract):
    seq: int = Field(ge=1)
    scene: int = Field(ge=1)
    location: str = Field(max_length=160)
    witnesses: dict[str, dict[str, Observation]]
    incidents: PartyIncidents = Field(default_factory=dict)


def party_events(room, state, events):
    """Keep personal accounts of party injuries and aid, including a knockout blow."""
    from .combat_v2.geometry import sees_creature
    data = room["combat_v2"]
    party = {c["id"] for c in room["characters"]}
    before = data.get("state", {}).get("creatures", {})
    for event in events:
        kind = event["kind"]
        if kind not in ("damage", "stabilized", "heal", "healing") or event.get("target") not in party:
            continue
        target = state.creatures.get(event["target"])
        source = state.creatures.get(event.get("actor_id"))
        if not target or not source or source is target:
            continue
        if kind == "damage":
            lost = event.get("hp_lost", 0)
            if not lost:
                continue
            cause = "的灵体卫士" if ":guardian:" in (event.get("attack_id") or "") else ""
            what = f"{cause}使{target.name}损失{lost}HP" + ("并倒地" if not target.hp else "")
        elif kind == "stabilized":
            what = f"使{target.name}脱离濒死（稳定）"
        else:
            what = f"为{target.name}治疗"
        for key in party:
            witness = state.creatures.get(key)
            if not witness or witness.dead or witness.banished:
                continue
            if witness.unconscious or not witness.hp:
                if witness is not target or kind != "damage" or not before.get(key, {}).get("hp"):
                    continue
            if not sees_creature(state, witness, source) or not sees_creature(state, witness, target):
                continue
            history = data.setdefault("incidents", {}).setdefault(key, [])
            history.append((source.name + what)[:220])
            del history[:-10]


def observe(room, state, events, *, final=False, legacy=False):
    """Record only visible opponents and witnessed outcomes before the UI log rotates."""
    from .combat_v2.geometry import sees_creature

    data = room["combat_v2"]
    notes = {} if legacy else data.setdefault("observations", {})
    enemies = set(data["enemies"])
    hits = [e for e in events if e.get("kind") in {"damage", "final_hit", "final_miss"}
            and e.get("target") in enemies]
    targets = enemies if final or not notes else {e["target"] for e in hits}
    if not targets:
        return notes
    for c in room["characters"]:
        actor = state.creatures.get(c["id"])
        if not actor or actor.dead or actor.unconscious or actor.banished or actor.hp <= 0:
            continue
        seen = notes.setdefault(actor.id, {})
        for key in sorted(targets):
            unit = state.creatures.get(key)
            if not unit or not sees_creature(state, actor, unit):
                continue
            entry = seen.setdefault(key, dict(name=unit.name[:100], actions=[], finisher=""))
            entry["status"] = ("死亡" if unit.dead else "撤退" if unit.retreated else
                               "倒下" if unit.hp == 0 else "仍在场" if final else "曾交战")
            if unit.hp > 0:
                entry["finisher"] = ""
            for hit in hits:
                if hit["target"] != key:
                    continue
                source = state.creatures.get(hit.get("actor_id"))
                if source is actor:
                    action = ("我反击" if ":riposte:" in hit.get("attack_id", "") else
                              "我攻击未中" if hit["kind"] == "final_miss" else "我攻击命中"
                              if hit["kind"] == "final_hit" else "我造成伤害")
                    if action not in entry["actions"] and not (action == "我造成伤害" and "我攻击命中" in entry["actions"]):
                        entry["actions"].append(action)
                if not legacy and unit.hp == 0 and hit.get("hp_lost", 0) > 0:
                    visible = source and sees_creature(state, actor, source)
                    entry["finisher"] = source.name[:100] if visible else ""
    return notes


def remember(room, state, event, *, legacy=False):
    data = room["combat_v2"]
    notes = observe(room, state, data["events"] if legacy else (), final=True, legacy=legacy)
    location = (room.get("story_location") or {}).get("location", "")
    if legacy:
        # Old campaigns may have moved since the encounter. Only use contemporary evidence.
        location = next(((e.get("story_location") or {}).get("location", "")
                         for e in reversed(room["events"][:event["seq"]-1])
                         if e.get("story_location") and e["audience"] == "public"), "")
    row = dict(seq=event["seq"], scene=room.get("round", 1), location=location[:160], witnesses=notes)
    if not legacy:
        row["incidents"] = data.pop("incidents", {})
        room.setdefault("battle_memories", {})[state.id] = row
        data.pop("observations", None)
    return row


def previous(room):
    """Recover the last pre-upgrade encounter while its final state is still available."""
    data = room.get("combat_v2")
    if not data or data.get("active") or not data.get("state", {}).get("id"):
        return None
    key = data["state"]["id"]
    if key in room.get("battle_memories", {}):
        return None
    for event in reversed(room["events"]):
        if event["kind"] == "battle_end" and event.get("encounter_id") == key and event["audience"] == "public":
            from .combat_v2 import session
            row = remember(room, session.load(room), event, legacy=True)
            row["scene"] = next((e["round"] for e in reversed(room["events"][:event["seq"]-1])
                                 if e.get("round") and e["audience"] == "public"), 1)
            return key, row


def restore(room, saved):
    if not isinstance(saved, dict):
        raise ValueError("战斗记忆格式无效")
    ids = {c["id"] for c in room["characters"]}
    for key, raw in saved.items():
        record = Recollection.model_validate(raw)
        event = room["events"][record.seq-1] if record.seq <= len(room["events"]) else {}
        if (event.get("kind") != "battle_end" or event.get("audience") != "public"
                or event.get("encounter_id") != key or record.scene > room["round"]
                or set(record.incidents) - ids or set(record.witnesses) - ids):
            raise ValueError("战斗记忆与战役记录不符")
        room.setdefault("battle_memories", {})[key] = record.model_dump()


def restore_observations(saved, characters, enemies):
    from pydantic import TypeAdapter
    observations = TypeAdapter(dict[str, dict[str, Observation]]).validate_python(saved)
    if set(observations) - characters or any(set(seen) - enemies for seen in observations.values()):
        raise ValueError("战斗记忆包含未知单位")
    return {actor: {key: value.model_dump() for key, value in seen.items()} for actor, seen in observations.items()}
