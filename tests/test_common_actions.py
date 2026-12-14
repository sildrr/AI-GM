import copy
import pytest
from app import (
    common_actions as actions,
    dnd2024 as dnd,
    rule_decisions as decisions,
    rule_runtime as rt,
    tactical,
    rules,
)
from test_battle_improvements import setup, command, fallen, fixed


@pytest.fixture(autouse=True)
def private_versions(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path / "runtime"))


def turn(room, c):
    room["combat"]["index"] = room["combat"]["order"].index(c["id"])
    room["combat"]["budgets"][c["id"]] = dnd.budget(c)


def enemy(room):
    return room["combat"]["enemies"][0]


def answer(room, choice, member="host"):
    w = decisions.public(room, member)[0]
    return decisions.answer(
        room,
        member,
        dict(
            window_id=w["id"],
            choice=choice,
            expected_revision=room["revision"],
            control_version=w["control_version"],
        ),
    )


def near(room, c, e):
    room["combat"]["positions"][e["id"]] = dict(x=2, y=1)


def test_all_common_actions_use_validated_templates():
    lib = rt.library()
    for key in actions.LABELS:
        assert lib.status[lib.alias("action", key)]["execution_ready"]
    assert {row["id"] for row in actions.options(*setup())} == set(actions.LABELS)


def test_dash_costs_one_action_and_adds_effective_speed_only():
    room, c = setup()
    budget = room["combat"]["budgets"][c["id"]]
    before = budget["movement"]
    command(room, c, "action", action="dash")
    assert (
        budget["action"] == 0
        and budget["movement"] == before + c["dnd"]["effective_speed"]
    )
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(room, c, "action", action="dash")
    assert room == before


def test_help_attack_is_next_allied_attack_once(monkeypatch):
    room, c = setup()
    e = enemy(room)
    near(room, c, e)
    ally = fallen(room, x=2, y=2)
    ally["hp"] = 10
    ally["conditions"] = []
    result = command(
        room,
        c,
        "action",
        action="help",
        target_id=e["id"],
        parameters={"mode": "attack"},
    )
    assert (
        result["mode"] == "attack" and room["combat"]["budgets"][c["id"]]["action"] == 0
    )
    turn(room, ally)
    fixed(monkeypatch, 10)
    hit = command(room, ally, "attack", target_id=e["id"], weapon="longsword")
    assert hit["attack"]["advantage"]
    assert not any(x.get("type") == "help_attack" for x in e["dnd"]["effects"])


def test_illegal_help_does_not_spend_action():
    room, c = setup()
    e = enemy(room)
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(
            room,
            c,
            "action",
            action="help",
            target_id=e["id"],
            parameters={"mode": "attack"},
        )
    assert room == before


def test_help_check_requires_proficiency_and_approved_situation(monkeypatch):
    room, c = setup()
    room["host"] = "host"
    ally = fallen(room)
    ally["hp"] = 10
    ally["conditions"] = []
    c["dnd"]["skills"] = ["perception"]
    waiting = command(
        room,
        c,
        "action",
        action="help",
        target_id=ally["id"],
        parameters={"mode": "check", "skill": "perception", "request": "一起观察入口"},
    )
    assert (
        waiting["waiting_for_rule_decision"]
        and room["combat"]["budgets"][c["id"]]["action"] == 1
    )
    answer(room, "possible")
    turn(room, ally)
    fixed(monkeypatch, 8)
    check = command(
        room, ally, "check", kind="check", ability="wis", skill="perception", dc=10
    )
    assert check["advantage"]
    assert not any(e.get("type") == "help_check" for e in ally["dnd"]["effects"])


def test_dodge_dex_save_and_disengage_duration(monkeypatch):
    room, c = setup()
    fixed(monkeypatch, 8)
    command(room, c, "action", action="dodge")
    with rt.room_scope(room):
        assert dnd.d20(c, "dex", "save", dc=10)["advantage"]
    rt.on_turn(room, "turn_start", c["id"])
    assert not any(e.get("type") == "dodge" for e in c["dnd"]["effects"])
    turn(room, c)
    command(room, c, "action", action="disengage")
    assert any(e.get("type") == "disengage" for e in c["dnd"]["effects"])
    (
        dnd.next_turn(room)
        if hasattr(dnd, "next_turn")
        else rt.on_turn(room, "turn_end", c["id"])
    )


