import copy
import asyncio
import json
import pytest
from fastapi.testclient import TestClient
from app.main import create_app
from app import inventory as inv, commerce, dnd2024 as dnd, tactical, models
from test_inventory import give, quantity
from party_fixture import add_test_teammates


def create(app, client):
    client.post(
        "/api/auth/register", json=dict(username="host", password="test-password")
    )
    r = client.post("/api/rooms", json=dict(name="物品API")).json()
    rid = r["id"]
    with app.state.store.edit(rid) as room:
        add_test_teammates(room)
        room["character_creation_ids"] = []
        room["party_confirmed"] = True
    return rid


def post(client, rid, cmd, key="goods-request-1"):
    return client.post(
        "/api/rooms/" + rid + "/inventory/command",
        json=dict(request_id=key, command=cmd),
    )


def test_ai_bag_delegation_is_revoked_immediately_on_human_takeover(tmp_path):
    app = create_app(tmp_path, battle_lab=False)
    with TestClient(app) as host, TestClient(app) as guest:
        rid = create(app, host)
        r = app.state.store.get("rooms", rid)
        host_id = r["characters"][0]["id"]
        guest_id = r["characters"][1]["id"]
        code = host.post(f"/api/rooms/{rid}/invites/{guest_id}").json()["code"]
        guest.post(
            "/api/auth/register", json=dict(username="guest", password="test-password")
        )
        assert guest.post("/api/join", json=dict(code=code)).status_code == 200
        with app.state.store.edit(rid) as live:
            p = give(live, live["characters"][1], "potion-of-healing", 5)
            pid = p["id"]
        cmd = dict(
            op="transfer_item",
            actor_id=guest_id,
            item_id=pid,
            target_id=host_id,
            quantity=1,
        )
        assert post(host, rid, cmd).status_code == 403
        v = app.state.store.get("rooms", rid)["characters"][1]["control_version"]
        assert (
            guest.post(
                f"/api/rooms/{rid}/control/{guest_id}",
                json=dict(mode="ai", version=v, handoff="保护队友"),
            ).status_code
            == 200
        )
        assert post(host, rid, cmd, "ai-transfer").status_code == 200
        assert post(host, rid, cmd, "ai-transfer").status_code == 200
        saved = app.state.store.get("rooms", rid)
        assert (
            quantity(saved["characters"][0], "potion-of-healing") == 1
            and quantity(saved["characters"][1], "potion-of-healing") == 4
        )
        v = saved["characters"][1]["control_version"]
        assert (
            guest.post(
                f"/api/rooms/{rid}/control/{guest_id}",
                json=dict(mode="human", version=v, handoff=""),
            ).status_code
            == 200
        )
        assert post(host, rid, cmd, "after-takeover").status_code == 403


def test_rejected_transfer_is_atomic_when_destination_cannot_carry_it(tmp_path):
    app = create_app(tmp_path, battle_lab=False)
    with TestClient(app) as client:
        rid = create(app, client)
        with app.state.store.edit(rid) as room:
            p = give(room, room["characters"][0], "plate", 3)
            pid = p["id"]
            room["characters"][1]["dnd"]["abilities"]["str"] = 1
        before = app.state.store.get("rooms", rid)
        cmd = dict(
            op="transfer_item",
            actor_id=before["characters"][0]["id"],
            item_id=pid,
            target_id=before["characters"][1]["id"],
            quantity=1,
        )
        response = post(client, rid, cmd)
        assert response.status_code == 400 and "负重" in response.json()["detail"]
        assert app.state.store.get("rooms", rid) == before


def test_combat_item_api_rejects_out_of_turn_and_duplicate_consumption(
    tmp_path, monkeypatch
):
    app = create_app(tmp_path, battle_lab=True)
    monkeypatch.setattr(app.state.engine.battles, "kick", lambda _: None)
    with TestClient(app) as client:
        rid = create(app, client)
        with app.state.store.edit(rid) as room:
            p = give(room, room["characters"][0], "potion-of-healing", 2)
            pid = p["id"]
            cid = room["characters"][0]["id"]
            room["characters"][0]["hp"] = 1
        client.post(f"/api/rooms/{rid}/battle/example")
        with app.state.store.edit(rid) as room:
            room["combat"]["index"] = room["combat"]["order"].index(cid)
        r = app.state.store.get("rooms", rid)
        cmd = dict(
            op="use_item",
            actor_id=cid,
            item_id=pid,
            target_id=cid,
            turn_id=tactical.turn_id(r),
        )
        assert post(client, rid, cmd, "potion-once").status_code == 200
        assert post(client, rid, cmd, "potion-once").status_code == 200
        saved = app.state.store.get("rooms", rid)
        assert quantity(saved["characters"][0], "potion-of-healing") == 1
        assert saved["combat"]["budgets"][cid]["bonus"] == 0
        assert post(client, rid, cmd, "potion-again").status_code == 400


