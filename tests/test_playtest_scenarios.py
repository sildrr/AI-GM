import copy
from app.playtest_scenarios import build_items_playtest, export_items_playtest
from app import commerce, inventory as inv, dnd2024 as dnd, tactical
from app.restore import restore_bundle


def count(c, key):
    return sum(i["quantity"] for i in inv.items(c) if i["definition_id"] == key)


def test_playtest_initial_state_is_ready_without_consuming_rewards_or_opening_trade():
    room = build_items_playtest("owner", "model")
    hero, medic, fighter = room["characters"]
    assert [c["mode"] for c in room["characters"]] == ["human", "ai", "ai"]
    assert hero["dnd"]["class_id"] == "wizard" and medic["dnd"]["class_id"] == "cleric"
    assert all(
        c["hp"] < c["max_hp"] and c["dnd"]["level"] == 3 and c["dnd"]["configured"]
        for c in room["characters"]
    )
    assert all(
        s["remaining"] == 0
        for c in room["characters"]
        for s in c["dnd"]["slots"].values()
    )
    assert inv.balance(room, inv.items(hero)) == 12000 and count(hero, "dagger") == 3
    assert (
        count(hero, "potion-of-healing") == 3
        and count(hero, "scroll-burning-hands") == 2
    )
    assert room["quests"]["supply_practice"]["status"] == "active" and not room.get(
        "reward_ledger"
    )
    assert "pending_trade" not in room and "combat" not in room
    assert room["events"][-1]["kind"] == "narration" and room["round"] == 2
    for c in room["characters"]:
        dnd.validate_sheet(c)
        inv.capacity(room, c)
    inv.validate(room)
    wrong = next(
        i for i in inv.usable(room, hero) if i["definition_id"] == "scroll-cure-wounds"
    )
    assert not wrong["available"] and "职业" in wrong["unavailable_reason"]


def test_playtest_buy_sell_baseline_and_new_open_does_not_reset_stock():
    baseline = build_items_playtest("owner", "model")
    room = copy.deepcopy(baseline)
    hero = room["characters"][0]
    offer = commerce.open_trade(
        room,
        dict(
            merchant_ref="raven_supply", merchant_name="补给官洛恩", actor_id=hero["id"]
        ),
    )
    merchant = room["merchants"]["raven_supply"]
    potion = next(
        i for i in merchant["items"] if i["definition_id"] == "potion-of-healing"
    )
    dagger = next(
        i
        for i in inv.items(hero)
        if i["definition_id"] == "dagger" and not inv.equipped(hero, i["id"])
    )
    quote = commerce.quote(
        room,
        dict(
            trade_id=offer["trade_id"],
            buy=[dict(item_id=potion["id"], quantity=1)],
            sell=[dict(item_id=dagger["id"], quantity=1)],
        ),
    )
    assert quote["player_pays_cp"] == 4800
    commerce.commit(room, dict(quote_id=quote["id"]))
    assert inv.balance(room, inv.items(hero)) == 7200
    assert count(hero, "potion-of-healing") == 4 and count(hero, "dagger") == 2
    assert (
        sum(
            i["quantity"]
            for i in merchant["items"]
            if i["definition_id"] == "potion-of-healing"
        )
        == 7
    )
    commerce.open_trade(
        room,
        dict(
            merchant_ref="raven_supply", merchant_name="补给官洛恩", actor_id=hero["id"]
        ),
    )
    assert (
        sum(
            i["quantity"]
            for i in merchant["items"]
            if i["definition_id"] == "potion-of-healing"
        )
        == 7
    )
    assert inv.balance(baseline, inv.items(baseline["characters"][0])) == 12000


def test_playtest_export_restores_fresh_owner_and_keeps_stock_and_handoffs():
    room = build_items_playtest("owner", "model")
    bundle = export_items_playtest(room)
    assert "host" not in bundle and "members" not in bundle
    assert all(
        c["owner"] is None and c["profile_id"] == "demo" for c in bundle["characters"]
    )
    restored = restore_bundle(bundle, "重开", "new-owner", "new-model")
    assert restored["host"] == "new-owner"
    assert [c["owner"] for c in restored["characters"]] == ["new-owner", None, None]
    assert all(c["profile_id"] == "new-model" for c in restored["characters"])
    assert restored["characters"][1]["handoff"] == room["characters"][1]["handoff"]
    assert (
        inv.balance(restored, restored["merchants"]["raven_supply"]["items"]) == 20000
    )
    assert inv.balance(restored, inv.items(restored["characters"][0])) == 12000
    assert restored["quests"] == room["quests"] and not restored.get("reward_ledger")


