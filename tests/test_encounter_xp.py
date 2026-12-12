import copy

import pytest

from app import encounter_xp, progression, scene_settlement, tactical
from app.combat_v2 import session
from app.playtest_scenarios import build_items_playtest
from app.store import emit, public_room


def campaign():
    room = build_items_playtest("host", "fake")
    room["adventure"] = dict(collection_id="lost-mine-of-phandelver")
    return room


def settle(room, *rewards, objectives=(), proposal=""):
    data = scene_settlement.Settlement.model_validate(
        dict(
            completed_quests=[],
            elapsed_seconds=0,
            rewards=list(rewards),
            xp_objectives=list(objectives),
        )
    )
    return scene_settlement.apply(room, data, proposal=proposal)


def reward(ref, kind="encounter", **fields):
    return (
        dict(
            source=dict(type=kind, id=ref),
            reason="队伍达成停战，解除了威胁",
            allocations=[],
            resolution="negotiation" if kind == "encounter" else None,
        )
        | fields
    )


def victory(room, challenge):
    room["combat"] = dict(
        active=False,
        outcome="victory",
        encounter_id="battle-01",
        challenge_id=challenge,
    )
    return reward("battle-01", "battle", xp_each=999)


def test_cross_scene_evidence_and_checkpoint_restore():
    room = campaign()
    event = emit(room, "narration", "地精接受谈判，车队平安通过伏击点。")
    before = dict(id="road.ambush", quote="车队平安通过伏击点", event_seq=event["seq"])
    assert not settle(room, objectives=[before])["rewards"]
    assert "xp_objectives" not in public_room(room, "host")
    saved = copy.deepcopy(room)
    room.pop("xp_objectives")
    progression.restore_state(room, saved)
    assert room["xp_objectives"] == saved["xp_objectives"]
    room["round"] += 1
    quote = "你们抵达了克拉摩窝点的洞口"
    arrival = dict(id="trail.arrival", quote=quote)
    with pytest.raises(ValueError, match="引文"):
        settle(room, objectives=[arrival], proposal="你们仍在小径上。")
    assert not room.get("experience_ledger")
    result = settle(room, objectives=[arrival], proposal=quote)
    assert result["rewards"][0]["experience"]["xp_each"] == 75
    assert not settle(room, objectives=[arrival])["rewards"]
    assert all(c["dnd"]["xp"] == 975 for c in room["characters"])
    progression.restore_state(copy.deepcopy(room), room)


@pytest.mark.parametrize(
    "ref", ["road.ambush", "trail.pit", "hideout.guards", "hideout.klarg"]
)
def test_group_members_cannot_pay_separately(ref):
    room = campaign()
    settle(room, reward(ref, xp_each=999))
    result = progression.grant_experience(room, victory(room, ref))
    assert result["covered_by"] and not room.get("experience_ledger")


@pytest.mark.parametrize("combat_first", [False, True])
def test_same_objective_cannot_be_paid_again_in_either_direction(combat_first):
    room = campaign()
    ref = "redbrand.nothic"
    offers = [reward(ref), victory(room, ref)]
    if combat_first:
        offers.reverse()
    assert settle(room, offers[0])["rewards"][0]["experience"]["xp_each"] == 150
    assert settle(room, offers[1])["rewards"][0]["experience"]["duplicate"]
    assert len(room["experience_ledger"]) == 1
    assert all(c["dnd"]["xp"] == 1050 for c in room["characters"])


def test_custom_encounter_and_milestone_and_validation():
    room = campaign()
    room.pop("adventure")
    offer = reward("pass.bridge", xp_each=50, resolution="stealth")
    for bad in [
        dict(resolution="retreat"),
        dict(resolution=None),
        dict(xp_each=None),
        dict(
            allocations=[
                dict(
                    recipient_id="hero",
                    items=[dict(definition_id="coin-gp", quantity=1)],
                )
            ]
        ),
    ]:
        with pytest.raises(ValueError):
            settle(room, offer | bad)
    assert not room.get("experience_ledger")
    settle(room, offer)
    settle(
        room, reward("chapter.end", "milestone", resolution="objective", xp_each=1750)
    )
    assert len(progression.pending(room)) == 3
    assert all(c["dnd"]["xp"] == 2700 for c in room["characters"])


def test_battle_keeps_stable_identity_separate_from_runtime_id():
    room = campaign()
    config = tactical.example(room)
    config.pop("op")
    session.start(room, config | dict(challenge_id="road.ambush"))
    assert room["combat"]["challenge_id"] == "road.ambush"
    assert room["combat"]["encounter_id"] != "road.ambush"
    restored = copy.deepcopy(room)
    restored.pop("combat")
    session.restore(restored, room)
    assert restored["combat"]["challenge_id"] == "road.ambush"
    assert "challenge_id" not in public_room(restored, "host")["combat"]


def test_cannot_claim_milestone_directly_before_arrival():
    room = campaign()
    with pytest.raises(ValueError, match="条件"):
        settle(
            room,
            reward(
                "lmop.reach-hideout", "milestone", resolution="objective", xp_each=999
            ),
        )
    assert not room.get("experience_ledger")


def test_evidence_retry_defers_only_optional_updates():
    import json

    room = campaign()
    raw = json.dumps(
        dict(
            completed_quests=[],
            elapsed_seconds=0,
            rewards=[reward("redbrand.pit", resolution="disarm")],
            xp_objectives=[
                dict(id="trail.arrival", quote="抵达窝点大门", event_seq=999)
            ],
        )
    )
    with pytest.raises(encounter_xp.InvalidEvidence):
        scene_settlement.apply(room, scene_settlement.Settlement.from_model_reply(raw))
    result = scene_settlement.apply(
        room, scene_settlement.Settlement.from_model_reply(raw, defer_memory=True)
    )
    assert result["rewards"][0]["experience"]["xp_each"] == 33
    assert not room.get("xp_objectives")


def test_legacy_victory_and_quest_still_use_separate_sources():
    room = campaign()
    room["combat"] = dict(active=False, outcome="victory", encounter_id="old")
    room["quests"] = {"test": dict(id="old", status="completed")}
    settle(
        room, reward("old", "battle", xp_each=30), reward("old", "quest", xp_each=20)
    )
    assert set(room["experience_ledger"]) == {"battle:old", "quest:old"}
    assert all(c["dnd"]["xp"] == 950 for c in room["characters"])


def test_plan_keys_are_unique_and_covered():
    for slug, plan in encounter_xp.PLANS.items():
        room = dict(adventure=dict(collection_id=slug))
        seen = set(plan["pools"])
        for key, group in plan["milestones"].items():
            for challenge in [*group["conditions"], *group["includes"]]:
                assert challenge not in seen
                seen.add(challenge)
                assert encounter_xp.covered(room, challenge) == key
        for ref in seen:
            assert encounter_xp.challenge(room, ref) == ref
