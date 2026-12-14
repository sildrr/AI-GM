"""Reviewed rule data through real command, decision, selection and lifecycle paths."""

import copy, json
import pytest
from app import (
    dnd2024 as dnd,
    rules,
    rule_runtime as runtime,
    rule_passives as passives,
)
from app import (
    rule_decisions as decisions,
    character_rules as cr,
    rules_content as rc,
    tactical,
)
from app.rule_library import library
from test_class_abilities import build, fixed
from test_battle_improvements import command, fallen


@pytest.fixture(autouse=True)
def private_versions(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path / "runtime"))


def caster(cls="wizard", level=7, subclass=None):
    room, c, enemy = build(cls, level, subclass)
    room["host"] = "host"
    return room, c, enemy


def prepare(c, spell):
    c["dnd"]["prepared"] = [spell]


def renew(room, c):
    room["combat"]["serial"] += 1
    room["combat"]["budgets"][c["id"]] = dnd.budget(c)


def test_all_reviewed_batch_entries_have_registered_complete_sources_and_groups():
    from scripts.build_rule_batch01 import documents

    lib = library()
    docs = documents()
    assert len(docs) == 20 and len(lib.definitions) >= 34
    for doc in docs.values():
        identifier = doc["definition"]["id"]
        assert lib.status[identifier]["execution_ready"]
        assert (
            rc.get(doc["source_entry"])["implementation"]["engine"]
            == "rule-contract/0.2"
        )
    assert rc.get("subclass:trickery-domain")["implementation"]["state"] == "partial"


@pytest.mark.parametrize("dc,spent,success", [(12, 1, True), (30, 0, False)])
def test_tactical_mind_adds_d10_and_refunds_failed_attempt_without_healing(
    monkeypatch, dc, spent, success
):
    room, c, _ = caster("fighter", 2)
    c["dnd"].update(
        detailed_rules=True,
        rule_selections={"fighting-style": dict(entry_id="feat:defense", level=1)},
    )
    c["hp"] = 10
    c["dnd"]["abilities"]["str"] = 16
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, s: [3 if s == 20 else 7] * n)
    before = c["dnd"]["resources"]["second_wind"]
    waiting = command(room, c, "check", ability="str", kind="check", dc=dc)
    assert (
        waiting["waiting_for_rule_decision"]
        and c["hp"] == 10
        and c["dnd"]["resources"]["second_wind"] == before
    )
    w = decisions.public(room, "host")[0]
    result = decisions.answer(
        room,
        "host",
        dict(
            window_id=w["id"],
            choice="accept",
            expected_revision=room["revision"],
            control_version=c.get("control_version", 0),
        ),
    )
    assert (
        result["total"] == 13
        and result["success"] == success
        and result["natural"] == 3
    )
    assert c["dnd"]["resources"]["second_wind"] == before - spent and c["hp"] == 10


def test_tough_is_automatic_does_not_heal_and_recomputes_without_restacking():
    room, c, _ = caster("fighter", 2)
    c["dnd"]["rule_selections"] = {
        "origin": dict(entry_id="feat:tough", level=1, ability_boosts={})
    }
    base = c["max_hp"]
    c["hp"] = 10
    passives.sync(room, c)
    assert c["max_hp"] == base + 4 and c["hp"] == 10
    original = c["dnd"]["rule_derived"][0]["id"]
    passives.sync(room, c)
    dnd.refresh(c)
    dnd.refresh(c)
    assert c["max_hp"] == base + 4 and c["dnd"]["rule_derived"][0]["id"] == original
    c["dnd"]["level"] = 5
    dnd.refresh(c)
    assert c["max_hp"] == base + 10 and c["hp"] == 10
    c["dnd"]["rule_selections"] = {}
    passives.sync(room, c)
    assert c["max_hp"] == base and not c["dnd"]["rule_derived"]


def test_resilient_uses_the_existing_asi_choice_and_grants_save_once():
    room, c, _ = caster("fighter", 4)
    room["combat"]["active"] = False
    c["dnd"].update(
        detailed_rules=True,
        subclass="champion",
        rule_selections={"fighting-style": dict(entry_id="feat:defense", level=1)},
    )
    before = c["dnd"]["abilities"]["wis"]
    cr.select(
        room,
        c,
        dict(choice_id="feat-4", entry_id="feat:resilient", ability_boosts={"wis": 1}),
    )
    assert c["dnd"]["abilities"]["wis"] == before + 1 and "wis" in c["dnd"]["saves"]
    passives.sync(room, c)
    dnd.refresh(c)
    assert (
        c["dnd"]["abilities"]["wis"] == before + 1
        and c["dnd"]["saves"].count("wis") == 1
    )