def test_trade_cash_settlement_idempotent_and_outsiders_cannot_access(tmp_path):
    app = create_app(tmp_path, battle_lab=False)
    with TestClient(app) as client:
        rid = create(app, client)
        with app.state.store.edit(rid) as room:
            c = room["characters"][0]
            cid = c["id"]
            give(room, c, "coin-gp", 100)
            offer = commerce.open_trade(
                room,
                dict(
                    merchant_ref="shop",
                    merchant_name="商人",
                    actor_id=cid,
                    initial_stock=[
                        dict(definition_id="potion-of-healing", quantity=3),
                        dict(definition_id="coin-gp", quantity=100),
                    ],
                ),
            )
        state = client.get(f"/api/rooms/{rid}/inventory").json()
        p = next(
            i
            for i in state["trade"]["merchant"]["items"]
            if i["definition_id"] == "potion-of-healing"
        )
        response = post(
            client,
            rid,
            dict(
                op="quote_trade",
                actor_id=cid,
                trade_id=offer["trade_id"],
                buy=[dict(item_id=p["id"], quantity=1)],
                sell=[],
            ),
            "quote-trade",
        )
        assert response.status_code == 200
        q = response.json()
        cmd = dict(op="commit_trade", actor_id=cid, quote_id=q["id"])
        assert post(client, rid, cmd, "commit-once").status_code == 200
        assert post(client, rid, cmd, "commit-once").status_code == 200
        saved = app.state.store.get("rooms", rid)
        assert quantity(saved["characters"][0], "potion-of-healing") == 1
        assert inv.balance(saved, inv.items(saved["characters"][0])) == 5000
        client.post("/api/auth/logout")
        client.post(
            "/api/auth/register",
            json=dict(username="outside", password="test-password"),
        )
        assert client.get(f"/api/rooms/{rid}/inventory").status_code in (403, 404)


def test_export_restore_keeps_items_merchant_cash_and_reward_ledger(
    tmp_path, monkeypatch
):
    app = create_app(tmp_path, battle_lab=False)
    monkeypatch.setattr(app.state.engine.battles, "kick", lambda _: None)
    with TestClient(app) as client:
        rid = create(app, client)
        with app.state.store.edit(rid) as room:
            c = room["characters"][0]
            cid = c["id"]
            custom = commerce.register_item(
                room,
                dict(
                    ref="token",
                    name="行会徽记",
                    base_price_cp=25,
                    unit_weight_g=10,
                    unit_bulk=10,
                    stack_max=10,
                ),
            )["definition_id"]
            q = commerce.record_quest(room, dict(quest_ref="job", name="护送"))
            commerce.complete_quest(room, dict(quest_ref="job"))
            reward = dict(
                source=dict(type="quest", id=q["id"]),
                recipient_id=cid,
                items=[dict(definition_id=custom, quantity=3)],
                reason="护送完成",
            )
            commerce.grant_rewards(room, reward)
            bonus = commerce.record_quest(room, dict(quest_ref="bonus", name="交货"))
            commerce.complete_quest(room, dict(quest_ref="bonus"))
            team_reward = dict(
                source=dict(type="quest", id=bonus["id"]),
                allocations=[
                    dict(
                        recipient_id=member["id"],
                        items=[dict(definition_id="coin-gp", quantity=10)],
                    )
                    for member in room["characters"]
                ],
                reason="交货完成",
            )
            commerce.grant_rewards(room, team_reward)
            commerce.open_trade(
                room,
                dict(
                    merchant_ref="shop",
                    merchant_name="商人",
                    actor_id=cid,
                    initial_stock=[dict(definition_id="coin-gp", quantity=12)],
                ),
            )
        old = app.state.store.get("rooms", rid)
        bundle = client.get(f"/api/rooms/{rid}/export").json()
        response = client.post(
            "/api/restore", json=dict(bundle=bundle, name="物品副本", dm_profile="demo")
        )
        assert response.status_code == 200, response.text
        new = app.state.store.get("rooms", response.json()["id"])
        assert (
            new["characters"][0]["dnd"]["inventory"]
            == old["characters"][0]["dnd"]["inventory"]
        )
        assert new["reward_ledger"] == old["reward_ledger"]
        assert inv.balance(new, new["merchants"]["shop"]["items"]) == 1200
        assert "pending_trade" not in new and "trade_quotes" not in new
        assert commerce.grant_rewards(new, reward)["duplicate"]
        assert commerce.grant_rewards(new, team_reward)["duplicate"]
        assert all(quantity(member, "coin-gp") == 10 for member in new["characters"])
        bad = copy.deepcopy(bundle)
        bad["characters"][0]["dnd"]["inventory"][0]["quantity"] = 999999
        assert (
            client.post(
                "/api/restore", json=dict(bundle=bad, name="非法", dm_profile="demo")
            ).status_code
            == 400
        )


