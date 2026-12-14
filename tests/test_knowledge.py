import base64
import json

from fastapi.testclient import TestClient

from app import knowledge, models
from app.engine import context
from app.main import create_app
from scripts.build_knowledge import markdown_sections


def test_sections_preserve_tables_statblocks_and_line_citations(tmp_path):
    source = tmp_path / "source.md"
    source.write_text("# 地城\n秘密\n## 地精\n>|STR|DEX|\n>|8|14|\n>生命值 7\n")
    sections = markdown_sections(source)
    assert sections[1]["heading_path"] == ["地城", "地精"]
    assert ">|8|14|" in sections[1]["text"]
    assert sections[1]["locator"]["start_line"] == 3


def test_real_library_search_and_provenance():
    assert len([item for item in knowledge.collections() if item.get("ruleset") != "coc7"]) == 11
    for query, selected in [("地精", "lost-mine-of-phandelver"), ("耶斯卓伊", "sunless-citadel"),
                            ("鸦阁城堡", "curse-of-strahd"), ("海鬼", "ghosts-of-saltmarsh"),
                            ("火球术", "players-handbook-2024"), ("据点", "dungeon-masters-guide-2024"),
                            ("底栖魔鱼", "monster-manual-2025")]:
        hits = knowledge.search(query, [selected])
        assert hits
        assert all(hit["collection_id"] == selected and hit["locator"] and hit["source_sha256"] for hit in hits)
    assert knowledge.search('" OR 1=1 -- absentzzzz') == []
    assert knowledge.search("地精", []) == []


