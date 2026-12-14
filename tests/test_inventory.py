import copy
import pytest
from fastapi.testclient import TestClient
from app import inventory as inv, commerce, dnd2024 as dnd, tactical, rules
from app.main import create_app, character
from test_battle_improvements import setup, command as battle_command


def scene():
    c = character("战士", "战士", "host", "demo", "human")
    dnd.initialize(c)
    other = character("队友", "法师", None, "demo", "ai")
    dnd.initialize(other)
    room = dict(
        id="goods",
        name="物品测试",
        premise="",
        characters=[c, other],
        ruleset="dnd2024",
        events=[],
        round=1,
        revision=0,
        requests={},
        host="host",
        members=["host"],
        dm_profile="demo",
        busy=False,
        paused=False,
        error="",
        run_id=None,
        initiative=[],
    )
    inv.ensure_room(room)
    return room, c, other


def give(room, c, key, n=1):
    ids = inv.add(room, inv.items(c), key, n)
    inv.touch(c)
    inv.sync(room, c)
    return next(i for i in inv.items(c) if i["id"] == ids[0])


def quantity(c, key):
    return sum(i["quantity"] for i in inv.items(c) if i["definition_id"] == key)


def quest_reward(room, c, lines):
    q = commerce.record_quest(room, dict(quest_ref="test", name="测试任务"))
    commerce.complete_quest(room, dict(quest_ref="test"))
    return dict(
        source=dict(type="quest", id=q["id"]),
        recipient_id=c["id"],
        items=lines,
        reason="任务完成",
    )


def test_migration_is_once_and_existing_weapon_is_not_duplicated():
    room, c, other = scene()
    s = c["dnd"]
    s.pop("inventory_version")
    s["inventory"] = [dict(id="old", name="匕首", quantity=3, attuned=False)]
    s["currency_gp"] = 12.35
    assert inv.ensure_character(room, c)
    assert quantity(c, "dagger") == 3 and inv.balance(room, inv.items(c)) == 1235
    assert all(
        inv.find(c, key)["quantity"] == 1 for key in s["equipment_slots"].values()
    )
    before = copy.deepcopy(room)
    assert not inv.ensure_room(room)
    assert room == before


def test_equipping_splits_stack_updates_ac_and_requires_owned_items():
    room, c, _ = scene()
    dagger = give(room, c, "dagger", 3)
    before = quantity(c, "dagger")
    result = inv.command(
        room,
        dict(op="equip_item", actor_id=c["id"], item_id=dagger["id"], slot="main_hand"),
    )
    assert (
        quantity(c, "dagger") == before
        and inv.find(c, result["item_id"])["quantity"] == 1
    )
    inv.command(room, dict(op="merge_items", actor_id=c["id"]))
    assert inv.find(c, result["item_id"])["quantity"] == 1
    shield = give(room, c, "shield")
    ac = c["ac"]
    inv.command(
        room,
        dict(op="equip_item", actor_id=c["id"], item_id=shield["id"], slot="off_hand"),
    )
    assert c["ac"] == ac + 2
    with pytest.raises(ValueError):
        dnd.execute(room, dict(op="equipment", actor_id=c["id"], armor="plate"))
    inv.validate(room)


def test_two_handed_equipment_cannot_share_offhand():
    room, c, _ = scene()
    sword = give(room, c, "greatsword")
    shield = give(room, c, "shield")
    inv.command(
        room,
        dict(op="equip_item", actor_id=c["id"], item_id=sword["id"], slot="main_hand"),
    )
    with pytest.raises(ValueError, match="双手"):
        inv.command(
            room,
            dict(
                op="equip_item", actor_id=c["id"], item_id=shield["id"], slot="off_hand"
            ),
        )


def test_partial_transfer_stacks_and_insufficient_quantity_rejected():
    room, c, other = scene()
    p = give(room, c, "potion-of-healing", 5)
    give(room, other, "potion-of-healing", 2)
    inv.command(
        room,
        dict(
            op="transfer_item",
            actor_id=c["id"],
            item_id=p["id"],
            target_id=other["id"],
            quantity=3,
        ),
    )
    assert (
        quantity(c, "potion-of-healing") == 2
        and quantity(other, "potion-of-healing") == 5
    )
    with pytest.raises(ValueError, match="数量不足"):
        inv.command(
            room,
            dict(
                op="transfer_item",
                actor_id=c["id"],
                item_id=p["id"],
                target_id=other["id"],
                quantity=99,
            ),
        )


def test_potion_in_combat_uses_bonus_and_records_real_dice_without_spending_action(
    monkeypatch,
):
    room, c = setup()
    inv.ensure_room(room)
    p = give(room, c, "potion-of-healing", 2)
    c["hp"] = 1
    old = c["hp"]
    before = copy.deepcopy(room["combat"]["budgets"][c["id"]])
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, s: [2] * n)
    result = battle_command(room, c, "use_item", item_id=p["id"], target_id=c["id"])
    assert result["healed"] == 6 and result["rolls"][0]["notation"] == "2d4+2"
    assert c["hp"] == old + 6 and quantity(c, "potion-of-healing") == 1
    assert room["combat"]["budgets"][c["id"]] == before | dict(bonus=0)
    with pytest.raises(ValueError, match="动作"):
        battle_command(room, c, "use_item", item_id=p["id"], target_id=c["id"])
    assert quantity(c, "potion-of-healing") == 1


