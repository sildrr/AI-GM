import asyncio
import copy
import json
import pytest
from fastapi.testclient import TestClient
from app import progression as growth, commerce, dnd2024 as dnd, models, tactical
from app.engine import Engine
from app.playtest_scenarios import build_items_playtest, export_items_playtest
from app.restore import restore_bundle
from app.main import create_app
from app.store import Store
from test_main_battle_flow import ready, wait_room, create_call, settlement_call


def fixture():
    r = build_items_playtest("host", "fake")
    r["quests"]["supply_practice"]["status"] = "completed"
    source = dict(type="quest", id=r["quests"]["supply_practice"]["id"])
    return r, dict(source=source, xp_each=1800, reason="完成补给演练")


def test_party_award_includes_ai_offline_and_deduplicates_independently_of_items():
    r, args = fixture()
    r["characters"][1].update(owner="offline", mode="ai")
    result = growth.grant_experience(r, args)
    assert len(result["recipients"]) == 3 and result["waiting_for_confirmation"]
    assert all(
        c["dnd"]["xp"] == 2700 and c["dnd"]["level"] == 4 for c in r["characters"]
    )
    before = copy.deepcopy(r)
    assert growth.grant_experience(r, args | dict(xp_each=999))["duplicate"]
    assert r == before
    items = commerce.grant_rewards(
        r,
        dict(
            source=args["source"],
            recipient_id=r["characters"][0]["id"],
            items=[dict(definition_id="coin-gp", quantity=1)],
            reason="金币",
        ),
    )
    assert not items.get("duplicate")
    assert len(r["reward_ledger"]) == len(r["experience_ledger"]) == 1


def test_multilevel_growth_retains_spent_slots_and_does_not_revive():
    r, args = fixture()
    hero = r["characters"][0]
    hero["hp"] = 0
    hero["conditions"] = ["unconscious", "prone"]
    hero["dnd"]["death"]["failures"] = 2
    slots = copy.deepcopy(hero["dnd"]["slots"])
    before = hero["max_hp"]
    growth.grant_experience(r, args | dict(xp_each=5600))
    s = hero["dnd"]
    confirmation = s["level_confirmation"]
    assert s["level"] == 5 and s["xp"] == 6500 and s["proficiency"] == 3
    assert confirmation["from_level"] == 3 and confirmation["to_level"] == 5
    assert len(confirmation["changes"]) == 2 and hero["max_hp"] > before
    assert (
        hero["hp"] == 0
        and s["death"]["failures"] == 2
        and "unconscious" in hero["conditions"]
    )
    for key, slot in s["slots"].items():
        assert slot["max"] - slot["remaining"] == slots.get(key, {}).get("max", 0)
    assert s["resources"]["second_wind"] == 0
    with pytest.raises(ValueError, match="变化"):
        growth.confirm(r, hero, "stale")
    growth.confirm(r, hero, confirmation["id"])
    assert "level_confirmation" not in s and growth.pending(r)


@pytest.mark.parametrize("bad", [0, -1, True, 1.5, "200", 1000001])
def test_invalid_award_is_atomic(bad):
    r, args = fixture()
    before = copy.deepcopy(r)
    with pytest.raises(ValueError):
        growth.grant_experience(r, args | dict(xp_each=bad))
    # No resources/XP were changed; an empty ledger is harmless.
    r.pop("experience_ledger", None)
    assert r == before


def test_sources_combat_and_xp_caps_are_validated_before_any_party_changes():
    for source in [
        dict(type="quest", id="missing"),
        dict(type="battle", id="missing"),
        dict(type="other", id="fake"),
    ]:
        r, args = fixture()
        with pytest.raises(ValueError):
            growth.grant_experience(r, args | dict(source=source))
        assert all(c["dnd"]["xp"] == 900 for c in r["characters"])
    r, args = fixture()
    r["characters"][-1]["dnd"]["xp"] = 10000000
    before = copy.deepcopy(r["characters"])
    with pytest.raises(ValueError):
        growth.grant_experience(r, args)
    assert r["characters"] == before
    r, args = fixture()
    r["combat"] = dict(encounter_id="won", active=True, outcome="victory")
    with pytest.raises(ValueError):
        growth.grant_experience(r, args | dict(source=dict(type="battle", id="won")))
    r["combat"]["active"] = False
    assert growth.grant_experience(
        r, args | dict(source=dict(type="battle", id="won"))
    )["waiting_for_confirmation"]


