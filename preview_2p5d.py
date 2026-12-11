"""Loopback preview with a standalone account and an offline combat fixture."""
import json
import os
from pathlib import Path
import secrets
from unittest.mock import patch

from fastapi.responses import RedirectResponse
import uvicorn

ROOT = Path(__file__).resolve().parent
os.environ["GM_WEB_DATA"] = str(ROOT / ".runtime-preview")
os.environ["GM_WEB_SESSION_COOKIE"] = "ember_2p5d_session"
os.environ["GM_BATTLE_LAB"] = "0"

from app import dnd2024 as dnd, inventory
from app.combat_v2 import session
from app.combat_v2.engine import CombatEngine
from app.main import app, character
from app.store import emit, now, uid

store = app.state.store
accounts = app.state.accounts
PREVIEW_SCENE = "2.5D 战场预览 · 石阶与棋子"


def build(owner):
    specifications = [
        ("phone", "游侠", "human", None, 4, 0),
        ("Claude", "牧师", "ai", "claude", 6, 1),
        ("DeepSeek", "战士", "ai", "deepseek", 2, 1),
        ("sildr", "法师", "ai", None, 5, 0),
    ]
    characters = []
    positions = []
    for name, role, mode, companion, x, y in specifications:
        actor = character(name, role, owner if mode == "human" else None, "demo", mode)
        dnd.initialize(actor)
        actor["dnd"]["configured"] = True
        if companion:
            actor["companion_id"] = companion
        characters.append(actor)
        positions.append(dict(actor=actor["id"], x=x, y=y))
    room = dict(
        id=uid(), name="吊桥西侧 · 地精休息室", premise=PREVIEW_SCENE, gm_notes="",
        dm_profile="demo", host=owner, members=[owner], invites={}, events=[], requests={}, read={},
        recaps={}, round=2, revision=0, busy=False, paused=False, error="", activity="", run_id=None,
        created_at=now(), initiative=[], characters=characters, ruleset=dnd.RULESET, rules_version="5.2.1",
        party_confirmed=True, character_creation_ids=[], elapsed_hours=0,
    )
    inventory.ensure_room(room)
    emit(room, "narration", "洞室里还有微弱的火光。岩台比下层洞室高十尺。", "DM", round=1)
    command = json.loads((ROOT / "preview-map.json").read_text())
    command["placements"] = positions + [
        dict(actor="den-investigator", x=4, y=3), dict(actor="den-hostage-guard", x=4, y=7),
    ]
    for enemy in command["enemies"]:
        enemy["model_controlled"] = False
    dice = iter((20, 10, 8, 6, 11, 9))
    with patch.object(session, "engine", return_value=CombatEngine(lambda _: next(dice, 10))):
        session.start(room, command)
    return room


def seed():
    rooms = [room for room in store.all("rooms") if room["premise"] == PREVIEW_SCENE]
    if room := next((room for room in rooms if (room.get("combat") or {}).get("active")), None):
        return room
    member = rooms[0]["host"] if rooms else accounts.register(
        "battle-diorama", secrets.token_urlsafe(24), "战场预览"
    )
    room = build(member)
    store.put("rooms", room)
    return room


@app.get("/preview", include_in_schema=False)
def preview():
    room = seed()
    response = RedirectResponse(f"/?battle-preview=cave&preview-room={room['id']}")
    response.set_cookie("ember_2p5d_session", accounts.issue(room["host"]), httponly=True, samesite="lax")
    return response


if __name__ == "__main__":
    seed()
    uvicorn.run(app, host="127.0.0.1", port=8767)
