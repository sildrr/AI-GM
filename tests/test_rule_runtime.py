"""Real state transitions through authored JSON, without models or live databases."""

import copy
import json
import shutil
import pytest
from fastapi.testclient import TestClient
from app import rule_runtime as runtime, rules, dnd2024 as dnd, tactical
from app.rule_library import Library, ROOT, library
from app.main import create_app
from test_battle_improvements import setup, command, fallen
from test_class_abilities import build, fixed


def intent(room, c, identifier="feature.second_wind", **changes):
    value = dict(
        schema_version="0.2.0",
        request_id="runtime-request-001",
        definition_id=identifier,
        trigger_id="use",
        actor_id=c["id"],
        expected_revision=room["revision"],
        expected_control_version=c.get("control_version", 0),
        selections=[],
    )
    return value | changes


def custom_library(tmp_path, edit):
    root = tmp_path / "rules"
    shutil.copytree(ROOT, root)
    path = root / "rules/fighter/core/second-wind.rule.json"
    doc = json.loads(path.read_text())
    edit(doc)
    path.write_text(json.dumps(doc, ensure_ascii=False))
    return Library(root)


def test_live_library_validated_and_complete_sources():
    lib = library()
    assert len(lib.definitions) == len(list(ROOT.glob("rules/**/*.rule.json")))
    assert all(s["execution_ready"] for s in lib.status.values())
    assert all(d.provenance.sources[0].sha256 for d in lib.pack.definitions)


def test_exact_retry_returns_same_result_without_dice_or_cost(monkeypatch):
    room, c = setup()
    c["hp"] = 1
    fixed(monkeypatch, 3)
    req = intent(room, c)
    result = runtime.execute(room, req)
    saved = copy.deepcopy(room)
    monkeypatch.setattr(rules.dice, "roll_dice", lambda *_: pytest.fail("retry rolled"))
    assert runtime.execute(room, req) == result
    assert room == saved
    with pytest.raises(ValueError):
        runtime.execute(room, req | {"definition_id": "action.dash"})
    assert room == saved


@pytest.mark.parametrize(
    "change", [{"expected_revision": -1}, {"expected_control_version": 12}]
)
def test_stale_version_cannot_spend(change):
    room, c = setup()
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        runtime.execute(room, intent(room, c, **change))
    assert room == before


def test_json_parameters_drive_real_settlement_without_python_handler(
    tmp_path, monkeypatch
):
    lib = custom_library(
        tmp_path,
        lambda doc: doc["definition"]["programs"][0]["steps"][0].update(sides=6),
    )
    room, c = setup()
    c["hp"] = 1
    seen = []
    monkeypatch.setattr(
        rules.dice, "roll_dice", lambda n, sides: seen.append(sides) or [sides] * n
    )
    runtime.execute(room, intent(room, c), lib=lib)
    assert seen == [6] and c["hp"] == 8
    assert lib.digest != library().digest


def test_late_failure_rolls_back_hp_costs_limits_and_history(tmp_path, monkeypatch):
    def edit(doc):
        doc["definition"]["programs"][0]["steps"].append(
            dict(
                id="bad",
                type="heal",
                subject="actor",
                amount=dict(
                    type="operation",
                    op="divide",
                    args=[
                        dict(type="constant", value=1),
                        dict(
                            type="operation",
                            op="subtract",
                            args=[
                                dict(type="reference", path="target.hp"),
                                dict(type="reference", path="target.hp"),
                            ],
                        ),
                    ],
                ),
            )
        )

    lib = custom_library(tmp_path, edit)
    room, c = setup()
    c["hp"] = 1
    before = copy.deepcopy(room)
    fixed(monkeypatch, 3)
    with pytest.raises(ValueError, match="除零"):
        runtime.execute(room, intent(room, c), lib=lib)
    assert room == before


def test_unsupported_deferred_cost_is_rejected_before_roll_or_spend(
    tmp_path, monkeypatch
):
    lib = custom_library(
        tmp_path,
        lambda doc: doc["definition"]["programs"][0]["costs"][0].update(
            commit_at="resolution"
        ),
    )
    room, c = setup()
    before = copy.deepcopy(room)
    monkeypatch.setattr(
        rules.dice, "roll_dice", lambda *_: pytest.fail("unsupported rule rolled")
    )
    assert not lib.status["feature.second_wind"]["execution_ready"]
    with pytest.raises(ValueError, match="尚缺执行适配"):
        runtime.execute(room, intent(room, c), lib=lib)
    assert room == before


def test_event_trigger_cannot_be_activated_by_client():
    room, c, _ = build("cleric", 17, "life-domain")
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        runtime.execute(
            room, intent(room, c, "feature.supreme_healing", trigger_id="maximize")
        )
    assert room == before


