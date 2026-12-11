"""Serve the narrative worktree with an isolated save and a hands-on sample."""
import os
from pathlib import Path
import secrets
import tomllib

from fastapi.responses import RedirectResponse
import uvicorn

ROOT = Path(__file__).resolve().parent
runtime = ROOT / ".runtime-preview"
runtime.mkdir(mode=0o700, exist_ok=True)
os.environ["GM_WEB_DATA"] = str(runtime)
os.environ["GM_WEB_SESSION_COOKIE"] = "ember_story_preview"
os.environ["GM_BATTLE_LAB"] = "0"

from app.main import app, character
from app import dnd2024 as dnd, inventory
from app.store import emit, now, uid

store = app.state.store
accounts = app.state.accounts


def configure_image_model():
    source = ROOT.parent / "ai-gm-web/.runtime/model-profiles.toml"
    if not source.is_file():
        return
    with source.open("rb") as file:
        config = tomllib.load(file)
    for row in config["models"]:
        if row["id"] == "local-gpt-image":
            store.put("profiles", config.get("defaults", {}) | row)
            return


def seed():
    if room := next((room for room in store.all("rooms") if room.get("story_preview")), None):
        return room
    member = accounts.register("story-preview", secrets.token_urlsafe(24), "叙事预览")
    ranger = character("艾琳", "游侠", member, "demo", "human")
    companion = character("维娜", "牧师", None, "demo", "ai")
    companion["companion_id"] = "claude"
    for actor in (ranger, companion):
        dnd.initialize(actor)
        actor["dnd"]["configured"] = True
    room = dict(
        id=uid(), name="渡鸦旅店的来信", premise="一封黑蜡封缄的信，把两位旅人引到这间雨中的旅店。",
        gm_notes="", dm_profile="demo", host=member, members=[member], invites={}, events=[],
        requests={}, read={}, recaps={}, round=2, revision=0, busy=False, paused=False,
        error="", activity="", run_id=None, created_at=now(), initiative=[], characters=[ranger,companion],
        ruleset=dnd.RULESET, rules_version="5.2.1", party_confirmed=True, character_creation_ids=[],
        elapsed_hours=0, story_preview=True, story_location=dict(location="渡鸦旅店", plane="主物质位面"),
    )
    inventory.ensure_room(room)
    emit(room, "narration", "雨声敲着窗。壁炉旁的桌上，压着一封盖有黑蜡的信。", "DM", round=1)
    emit(room, "action", "艾琳把湿透的斗篷搭在椅背上。\n“那封信，是谁留给我们的？”",
         ranger["name"], round=1, character_id=ranger["id"], controller="human")
    store.put("rooms", room)
    return room


@app.get("/preview", include_in_schema=False)
def preview():
    room = seed()
    response = RedirectResponse("/")
    response.set_cookie("ember_story_preview", accounts.issue(room["host"]), httponly=True, samesite="lax")
    return response


if __name__ == "__main__":
    configure_image_model()
    seed()
    uvicorn.run(app, host="127.0.0.1", port=8768)