def test_playtest_separate_battle_and_quest_rewards_are_deduplicated():
    room = build_items_playtest("owner", "model")
    hero = room["characters"][0]
    dnd.execute(room, tactical.example(room))
    room["combat"].update(active=False, outcome="victory")
    battle = dict(
        source=dict(type="battle", id=room["combat"]["encounter_id"]),
        recipient_id=hero["id"],
        items=[dict(definition_id="coin-gp", quantity=10)],
        reason="战利品",
    )
    commerce.grant_rewards(room, battle)
    q = commerce.complete_quest(room, dict(quest_ref="supply_practice"))
    quest = dict(
        source=dict(type="quest", id=q["id"]),
        recipient_id=hero["id"],
        items=[
            dict(definition_id="coin-gp", quantity=20),
            dict(definition_id="potion-of-healing", quantity=1),
        ],
        reason="任务奖励",
    )
    commerce.grant_rewards(room, quest)
    commerce.grant_rewards(room, battle)
    commerce.grant_rewards(room, quest)
    assert (
        inv.balance(room, inv.items(hero)) == 15000
        and count(hero, "potion-of-healing") == 4
    )
    assert len(room["reward_ledger"]) == 2


def practice_command(room, mode="mixed"):
    from app.playtest_scenarios import items_end_conditions

    conditions = items_end_conditions(room)
    if mode != "mixed":
        conditions = [rule for rule in conditions if rule["id"] == mode]
    return dict(
        op="start_combat",
        opening="新一轮验收开始。",
        map=dict(
            width=8,
            height=6,
            regions=[
                dict(id="yard", runs=[[y, 0, 8] for y in range(6)], elevation_ft=0)
            ],
            transitions=[],
            obstacles=[],
        ),
        enemies=[
            dict(
                ref=ref,
                name=name,
                hp=18,
                ac=10,
                dex=8,
                attack_bonus=0,
                damage="1d2",
                damage_type="bludgeoning",
                range=[5, 5],
                speed=20,
            )
            for ref, name in [
                ("practice_leader", "主木偶"),
                ("practice_guard", "陪练木偶"),
            ]
        ],
        placements=[
            dict(actor=c["id"], x=x, y=y)
            for c, (x, y) in zip(room["characters"], [(1, 2), (1, 3), (2, 2)])
        ]
        + [
            dict(actor="practice_leader", x=4, y=2),
            dict(actor="practice_guard", x=4, y=3),
        ],
        end_conditions=conditions,
    )


def test_extended_playtest_exact_xp_upgrade_and_item_rewards_after_special_victory():
    import pytest
    from app import progression
    from app.playtest_scenarios import BATTLE_XP, QUEST_XP

    room = build_items_playtest("owner", "model")
    hero = room["characters"][0]
    dnd.execute(room, practice_command(room))
    boss, guard = room["combat"]["enemies"]
    dnd.execute(room, dict(op="damage", actor_id=boss["id"], amount=13))
    assert (
        boss["hp"] == 5 and guard["hp"] == 18 and room["combat"]["outcome"] == "victory"
    )
    assert room["combat"]["end_reason"]["condition"]["id"] == "dummy-yields"
    source = dict(type="battle", id=room["combat"]["encounter_id"])
    battle_items = dict(
        source=source,
        recipient_id=hero["id"],
        items=[dict(definition_id="coin-gp", quantity=10)],
        reason="验收战利品",
    )
    battle_xp = dict(source=source, xp_each=BATTLE_XP, reason="验收通过")
    commerce.grant_rewards(room, battle_items)
    progression.grant_experience(room, battle_xp)
    assert all(
        c["dnd"]["xp"] == 1400 and c["dnd"]["level"] == 3 for c in room["characters"]
    )
    assert not progression.pending(room)
    quest = commerce.complete_quest(room, dict(quest_ref="supply_practice"))
    source = dict(type="quest", id=quest["id"])
    quest_items = dict(
        source=source,
        recipient_id=hero["id"],
        items=[
            dict(definition_id="coin-gp", quantity=20),
            dict(definition_id="potion-of-healing", quantity=1),
        ],
        reason="验收报酬",
    )
    quest_xp = dict(source=source, xp_each=QUEST_XP, reason="完成任务")
    commerce.grant_rewards(room, quest_items)
    progression.grant_experience(room, quest_xp)
    assert all(
        c["dnd"]["xp"] == 2700 and c["dnd"]["level"] == 4 for c in room["characters"]
    )
    assert len(progression.pending(room)) == 3
    before = copy.deepcopy(room)
    assert commerce.grant_rewards(room, battle_items)["duplicate"]
    assert commerce.grant_rewards(room, quest_items)["duplicate"]
    assert progression.grant_experience(room, battle_xp)["duplicate"]
    assert progression.grant_experience(room, quest_xp)["duplicate"]
    assert room == before
    with pytest.raises(ValueError, match="确认升级"):
        dnd.execute(room, practice_command(room))
    for c in room["characters"]:
        dnd.execute(
            room,
            dict(
                op="confirm_level_up",
                actor_id=c["id"],
                confirmation_id=c["dnd"]["level_confirmation"]["id"],
            ),
        )
    assert not progression.pending(room)
    assert (
        inv.balance(room, inv.items(hero)) == 15000
        and count(hero, "potion-of-healing") == 4
    )


