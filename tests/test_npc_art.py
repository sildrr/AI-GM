import asyncio

import pytest

from fastapi.testclient import TestClient

from app import scene_art, story_npcs
from app.main import create_app
from app.playtest_scenarios import build_items_playtest
from app.store import public_room

@pytest.fixture(autouse=True)
def unindexed_adventure(monkeypatch):
    # This suite exercises the runtime fallback for adventures without a cast.
    monkeypatch.setattr(story_npcs.module_portraits, "catalog", lambda room: {})


MODULE = {"collection_id": "lost-mine-of-phandelver"}


def test_important_names_and_custom_looks_follow_current_branch():
    room = dict(ruleset="dnd2024", adventure=MODULE, events=[])
    text, cues = story_npcs.dialogue(
        "[[npc:unique|西尔达]]走吧。\n[[npc:unique|甘德伦·寻岩者]]等等。\n[[npc:unique|巴森]]欢迎。",
        room=room,
    )
    assert text == "走吧。\n等等。\n欢迎。"
    a, b, c = cues["npc_lines"]
    assert (
        "五十" in a["appearance"] and "矮人" in b["appearance"] and "art_key" not in c
    )
    room["events"].append(dict(kind="narration", audience="public", **cues))
    _, second = story_npcs.dialogue(
        "[[npc:guard|修达·霍温特]]好。\n[[npc:unique|艾尔玛·巴森]]欢迎。\n[[npc:unique|利娜|红发绿眼的女旅者]]你好。",
        room=room,
    )
    x, y, z = second["npc_lines"]
    assert x["art_key"] == a["art_key"] and "秃顶" in y["appearance"]
    room["events"].append(dict(kind="narration", audience="public", **second))
    assert "利娜" in story_npcs.guidance(room)
    _, later = story_npcs.dialogue("[[npc:unique|利娜|换成黑色斗篷]]谢谢。", room=room)
    assert later["npc_lines"][0]["art_key"] == z["art_key"]
    room["events"].pop()
    assert "利娜" not in story_npcs.guidance(room)
    assert not story_npcs.dialogue(
        "[[npc:unique|某人|高大的陌生人]]你好。", story_npcs.COC_ROLES
    )[1]


def test_committed_dialogue_generates_once_and_checks_room_access(
    tmp_path, monkeypatch
):
    app = create_app(data_dir=tmp_path, battle_lab=False)
    store, engine = app.state.store, app.state.engine
    calls = []
    image = b"\x89PNG\r\n\x1a\n"

    async def fake(profile, prompt, size):
        calls.append((prompt, size))
        await asyncio.sleep(0.01)
        return image, "png"

    monkeypatch.setattr(scene_art, "request_image", fake)
    store.put("profiles", dict(id=scene_art.PROFILE_ID, api_key="mock"))
    with TestClient(app) as client:
        token = client.post(
            "/api/auth/register",
            json=dict(
                username="portrait-test",
                password="testing-portrait",
                display_name="房主",
            ),
        ).cookies["gm_session"]
        owner = app.state.accounts.session(token)
        room = build_items_playtest(owner, "real")
        rid = room["id"]
        room.update(busy=True, run_id="run", adventure=MODULE, gm_notes="绝密资料")
        store.put("rooms", room)

        async def run():
            await engine.commit_dm(
                rid, "run", "[[npc:unique|巴森]]台词甲\n[[npc:unique|巴森]]台词乙"
            )
            assert len(engine.portraits.tasks) == 1
            await asyncio.gather(*engine.portraits.tasks.values())
            with store.edit(rid) as live:
                live.update(busy=True, run_id="again")
            await engine.commit_dm(rid, "again", "[[npc:unique|巴森]]下次见。")
            await asyncio.gather(*engine.portraits.tasks.values())

        client.portal.call(run)
        assert (
            len(calls) == 1
            and "绝密资料" not in calls[0][0]
            and "台词" not in calls[0][0]
        )
        live = store.get("rooms", rid)
        cue = public_room(live, owner)["events"][-1]["npc_lines"][0]
        assert (
            "appearance" not in cue
            and "秃顶" in live["events"][-1]["npc_lines"][0]["appearance"]
        )
        url = f"/api/rooms/{rid}/npc-art/{cue['art_key']}"
        status = client.get(url).json()
        assert (
            status["status"] == "ready" and client.get(status["url"]).content == image
        )
        with store.edit(rid) as live:
            live["events"] = room["events"]
        assert client.get(status["url"]).status_code == 404
        client.cookies.clear()
        assert client.get(url).status_code in (401, 403)


def test_image_failure_does_not_block_and_does_not_retry_on_every_line(
    tmp_path, monkeypatch
):
    app = create_app(data_dir=tmp_path, battle_lab=False)
    engine = app.state.engine
    app.state.store.put("profiles", dict(id=scene_art.PROFILE_ID, api_key="mock"))
    calls = []

    async def fail(*args):
        calls.append(1)
        raise TimeoutError

    monkeypatch.setattr(scene_art, "request_image", fail)
    room = dict(id="room", ruleset="dnd2024", dm_profile="real", adventure=MODULE)
    _, cues = story_npcs.dialogue("[[npc:unique|甘德伦]]你好。", room=room)

    async def run():
        for _ in range(2):
            engine.portraits.enqueue(room, cues)
            await asyncio.gather(*engine.portraits.tasks.values())

    asyncio.run(run())
    assert calls == [1] and not engine.portraits.tasks


def test_portrait_size_fallback_only_for_explicit_rejection(tmp_path, monkeypatch):
    import httpx

    app = create_app(data_dir=tmp_path, battle_lab=False)
    service = app.state.engine.portraits
    app.state.store.put("profiles", dict(id=scene_art.PROFILE_ID, api_key="mock"))
    sizes = []

    async def request(profile, prompt, size):
        sizes.append(size)
        if size != "1024x1024":
            response = httpx.Response(
                400,
                text="Unsupported size",
                request=httpx.Request("POST", "https://example.test"),
            )
            response.raise_for_status()
        return b"fake", "png"

    monkeypatch.setattr(scene_art, "request_image", request)
    asyncio.run(service.draw(("room", "a" * 32), "矮人矿工"))
    assert sizes == ["1024x1536", "1024x1024"]
