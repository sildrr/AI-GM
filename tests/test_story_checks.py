import pytest

from app import party_resources, rule_decisions, scene_settlement, session_flow
from app.story_powers import ENHANCE, INSPIRE, TRACE, TRICKSTER, Decision, result_for
from test_table_play import game, sheet
from vendor.otgm.scripts import dice


def cast(room, caster, key, target, *, slot=0, option=None, kind="spell"):
    return result_for(room, {
        "id": key, "actor_id": caster["id"], "version": caster["control_version"], "member": room["host"],
        "kind": kind, "power_id": key, "slot": slot, "option": option, "ritual": False,
        "target_ids": [target["id"]],
    }, Decision(allowed=True, reason="目标在场且自愿"))


def check(room, c, **fields):
    row = session_flow.request_check(room, dict(actor_id=c["id"], **fields), scene_round=room["round"])
    return session_flow.resolve_check(room, row["check_id"])


def answer(room, key, option):
    window, = rule_decisions.public(room, room["host"])
    assert window["definition_id"] == "story-check." + key
    return rule_decisions.answer(room, room["host"], {
        "window_id": window["id"], "expected_revision": room["revision"],
        "control_version": window["control_version"], "choice": option,
    })


def test_narrative_test_buffs_use_the_right_attribute_skill_radius_and_duration(game, monkeypatch):
    app, _, rid = game
    room = app.state.store.get("rooms", rid)
    caster, recipient, third = room["characters"]
    s = sheet(caster, "druid", 3)
    s["prepared"] = [ENHANCE, TRACE]
    s["inventory"] = []
    sheet(recipient, "rogue")
    sheet(third, "cleric", 3, "trickery-domain")
    third.update(mode="human", owner=room["host"])
    monkeypatch.setattr(dice, "roll_dice", lambda count, sides: [10] * count)
    cast(room, caster, ENHANCE, recipient, slot=2, option="dex")
    assert s["slots"]["2"]["remaining"] == 1 and s["inventory"] == []
    assert check(room, recipient, skill="stealth")["advantage"]
    assert not check(room, recipient, skill="perception")["advantage"]
    assert not check(room, recipient, kind="save", ability="dex")["advantage"]
    cast(room, caster, TRACE, recipient, slot=2)
    assert s["slots"]["2"]["remaining"] == 0
    ordinary = check(room, recipient, skill="stealth")
    protected = check(room, recipient, skill="stealth", pass_without_trace=True)
    assert not ordinary["advantage"] and protected["total"] == ordinary["total"] + 10
    assert check(room, third, skill="stealth", pass_without_trace=True)["total"] == check(room, third, skill="stealth")["total"]
    cast(room, third, TRICKSTER, recipient, kind="feature")
    assert check(room, recipient, skill="stealth")["advantage"]
    scene_settlement.apply(room, scene_settlement.Settlement(completed_quests=[], rewards=[], elapsed_seconds=3600))
    assert s["concentration"] is None
    assert check(room, recipient, skill="stealth", pass_without_trace=True)["total"] == ordinary["total"]
    cast(room, third, TRICKSTER, caster, kind="feature")
    assert not check(room, recipient, skill="stealth")["advantage"]


@pytest.mark.parametrize("tactical_result", [2, 9])
def test_lucky_heroic_bard_and_tactical_mind_use_one_durable_roll_chain(game, monkeypatch, tactical_result):
    app, _, rid = game
    room = app.state.store.get("rooms", rid)
    actor, bard, _ = room["characters"]
    s = sheet(actor, "fighter", 2)
    s["abilities"]["dex"] = 10
    s["heroic_inspiration"] = True
    s["rule_selections"] = {"feat-1": {"entry_id": "feat:lucky", "level": 1}}
    sheet(bard, "bard")
    bard.update(mode="human", owner=room["host"])
    cast(room, bard, INSPIRE, actor, kind="feature")
    luck_before = party_resources.left(actor, "feat.lucky")
    wind_before = s["resources"]["second_wind"]
    rolls = []
    faces = iter([1, 5, 7, 3, tactical_result])

    def roll(count, sides):
        rolls.append(sides)
        return [next(faces)] * count

    monkeypatch.setattr(dice, "roll_dice", roll)
    assert check(room, actor, ability="dex", dc=15)["waiting_for_rule_decision"]
    owner_window, = rule_decisions.public(room, room["host"])
    spectator_window, = rule_decisions.public(room, "another-account")
    assert owner_window["check_id"] == spectator_window["check_id"] == room["pending_checks"][0]["id"]
    assert owner_window["choices"] == ["accept", "decline"] and not spectator_window["can_answer"]
    assert "choices" not in spectator_window
    assert rolls == []
    assert answer(room, "lucky", "accept")["waiting_for_rule_decision"]
    assert rolls == [20, 20]
    assert answer(room, "heroic-inspiration", "1")["waiting_for_rule_decision"]
    assert answer(room, "bardic-inspiration", "accept")["waiting_for_rule_decision"]
    result = answer(room, "tactical-mind", "accept")
    assert rolls == [20, 20, 20, 6, 10]
    assert result["rolls"] == [[1], [7]] and result["natural"] == 7
    assert result["total"] == 10 + tactical_result
    assert not s["heroic_inspiration"] and party_resources.left(actor, "feat.lucky") == luck_before - 1
    assert s["resources"]["second_wind"] == wind_before - int(result["success"])
    assert not room["pending_checks"] and len(session_flow.scene_check_results(room)) == 1


def test_portent_replaces_the_d20_only_when_the_wizard_can_see_the_subject(game, monkeypatch):
    app, _, rid = game
    room = app.state.store.get("rooms", rid)
    wizard, subject, _ = room["characters"]
    s = sheet(wizard, "wizard", 3, "diviner")
    s["wizard_portent"] = [13, 4]
    monkeypatch.setattr(dice, "roll_dice", lambda count, sides: [7] * count)
    assert check(room, subject, ability="int", dc=10)["natural"] == 7
    assert check(room, subject, ability="int", dc=10, visible_to=[wizard["id"]])["waiting_for_rule_decision"]
    result = answer(room, "portent", "0")
    assert result["natural"] == 13 and result["rolls"] == [] and s["wizard_portent"] == [4]