def test_level20_and_pending_confirmation_merging():
    r, args = fixture()
    c = r["characters"][0]
    growth.apply_xp(r, c, 1800)
    old = c["dnd"]["level_confirmation"]["id"]
    growth.apply_xp(r, c, 3800)
    item = c["dnd"]["level_confirmation"]
    assert item["id"] != old and (item["from_level"], item["to_level"]) == (3, 5)
    assert [v["level"] for v in item["changes"]] == [4, 5]
    growth.apply_xp(r, c, 1000000)
    assert c["dnd"]["level"] == 20
    growth.confirm(r, c, c["dnd"]["level_confirmation"]["id"])
    growth.apply_xp(r, c, 100)
    assert c["dnd"]["level"] == 20 and not c["dnd"].get("level_confirmation")


def test_export_restore_preserves_pending_confirmation_and_reward_deduplication():
    r, args = fixture()
    growth.grant_experience(r, args)
    bundle = export_items_playtest(r)
    restored = restore_bundle(bundle, "恢复升级", "new-owner", "fake")
    assert restored["experience_ledger"] == r["experience_ledger"]
    assert (
        restored["characters"][0]["dnd"]["level_confirmation"]
        == r["characters"][0]["dnd"]["level_confirmation"]
    )
    before = copy.deepcopy(restored["characters"])
    assert (
        growth.grant_experience(restored, args)["duplicate"]
        and restored["characters"] == before
    )
    bundle["characters"][0]["dnd"]["level_confirmation"]["to_level"] = 20
    from fastapi import HTTPException

    with pytest.raises(HTTPException):
        restore_bundle(bundle, "错误存档", "owner", "fake")


def test_account_permissions_gate_story_and_reject_stale_confirmation(tmp_path):
    app = create_app(tmp_path, battle_lab=False)
    with TestClient(app) as host, TestClient(app) as guest:
        rid = ready(app, host)
        prefix = f"/api/rooms/{rid}"
        r = app.state.store.get("rooms", rid)
        guest_id = r["characters"][1]["id"]
        code = host.post(prefix + "/invites/" + guest_id).json()["code"]
        guest.post(
            "/api/auth/register", json=dict(username="guest", password="test-password")
        )
        assert guest.post("/api/join", json=dict(code=code)).status_code == 200
        with app.state.store.edit(rid) as live:
            for c in live["characters"]:
                growth.apply_xp(live, c, 300)
        room = host.get(prefix).json()
        assert len(room["pending_level_ups"]) == 3
        assert host.post(prefix + "/turn").status_code == 409
        c = room["characters"][0]
        assert (
            host.post(
                prefix + "/actions",
                json=dict(
                    character_id=c["id"],
                    version=c["control_version"],
                    request_id="blocked-action",
                    text="继续",
                ),
            ).status_code
            == 409
        )

        def confirm(client, c, key="confirm-level", token=None):
            return client.post(
                prefix + "/dnd/command",
                json=dict(
                    request_id=key,
                    command=dict(
                        op="confirm_level_up",
                        actor_id=c["id"],
                        confirmation_id=token or c["dnd"]["level_confirmation"]["id"],
                    ),
                ),
            )

        assert confirm(host, room["characters"][1]).status_code == 403
        assert confirm(guest, c).status_code == 403
        assert confirm(host, c, token="stale").status_code == 400
        assert confirm(host, c).status_code == 200
        assert confirm(host, c).status_code == 200  # idempotent retry
        assert confirm(host, room["characters"][2], key="confirm-ai").status_code == 200
        assert host.post(prefix + "/turn").status_code == 409  # guest still pending
        # Owner may confirm while character remains AI-controlled; no takeover needed.
        assert confirm(guest, room["characters"][1]).status_code == 200
        assert not host.get(prefix).json()["pending_level_ups"]
        assert not app.state.store.get("rooms", rid)["busy"]


