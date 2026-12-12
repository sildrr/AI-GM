import hashlib
import json
import sqlite3

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app import coc7, module_portraits, npc_art, story_npcs
from app.playtest_scenarios import build_items_playtest
from app.store import emit, public_room


@pytest.fixture
def library(tmp_path, monkeypatch):
    path = tmp_path / "test-library.db"
    modules = json.loads((module_portraits.ART / "cast.json").read_text())
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE collections (id TEXT PRIMARY KEY)")
        db.executemany(
            "INSERT INTO collections VALUES (?)", [(slug,) for slug in modules]
        )
        for _ in range(2):
            assert module_portraits.index(db) == sum(map(len, modules.values()))
        assert (
            db.execute("SELECT count(distinct art_key) FROM npc_portraits").fetchone()[
                0
            ]
            == 55
        )
    monkeypatch.setenv("GM_LIBRARY_INDEX", str(path))
    return modules


def campaign(slug):
    room = build_items_playtest("host", "real")
    room["adventure"] = {"collection_id": slug}
    return room


def test_full_catalog_round_trip_and_model_free_delivery(library):
    assert len(library) == 12
    service = npc_art.Portraits(None)
    for slug, cast in library.items():
        room = campaign(slug)
        for role, names in cast.items():
            name = names.split("|")[0]
            text, cues = story_npcs.dialogue(
                f"开头。\n[[npc:cast-{role}|{name}]]你好。", room=room
            )
            assert text == "开头。\n你好。"
            assert f"cast-{role}=" in story_npcs.guidance(room)
            cue = cues["npc_lines"][0]
            assert cue["name"] == name and cue["line"] == 1
            path = module_portraits.file_for(slug, cue["art_key"])
            assert (
                path.stem == role
                and hashlib.sha256(path.read_bytes()).hexdigest()[:32] == cue["art_key"]
            )
            service.enqueue(room, cues)
            assert not service.tasks


def test_aliases_match_without_paid_generation(library):
    room = campaign("lost-mine-of-phandelver")
    _, cues = story_npcs.dialogue(
        "[[npc:guard|修达]]一\n[[npc:unique|西尔达·霍温特]]二\n[[npc:cast-sildar|Sildar]]三",
        room=room,
    )
    assert (
        len(cues["npc_lines"]) == 3
        and len({row["art_key"] for row in cues["npc_lines"]}) == 1
    )
    assert not story_npcs.dialogue("[[npc:cast-tillus|陌生人]]你好", room=room)[1]
    assert not story_npcs.dialogue("[[npc:unique|某人|披斗篷的男人]]你好", room=room)[1]
    assert "unique|" not in story_npcs.guidance(room)


def test_forms_remain_distinct_and_public_names_are_preserved(library):
    room = campaign("wild-sheep-chase")
    _, cues = story_npcs.dialogue(
        "[[npc:cast-sheep|夏布莱特]]一\n[[npc:cast-shinebright|夏布莱特]]二", room=room
    )
    assert len({row["art_key"] for row in cues["npc_lines"]}) == 2
    emit(room, "narration", "一\n二", **cues)
    rows = public_room(room, "host")["events"][-1]["npc_lines"]
    assert all(set(row) == {"portrait", "art_key", "name", "line"} for row in rows)
    assert not story_npcs.dialogue("[[npc:unique|夏布莱特]]你好", room=room)[1]


def test_keeper_and_visibility_after_rewind(library):
    room = campaign("the-haunting")
    room["ruleset"] = "coc7"
    assert "cast-knott" in story_npcs.guidance(room)
    service = npc_art.Portraits(None)
    app = FastAPI()

    def room_for(rid, member):
        if rid != room["id"]:
            raise HTTPException(403)
        return room

    app.include_router(service.router(lambda: "host", room_for))
    with TestClient(app) as client:
        coc7.commit(room, "[[npc:cast-knott|Mr. Knott]]请进。")
        event = room["events"][-1]
        assert event["text"] == "请进。"
        key = event["npc_lines"][0]["art_key"]
        url = f"/api/rooms/{room['id']}/npc-art/{key}"
        result = client.get(url).json()
        assert result["status"] == "ready"
        response = client.get(result["url"])
        assert response.headers["content-type"] == "image/webp"
        assert response.content == (module_portraits.ART / "knott.webp").read_bytes()
        assert client.get(url.replace(room["id"], "other")).status_code == 403
        event["audience"] = "gm"
        assert client.get(url).status_code == 404
        room["events"].pop()
        assert client.get(result["url"]).status_code == 404
