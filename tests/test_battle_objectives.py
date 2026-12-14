import copy
import json
import pytest
from app import (
    battle_objectives as objectives,
    dnd2024 as dnd,
    tactical,
    commerce,
    progression,
    models,
    rules,
)
from app.main import character
from app.restore import restore_bundle
from app.playtest_scenarios import build_items_playtest, export_items_playtest
from test_battle_improvements import setup
from test_main_battle_flow import ready, settlement_call, wait_room
from fastapi.testclient import TestClient
from app.main import create_app


def make_rule(trigger="hp_at_most", **extra):
    return (
        dict(
            id="goal",
            description="迫使首领投降",
            outcome="victory",
            trigger=trigger,
        )
        | extra
    )


def new_battle(configure):
    r, c = setup()
    r["combat"]["active"] = False
    cmd = tactical.example(r)
    cmd["end_conditions"] = configure(r, cmd)
    result = dnd.execute(r, cmd)
    return r, c, result


def test_enemy_refs_resolve_to_ids_and_weaponless_damage_ends_at_threshold():
    r, c, result = new_battle(
        lambda r, cmd: [make_rule(actors=[cmd["enemies"][0]["ref"]], hp=5)]
    )
    boss, guard = r["combat"]["enemies"]
    goal = r["combat"]["end_conditions"][0]
    assert goal["actors"] == [boss["id"]] and result["end_conditions"] == [goal]
    before = copy.deepcopy(guard)
    dnd.execute(r, dict(op="damage", actor_id=boss["id"], amount=boss["hp"] - 5))
    assert boss["hp"] == 5 and not boss["dnd"]["death"]["dead"]
    assert not r["combat"]["active"] and r["combat"]["outcome"] == "victory"
    assert guard == before
    assert r["combat"]["end_reason"]["condition"] == goal
    events = len(r["events"])
    assert tactical.finish_if_needed(r, dnd._execute)
    assert len(r["events"]) == events  # ending emits once
    with pytest.raises(ValueError, match="结束"):
        dnd.execute(
            r,
            dict(
                op="attack",
                actor_id=c["id"],
                target_id=guard["id"],
                turn_id=tactical.turn_id(r),
            ),
        )


@pytest.mark.parametrize("match,one_finished", [("any", True), ("all", False)])
def test_group_enemy_death_matches_any_or_all_with_other_enemies_alive(
    match, one_finished
):
    r, c, _ = new_battle(
        lambda r, cmd: [
            make_rule("dead", actors=[e["ref"] for e in cmd["enemies"]], match=match)
        ]
    )
    a, b = r["combat"]["enemies"]
    a["hp"] = 0
    a["dnd"]["death"]["dead"] = True
    assert tactical.finish_if_needed(r, dnd._execute) == one_finished
    if not one_finished:
        b["hp"] = 0
        b["dnd"]["death"]["dead"] = True
        assert tactical.finish_if_needed(r, dnd._execute)
    assert r["combat"]["end_reason"]["condition"]["id"] == "goal"


def test_friendly_zero_hp_can_end_without_being_treated_as_death():
    r, c, _ = new_battle(
        lambda r, cmd: [
            make_rule(
                actors=[r["characters"][0]["id"]],
                hp=0,
                outcome="defeat",
                description="保护对象倒地",
            )
        ]
    )
    dnd.execute(r, dict(op="damage", actor_id=c["id"], amount=c["hp"]))
    assert not r["combat"]["active"] and r["combat"]["outcome"] == "defeat"
    assert c["hp"] == 0 and not c["dnd"]["death"]["dead"]
    assert c["dnd"]["death"]["failures"] == 0
    assert all(e["hp"] > 0 for e in r["combat"]["enemies"])
    with pytest.raises(ValueError):
        progression.grant_experience(
            r,
            dict(
                source=dict(type="battle", id=r["combat"]["encounter_id"]),
                xp_each=50,
                reason="不应发奖",
            ),
        )


def test_friendly_dead_condition_waits_for_actual_death_not_unconsciousness():
    r, c, _ = new_battle(
        lambda r, cmd: [
            make_rule(
                "dead",
                actors=[r["characters"][0]["id"]],
                outcome="defeat",
                description="保护对象死亡",
            )
        ]
    )
    dnd.execute(r, dict(op="damage", actor_id=c["id"], amount=c["hp"]))
    assert r["combat"]["active"] and not c["dnd"]["death"]["dead"]
    c["dnd"]["death"].update(dead=True, failures=3)
    assert tactical.finish_if_needed(r, dnd._execute)
    assert r["combat"]["end_reason"]["condition"]["trigger"] == "dead"