def test_scholar_choice_rejects_untrained_skill_and_cannot_be_repeated():
    room, c, _ = caster("wizard", 2)
    room["combat"]["active"] = False
    c["dnd"].update(detailed_rules=True, skills=["arcana", "history"], expertise=[])
    req = next(r for r in cr.requirements(c) if r["kind"] == "executor_choice")
    assert [r["value"] for r in req["parameters"][0]["available_options"]] == [
        "arcana",
        "history",
    ]
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        passives.select(
            room,
            c,
            dict(
                definition_id="feature.scholar",
                selections=[
                    dict(id="skill", value=dict(kind="option", value="medicine"))
                ],
            ),
        )
    assert room == before
    passives.select(
        room,
        c,
        dict(
            definition_id="feature.scholar",
            selections=[dict(id="skill", value=dict(kind="option", value="arcana"))],
        ),
    )
    assert c["dnd"]["expertise"] == ["arcana"]
    with pytest.raises(ValueError):
        passives.select(
            room,
            c,
            dict(
                definition_id="feature.scholar",
                selections=[
                    dict(id="skill", value=dict(kind="option", value="history"))
                ],
            ),
        )


def test_blind_fighting_changes_real_visibility_without_seeing_through_walls():
    room, c, enemy = caster("fighter", 1)
    c["dnd"]["rule_selections"] = {
        "fighting-style": dict(entry_id="feat:blind-fighting", level=1)
    }
    enemy["conditions"] = ["invisible"]
    room["combat"]["positions"][enemy["id"]] = dict(x=2, y=1)
    assert not tactical.can_see(room, c["id"], enemy["id"])
    passives.sync(room, c)
    assert tactical.can_see(room, c["id"], enemy["id"])
    room["combat"]["positions"][enemy["id"]] = dict(x=5, y=1)
    assert not tactical.can_see(room, c["id"], enemy["id"])


def test_lay_on_hands_uses_one_points_pool_for_healing_and_poison(monkeypatch):
    room, c, _ = caster("paladin", 3)
    target = fallen(room)
    result = command(
        room,
        c,
        "feature",
        feature="lay_on_hands",
        target_id=target["id"],
        parameters={"amount": 6},
    )
    assert target["hp"] == 6 and c["dnd"]["resources"]["paladin_lay_on_hands"] == 9
    assert room["combat"]["budgets"][c["id"]]["bonus"] == 0
    renew(room, c)
    target["conditions"].append("poisoned")
    command(room, c, "feature", feature="lay_on_hands_poison", target_id=target["id"])
    assert (
        "poisoned" not in target["conditions"]
        and c["dnd"]["resources"]["paladin_lay_on_hands"] == 4
    )
    renew(room, c)
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(
            room,
            c,
            "feature",
            feature="lay_on_hands",
            target_id=target["id"],
            parameters={"amount": 5},
        )
    assert room == before
    room["combat"]["active"] = False
    dnd.execute(room, dict(op="rest", actor_id=c["id"], kind="long"))
    assert c["dnd"]["resources"]["paladin_lay_on_hands"] == 15


@pytest.mark.parametrize("level,sides", [(6, 8), (11, 10), (17, 12)])
def test_wholeness_uses_the_correct_martial_die_and_long_rest_pool(
    monkeypatch, level, sides
):
    room, c, _ = caster("monk", level, "warrior-of-the-open-hand")
    c["hp"] = 10
    c["dnd"]["abilities"]["wis"] = 3
    rolled = []

    def dice(n, s):
        rolled.append(s)
        return [1] * n

    monkeypatch.setattr(rules.dice, "roll_dice", dice)
    command(room, c, "feature", feature="wholeness_of_body")
    assert (
        sides in rolled
        and c["hp"] == 11
        and c["dnd"]["resources"]["monk_wholeness_of_body"] == 0
    )
    renew(room, c)
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(room, c, "feature", feature="wholeness_of_body")
    assert room == before