def test_aftermath_retries_keep_awarded_items_without_duplication(
    tmp_path, monkeypatch
):
    app = create_app(tmp_path, battle_lab=False)
    monkeypatch.setattr(app.state.engine.battles, "kick", lambda _: None)
    with TestClient(app) as client:
        rid = create(app, client)
        app.state.store.put("profiles", dict(id="fake", model="test", tools=True))
        with app.state.store.edit(rid) as room:
            room["dm_profile"] = "fake"
            dnd.execute(room, tactical.example(room))
            room["combat"].update(active=False, outcome="victory")
            room.update(busy=True, run_id="first")
        source = app.state.store.get("rooms", rid)
        attempt = []

        async def fake(profile, messages, tools=None):
            from test_main_battle_flow import settlement_call

            attempt.append(1)
            if len(attempt) == 2:
                raise models.ModelError("叙述中断")
            if any(t["function"]["name"] == "settle_scene" for t in tools or []):
                return settlement_call()
            if len(attempt) == 4 or not tools:
                return dict(role="assistant", content="商队向你们致谢。")
            return dict(
                role="assistant",
                tool_calls=[
                    dict(
                        id="reward-" + str(len(attempt)),
                        type="function",
                        function=dict(
                            name="grant_rewards",
                            arguments=json.dumps(
                                dict(
                                    source=dict(
                                        type="battle",
                                        id=source["combat"]["encounter_id"],
                                    ),
                                    allocations=[
                                        dict(
                                            recipient_id=member["id"],
                                            items=[dict(definition_id="coin-gp", quantity=20)],
                                        )
                                        for member in source["characters"]
                                    ],
                                    reason="战利品",
                                )
                            ),
                        ),
                    )
                ],
            )

        monkeypatch.setattr(models, "complete", fake)
        asyncio.run(app.state.engine.aftermath(rid, "first"))
        assert (
            quantity(app.state.store.get("rooms", rid)["characters"][0], "coin-gp")
            == 20
        )
        with app.state.store.edit(rid) as room:
            room.update(busy=True, run_id="retry", error="")
        asyncio.run(app.state.engine.aftermath(rid, "retry"))
        saved = app.state.store.get("rooms", rid)
        assert saved["combat"]["story_status"] == "done"
        assert all(quantity(member, "coin-gp") == 20 for member in saved["characters"])
        assert len([e for e in saved["events"] if e["kind"] == "reward"]) == len(
            saved["characters"]
        )


def test_concurrent_ai_bag_transfers_cannot_duplicate_a_stack(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    app = create_app(tmp_path, battle_lab=False)
    with TestClient(app) as client:
        rid = create(app, client)
        with app.state.store.edit(rid) as room:
            src = room["characters"][1]
            dst = room["characters"][0]
            item = give(room, src, "potion-of-healing", 5)
            cmd = dict(
                op="transfer_item",
                actor_id=src["id"],
                item_id=item["id"],
                target_id=dst["id"],
                quantity=3,
            )
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(
                pool.map(
                    lambda key: post(client, rid, cmd, key).status_code,
                    ["race-001", "race-002"],
                )
            )
        assert sorted(results) == [200, 400]
        saved = app.state.store.get("rooms", rid)
        assert quantity(saved["characters"][0], "potion-of-healing") == 3
        assert quantity(saved["characters"][1], "potion-of-healing") == 2


def test_trade_can_be_closed_after_owner_hands_character_to_ai(tmp_path):
    app = create_app(tmp_path, battle_lab=False)
    with TestClient(app) as client:
        rid = create(app, client)
        with app.state.store.edit(rid) as room:
            c = room["characters"][0]
            cid = c["id"]
            trade = commerce.open_trade(
                room,
                dict(
                    merchant_ref="shop",
                    merchant_name="商人",
                    actor_id=cid,
                    initial_stock=[],
                ),
            )
            c["mode"] = "ai"
        assert (
            post(
                client,
                rid,
                dict(op="close_trade", actor_id=cid, trade_id=trade["trade_id"]),
                "close-after-handoff",
            ).status_code
            == 200
        )
        assert app.state.store.get("rooms", rid)["pending_trade"]["status"] == "closed"


def test_review_legacy_metadata_retains_quantity_and_invalidates_quotations(tmp_path):
    app = create_app(tmp_path, battle_lab=False)
    with TestClient(app) as client:
        rid = create(app, client)
        with app.state.store.edit(rid) as room:
            c = room["characters"][0]
            c["dnd"].pop("inventory_version")
            c["dnd"]["currency_gp"] = 0
            c["dnd"]["inventory"] = [
                dict(id="old", name="黄铜提灯", quantity=2, attuned=False)
            ]
            inv.ensure_character(room, c)
            cid = c["id"]
            item = next(i for i in inv.items(c) if i["name"] == "黄铜提灯")
            key = item["id"]
            room["trade_quotes"] = {"old": dict(id="old")}
        cmd = dict(
            op="review_legacy_item",
            actor_id=cid,
            item_id=key,
            base_price_cp=500,
            unit_weight_g=1000,
            unit_bulk=1000,
        )
        assert post(client, rid, cmd, "review-lamp").status_code == 200
        saved = app.state.store.get("rooms", rid)
        i = inv.find(saved["characters"][0], key)
        d = inv.definition(saved, i["definition_id"])
        assert (
            i["quantity"] == 2
            and d["base_price_cp"] == 500
            and d["unit_weight_g"] == 1000
            and d["tradeable"]
        )
        assert "trade_quotes" not in saved