def test_round_limit_is_completed_rounds_not_start_of_requested_round():
    r, c, _ = new_battle(
        lambda r, cmd: [
            make_rule(
                "rounds_completed",
                rounds=2,
                outcome="ended",
                description="援军赶到，双方停战",
            )
        ]
    )
    count = len(r["combat"]["order"])
    for _ in range(count):
        dnd.execute(
            r,
            dict(
                op="end_turn", actor_id=tactical.current(r), turn_id=tactical.turn_id(r)
            ),
        )
    assert r["combat"]["round"] == 2 and r["combat"]["active"]
    for _ in range(count):
        dnd.execute(
            r,
            dict(
                op="end_turn", actor_id=tactical.current(r), turn_id=tactical.turn_id(r)
            ),
        )
    assert r["combat"]["round"] == 3 and not r["combat"]["active"]
    assert (
        r["combat"]["outcome"] == "ended"
        and r["combat"]["end_reason"]["completed_rounds"] == 2
    )
    assert objectives.rounds_played(r["combat"]) == 2
    with pytest.raises(ValueError):
        commerce.grant_rewards(
            r, dict(source=dict(type="battle", id=r["combat"]["encounter_id"]))
        )


def test_round_ending_prevents_next_round_death_save(monkeypatch):
    r, c, _ = new_battle(
        lambda r, cmd: [make_rule("rounds_completed", rounds=1, outcome="ended")]
    )
    b = r["combat"]
    b["order"].remove(c["id"])
    b["order"].insert(0, c["id"])
    b["index"] = len(b["order"]) - 1
    c["hp"] = 0
    c["conditions"] = ["unconscious", "prone"]
    # Keep one other friendly alive, so normal incapacitation does not skip enemies.
    other = character("援手", "战士", "host", "demo", "human")
    dnd.initialize(other)
    r["characters"].append(other)
    b["order"].insert(-1, other["id"])
    b["index"] = len(b["order"]) - 1
    b["budgets"][other["id"]] = dnd.budget(other)
    b["positions"][other["id"]] = dict(x=2, y=2)

    def no_roll(*args):
        raise AssertionError("下一轮开始前已结束，不应掷濒死骰")

    monkeypatch.setattr(rules.dice, "roll_dice", no_roll)
    assert tactical.advance(r, dnd._execute)["ended"]
    assert c["dnd"]["death"]["failures"] == 0 and c["dnd"]["death"]["successes"] == 0


def test_simultaneous_conditions_prefer_defeat_then_neutral_then_victory():
    r, c, _ = new_battle(
        lambda r, cmd: [
            make_rule(id="win", actors=[r["characters"][0]["id"]], hp=0),
            make_rule(
                id="lose", actors=[r["characters"][0]["id"]], hp=0, outcome="defeat"
            ),
        ]
    )
    c["hp"] = 0
    assert tactical.finish_if_needed(r, dnd._execute)
    assert (
        r["combat"]["outcome"] == "defeat"
        and r["combat"]["end_reason"]["condition"]["id"] == "lose"
    )


@pytest.mark.parametrize(
    "invalid",
    [
        None,
        {},
        [make_rule(actors=["missing"], hp=5)],
        [make_rule(actors=[], hp=5)],
        [make_rule(actors=["unknown"], hp=True)],
        [make_rule("rounds_completed", rounds=True)],
        [make_rule("rounds_completed", rounds=0)],
        [make_rule("rounds_completed", rounds=2, actors=["bad"])],
        [make_rule("code", script="anything")],
        [make_rule("rounds_completed", rounds=1, outcome="draw")],
        [make_rule("rounds_completed", rounds=1)] * 2,
    ],
)
def test_invalid_conditions_rejected_before_initiative_and_preserve_previous_battle(
    invalid, monkeypatch
):
    r, c = setup()
    r["combat"]["active"] = False
    before = copy.deepcopy(r)
    cmd = tactical.example(r)
    cmd["end_conditions"] = invalid

    def no_roll(*args):
        raise AssertionError("无效条件不能掷先攻")

    monkeypatch.setattr(rules.dice, "roll_dice", no_roll)
    with pytest.raises(ValueError):
        dnd.execute(r, cmd)
    assert r == before


