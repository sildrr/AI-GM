import copy
import json
from collections import Counter
from pathlib import Path
import pytest
from app import rules_content as rc, character_rules as cr, progression
from app.playtest_scenarios import build_items_playtest, export_items_playtest
from app.restore import restore_bundle
from scripts.merge_rules_supplement import merge

ROOT = Path(__file__).resolve().parents[1]


def fill_masteries(room, c):
    training = cr.mastery_training(c)
    if training and training["missing"]:
        selected = (
            training["selected"]
            + [
                o["id"]
                for o in training["options"]
                if o["id"] not in training["selected"]
            ][: training["missing"]]
        )
        cr.select_masteries(room, c, dict(masteries=selected))


def test_2024_supplement_completes_all_classes_and_real_feats_without_titles():
    subclasses = rc.find("subclass")
    assert Counter(s["class_id"] for s in subclasses) == {
        k: 4
        for k in [
            "barbarian",
            "bard",
            "cleric",
            "druid",
            "fighter",
            "monk",
            "paladin",
            "ranger",
            "rogue",
            "sorcerer",
            "warlock",
            "wizard",
        ]
    }
    assert len(rc.find("feat")) == 75
    assert all(e["english_name"] for e in rc.find("feat"))
    for key in ["tough", "piercer", "resilient", "sentinel"]:
        e = rc.get("feat:" + key)
        assert e["source"]["book"] == "XPHB" and e["source"]["url"].startswith(
            "https://5e.kiwee.top/feats.html#"
        )
        assert e["documentation"] == "rule_summary" and e["automation"] == "reference"
    assert not rc.data()["report"]["missing"]


def test_existing_ids_prose_and_citations_preserved_and_related_refs_resolve():
    for key in ["champion", "evoker", "life-domain", "college-of-lore"]:
        e = rc.get("subclass:" + key)
        assert e["source"]["file"] == "SRD_CC_v5.2.1.pdf"
        assert "Subclass:" in e["text"] and e["source_refs"][0]["book"] == "XPHB"
    for e in rc.entries().values():
        assert all(k in rc.entries() for k in e.get("related_entries", []))
        assert "WoW" not in json.dumps(e, ensure_ascii=False)
    battle = rc.get("subclass:battle-master")
    assert battle["documentation"] == "structured_index"
    assert any(e["name"] == "卓越战技" for e in battle["related_entry_summaries"])
    report = rc.data()["report"]["supplement"]
    assert (
        report["unresolved_references"] == []
        and len(report["excluded_external_references"]) == 5
    )


def test_new_subclasses_are_selectable_and_restore_without_changing_assets():
    r = build_items_playtest("owner", "model")
    c = r["characters"][2]
    before = copy.deepcopy(c)
    cr.enable(r, c)
    cr.select(r, c, dict(choice_id="subclass", entry_id="subclass:battle-master"))
    cr.select(r, c, dict(choice_id="fighting-style", entry_id="feat:defense"))
    fill_masteries(r, c)
    from app.battle_maneuvers import select_training

    select_training(
        r,
        c,
        dict(
            maneuvers=["rally", "trip_attack", "precision_attack"],
            skill="history",
            tool="smiths-tools",
        ),
    )
    progression.confirm(r, c, c["dnd"]["rule_review"])
    assert c["dnd"]["inventory"] == before["dnd"]["inventory"]
    assert c["dnd"]["level"] == before["dnd"]["level"] and c["hp"] == before["hp"]
    restored = restore_bundle(
        export_items_playtest(r), "恢复新增子职", "new-owner", "model"
    )
    assert restored["characters"][2]["dnd"]["subclass"] == "battle-master"
    assert c["dnd"]["rule_selections"]["subclass"]["effects_status"] == "dm_ruling"


def test_new_feat_ability_data_and_resilient_constraints_are_available():
    assert rc.summary(rc.get("feat:piercer"))["ability_points"] == 1
    assert rc.summary(rc.get("feat:sentinel"))["ability_choices"] == ["str", "dex"]
    r = build_items_playtest("owner", "model")
    c = r["characters"][2]
    cr.enable(r, c)
    cr.select(r, c, dict(choice_id="subclass", entry_id="subclass:champion"))
    cr.select(r, c, dict(choice_id="fighting-style", entry_id="feat:defense"))
    fill_masteries(r, c)
    progression.confirm(r, c, c["dnd"]["rule_review"])
    progression.apply_xp(r, c, 1800)
    with pytest.raises(ValueError, match="豁免熟练"):
        cr.select(
            r,
            c,
            dict(
                choice_id="feat-4", entry_id="feat:resilient", ability_boosts={"con": 1}
            ),
        )
    cr.select(
        r,
        c,
        dict(choice_id="feat-4", entry_id="feat:resilient", ability_boosts={"wis": 1}),
    )
    assert c["dnd"]["rule_selections"]["feat-4"]["effects_status"] == "automatic"
    assert "wis" in c["dnd"]["saves"]


def test_supplement_merge_is_idempotent_and_does_not_replace_existing_text():
    supplement = json.loads((ROOT / "rules/dnd2024/wiki-supplement.json").read_text())
    current = list(rc.entries().values())
    first = merge(current, supplement)
    again = merge(first, supplement)
    assert first == again and first == current
    assert len({e["id"] for e in again}) == len(again)
    assert (
        len([e for e in again if e["kind"] == "feature" and e.get("option_types")])
        == 58
    )
