import copy
import pytest
from app import commerce, inventory, scene_settlement as close
from test_inventory import scene


def setup_delivery():
    room, *_ = scene()
    room["story_location"] = dict(location="镇口", plane="shadow")
    room["scene_visual"] = dict(weather="fog")
    commerce.record_quest(room, dict(quest_ref="delivery", name="运货"))
    return room


def settle(room, location="补给站", **fields):
    entry = dict(quest_ref="delivery", reason="验收", **fields)
    return close.apply(room, close.Settlement(
        completed_quests=[entry], rewards=[], elapsed_seconds=900, end_location=location,
    ))


def test_unregistered_completion_requires_payment_decision_before_writes():
    room = setup_delivery()
    before = copy.deepcopy(room)
    with pytest.raises(ValueError, match="自动付款"):
        settle(room)
    with pytest.raises(ValueError, match="end_location"):
        settle(room, location=None, unpaid="none")
    with pytest.raises(ValueError, match="冲突"):
        settle(room, unpaid="deferred", items_each=[dict(definition_id="coin-gp", quantity=10)])
    assert room == before


def test_each_player_payment_preserves_plane_and_skips_npc():
    room = setup_delivery()
    npc = copy.deepcopy(room["characters"][0])
    npc["id"] = "npc"
    npc["dnd"]["npc"] = True
    room["characters"].append(npc)
    def balances():
        return [inventory.balance(room, inventory.items(c)) for c in room["characters"]]
    before = balances()
    terms = [dict(definition_id="coin-gp", quantity=10)]
    receipt = settle(room, items_each=terms)
    assert receipt["end_location"] == "补给站" and room["story_location"] == dict(location="补给站", plane="shadow")
    assert "scene_visual" not in room
    assert len(receipt["rewards"]) == 1
    settle(room, items_each=terms)
    assert [a-b for a,b in zip(balances(),before)] == [1000,1000,0]


@pytest.mark.parametrize("unpaid", ["none", "deferred"])
def test_explicit_nonpayment_does_not_change_visual(unpaid):
    room = setup_delivery()
    receipt = settle(room, location="镇口", unpaid=unpaid)
    assert not receipt["rewards"]
    assert room["scene_visual"] == dict(weather="fog")


def test_registered_equal_shares_are_checked_and_paid_only_once():
    room = setup_delivery()
    terms = dict(trigger="completion", items_each=[dict(definition_id="coin-gp", quantity=10)])
    commerce.record_quest(room, dict(quest_ref="delivery", name="运货", reward=terms))
    with pytest.raises(ValueError, match="冲突"):
        settle(room, items_each=[dict(definition_id="coin-gp", quantity=11)])
    assert room["quests"]["delivery"]["status"] == "active"
    receipt = settle(room, items_each=terms["items_each"])
    assert len(receipt["rewards"]) == 1
    assert not settle(room, items_each=terms["items_each"])["rewards"]


def test_missing_rewards_array_only_allowed_with_explicit_shares():
    import json
    payload = dict(elapsed_seconds=900, completed_quests=[dict(quest_ref="delivery", reason="交货")])
    with pytest.raises(ValueError, match="rewards"):
        close.Settlement.from_model_reply(json.dumps(payload))
    payload["completed_quests"][0]["items_each"] = [dict(definition_id="coin-gp", quantity=10)]
    parsed = close.Settlement.from_model_reply(json.dumps(payload))
    assert parsed.rewards == [] and parsed.completed_quests[0].items_each[0].quantity == 10


def test_dsml_retry_only_rewrites_final_narration(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app import models
    from app.main import create_app
    from test_main_battle_flow import ready, settlement_call, wait_room

    app = create_app(tmp_path, battle_lab=False)
    calls = []
    async def fake(profile, messages, tools=None):
        names = [tool["function"]["name"] for tool in tools or []]
        if messages[0]["content"].startswith("本次唯一指定角色"):
            return dict(content="我仔细听。")
        if "create_battle" in names:
            return dict(content="店门打开了。")
        if "settle_scene" in names:
            calls.append("settle")
            return settlement_call(elapsed_seconds=30, end_location="店门")
        calls.append("text")
        if calls.count("text") == 1:
            return dict(content='<｜DSML｜ calls><｜DSML｜ invoke name="mark_scene_end">')
        return dict(content="店门打开了。")

    monkeypatch.setattr(models, "complete", fake)
    with TestClient(app) as client:
        rid = ready(app, client)
        assert client.post(f"/api/rooms/{rid}/turn").is_success
        room = wait_room(app, rid, lambda r: not r["busy"])
        assert not room["error"]
        assert calls == ["settle", "text", "text"]
        assert room["events"][-1]["text"] == "店门打开了。"
        assert room["events"][-1]["story_location"]["location"] == "店门"


def test_timing_reference_stops_at_last_published_scene():
    import json
    room = setup_delivery()
    room.update(round=3, events=[
        dict(kind="narration", round=1, text="出发。"),
        dict(kind="narration", round=2, text="已经抵达镇口。", story_location=room["story_location"]),
        dict(kind="action", round=3, text="进店。"),
    ])
    state = json.loads(close.status(room, before_settlement=True))
    assert state["计时起点（上幕结束，此前路程已结清）"] == dict(地点="镇口", 上幕末尾="已经抵达镇口。")
    assert "上幕末尾" not in close.status(room)


def test_reasoning_switch_only_on_selected_flash_stages(monkeypatch):
    import asyncio
    from app import models
    from app.engine import Engine

    sent = []
    async def fake(profile, *args, **kwargs):
        sent.append(profile.get("disable_thinking", False))

    monkeypatch.setattr(models, "complete", fake)
    profile = dict(model="deepseek-flash", protocol="openai")
    for purpose in ("dm", "scene_settlement", "scene_narration", "battle_v2", "pc_action", "pc"):
        asyncio.run(Engine.complete_at_endpoint(None, None, purpose, profile, [], None))
    asyncio.run(Engine.complete_at_endpoint(None, None, "battle_v2", dict(profile, model="other"), [], None))
    assert sent == [False, True, True, True, True, False, False]
    assert "disable_thinking" not in profile