def test_playtest_timer_and_protection_variants_use_real_server_conditions():
    from app import progression
    import pytest

    timer = build_items_playtest("owner", "model")
    dnd.execute(timer, practice_command(timer, "three-rounds"))
    for _ in range(3 * len(timer["combat"]["order"])):
        dnd.execute(
            timer,
            dict(
                op="end_turn",
                actor_id=tactical.current(timer),
                turn_id=tactical.turn_id(timer),
            ),
        )
    assert timer["combat"]["end_reason"]["condition"]["id"] == "three-rounds"
    assert timer["combat"]["outcome"] == "victory" and all(
        e["hp"] == 18 for e in timer["combat"]["enemies"]
    )
    protection = build_items_playtest("owner", "model")
    dnd.execute(protection, practice_command(protection, "protect-party"))
    hero = protection["characters"][0]
    dnd.execute(protection, dict(op="damage", actor_id=hero["id"], amount=3))
    assert hero["hp"] == 2 and protection["combat"]["outcome"] == "defeat"
    with pytest.raises(ValueError):
        progression.grant_experience(
            protection,
            dict(
                source=dict(type="battle", id=protection["combat"]["encounter_id"]),
                xp_each=500,
                reason="失败不发奖",
            ),
        )
    assert all(c["dnd"]["xp"] == 900 for c in protection["characters"])


def test_extending_completed_live_example_preserves_progress_and_is_idempotent():
    from app.playtest_scenarios import extend_items_playtest

    room = build_items_playtest("owner", "model")
    room.pop("items_playtest_revision")
    room["quests"]["supply_practice"]["status"] = "completed"
    room["characters"][0]["hp"] = 3
    room["reward_ledger"] = {"legacy": dict(items=["already paid"])}
    before = copy.deepcopy(room)
    assert extend_items_playtest(room)
    assert (
        room["characters"] == before["characters"]
        and room["reward_ledger"] == before["reward_ledger"]
    )
    assert room["quests"]["supply_practice"] == before["quests"]["supply_practice"]
    quest = room["quests"]["supply_advanced_practice"]
    assert quest["status"] == "active" and quest["id"] in room["gm_notes"]
    assert not room.get("experience_ledger") and not room.get("combat")
    assert len(room["events"]) == len(before["events"]) + 1
    snapshot = copy.deepcopy(room)
    assert not extend_items_playtest(room) and room == snapshot


def test_extending_old_unfinished_example_reuses_quest_without_pregranting_rewards():
    from app.playtest_scenarios import extend_items_playtest

    room = build_items_playtest("owner", "model")
    room.pop("items_playtest_revision")
    quest = copy.deepcopy(room["quests"]["supply_practice"])
    assert extend_items_playtest(room)
    assert room["quests"] == {"supply_practice": quest}
    assert not room.get("experience_ledger") and not room.get("reward_ledger")
    restored = restore_bundle(
        export_items_playtest(room), "新测试", "new-owner", "new-model"
    )
    assert (
        "xp_each=500" in restored["gm_notes"] and "xp_each=1300" in restored["gm_notes"]
    )
    assert all(c["dnd"]["xp"] == 900 for c in restored["characters"])