def test_host_binding_assets_and_player_isolation(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as host, TestClient(app) as player:
        for client, name in [(host, "host"), (player, "player")]:
            assert client.post("/api/auth/register", json=dict(username=name, password="test-password")).status_code == 200
        room = host.post("/api/rooms", json=dict(name="模组测试")).json()
        rid = room["id"]
        prefix = f"/api/rooms/{rid}"
        assert host.put(prefix + "/adventure", json=dict(collection_id="curse-of-strahd")).status_code == 200
        character = host.post(prefix + "/characters", json=dict(name="玩家角色")).json()["character_id"]
        code = host.post(prefix + "/invites/" + character).json()["code"]
        assert player.post("/api/join", json=dict(code=code)).status_code == 200
        assert player.get(prefix + "/library").status_code == 403
        assert player.get(prefix + "/library/search", params=dict(q="施特拉德")).status_code == 403
        assets = host.get(prefix + "/library/assets", params=dict(collection_id="curse-of-strahd")).json()["assets"]
        assert len(assets) == 151
        asset_url = prefix + "/library/assets/" + assets[0]["id"]
        assert player.get(asset_url).status_code == 403
        assert host.get(asset_url).status_code == 200
        assert "adventure" not in player.get(prefix).json()
        snapshot = app.state.store.get("rooms", rid)
        assert "仅供GM参考的模组资料" in context(snapshot)
        assert "仅供GM参考的模组资料" not in context(snapshot, snapshot["characters"][0])
        assert player.put(prefix + "/adventure", json=dict(collection_id=None)).status_code == 403
        assert host.put(prefix + "/adventure", json=dict(collection_id="players-handbook-2024")).status_code == 404
        bundle = host.get(prefix + "/export").json()
        restored = host.post("/api/restore", json=dict(name="恢复模组", bundle=bundle)).json()
        assert restored["adventure"]["collection_id"] == "curse-of-strahd"
        with app.state.store.edit(rid) as live:
            live.update(busy=True, run_id="test-run")
        result = app.state.engine.apply_tool(rid, "test-run", "lookup_library", dict(query="海鬼", collection_id="ghosts-of-saltmarsh"))
        assert "error" in result
        result = app.state.engine.apply_tool(rid, "test-run", "lookup_library", dict(query="鸦阁城堡"))
        assert result["results"]
        with app.state.store.edit(rid) as live:
            live["busy"] = False
        assert host.put(prefix + "/adventure", json=dict(collection_id=None)).status_code == 200


def test_frontend_creation_and_settings_bind_atomically(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as host:
        assert host.get("/api/library/adventures").status_code == 401
        host.post("/api/auth/register", json=dict(username="host", password="test-password"))
        catalog = host.get("/api/library/adventures").json()["adventures"]
        assert any(item["id"] == "lost-mine-of-phandelver" for item in catalog)
        assert all(set(item) == {"id", "title", "edition"} for item in catalog)
        room = host.post("/api/rooms", json=dict(name="矿坑", adventure_id="lost-mine-of-phandelver", premise="")).json()
        assert room["adventure"]["collection_id"] == "lost-mine-of-phandelver"
        prefix = f"/api/rooms/{room['id']}"
        assert host.post(prefix + "/settings", json=dict(dm_profile="demo")).status_code == 200
        assert host.get(prefix).json()["adventure"]["collection_id"] == "lost-mine-of-phandelver"
        assert host.post(prefix + "/settings", json=dict(dm_profile="demo", adventure_id="players-handbook-2024")).status_code == 400
        assert host.get(prefix).json()["adventure"]["collection_id"] == "lost-mine-of-phandelver"
        assert host.post(prefix + "/settings", json=dict(dm_profile="demo", adventure_id=None)).status_code == 200
        assert "adventure" not in host.get(prefix).json()


def test_module_image_search_dnd_scope_and_visual_payload(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as host:
        host.post("/api/auth/register", json=dict(username="host", password="test-password"))
        room = host.post("/api/rooms", json=dict(name="地图", adventure_id="lost-mine-of-phandelver")).json()
        rid = room["id"]
        with app.state.store.edit(rid) as live:
            live.update(busy=True, run_id="test-map")
        engine = app.state.engine
        query = engine.apply_tool(rid, "test-map", "lookup_adventure_image", dict(query="克拉摩窝点 洞穴地图"))
        figure = query["results"][0]
        assert figure["locator"]["page"] == 9 and "bounds" in figure["locator"]
        assert figure["id"].startswith("lost-mine-of-phandelver:")
        result = engine.apply_tool(rid, "test-map", "lookup_adventure_image", {"image_id": figure["id"]})
        assert engine.apply_tool(rid, "test-map", "lookup_adventure_image", {
            "image_id": "the-lightless-beacon:visual:p016",
        }) == {"error": "当前模组没有这张图。"}
        call = {"id": "figure", "type": "function", "function": {
            "name": "lookup_adventure_image", "arguments": json.dumps({"image_id": figure["id"]}),
        }}
        receipt = models.library_tool_message(call["id"], result, visual_call=True)
        messages = [dict(role="assistant", content="", tool_calls=[call]), receipt]
        assert "_image_data" not in receipt
        nonvisual = models.library_image_messages({"model": "deepseek-v4-flash"}, messages)
        assert len(nonvisual) == 2 and "未启用图像输入" in nonvisual[-1]["content"]
        profile = {"model": "custom", "vision": True}
        visual = models.library_image_messages(profile, messages)
        assert base64.b64decode(visual[-1]["_image_data"]).startswith(b"\xff\xd8")
        assert visual[1]["tool_call_id"] == "figure" and visual[-1]["role"] == "user"
        assert models.chat_messages(visual)[-1]["content"][-1]["type"] == "image_url"
        anthropic = models.anthropic_protocol.request_body(profile, visual, [models.VISUAL_TOOL], False)
        assert anthropic["messages"][-1]["content"][-1]["source"]["media_type"] == "image/jpeg"
        responses = models.responses_protocol.request_body(profile, visual, [models.VISUAL_TOOL], False, 1000)
        assert responses["input"][-1]["content"][-1]["type"] == "input_image"
        gemini = models.gemini_protocol.request_body(profile, visual, [models.VISUAL_TOOL], 1000, set())
        assert gemini["contents"][-1]["parts"][-1]["inlineData"]["mimeType"] == "image/jpeg"
        assert "functionResponse" in gemini["contents"][-1]["parts"][0]