def test_bless_is_persisted_rolls_each_time_and_expires(monkeypatch):
    room, c, _ = build("cleric", 5)
    c["dnd"]["prepared"] = ["bless"]
    fixed(monkeypatch, 2)
    command(room, c, "cast", spell="bless", slot_level=1, targets=[c["id"]])
    assert len([e for e in c["dnd"]["effects"] if e["type"] == "rule_modifier"]) == 2
    for _ in range(2):
        with rules.capture_rolls() as rolls:
            result = dnd.d20(c, "wis", "save")
        assert len([r for r in rolls if r["notation"] == "1d4"]) == 1
        assert result["total"] >= 4
    room["elapsed_hours"] = 1 / 60
    runtime.expire(room)
    assert not any(e["type"] == "rule_modifier" for e in c["dnd"]["effects"])
    assert not c["dnd"]["concentration"]


def test_bless_does_not_double_native_bonus(monkeypatch):
    room, c, _ = build("cleric", 5)
    c["dnd"]["prepared"] = ["bless"]
    fixed(monkeypatch, 2)
    command(room, c, "cast", spell="bless", slot_level=1, targets=[c["id"]])
    c["dnd"]["effects"].append(dict(type="bless", source="legacy"))
    with rules.capture_rolls() as rolls:
        dnd.d20(c, "wis", "save")
    assert len([r for r in rolls if r["notation"] == "1d4"]) == 1


def test_direct_new_intent_obeys_shared_turn_budget(monkeypatch):
    room, c = setup()
    fixed(monkeypatch, 3)
    result = command(room, c, "rule", intent=intent(room, c))
    assert result["engine"] == "rule-contract/0.2"
    assert room["combat"]["budgets"][c["id"]]["bonus"] == 0
    before = copy.deepcopy(room)
    with pytest.raises(ValueError, match="附赠动作"):
        runtime.execute(room, intent(room, c, request_id="runtime-other-request"))
    assert room == before


def test_http_inspection_permissions_actor_binding_and_request_identity(
    tmp_path, monkeypatch
):
    app = create_app(tmp_path, battle_lab=True)
    monkeypatch.setattr(app.state.engine.battles, "kick", lambda _: None)
    with TestClient(app) as client:
        assert client.get("/api/dnd/executor").status_code == 401
        client.post(
            "/api/auth/register",
            json=dict(username="runtime", password="test-password"),
        )
        assert len(client.get("/api/dnd/executor").json()["definitions"]) == len(
            library().definitions
        )
        assert (
            client.get("/api/dnd/executor/feature.second_wind").json()["definition"][
                "name"
            ]
            == "回气"
        )
        room = client.post("/api/rooms", json=dict(name="runtime test")).json()
        rid = room["id"]
        with app.state.store.edit(rid) as live:
            c = live["characters"][0]
            c["role"] = "战士"
            c.pop("dnd")
            dnd.initialize(c)
            req = intent(live, c)
            cid = c["id"]
            other = live["characters"][1]["id"]
        req["expected_revision"] = app.state.store.get("rooms", rid)["revision"]
        endpoint = "/api/rooms/" + rid + "/dnd/command"
        payload = dict(
            request_id="http-rule-request-001",
            command=dict(op="rule", actor_id=cid, intent=req),
        )
        response = client.post(endpoint, json=payload)
        assert response.status_code == 200, response.text
        assert client.post(endpoint, json=payload).json() == response.json()
        changed = copy.deepcopy(payload)
        changed["command"]["intent"]["expected_revision"] += 1
        assert client.post(endpoint, json=changed).status_code == 400
        forged = copy.deepcopy(payload)
        forged["request_id"] = "http-rule-request-002"
        forged["command"]["intent"]["actor_id"] = other
        assert client.post(endpoint, json=forged).status_code == 400


def test_passive_events_are_auditable_and_do_not_double_apply(monkeypatch):
    room, c, _ = build("cleric", 17, "life-domain")
    ally = fallen(room)
    ally["max_hp"] = 100
    c["dnd"]["prepared"] = ["healing-word"]
    c["hp"] = 20
    monkeypatch.setattr(
        rules.dice, "roll_dice", lambda *_: pytest.fail("maximized healing rolled")
    )
    result = command(
        room, c, "cast", spell="healing-word", slot_level=1, targets=[ally["id"]]
    )
    assert ally["hp"] == 8 + dnd.modifier(c["dnd"]["abilities"]["wis"]) + 3
    assert c["hp"] == 23
    assert {r.get("definition_id") for r in result["trace"]} >= {
        "feature.supreme_healing",
        "feature.disciple_of_life",
        "feature.blessed_healer",
    }


def test_unsupported_context_is_not_mistaken_for_executable_data(tmp_path):
    def edit(doc):
        # The author may declare a field, but that does not create a server producer.
        p = tmp_path / "rules/common.json"
        common = json.loads(p.read_text())
        common["context"].append(
            dict(
                path=dict(type="reference", path="actor.future_bonus"),
                value_type="integer",
                visibility="public",
            )
        )
        p.write_text(json.dumps(common))
        doc["definition"]["programs"][0]["steps"][0]["add"] = dict(
            type="reference", path="actor.future_bonus"
        )

    lib = custom_library(tmp_path, edit)
    assert (
        "context:actor.future_bonus" in lib.status["feature.second_wind"]["unsupported"]
    )