def test_remote_potion_is_rejected_without_consumption():
    room, c = setup()
    inv.ensure_room(room)
    p = give(room, c, "potion-of-healing")
    with pytest.raises(ValueError, match="5英尺"):
        battle_command(
            room,
            c,
            "use_item",
            item_id=p["id"],
            target_id=room["combat"]["enemies"][0]["id"],
        )
    assert quantity(c, "potion-of-healing") == 1


def test_scroll_can_use_unprepared_spell_without_restoring_or_spending_slots(
    monkeypatch,
):
    room, c = setup()
    c["role"] = "牧师"
    c.pop("dnd")
    dnd.initialize(c)
    inv.ensure_room(room)
    c["dnd"]["prepared"] = []
    scroll = give(room, c, "scroll-cure-wounds")
    c["hp"] = 1
    for s in c["dnd"]["slots"].values():
        s["remaining"] = 0
    slots = copy.deepcopy(c["dnd"]["slots"])
    prepared = copy.deepcopy(c["dnd"]["prepared"])
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, s: [1] * n)
    result = battle_command(
        room, c, "use_item", item_id=scroll["id"], target_id=c["id"]
    )
    assert result["effects"][0]["healed"] > 0
    assert c["dnd"]["slots"] == slots and c["dnd"]["prepared"] == prepared
    assert quantity(c, "scroll-cure-wounds") == 0
    assert room["combat"]["budgets"][c["id"]]["action"] == 0


def test_scroll_wrong_class_and_invalid_target_do_not_consume():
    room, c = setup()
    inv.ensure_room(room)
    s = give(room, c, "scroll-magic-missile")
    with pytest.raises(ValueError, match="职业"):
        battle_command(
            room,
            c,
            "use_item",
            item_id=s["id"],
            target_id=room["combat"]["enemies"][0]["id"],
        )
    assert quantity(c, "scroll-magic-missile") == 1


def test_source_reward_is_idempotent_even_if_recipient_or_items_changed():
    room, c, other = scene()
    args = quest_reward(
        room,
        c,
        [
            dict(definition_id="coin-gp", quantity=20),
            dict(definition_id="potion-of-healing", quantity=3),
        ],
    )
    first = commerce.grant_rewards(room, args)
    second = commerce.grant_rewards(room, args | dict(recipient_id=other["id"]))
    assert (
        second["duplicate"]
        and quantity(c, "coin-gp") == 20
        and quantity(other, "coin-gp") == 0
    )
    assert first["source"] == second["source"]


def test_team_reward_validates_every_allocation_before_paying():
    room, recipient, teammate = scene()
    args = quest_reward(room, recipient, [])
    args.pop("recipient_id")
    args.pop("items")
    args["allocations"] = [
        dict(recipient_id=recipient["id"], items=[dict(definition_id="coin-gp", quantity=10)]),
        dict(recipient_id=teammate["id"], items=[dict(definition_id="missing", quantity=10)]),
    ]
    with pytest.raises(ValueError, match="未知物品定义"):
        commerce.grant_rewards(room, args)
    assert quantity(recipient, "coin-gp") == quantity(teammate, "coin-gp") == 0
    assert not room.get("reward_ledger") and not room["events"]

    args["allocations"][1]["items"][0]["definition_id"] = "coin-gp"
    first = commerce.grant_rewards(room, args)
    assert commerce.grant_rewards(room, args) == first | {"duplicate": True}
    assert quantity(recipient, "coin-gp") == quantity(teammate, "coin-gp") == 10
    assert len(room["reward_ledger"]) == 1
    assert [event["kind"] for event in room["events"]] == ["reward", "reward"]


def test_overflow_rewards_are_retained_then_can_be_claimed_in_parts():
    room, c, other = scene()
    args = quest_reward(room, c, [dict(definition_id="plate", quantity=10)])
    result = commerce.grant_rewards(room, args)
    pending = room["pending_rewards"][result["pending_reward_id"]]
    assert sum(i["quantity"] for i in pending["items"]) + quantity(c, "plate") == 10
    row = pending["items"][0]
    prior = quantity(other, "plate")
    commerce.claim_reward(
        room,
        dict(
            actor_id=other["id"], reward_id=pending["id"], item_id=row["id"], quantity=1
        ),
    )
    assert quantity(other, "plate") == prior + 1


def trade_scene():
    room, c, other = scene()
    give(room, c, "coin-gp", 100)
    give(room, c, "potion-of-healing", 2)
    result = commerce.open_trade(
        room,
        dict(
            merchant_ref="smith",
            merchant_name="铁匠",
            actor_id=c["id"],
            initial_stock=[
                dict(definition_id="potion-of-healing", quantity=5),
                dict(definition_id="dagger", quantity=3),
                dict(definition_id="coin-gp", quantity=200),
            ],
        ),
    )
    return room, c, room["merchants"]["smith"], result["trade_id"]


