"""Atomic recording journal. A frame is a presentation snapshot after a committed edit."""

import gzip
import json
import zlib

from scripts.narrative_playtest import PlaytestStore


def fields(row, names):
    return {k: row[k] for k in names.split() if k in row}


def party(room):
    return [
        dict(
            **fields(c, "id name role companion_id hp max_hp ac conditions"),
            sheet=fields(
                c["dnd"],
                "level xp class_id subclass species abilities slots prepared "
                "resources hit_dice temp_hp death exhaustion effects inventory equipment_slots",
            ),
        )
        for c in room["characters"]
    ]


def battle_frame(room):
    battle = room["combat_v2"]
    state = battle["state"]
    # Leave out AI plans, internal tactics, queued future rolls and GM instructions.
    board = fields(
        state,
        "id version revision round turn_index order cells objects terrain zones stormy",
    )
    board["creatures"] = {
        key: fields(
            unit,
            "id name side location hp max_hp temp_hp initiative ac speed movement "
            "movement_spent incapacitated unconscious actions bonus_actions reactions spell_slots "
            "resources buff hidden altitude prone dead stable retreated banished concentration "
            "creature_type form death_successes death_failures",
        )
        for key, unit in state["creatures"].items()
    }
    from app.combat_v2.state import BattleState
    from app.combat_v2.interface import (
        terrain_view,
        stair_edges,
        miniature_form,
        lighting_rows,
    )

    snapshot = BattleState.model_validate(state)
    board["terrain"] = terrain_view(snapshot)
    board["terrain"]["stair_edges"] = stair_edges(
        board["terrain"], snapshot.objects.values()
    )
    board["lighting"] = lighting_rows(snapshot)
    for key, unit in snapshot.creatures.items():
        if form := miniature_form(unit):
            board["creatures"][key]["miniature_form"] = form
    return dict(
        active=battle["active"],
        state=board,
        result=fields(room["combat"], "outcome end_reason"),
        **battle.get("recorded_step", {}),
    )


def battle_key(room):
    battle = room.get("combat_v2") or {}
    state = battle.get("state") or {}
    return state.get("id"), state.get("revision"), battle.get("active")


def presentation(room):
    return dict(
        scene=room["round"],
        party=party(room),
        **fields(room, "elapsed_hours story_location scene_art_key short_rest_count"),
    )


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


class Recorder(PlaytestStore):
    def __init__(self, path, profiles, profile_source=None):
        super().__init__(path, profiles, profile_source)
        with self.connect() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS frames (revision INTEGER PRIMARY KEY, payload BLOB NOT NULL)"
            )

    def record_change(self, db, room, previous):
        before = json.loads(previous) if previous else {}
        start = len(before.get("events", []))
        events = [
            fields(
                e,
                "seq kind actor text round scene_round character_id companion_id controller "
                "at story_location npc npcs label check_id item_name quantity npc_lines npc_dialogue npc_cues operation result rolls "
                "encounter_id outcome end_reason power_name description",
            )
            for e in room["events"][start:]
            if e.get("audience") == "public" and e["kind"] not in ("error", "system")
        ]
        frame = presentation(room)
        if battle_key(before) != battle_key(room) and room.get("combat_v2"):
            frame["battle"] = battle_frame(room)
        chat = (room.get("companion_chat") or {}).get("messages", [])
        offset = len((before.get("companion_chat") or {}).get("messages", []))
        if len(chat) > offset:
            frame["chat"] = [
                fields(m, "seq name text companion_id at") for m in chat[offset:]
            ]
        speech = room.get("table_talk", [])[len(before.get("table_talk", [])) :]
        if speech:
            frame["table_talk"] = speech
        if room.get("theater_show") and room["theater_show"] != before.get(
            "theater_show"
        ):
            from .show import program

            known = {r["id"] for r in program(before)}
            added = [r for r in program(room) if r["id"] not in known]
            if added:
                frame["program"] = added
        if before.get("cast_models") != room["cast_models"]:
            frame["cast"] = room["cast_models"]
            frame["module"] = room["adventure"]["collection_id"]
        elif not events and frame == presentation(before):
            return
        frame.update(version=1, revision=room["revision"], events=events)
        db.execute(
            "INSERT INTO frames VALUES (?,?)",
            (room["revision"], zlib.compress(encode(frame).encode())),
        )

    def battle_summaries(self):
        from .battle_summary import summaries

        with self.connect() as db:
            return summaries(db)

    def export(self):
        summaries = self.battle_summaries()
        directory = self.path.parent
        target = directory / "frames.jsonl.gz"
        draft = target.with_suffix(".tmp")
        transcript = directory / "transcript.md"
        with self.connect() as db, gzip.open(draft, "wb") as out, transcript.open(
            "w", encoding="utf8"
        ) as text:
            for (payload,) in db.execute(
                "SELECT payload FROM frames ORDER BY revision"
            ):
                line = zlib.decompress(payload)
                out.write(line + b"\n")
                for event in json.loads(line)["events"]:
                    if event["seq"] in summaries:
                        text.write(summaries[event["seq"]])
                    text.write(
                        f"## #{event['seq']} · {event['actor']}\n\n{event['text']}\n\n"
                    )
        draft.replace(target)
        rooms = self.all("rooms")
        if len(rooms) == 1 and rooms[0].get("player_table"):
            from .transcript import write

            info = directory / "summary.json"
            write(
                self,
                rooms[0],
                json.loads(info.read_text())["status"] if info.exists() else "paused",
            )