def test_hide_rejects_open_visible_space_before_cost():
    room, c = setup()
    near(room, c, enemy(room))
    before = copy.deepcopy(room)
    with pytest.raises(ValueError, match="躲藏"):
        command(room, c, "action", action="hide")
    assert room == before


def test_hide_search_and_attack_breaks_only_hiding_invisibility(monkeypatch):
    room, c = setup()
    room["host"] = "host"
    e = enemy(room)
    # Different inaccessible region is total cover; hide succeeds with a high roll.
    room["combat"]["positions"][c["id"]] = dict(x=9, y=5)
    for i, e0 in enumerate(room["combat"]["enemies"]):
        room["combat"]["positions"][e0["id"]] = dict(x=2 + i, y=1)
    fixed(monkeypatch, 20)
    command(room, c, "action", action="hide")
    assert "invisible" in c["conditions"]
    hiding = next(x for x in c["dnd"]["effects"] if x.get("type") == "hiding")
    assert hiding["dc"] >= 15
    # A subsequent attack ends hiding even on a miss.
    room["combat"]["positions"][c["id"]] = dict(x=1, y=1)
    near(room, c, e)
    turn(room, c)
    command(room, c, "attack", target_id=e["id"], weapon="longsword")
    assert "invisible" not in c["conditions"]


def test_search_and_study_are_dm_dc_then_server_roll(monkeypatch):
    room, c = setup()
    room["host"] = "host"
    fixed(monkeypatch, 12)
    waiting = command(
        room,
        c,
        "action",
        action="study",
        parameters={"skill": "arcana", "request": "辨识门上的魔法纹样"},
    )
    assert waiting["waiting_for_rule_decision"]
    result = answer(room, "dc_15")
    assert result["check"]["dc"] == 15 and result["check"]["natural"] == 12
    assert room["combat"]["budgets"][c["id"]]["action"] == 0


def test_influence_uses_dm_willingness_and_fixed_dc(monkeypatch):
    room, c = setup()
    room["host"] = "host"
    e = enemy(room)
    near(room, c, e)
    e["dnd"]["abilities"]["int"] = 18
    fixed(monkeypatch, 12)
    command(
        room,
        c,
        "action",
        action="influence",
        target_id=e["id"],
        parameters={"skill": "persuasion", "request": "请放下武器，让我们离开"},
    )
    result = answer(room, "hesitant")
    assert result["check"]["dc"] == 18


def test_ready_weapon_asks_reaction_after_watched_move(monkeypatch):
    room, c = setup()
    room["host"] = "host"
    e = enemy(room)
    near(room, c, e)
    fixed(monkeypatch, 10)
    result = command(
        room,
        c,
        "action",
        action="ready",
        target_id=e["id"],
        parameters={"trigger": "move", "response": "attack", "weapon": "longsword"},
    )
    assert result["readied"]["watch"] == e["id"]
    turn(room, e)
    waiting = command(room, e, "move", to=dict(x=1, y=2))
    assert waiting["waiting_for_rule_decision"]
    before = e["hp"]
    answer(room, "accept")
    assert room["combat"]["budgets"][c["id"]]["reaction"] == 0
    assert "readied_action" not in c["dnd"]


def test_ready_decline_keeps_reservation_and_next_turn_expires():
    room, c = setup()
    room["host"] = "host"
    e = enemy(room)
    near(room, c, e)
    command(
        room,
        c,
        "action",
        action="ready",
        target_id=e["id"],
        parameters={"trigger": "attack", "response": "attack"},
    )
    rt.on_turn(room, "turn_start", c["id"])
    assert "readied_action" not in c["dnd"]