def test_trade_value_and_item_conservation_both_directions():
    room, c, m, tid = trade_scene()
    allcash = inv.balance(room, inv.items(c)) + inv.balance(room, m["items"])
    potion = next(i for i in m["items"] if i["definition_id"] == "potion-of-healing")
    dagger = next(i for i in inv.items(c) if i["definition_id"] == "dagger")
    q = commerce.quote(
        room,
        dict(
            trade_id=tid,
            buy=[dict(item_id=potion["id"], quantity=1)],
            sell=[dict(item_id=dagger["id"], quantity=1)],
        ),
    )
    assert q["player_pays_cp"] == 4800
    result = commerce.commit(room, dict(quote_id=q["id"]))
    assert inv.balance(room, inv.items(c)) == 5200
    assert inv.balance(room, inv.items(c)) + inv.balance(room, m["items"]) == allcash
    assert quantity(c, "potion-of-healing") == 3
    with pytest.raises(ValueError):
        commerce.commit(room, dict(quote_id=q["id"]))
    # Reopening this NPC never replenishes stock or cash.
    before = copy.deepcopy(m)
    commerce.open_trade(
        room,
        dict(
            merchant_ref="smith",
            merchant_name="铁匠",
            actor_id=c["id"],
            initial_stock=[dict(definition_id="coin-gp", quantity=999)],
        ),
    )
    assert m == before


def test_stale_quote_and_insufficient_merchant_funds_are_rejected():
    room, c, m, tid = trade_scene()
    p = next(i for i in inv.items(c) if i["definition_id"] == "potion-of-healing")
    inv.set_balance(room, m["items"], 0)
    with pytest.raises(ValueError, match="商人现金"):
        commerce.quote(
            room, dict(trade_id=tid, buy=[], sell=[dict(item_id=p["id"], quantity=1)])
        )
    inv.set_balance(room, m["items"], 20000)
    q = commerce.quote(
        room, dict(trade_id=tid, buy=[], sell=[dict(item_id=p["id"], quantity=1)])
    )
    inv.touch(c)
    before = copy.deepcopy(room)
    with pytest.raises(ValueError, match="库存变化"):
        commerce.commit(room, dict(quote_id=q["id"]))
    assert room == before


def test_custom_item_cannot_inject_effects_or_change_price_after_registration():
    room, c, _ = scene()
    args = dict(
        ref="letter",
        name="密信",
        base_price_cp=10,
        unit_weight_g=5,
        unit_bulk=10,
        stack_max=10,
    )
    assert commerce.register_item(room, args)["definition_id"] == "custom-letter"
    with pytest.raises(ValueError):
        commerce.register_item(room, args | dict(use_effect="heal"))
    with pytest.raises(ValueError):
        commerce.register_item(room, args | dict(base_price_cp=999))


def test_scroll_area_preview_matches_execution_and_fixed_save_dc(monkeypatch):
    from app import battle_preview

    room, c = setup()
    c["role"] = "法师"
    c.pop("dnd")
    dnd.initialize(c)
    inv.ensure_room(room)
    c["dnd"]["prepared"] = []
    s = give(room, c, "scroll-burning-hands")
    slots = copy.deepcopy(c["dnd"]["slots"])
    enemy = room["combat"]["enemies"][0]
    room["combat"]["positions"][c["id"]] = dict(x=2, y=2)
    room["combat"]["positions"][enemy["id"]] = dict(x=3, y=2)
    preview = battle_preview.preview(
        room,
        c["id"],
        tactical.turn_id(room),
        "use_item",
        to=dict(x=4, y=2),
        item_id=s["id"],
    )
    assert enemy["id"] in preview["targets"] and preview["has_slot"]
    result = battle_command(
        room, c, "use_item", item_id=s["id"], target_point=dict(x=4, y=2)
    )
    assert {e["target"] for e in result["effects"]} == set(preview["targets"])
    assert all(e["save"]["dc"] == 13 for e in result["effects"])
    assert c["dnd"]["slots"] == slots and quantity(c, "scroll-burning-hands") == 0


def test_unarmed_reaction_is_available_after_owned_weapons_are_put_away(monkeypatch):
    room, c = setup()
    inv.ensure_room(room)
    room["combat"]["positions"][c["id"]] = dict(x=9, y=5)
    c["dnd"]["equipment_slots"].pop("main_hand", None)
    inv.sync(room, c)
    weapon = tactical.melee_weapon(room, c)
    assert weapon["id"] == "unarmed"
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, s: [20] * n)
    budget = room["combat"]["budgets"][c["id"]].copy()
    result = dnd.attack(
        room, c, room["combat"]["enemies"][1], "unarmed", distance=5, reaction=True
    )
    assert result["hit"] and result["damage"]["incoming"] == max(
        0, 1 + dnd.modifier(c["dnd"]["abilities"]["str"])
    )
    assert room["combat"]["budgets"][c["id"]]["reaction"] == 0
    assert room["combat"]["budgets"][c["id"]]["action"] == budget["action"]
