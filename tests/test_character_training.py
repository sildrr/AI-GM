import pytest
from fastapi.testclient import TestClient

from app import character_rules, character_training, dnd2024 as dnd, feat_choices, progression
from app.combat_v2.party import creature_from_sheet
from app.combat_v2.state import Position
from app.main import create_app
from app.playtest_scenarios import build_items_playtest
from app.story_powers import feature_options, spell_options
from test_main_battle_flow import ready


def choose(room, character, feat, **options):
    return character_rules.select(room, character, dict(
        choice_id="feat-4", entry_id="feat:" + feat, **options,
    ))


def test_skill_expert_projects_the_new_proficiency_and_expertise():
    room = build_items_playtest("host", "fake")
    character = room["characters"][2]
    sheet = character["dnd"]
    sheet.update(detailed_rules=True, subclass="champion", background="soldier")
    progression.apply_xp(room, character, 1800)
    skill = next(key for key in dnd.cat.SKILLS if key not in sheet["skills"])
    with pytest.raises(ValueError, match="条件"):
        choose(room, character, "skill-expert", ability_boosts={"wis": 1},
               feat_choices=[skill, "bad-skill"])
    choose(room, character, "skill-expert", ability_boosts={"wis": 1},
           feat_choices=[skill, skill])
    dnd.refresh(character)
    assert skill in sheet["skills"] and skill in sheet["expertise"]


def test_background_skilled_and_tough_apply_to_the_sheet():
    room = build_items_playtest("host", "fake")
    character = room["characters"][2]
    sheet = character["dnd"]
    sheet.update(detailed_rules=True, background="noble")
    skill = next(key for key in dnd.cat.SKILLS if key not in sheet["skills"])
    feat_choices.reselect(room, character, dict(choice_id="background-skilled",
                         feat_choices=[skill, "thieves-tools", "smiths-tools"]))
    assert skill in sheet["skills"]
    assert {"thieves-tools", "smiths-tools"} <= feat_choices.tools_for(sheet)
    before = character["max_hp"]
    sheet["background"] = "farmer"
    dnd.refresh(character)
    dnd.refresh(character)
    assert character["max_hp"] == before + 2 * sheet["level"]


def test_upgrade_learns_class_spells_and_projects_metamagic_to_battle():
    room = build_items_playtest("host", "fake")
    character = room["characters"][0]
    sheet = dnd.make_sheet(character, "sorcerer", background="soldier")
    character["dnd"] = sheet
    sheet.update(configured=True, detailed_rules=True)
    dnd.refresh(character)
    progression.apply_xp(room, character, 300)
    rows = {req["id"]: req for req in character_rules.requirements(character)}
    with pytest.raises(ValueError, match="不同"):
        character_training.select(room, character, dict(
            choice_id="sorcerer_metamagic:2", choices=["subtle", "subtle"],
        ))
    character_training.select(room, character, dict(
        choice_id="sorcerer_metamagic:2", choices=["subtle", "quickened"],
    ))
    for key in ("class_cantrips:2", "class_learned:2"):
        group = rows[key]["groups"][0]
        character_training.select(room, character, dict(
            choice_id=key, choices=list(group["options"])[:group["count"]],
        ))
    progression.confirm(room, character, sheet["level_confirmation"]["id"])
    unit = creature_from_sheet(character, Position(x=0, y=0))
    assert set(unit.metamagic) == {"subtle", "quickened"}
    learned = set(sheet["class_training"]["class_learned:2"])
    assert learned <= set(sheet["known_spells"]) & set(sheet["prepared"])


def test_telepathic_grants_free_detect_thoughts_and_narrative_action():
    room = build_items_playtest("host", "fake")
    character = room["characters"][0]
    sheet = character["dnd"]
    sheet.update(detailed_rules=True, subclass="evoker", background="soldier")
    progression.apply_xp(room, character, 1800)
    choose(room, character, "telepathic", ability_boosts={"int": 1})
    row = next(row for row in spell_options(character) if row["id"] == "detect-thoughts")
    assert row["feat_ability"] == "int" and row["feat_payments"] == ["feat.telepathic:detect-thoughts"]
    assert "feat.telepathic.whisper" in {row["id"] for row in feature_options(character)}


def test_class_training_round_trips_through_main_room_upgrade(tmp_path):
    app = create_app(tmp_path, battle_lab=False)
    with TestClient(app) as client:
        room_id = ready(app, client)
        url = f"/api/rooms/{room_id}"
        with app.state.store.edit(room_id) as room:
            character = room["characters"][0]
            character["dnd"] = dnd.make_sheet(character, "sorcerer", background="soldier")
            character["dnd"].update(configured=True, detailed_rules=True)
            actor_id = character["id"]
            progression.apply_xp(room, character, 300)
        before = client.get(url).json()["characters"][0]
        assert "sorcerer_metamagic:2" in {row["id"] for row in before["rules_content"]["requirements"]}
        payload = dict(
            request_id="level-2-metamagic",
            command=dict(op="select_class_training", actor_id=actor_id,
                         choice_id="sorcerer_metamagic:2", choices=["subtle", "quickened"]),
        )
        for _ in range(2):
            result = client.post(url + "/dnd/command", json=payload)
            assert result.is_success, result.text
        saved = client.get(url).json()["characters"][0]
        assert saved["dnd"]["sorcerer_metamagic"] == ["subtle", "quickened"]
        assert "sorcerer_metamagic:2" not in {row["id"] for row in saved["rules_content"]["requirements"]}
