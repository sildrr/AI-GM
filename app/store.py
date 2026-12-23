"""Small-room transactional storage. No model request holds a transaction open."""

from contextlib import contextmanager
import copy
import hashlib
import json
from pathlib import Path
import secrets
import sqlite3
import threading
from datetime import datetime, timezone

from . import scene_checkpoints


def now():
    return datetime.now(timezone.utc).isoformat()


def uid():
    return secrets.token_hex(12)


def emit(room, kind, text, actor="系统", audience="public", **extra):
    event = dict(
        seq=len(room["events"]) + 1,
        kind=kind,
        text=text,
        actor=actor,
        audience=audience,
        at=now(),
        **extra,
    )
    if kind in {"narration", "action", "story_power", "stage_reply", "coc_clue"} and room.get("story_location"):
        event["story_location"] = dict(room["story_location"])
    room["events"].append(event)
    return event


def visible(events, member, host=False, character=None):
    # A PC context never inherits the host's GM access.
    return [
        e
        for e in events
        if e["audience"] == "public"
        or (character is not None and e["audience"] == f"character:{character}")
        or (
            character is None
            and (e["audience"] == member or (host and e["audience"] == "gm"))
        )
    ]


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path.parent.chmod(0o700)
        self.lock = threading.RLock()
        with self.connect() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS rooms (id TEXT PRIMARY KEY, data TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS scene_checkpoints (
                room_id TEXT NOT NULL,
                event_seq INTEGER NOT NULL,
                scene_round INTEGER NOT NULL,
                journal_hash TEXT NOT NULL,
                state BLOB NOT NULL,
                PRIMARY KEY (room_id, event_seq)
            );
            CREATE TABLE IF NOT EXISTS profiles (id TEXT PRIMARY KEY, data TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, member TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            """)
        self.path.chmod(0o600)

    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.execute("PRAGMA journal_mode=DELETE")
        return db

    def member(self, token=None):
        with self.lock, self.connect() as db:
            if token:
                result = db.execute(
                    "SELECT member FROM sessions WHERE token=?",
                    (hashlib.sha256(token.encode()).hexdigest(),),
                ).fetchone()
                if result:
                    return result[0], token
            member, token = uid(), secrets.token_urlsafe(32)
            db.execute(
                "INSERT INTO sessions VALUES (?,?)",
                (hashlib.sha256(token.encode()).hexdigest(), member),
            )
            return member, token

    def local_owner(self, member):
        with self.lock, self.connect() as db:
            db.execute("INSERT OR IGNORE INTO metadata VALUES ('owner',?)", (member,))
            return (
                db.execute("SELECT value FROM metadata WHERE key='owner'").fetchone()[0]
                == member
            )

    def get(self, table, key):
        assert table in ("rooms", "profiles")
        with self.lock, self.connect() as db:
            result = db.execute(
                f"SELECT data FROM {table} WHERE id=?", (key,)
            ).fetchone()
        return json.loads(result[0]) if result else None

    def all(self, table):
        assert table in ("rooms", "profiles")
        with self.lock, self.connect() as db:
            return [json.loads(r[0]) for r in db.execute(f"SELECT data FROM {table}")]

    def record_change(self, db, room, previous):
        """Optional transaction-local sink for isolated recording stores."""

    def put(self, table, data):
        assert table in ("rooms", "profiles")
        with self.lock, self.connect() as db:
            db.execute(
                f"INSERT OR REPLACE INTO {table} VALUES (?,?)",
                (data["id"], json.dumps(data, ensure_ascii=False)),
            )
            if table == "rooms":
                self.record_change(db, data, None)

    @contextmanager
    def edit(self, key):
        with self.lock, self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT data FROM rooms WHERE id=?", (key,)).fetchone()
            if not row:
                raise KeyError(key)
            room = json.loads(row[0])
            previous_round = room.get("round", 0)
            yield room
            room["revision"] += 1
            db.execute(
                "UPDATE rooms SET data=? WHERE id=?",
                (json.dumps(room, ensure_ascii=False), key),
            )
            self.record_change(db, room, row[0])
            if event := scene_checkpoints.closed_scene(room, previous_round):
                db.execute(
                    "INSERT INTO scene_checkpoints VALUES (?,?,?,?,?)",
                    (key, event["seq"], event["round"], scene_checkpoints.journal_digest(room["events"]),
                     scene_checkpoints.snapshot(room)),
                )

    def checkpoints(self, room_id):
        with self.lock, self.connect() as db:
            return db.execute(
                "SELECT event_seq, scene_round FROM scene_checkpoints WHERE room_id=? ORDER BY event_seq DESC",
                (room_id,),
            ).fetchall()

    def branch_from_checkpoint(self, room_id, member, event_seq, request_id):
        with self.lock, self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT data FROM rooms WHERE id=?", (room_id,)).fetchone()
            if not row:
                raise KeyError(room_id)
            source = json.loads(row[0])
            if member != source["host"] or member not in source["members"]:
                raise PermissionError
            identity = json.dumps([room_id, member, event_seq, request_id])
            branch_id = hashlib.sha256(identity.encode()).hexdigest()[:24]
            existing = db.execute("SELECT id FROM rooms WHERE id=?", (branch_id,)).fetchone()
            if existing:
                return branch_id
            row = db.execute(
                "SELECT scene_round, journal_hash, state FROM scene_checkpoints WHERE room_id=? AND event_seq=?",
                (room_id, event_seq),
            ).fetchone()
            if not row:
                raise KeyError(event_seq)
            scene_round, digest, state = row
            events = source["events"][:event_seq]
            if len(events) != event_seq or scene_checkpoints.journal_digest(events) != digest:
                raise ValueError("原战役的早期记录已变化，无法安全使用这个存档点。")
            branch = scene_checkpoints.branch(state, events, source, branch_id, now(), scene_round)
            db.execute("INSERT INTO rooms VALUES (?,?)", (branch["id"], json.dumps(branch, ensure_ascii=False)))
            db.execute(
                """INSERT INTO scene_checkpoints
                   SELECT ?, event_seq, scene_round, journal_hash, state FROM scene_checkpoints
                   WHERE room_id=? AND event_seq<=?""",
                (branch["id"], room_id, event_seq),
            )
            return branch_id

    def delete_room(self, key, validate):
        with self.lock, self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT data FROM rooms WHERE id=?", (key,)).fetchone()
            if not row:
                raise KeyError(key)
            validate(json.loads(row[0]))
            db.execute("DELETE FROM scene_checkpoints WHERE room_id=?", (key,))
            db.execute("DELETE FROM rooms WHERE id=?", (key,))

    def recover(self):
        for item in self.all("rooms"):
            if item["busy"] or item.get("model_retries"):
                with self.edit(item["id"]) as room:
                    room.pop("model_retries", None)
                    if room["busy"]:
                        room.update(busy=False, run_id=None, activity="",
                                    error="上次生成因服务停止而中断。已提交的行动与骰子保留，可点击继续。")
                        emit(room, "system", room["error"])


def public_room(room, member):
    from . import story_focus, world_clock, scene_art

    result = copy.deepcopy({
        k: v for k, v in room.items() if k not in {"combat_v2", "companion_chat", "story_memory", "battle_memories", "xp_objectives", "scene_redraws"}
    })
    host = member == room["host"]
    if place := scene_art.scene(room):
        result["scene_art_key"] = scene_art.cache_key(place)
    result.pop("world_clock_offset", None)
    result["world_clock"] = world_clock.view(room)
    result.pop("story_focus", None)
    result["story_focus_actor_ids"] = story_focus.current(room)
    result["story_expected_actor_ids"], result["story_waiting_actor_ids"] = story_focus.response_state(room)
    result["is_host"] = host
    result["member_id"] = member
    if room.get("ruleset") == "coc7":
        from . import coc7
        from .coc_occupations import occupation_presets

        result["coc_current"] = coc7.current(room)
        result["coc_catalog"] = dict(attributes=coc7.ATTRIBUTES, skills=coc7.SKILLS, occupations=occupation_presets())
        if host:
            result["coc_madness"] = [dict(id=c["id"], name=c["name"], status=c["coc"]["madness"]["status"])
                                     for c in room["characters"] if c["coc"].get("madness")]
        for field in ("coc_checkpoint", "coc_result"):
            result.pop(field, None)
        if pending := result.pop("coc_pending", None):
            c = coc7.actor(room, pending["actor_id"])
            can_answer = c["owner"] == member or (host and c["owner"] is None)
            cmd = pending["command"]
            result["coc_review"] = pending["stage"] == "review"
            if can_answer:
                result["coc_pending"] = {
                    "id": pending["id"], "actor_id": c["id"], "stage": pending["stage"],
                    "control_version": c["control_version"], "reason": cmd["reason"],
                    "push_consequence": cmd.get("push_consequence", "") if pending["stage"] == "push" else "",
                    "can_answer": True,
                }
            else:
                result["coc_pending"] = {"can_answer": False}
        for c in result["characters"]:
            if c["owner"] != member and not (host and c["owner"] is None):
                c["coc"] = {"configured": c["coc"]["configured"]}
            else:
                c["coc"] = coc7.sheet_view(c["coc"])
    from . import progression, dnd_catalog, character_rules, class_abilities

    result["pending_level_ups"] = [c["id"] for c in progression.pending(room)]
    from . import party_rest, story_powers, character_loadout, party_resources
    from .combat_v2 import party as combat_party

    result["table_rest"] = party_rest.public(room, member)
    result["story_power"] = story_powers.public(room, member)
    from .story_check_recovery import source

    if event := source(room):
        result["unissued_check"] = event["seq"]
    result.pop("rest_vote", None)
    result.pop("story_illusions", None)
    from . import scene_illusions

    (result.get("combat") or {}).pop("challenge_id", None)
    public_map = (result.get("combat") or {}).get("map") or {}
    for entity in public_map.get("scene_entities", []):
        remaining = entity["expires_at"] - scene_illusions.seconds(room)
        entity["rounds"] = scene_illusions.rounds_left(remaining)
    battle = room.get("combat") or {}
    native_battle = combat_party.active(room)
    result["phase"] = (
        "battle"
        if native_battle or (battle.get("map") and battle.get("active"))
        else (
            "aftermath"
            if battle.get("map")
            and battle.get("outcome")
            and battle.get("story_status") != "done"
            and not room.get("battle_lab")
            else "story"
        )
    )
    # Even the host's game feed is a player view; GM notes live only in host settings.
    owned = {c["id"] for c in room["characters"] if c["owner"] == member}
    result["events"] = [
        e
        for e in room["events"]
        if e["audience"] == "public"
        or e["audience"] == member
        or e["audience"] in {f"character:{c}" for c in owned}
    ]
    # Clients only need a portrait key, never the visual brief used by the model.
    for i, event in enumerate(result["events"]):
        if isinstance(event.get("npc_lines"), list):
            result["events"][i] = event | {"npc_lines": [
                {k: v for k, v in cue.items() if k not in ("appearance", "module_art")}
                for cue in event["npc_lines"] if isinstance(cue, dict)
            ]}
    if not host:
        result.pop("gm_notes", None)
        result.pop("invites", None)
        result.pop("adventure", None)
    from . import rule_decisions, rule_entities

    result["rule_windows"] = rule_decisions.public(room, member)
    result["rule_entities"] = copy.deepcopy(rule_entities.entities(room))
    from .rule_auxiliary import public_tokens

    result["rule_tokens"] = public_tokens(room, member)
    from .rule_effects import public as public_effects

    result["rule_effects"] = public_effects(room, member)
    result["rule_tasks"] = [
        dict(
            id=t["id"],
            source=t["source"],
            phase=t["phase"],
            name={
                "casting": "施法中",
                "preparing": "准备中",
                "ready": "准备就绪",
                "holding": "维持中",
                "waiting": "等待触发",
                "active": "生效中",
                "complete": "已完成",
            }.get(t["phase"], "进行中"),
            status=t["status"],
            can_act=any(
                c["id"] == t["source"]
                and c.get("owner") == member
                and c.get("mode") == "human"
                for c in room["characters"]
            ),
            can_observe=host and t["spec"]["trigger_authority"] == "gm_observed",
        )
        for t in room.get("rule_runtime", {}).get("tasks", [])
        if t["status"] in {"running", "waiting"}
    ]
    result["ground_items"] = copy.deepcopy(
        room.get("rule_runtime", {}).get("ground_items", [])
    )
    result.pop("rule_runtime", None)
    result.pop("requests", None)
    result.pop("dm_checkpoint", None)
    result.pop("tool_results", None)
    if not host:
        result["pending_checks"] = [
            {key: value for key, value in item.items() if key != "command"}
            for item in room.get("pending_checks", [])
        ]
    result.pop("recaps", None)
    result["read_cursor"] = room.get("read", {}).get(member, 0)
    result.pop("read", None)
    for c in result["characters"]:
        c["can_confirm_level"] = c["owner"] == member or (host and c["owner"] is None)
        if c.get("dnd"):
            c["rules_content"] = character_rules.state(c)
            # Active combat-v2 actions are evaluated by the combat snapshot.
            c["feature_options"] = [] if native_battle else class_abilities.options(room, c)
            c["resource_rows"] = party_resources.display(room, c)
            if result["table_rest"] is not None:
                features = story_powers.feature_options(c, room)
                story_ids = {row["id"] for row in features}
                features.extend(row for row in combat_party.ability_options(c) if row["id"] not in story_ids)
                names = {row["name"] for row in features}
                features.extend(
                    dict(id=row["id"], name=row["name"], scope="reference", available=True, options=[])
                    for row in c["feature_options"] if row["name"] not in names
                )
                c["table"] = dict(
                    spells=story_powers.spell_options(c, room),
                    features=features,
                    resources=[dict(row) for row in c["resource_rows"]],
                    preparation=character_loadout.public_preparation(c["dnd"])
                    if c["owner"] == member or (host and c["owner"] is None) else None,
                    recovery=party_resources.recovery_choices(c)
                    if c["owner"] == member or (host and c["owner"] is None) else None,
                    recovery_rest=c["dnd"].get("rest_preparation")
                    if c["owner"] == member or (host and c["owner"] is None) else None,
                    slots=c["dnd"]["slots"],
                )
            unit = combat_party.live_unit(room, c["id"])
            if unit:
                c["hp"], c["max_hp"] = unit["hp"], unit["max_hp"]
                c["dnd"]["temp_hp"] = unit["temp_hp"]
                c["dnd"]["death"] = dict(
                    dead=unit["dead"], stable=unit["stable"], successes=unit["death_successes"],
                    failures=unit["death_failures"],
                )
            if unit:
                for row in c["resource_rows"]:
                    key = {"second_wind": "fighter.second_wind", "superiority": "fighter.superiority"}.get(row["id"], row["id"])
                    row["remaining"] = unit["resources"].get(key, row["remaining"])
            if c.get("table") and unit:
                for row in c["table"]["resources"]:
                    key = {"second_wind": "fighter.second_wind", "superiority": "fighter.superiority"}.get(row["id"], row["id"])
                    row["remaining"] = unit["resources"].get(key, row["remaining"])
                c["table"]["slots"] = {
                    rank: dict(max=max(count, c["dnd"]["slots"].get(rank, {}).get("max", 0)), remaining=count)
                    for rank, count in unit["spell_slots"].items()
                }
            if battle.get("active") and not native_battle:
                from .common_actions import options

                c["common_actions"] = options(room, c)
            c["dnd"]["next_level_xp"] = (
                dnd_catalog.XP[c["dnd"]["level"]] if c["dnd"]["level"] < 20 else None
            )
        c["can_control"] = c["owner"] == member
        c["can_manage_ai"] = host and c["owner"] is None
        c["can_claim"] = host and c["owner"] is None and not owned
        if not c["can_control"] and not c["can_manage_ai"]:
            c.pop("handoff", None)
            c.pop("persona", None)
    return result
