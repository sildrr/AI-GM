import pytest

from app import commerce, inventory, scene_settlement
from app.restore import restore_bundle
from test_inventory import scene


def settle(room, **changes):
    return scene_settlement.apply(room, scene_settlement.Settlement(**(
        dict(completed_quests=[], rewards=[], elapsed_seconds=0) | changes
    )))


def test_completion_pays_registered_reward_even_with_empty_rewards():
    room, host, teammate = scene()
    gold = [dict(definition_id="coin-gp", quantity=10)]
    before = [inventory.balance(room, inventory.items(c)) for c in room["characters"]]
    terms = dict(trigger="completion", items_each=gold, xp_each=25)
    quest = commerce.record_quest(room, dict(quest_ref="delivery", name="送货", reward=terms))
    source = dict(type="quest", id=quest["id"])
    assert not room.get("reward_ledger")
    complete = [dict(quest_ref="delivery", reason="货物已验收")]
    payout = settle(room, completed_quests=complete, elapsed_seconds=900)
    assert payout["elapsed_seconds"] == 900 and room["elapsed_hours"] == .25
    assert payout["rewards"][0]["source"] == source
    assert payout["rewards"][0]["experience"]["xp_each"] == 25
    assert {part["recipient_id"] for part in payout["rewards"][0]["items"]["allocations"]} == {
        host["id"], teammate["id"],
    }
    assert [inventory.balance(room, inventory.items(c)) for c in room["characters"]] == [n + 1000 for n in before]
    assert settle(room, completed_quests=complete)["rewards"] == []
    assert len([e for e in room["events"] if e["kind"] == "reward"]) == 2
    with pytest.raises(ValueError, match="不能覆盖"):
        commerce.record_quest(room, dict(quest_ref="delivery", name="送货", reward=terms | {"xp_each": 50}))


def test_later_payout_remains_pending_and_survives_export():
    room, host, _ = scene()
    terms = dict(trigger="delivery", allocations=[
        dict(recipient_id=host["id"], items=[dict(definition_id="coin-gp", quantity=50)]),
    ])
    quest = commerce.record_quest(room, dict(quest_ref="escort", name="护送", reward=terms))
    with pytest.raises(ValueError, match="已完成"):
        settle(room, delivered_quest_rewards=["escort"])
    assert settle(room, completed_quests=[dict(quest_ref="escort", reason="进镇")])["rewards"] == []
    assert not room.get("reward_ledger")
    with pytest.raises(ValueError, match="按约定发放"):
        commerce.grant_rewards(room, dict(source=dict(type="quest", id=quest["id"]), **terms))
    restored = restore_bundle(room | {"format": "ai-gm-web-0.1"}, "继续", "owner", "demo")
    assert restored["quests"]["escort"]["reward"] == terms
    assert len(settle(restored, delivered_quest_rewards=["escort"])["rewards"]) == 1
    assert settle(restored, delivered_quest_rewards=["escort"])["rewards"] == []