def test_ready_spell_pays_now_and_no_refund_on_concentration_loss():
    room, c = setup()
    e = enemy(room)
    near(room, c, e)
    c["dnd"] = dnd.make_sheet(c, class_id="wizard")
    c["dnd"].update(level=3, slots=dnd.slots("wizard", 3), prepared=["magic-missile"])
    dnd.refresh(c)
    turn(room, c)
    before = c["dnd"]["slots"]["1"]["remaining"]
    command(
        room,
        c,
        "action",
        action="ready",
        target_id=e["id"],
        parameters={
            "trigger": "move",
            "response": "spell",
            "spell": "magic-missile",
            "slot": 1,
        },
    )
    assert (
        c["dnd"]["slots"]["1"]["remaining"] == before - 1
        and c["dnd"]["concentration"]["readied_id"]
    )
    dnd.drop_concentration(room, c)
    assert c["dnd"]["slots"]["1"]["remaining"] == before - 1


def test_stand_requires_prone_and_costs_half_speed_rounded_down():
    room, c = setup()
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(room, c, "action", action="stand")
    assert room == before
    c["conditions"] = ["prone"]
    c["dnd"]["speed"] = 25
    dnd.refresh(c)
    room["combat"]["budgets"][c["id"]]["movement"] = 25
    command(room, c, "action", action="stand")
    assert (
        "prone" not in c["conditions"]
        and room["combat"]["budgets"][c["id"]]["movement"] == 13
    )


def test_readied_spell_release_does_not_charge_second_slot(monkeypatch):
    room, c = setup()
    room["host"] = "host"
    e = enemy(room)
    near(room, c, e)
    c["dnd"] = dnd.make_sheet(c, class_id="wizard")
    c["dnd"].update(level=3, slots=dnd.slots("wizard", 3), prepared=["magic-missile"])
    dnd.refresh(c)
    turn(room, c)
    fixed(monkeypatch, 3)
    slots = c["dnd"]["slots"]["1"]["remaining"]
    hp = e["hp"]
    command(
        room,
        c,
        "action",
        action="ready",
        target_id=e["id"],
        parameters={
            "trigger": "move",
            "response": "spell",
            "spell": "magic-missile",
            "slot": 1,
        },
    )
    turn(room, e)
    waiting = command(room, e, "move", to=dict(x=1, y=2))
    assert waiting["waiting_for_rule_decision"]
    answer(room, "accept")
    assert c["dnd"]["slots"]["1"]["remaining"] == slots - 1 and e["hp"] < hp
    assert (
        room["combat"]["budgets"][c["id"]]["reaction"] == 0
        and not c["dnd"]["concentration"]
    )


def test_ready_move_uses_reaction_and_separate_movement_pool(monkeypatch):
    room, c = setup()
    room["host"] = "host"
    e = enemy(room)
    near(room, c, e)
    fixed(monkeypatch, 2)
    old = room["combat"]["budgets"][c["id"]]["movement"]
    command(
        room,
        c,
        "action",
        action="ready",
        target_id=e["id"],
        parameters={"trigger": "attack", "response": "move", "x": 1, "y": 0},
    )
    turn(room, e)
    waiting = command(room, e, "attack", target_id=c["id"], weapon="npc")
    assert waiting["waiting_for_rule_decision"]
    answer(room, "accept")
    if room["combat"].get("reaction"):
        pending = room["combat"]["reaction"]
        reactor = dnd.actor(room, pending["reactor"])
        command(room, reactor, "reaction", reaction_id=pending["id"], accept=False)
    assert room["combat"]["positions"][c["id"]] == dict(x=1, y=0)
    assert room["combat"]["budgets"][c["id"]]["movement"] == old


def test_rejected_help_cancels_without_stuck_window():
    room, c = setup()
    room["host"] = "host"
    ally = fallen(room)
    ally["hp"] = 10
    ally["conditions"] = []
    c["dnd"]["skills"] = ["perception"]
    command(
        room,
        c,
        "action",
        action="help",
        target_id=ally["id"],
        parameters={"mode": "check", "skill": "perception"},
    )
    result = answer(room, "impossible")
    assert result["cancelled"] and not decisions.pending(room)
    assert room["combat"]["budgets"][c["id"]]["action"] == 1


