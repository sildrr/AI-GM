from fastapi.testclient import TestClient

from app.companions import catalog, performance_prompt
from app.main import create_app


def test_new_main_room_adds_only_selected_performers_and_joins_chat(tmp_path):
    app = create_app(tmp_path, battle_lab=False)
    app.state.store.put(
        "profiles",
        dict(id="test-model", name="Kimi", model="moonshot-v1-test", protocol="openai"),
    )
    with TestClient(app) as client:
        assert client.post(
            "/api/auth/register", json=dict(username="host", password="test-password")
        ).is_success
        room = client.post("/api/rooms", json=dict(name="单人创建")).json()
        assert [c["mode"] for c in room["characters"]] == ["human"]
        path = f"/api/rooms/{room['id']}"
        for key in catalog()["personas"]:
            assert performance_prompt({"companion_id": key})
        payload = dict(
            name="伊莱恩", role="法师", profile_id="test-model", companion_id="kimi"
        )
        assert (
            client.post(
                path + "/characters", json=payload | {"companion_id": "unknown"}
            ).status_code
            == 400
        )
        result = client.post(path + "/characters", json=payload)
        assert result.is_success, result.text
        game = client.get(path).json()
        added = game["characters"][1]
        assert added["companion_id"] == "kimi"
        assert added["id"] in game["character_creation_ids"]
        chat = client.get(path + "/companion-chat").json()
        assert [c["id"] for c in chat["companions"]] == ["kimi"]
        assert chat["companions"][0]["available"]


def test_local_profile_file_preserves_existing_blank_key_and_loads_protocols(tmp_path):
    app = create_app(tmp_path, battle_lab=False)
    store = app.state.store
    store.put(
        "profiles",
        dict(id="old", model="deepseek-v4-flash", name="已有", api_key="prior-key"),
    )
    (tmp_path / "model-profiles.toml").write_text(
        """
[defaults]
base_url = "https://gateway.example/v1"
stream = true

[[models]]
id = "old"
companion_id = "deepseek"
name = "深度"
model = "deepseek-v4-flash"
api_key = ""

[[models]]
id = "anthropic-model"
companion_id = "claude"
name = "测试模型甲"
model = "proxy-alpha"
api_key = "fake-alpha-key"
protocol = "anthropic"

[[models]]
id = "openai-model"
companion_id = "gemini"
name = "测试模型乙"
model = "proxy-beta"
api_key = "fake-beta-key"
""",
        encoding="utf-8",
    )
    with TestClient(app) as client:
        client.post(
            "/api/auth/register", json=dict(username="host", password="test-password")
        )
        assert store.get("profiles", "old")["api_key"] == "prior-key"
        profiles = {p["id"]: p for p in client.get("/api/bootstrap").json()["profiles"]}
        assert profiles["anthropic-model"]["protocol"] == "anthropic"
        assert profiles["openai-model"]["protocol"] == "openai"
        assert profiles["openai-model"]["companion_id"] == "gemini"
        assert profiles["anthropic-model"]["base_url"] == "https://gateway.example/v1"
        assert all("api_key" not in p for p in profiles.values())