def test_false_life_upcast_and_longstrider_named_effect_does_not_stack(monkeypatch):
    room, c, enemy = caster()
    prepare(c, "false-life")
    fixed(monkeypatch, 2)
    command(room, c, "cast", spell="false-life", slot_level=3, targets=[c["id"]])
    assert c["dnd"]["temp_hp"] == 18
    renew(room, c)
    prepare(c, "longstrider")
    base = enemy["dnd"]["effective_speed"]
    command(room, c, "cast", spell="longstrider", slot_level=1, targets=[enemy["id"]])
    assert enemy["dnd"]["effective_speed"] == base + 10
    renew(room, c)
    command(room, c, "cast", spell="longstrider", slot_level=1, targets=[enemy["id"]])
    assert enemy["dnd"]["effective_speed"] == base + 10
    dnd.add_condition(room, enemy, "restrained")
    assert enemy["dnd"]["effective_speed"] == 0
    room["elapsed_hours"] = 1
    runtime.expire(room)
    dnd.add_condition(room, enemy, "restrained", True)
    assert enemy["dnd"]["effective_speed"] == base


def test_mass_healing_word_uses_one_roll_and_respects_six_target_cap(monkeypatch):
    room, c, _ = caster("cleric", 7)
    prepare(c, "mass-healing-word")
    c["hp"] = 1
    target = fallen(room)
    fixed(monkeypatch, 2)
    result = command(
        room,
        c,
        "cast",
        spell="mass-healing-word",
        slot_level=3,
        targets=[c["id"], target["id"]],
    )
    amount = 4 + dnd.modifier(c["dnd"]["abilities"]["wis"])
    assert c["hp"] == 1 + amount and target["hp"] == min(target["max_hp"], amount)
    assert room["combat"]["budgets"][c["id"]]["bonus"] == 0
    assert len([r for r in result["rolls"] if r["notation"] == "2d4"]) == 1


def test_heal_and_lesser_restoration_remove_exactly_the_declared_conditions(
    monkeypatch,
):
    room, c, enemy = caster("cleric", 11)
    prepare(c, "heal")
    enemy["hp"] = 1
    enemy["conditions"] = ["blinded", "deafened", "poisoned", "prone"]
    command(room, c, "cast", spell="heal", slot_level=6, targets=[enemy["id"]])
    assert enemy["hp"] == 71 and enemy["conditions"] == ["prone"]
    renew(room, c)
    prepare(c, "lesser-restoration")
    enemy["conditions"] = ["paralyzed", "poisoned"]
    command(
        room,
        c,
        "cast",
        spell="lesser-restoration",
        slot_level=2,
        targets=[enemy["id"]],
        parameters={"condition": "paralyzed"},
    )
    assert enemy["conditions"] == ["poisoned"]


def test_guidance_uses_chosen_skill_willingness_and_concentration(monkeypatch):
    room, c, _ = caster("cleric", 3)
    prepare(c, "guidance")
    fixed(monkeypatch, 2)
    command(
        room,
        c,
        "cast",
        spell="guidance",
        targets=[c["id"]],
        parameters={"skill": "perception"},
    )
    with runtime.room_scope(room):
        assert runtime.d20_modifiers(c, "wis", "check", "perception")["bonus"] == 2
        assert runtime.d20_modifiers(c, "wis", "check", "survival")["bonus"] == 0
    dnd.drop_concentration(room, c)
    assert not c["dnd"]["effects"]


def test_misty_step_rejects_occupied_destination_without_spending_slot():
    from app import battlefield as grid

    room, c, enemy = caster()
    prepare(c, "misty-step")
    before = copy.deepcopy(room)
    with pytest.raises(ValueError):
        command(
            room,
            c,
            "cast",
            spell="misty-step",
            slot_level=2,
            target_point=room["combat"]["positions"][enemy["id"]],
        )
    assert room == before
    command(
        room, c, "cast", spell="misty-step", slot_level=2, target_point=dict(x=3, y=2)
    )
    assert (
        room["combat"]["positions"][c["id"]] == dict(x=3, y=2)
        and room["combat"]["budgets"][c["id"]]["bonus"] == 0
    )