def test_omitting_conditions_keeps_existing_default_endings():
    r, c = setup()
    assert r["combat"]["end_conditions"] == []
    for enemy in r["combat"]["enemies"]:
        enemy["hp"] = 0
        enemy["dnd"]["death"]["dead"] = True
    assert tactical.finish_if_needed(r, dnd._execute)
    assert r["combat"]["outcome"] == "victory" and "end_reason" not in r["combat"]


def test_save_restore_preserves_conditions_reason_and_rejects_dangling_ids():
    r = build_items_playtest("host", "fake")
    cmd = tactical.example(r)
    cmd["end_conditions"] = [make_rule(actors=[cmd["enemies"][0]["ref"]], hp=0)]
    dnd.execute(r, cmd)
    enemy = r["combat"]["enemies"][0]
    enemy["hp"] = 0
    enemy["dnd"]["death"]["dead"] = True
    tactical.finish_if_needed(r, dnd._execute)
    bundle = export_items_playtest(r)
    restored = restore_bundle(bundle, "恢复目标", "owner", "fake")
    assert restored["combat"]["end_conditions"] == r["combat"]["end_conditions"]
    assert restored["combat"]["end_reason"] == r["combat"]["end_reason"]
    bundle["combat"]["end_conditions"][0]["actors"] = ["missing"]
    from fastapi import HTTPException

    with pytest.raises(HTTPException):
        restore_bundle(bundle, "坏目标", "owner", "fake")


def test_special_ending_hands_actual_survivors_and_reason_to_dm(tmp_path, monkeypatch):
    app = create_app(tmp_path, battle_lab=False)
    seen = []

    async def fake(profile, messages, tools=None):
        if any(t["function"]["name"] == "settle_scene" for t in tools or []):
            return settlement_call()
        if "服务器战果" in messages[-1]["content"]:
            seen.append(messages)
            assert "迫使首领投降" in messages[-1]["content"]
            assert "end_reason" in messages[-1]["content"]
        return dict(role="assistant", content="首领受伤后下令停手，守卫退到他身边。")

    monkeypatch.setattr(models, "complete", fake)
    monkeypatch.setattr(app.state.engine.battles, "kick", lambda rid: None)
    with TestClient(app) as client:
        rid = ready(app, client)
        with app.state.store.edit(rid) as r:
            cmd = tactical.example(r)
            cmd["end_conditions"] = [make_rule(actors=[cmd["enemies"][0]["ref"]], hp=5)]
            dnd.execute(r, cmd)
            boss = r["combat"]["enemies"][0]
            dnd.execute(
                r, dict(op="damage", actor_id=boss["id"], amount=boss["hp"] - 5)
            )
            r["combat"]["story_status"] = "pending"
        assert client.post(f"/api/rooms/{rid}/turn").status_code == 200
        result = wait_room(
            app, rid, lambda r: r["combat"].get("story_status") == "done"
        )
        assert len(seen) == 1 and result["combat"]["enemies"][0]["hp"] == 5
        assert all(e["hp"] > 0 for e in result["combat"]["enemies"])
        assert (
            result["events"][-1]["battle_result"]["end_reason"]["condition"]["id"]
            == "goal"
        )


def test_opportunity_attack_threshold_ends_before_remaining_movement(monkeypatch):
    r, c = setup()
    r["combat"]["end_conditions"] = objectives.validate(
        [make_rule(actors=[c["id"]], hp=c["hp"] - 1, outcome="ended")],
        {a["id"] for a in dnd.actors(r)},
    )
    r["combat"]["positions"][c["id"]] = dict(x=9, y=5)
    start = copy.deepcopy(r["combat"]["positions"][c["id"]])
    dnd.execute(
        r,
        dict(
            op="move", actor_id=c["id"], turn_id=tactical.turn_id(r), to=dict(x=9, y=4)
        ),
    )
    reaction = copy.deepcopy(r["combat"]["reaction"])
    monkeypatch.setattr(
        rules.dice, "roll_dice", lambda n, s: [20 if s == 20 else 1] * n
    )
    dnd.execute(
        r,
        dict(
            op="reaction",
            actor_id=reaction["reactor"],
            turn_id=tactical.turn_id(r),
            reaction_id=reaction["id"],
            accept=True,
        ),
    )
    assert not r["combat"]["active"] and r["combat"]["outcome"] == "ended"
    assert "reaction" not in r["combat"]
    assert r["combat"]["positions"][c["id"]] == start
