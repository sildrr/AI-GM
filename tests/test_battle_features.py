import copy
import pytest
from fastapi.testclient import TestClient
from app import tactical, rules, dnd2024 as dnd
from app.main import create_app
from test_battle_improvements import setup, command


def test_second_wind_uses_bonus_and_one_charge_but_does_not_need_action(monkeypatch):
    room, c = setup()
    c["hp"] = max(1, c["max_hp"] - 8)
    budget = room["combat"]["budgets"][c["id"]]
    budget["action"] = 0
    before = copy.deepcopy(budget)
    charges = c["dnd"]["resources"]["second_wind"]
    hp = c["hp"]
    options = tactical.feature_options(room, c["id"])
    assert options[0]["available"] and options[0]["cost"] == "bonus"
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, s: [4] * n)
    result = command(room, c, "feature", feature="second_wind")
    assert c["hp"] == min(c["max_hp"], hp + 5)
    assert budget == before | dict(bonus=0)
    assert c["dnd"]["resources"]["second_wind"] == charges - 1
    assert result["rolls"][0]["notation"] == "d10"
    assert not tactical.feature_options(room, c["id"])[0]["available"]
    assert (
        "附赠动作" in tactical.feature_options(room, c["id"])[0]["unavailable_reason"]
    )
    with pytest.raises(ValueError, match="资源"):
        command(room, c, "feature", feature="second_wind")
    assert c["dnd"]["resources"]["second_wind"] == charges - 1


def test_second_wind_unavailable_when_spent_or_incapacitated():
    room, c = setup()
    c["dnd"]["resources"]["second_wind"] = 0
    option = tactical.feature_options(room, c["id"])[0]
    assert option["remaining"] == 0 and "次数" in option["unavailable_reason"]
    before = copy.deepcopy(room["combat"]["budgets"][c["id"]])
    with pytest.raises(ValueError):
        command(room, c, "feature", feature="second_wind")
    assert room["combat"]["budgets"][c["id"]] == before
    c["dnd"]["resources"]["second_wind"] = 1
    c["hp"] = 0
    assert "失能" in tactical.feature_options(room, c["id"])[0]["unavailable_reason"]


def test_only_supported_player_features_are_advertised_and_npcs_cannot_use_second_wind():
    room, c = setup()
    enemy = room["combat"]["enemies"][0]
    assert tactical.feature_options(room, enemy["id"]) == []
    room["combat"]["index"] = room["combat"]["order"].index(enemy["id"])
    with pytest.raises(ValueError):
        command(room, enemy, "feature", feature="second_wind")
    c["dnd"]["class_id"] = "barbarian"
    assert tactical.feature_options(room, c["id"]) == []


def test_second_wind_http_entry_recomputes_availability_and_request_is_idempotent(
    tmp_path, monkeypatch
):
    app = create_app(tmp_path, battle_lab=True)
    monkeypatch.setattr(app.state.engine.battles, "kick", lambda rid: None)
    with TestClient(app) as client:
        client.post(
            "/api/auth/register",
            json=dict(username="fighter", password="test-password"),
        )
        room = client.post("/api/rooms", json=dict(name="feature test")).json()
        rid = room["id"]
        cid = room["characters"][0]["id"]
        prefix = "/api/rooms/" + rid
        with app.state.store.edit(rid) as live:
            fighter = live["characters"][0]
            fighter["role"] = "战士"
            fighter.pop("dnd")
            dnd.initialize(fighter)
        assert client.post(prefix + "/battle/example").status_code == 200
        with app.state.store.edit(rid) as live:
            live["combat"]["index"] = live["combat"]["order"].index(cid)
            live["combat"]["budgets"][cid]["action"] = 0
        view = client.get(prefix + "/battle/view").json()
        assert view["feature_options"][0]["available"]
        payload = dict(
            request_id="second-wind-once",
            command=dict(
                op="feature",
                feature="second_wind",
                actor_id=cid,
                turn_id=view["combat"]["turn_id"],
            ),
        )
        assert client.post(prefix + "/dnd/command", json=payload).status_code == 200
        assert client.post(prefix + "/dnd/command", json=payload).status_code == 200
        saved = client.get(prefix + "/battle/view").json()
        assert saved["feature_options"][0]["remaining"] == 1
        assert not saved["feature_options"][0]["available"]
        assert saved["combat"]["budgets"][cid]["action"] == 0
        assert saved["combat"]["budgets"][cid]["bonus"] == 0
        assert len([e for e in saved["events"] if e.get("operation") == "feature"]) == 1