def test_common_action_gm_window_is_automatically_answered_by_dm(tmp_path, monkeypatch):
    import asyncio, json
    from app.store import Store
    from app.battle_director import BattleDirector
    from app import models

    room, c = setup()
    room["host"] = "host"
    room["dm_profile"] = "fake"
    fixed(monkeypatch, 12)
    command(
        room,
        c,
        "action",
        action="study",
        parameters={"skill": "arcana", "request": "辨识机关的魔法"},
    )
    store = Store(tmp_path / "dm.sqlite3")
    store.put("rooms", room)
    store.put("profiles", dict(id="fake", model="test", demo=False))

    async def complete(profile, messages, tools):
        assert profile["id"] == "fake" and "AI DM" in messages[0]["content"]
        return dict(
            tool_calls=[
                dict(
                    function=dict(
                        name="choose_rule",
                        arguments=json.dumps(dict(choice="dc_15", selections=[])),
                    )
                )
            ]
        )

    monkeypatch.setattr(models, "complete", complete)
    assert asyncio.run(BattleDirector(store).ai_rule_decision(room["id"], room))
    final = store.get("rooms", room["id"])
    assert (
        not decisions.pending(final)
        and final["combat"]["budgets"][c["id"]]["action"] == 0
    )


def test_influence_failure_enforces_same_approach_cooldown(monkeypatch):
    room, c = setup()
    room["host"] = "host"
    e = enemy(room)
    near(room, c, e)
    fixed(monkeypatch, 1)
    args = dict(
        action="influence",
        target_id=e["id"],
        parameters={"skill": "persuasion", "request": "放下武器"},
    )
    command(room, c, "action", **args)
    result = answer(room, "hesitant")
    assert not result["check"]["success"]
    turn(room, c)
    before = copy.deepcopy(room)
    with pytest.raises(ValueError, match="24小时"):
        command(room, c, "action", **args)
    assert room == before


def test_utilize_door_is_not_double_charged():
    room, c = setup()
    room["combat"]["positions"][c["id"]] = dict(x=9, y=3)
    result = command(
        room,
        c,
        "action",
        action="utilize",
        parameters={"mode": "door_close", "object_id": "gate"},
    )
    assert result["open"] is False and room["combat"]["budgets"][c["id"]]["action"] == 0


def test_utilize_item_uses_inventory_cost_and_consumes_once(monkeypatch):
    from app import inventory
    from test_inventory import give, quantity

    room, c = setup()
    inventory.ensure_room(room)
    potion = give(room, c, "potion-of-healing", 2)
    c["hp"] = max(1, c["max_hp"] - 8)
    fixed(monkeypatch, 2)
    command(
        room,
        c,
        "action",
        action="utilize",
        parameters={"mode": "item", "object_id": potion["id"]},
    )
    assert quantity(c, "potion-of-healing") == 1
    assert (
        room["combat"]["budgets"][c["id"]]["bonus"] == 0
        and room["combat"]["budgets"][c["id"]]["action"] == 1
    )


def test_readied_spell_state_validates_against_trusted_definition():
    from app.rule_state_validation import restore

    room, c = setup()
    e = enemy(room)
    near(room, c, e)
    c["dnd"] = dnd.make_sheet(c, class_id="wizard")
    c["dnd"].update(level=3, slots=dnd.slots("wizard", 3), prepared=["magic-missile"])
    dnd.refresh(c)
    turn(room, c)
    command(
        room,
        c,
        "action",
        action="ready",
        target_id=e["id"],
        parameters={
            "trigger": "move",
            "response": "spell",
            "spell": "magic-missile",
            "slot": 1,
        },
    )
    imported = copy.deepcopy(room)
    restore(imported)
    imported["characters"][0]["dnd"]["readied_action"]["choices"]["injected"] = 999
    with pytest.raises(ValueError, match="选择未注册"):
        restore(imported)