def test_dm_reward_tool_stops_story_and_blocks_legacy_xp(tmp_path, monkeypatch):
    app = create_app(tmp_path, battle_lab=False)
    seen = []

    async def fake(profile, messages, tools=None):
        if "本次唯一指定角色" in messages[0]["content"]:
            return dict(role="assistant", content="我观察补给站。")
        seen.append(1)
        names = [t["function"]["name"] for t in tools or []]
        assert "grant_experience" in names
        q = app.state.store.get("rooms", rid)["quests"]["done"]["id"]

        def call(name, args, key):
            return dict(
                id=key,
                type="function",
                function=dict(name=name, arguments=json.dumps(args)),
            )

        return dict(
            role="assistant",
            tool_calls=[
                call(
                    "grant_experience",
                    dict(
                        source=dict(type="quest", id=q), xp_each=300, reason="任务完成"
                    ),
                    "xp",
                ),
                create_call(app.state.store.get("rooms", rid), "not-now"),
            ],
        )

    monkeypatch.setattr(models, "complete", fake)
    with TestClient(app) as client:
        rid = ready(app, client)
        with app.state.store.edit(rid) as r:
            r["quests"] = {
                "done": dict(id="done-quest", status="completed", name="任务")
            }
        assert client.post(f"/api/rooms/{rid}/turn").status_code == 200
        r = wait_room(app, rid, lambda r: not r["busy"])
        assert len(seen) == 1 and not r.get("combat") and len(growth.pending(r)) == 3
        assert all(c["dnd"]["level"] == 2 for c in r["characters"])
        assert "确认" in r["events"][-1]["text"]
        with app.state.store.edit(rid) as live:
            live.update(busy=True, run_id="test")
        response = app.state.engine.apply_tool(
            rid,
            "test",
            "dnd_resolve",
            dict(command=dict(op="xp", actor_id=r["characters"][0]["id"], amount=500)),
        )
        assert "error" in response


def test_aftermath_award_retry_does_not_duplicate_xp(tmp_path, monkeypatch):
    r, args = fixture()
    r.update(busy=True, run_id="after", party_confirmed=True)
    dnd.execute(r, tactical.example(r))
    r["combat"].update(active=False, outcome="victory", story_status="pending")
    store = Store(tmp_path / "game.sqlite3")
    store.put("rooms", r)
    store.put("profiles", dict(id="fake", tools=True))
    engine = Engine(store)
    attempts = []

    async def fake(profile, messages, tools=None):
        attempts.append(1)
        if any(t["function"]["name"] == "settle_scene" for t in tools or []):
            return settlement_call()
        if not tools:
            return dict(role="assistant", content="演练获胜。请确认升级内容。")
        if messages[-1]["role"] == "tool":
            return dict(role="assistant", content="演练获胜。请确认升级内容。")
        return dict(
            role="assistant",
            tool_calls=[
                dict(
                    id="xp",
                    type="function",
                    function=dict(
                        name="grant_experience",
                        arguments=json.dumps(
                            dict(
                                source=dict(
                                    type="battle", id=r["combat"]["encounter_id"]
                                ),
                                xp_each=1800,
                                reason="胜利",
                            )
                        ),
                    ),
                )
            ],
        )

    monkeypatch.setattr(models, "complete", fake)
    asyncio.run(engine.aftermath(r["id"], "after"))
    saved = store.get("rooms", r["id"])
    assert saved["combat"]["story_status"] == "done" and len(growth.pending(saved)) == 3
    assert all(c["dnd"]["xp"] == 2700 for c in saved["characters"])
    with store.edit(r["id"]) as live:
        live.update(busy=True)
        live["combat"]["story_status"] = "pending"
    asyncio.run(engine.aftermath(r["id"], "after"))
    assert all(
        c["dnd"]["xp"] == 2700 for c in store.get("rooms", r["id"])["characters"]
    )


def test_below_threshold_reward_does_not_block_and_pending_blocks_new_battles():
    r, args = fixture()
    result = growth.grant_experience(r, args | dict(xp_each=100))
    assert not result["waiting_for_confirmation"] and not growth.pending(r)
    assert all(
        c["dnd"]["xp"] == 1000 and c["dnd"]["level"] == 3 for c in r["characters"]
    )
    growth.apply_xp(r, r["characters"][0], 1700)
    before = copy.deepcopy(r)
    with pytest.raises(ValueError, match="确认升级"):
        dnd.execute(r, tactical.example(r))
    assert r == before