def test_inflict_wounds_success_halves_and_ray_poison_ends_after_next_caster_turn(
    monkeypatch,
):
    room, c, enemy = caster("cleric", 5)
    prepare(c, "inflict-wounds")
    fixed(monkeypatch, 20)
    before = enemy["hp"]
    command(
        room, c, "cast", spell="inflict-wounds", slot_level=1, targets=[enemy["id"]]
    )
    assert enemy["hp"] == before - 10
    room, c, enemy = caster()
    prepare(c, "ray-of-sickness")
    fixed(monkeypatch, 20)
    command(
        room, c, "cast", spell="ray-of-sickness", slot_level=1, targets=[enemy["id"]]
    )
    assert "poisoned" in enemy["conditions"]
    runtime.on_turn(room, "turn_end", c["id"])
    assert "poisoned" in enemy["conditions"]
    room["combat"]["serial"] += 3
    runtime.on_turn(room, "turn_end", c["id"])
    assert "poisoned" not in enemy["conditions"]


@pytest.mark.parametrize("level,dice", [(1, 1), (5, 2), (11, 3), (17, 4)])
def test_acid_splash_scales_by_character_level(monkeypatch, level, dice):
    room, c, enemy = caster("wizard", level)
    prepare(c, "acid-splash")
    fixed(monkeypatch, 1)
    before = enemy["hp"]
    command(
        room,
        c,
        "cast",
        spell="acid-splash",
        target_point=room["combat"]["positions"][enemy["id"]],
    )
    assert enemy["hp"] == before - dice


def test_acid_splash_preserves_evoker_potent_cantrip(monkeypatch):
    room, c, enemy = caster("wizard", 5, "evoker")
    prepare(c, "acid-splash")
    fixed(monkeypatch, 20)
    before = enemy["hp"]
    command(
        room,
        c,
        "cast",
        spell="acid-splash",
        target_point=room["combat"]["positions"][enemy["id"]],
    )
    assert enemy["hp"] == before - 6


def test_blindness_upcast_and_repeat_save(monkeypatch):
    room, c, enemy = caster()
    prepare(c, "blindness-deafness")
    other = copy.deepcopy(enemy)
    other["id"] = "second-enemy"
    room["combat"]["enemies"].append(other)
    room["combat"]["positions"][other["id"]] = {"x": 3, "y": 1}
    fixed(monkeypatch, 1)
    command(
        room,
        c,
        "cast",
        spell="blindness-deafness",
        slot_level=3,
        targets=[enemy["id"], other["id"]],
        parameters={"condition": "deafened"},
    )
    assert "deafened" in enemy["conditions"] and "deafened" in other["conditions"]
    fixed(monkeypatch, 20)
    runtime.on_turn(room, "turn_end", enemy["id"])
    assert "deafened" not in enemy["conditions"] and "deafened" in other["conditions"]


def test_unknown_parameters_are_rejected_atomically():
    room, c, enemy = caster("paladin", 3)
    before = copy.deepcopy(room)
    with pytest.raises(ValueError, match="参数"):
        command(
            room,
            c,
            "feature",
            feature="lay_on_hands",
            targets=[c["id"]],
            parameters={"amount": 3, "invented": 999},
        )
    assert room == before


def test_passive_choices_survive_restore_validation_and_reject_tampering():
    from app.rule_state_validation import restore

    room, c, _ = caster("wizard", 3)
    room["combat"]["active"] = False
    c["dnd"]["skills"] = ["arcana"]
    passives.select(
        room,
        c,
        dict(
            definition_id="feature.scholar",
            selections=[dict(id="skill", value=dict(kind="option", value="arcana"))],
        ),
    )
    restored = copy.deepcopy(room)
    restore(restored)
    restored["characters"][0]["dnd"]["rule_passive_choices"]["feature.scholar"][0][
        "value"
    ]["value"] = "invented"
    with pytest.raises(ValueError):
        restore(restored)


def test_ai_context_exposes_new_abilities_and_spell_parameters():
    from app.battle_director import BattleDirector, INTENT_TOOL
    from app import models

    room, c, _ = caster("paladin", 3)
    view = BattleDirector(None).ai_view(room, c["id"])
    assert any(
        o["id"] == "lay_on_hands" and o["parameters"] for o in view["feature_options"]
    )
    assert "parameters" in INTENT_TOOL["function"]["parameters"]["properties"]
    assert "parameters" in models.DND_COMMAND_PROPERTIES
