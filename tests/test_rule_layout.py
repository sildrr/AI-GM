"""Folder discovery, passive lifecycle, and the fighter's first shared style."""

import copy
import json
import shutil
import pytest
from app import dnd2024 as dnd, rule_passives as passives, rule_runtime as runtime
from app.rule_library import Library, ROOT, library, pinned, pin
from app.rule_paths import relative_path
from test_class_abilities import build


@pytest.fixture(autouse=True)
def private_versions(tmp_path, monkeypatch):
    monkeypatch.setenv("GM_WEB_DATA", str(tmp_path / "runtime"))


def test_every_rule_has_one_canonical_path_and_nested_rules_load():
    lib = library()
    paths = list((ROOT / "rules").rglob("*.rule.json"))
    assert len(paths) == len(lib.definitions)
    assert not list((ROOT / "rules").glob("*.rule.json"))
    for p in paths:
        doc = json.loads(p.read_text())
        assert str(p.relative_to(ROOT / "rules")) == relative_path(doc)
        assert lib.status[doc["definition"]["id"]]["execution_ready"]
    assert {
        lib.alias("feature", k)
        for k in ["second_wind", "action_surge", "tactical_mind"]
    } == {"feature.second_wind", "feature.action_surge", None}
    pin(lib)
    assert pinned(lib.digest).snapshot() == lib.snapshot()


def test_duplicate_rule_in_another_subfolder_is_rejected(tmp_path):
    root = tmp_path / "copy"
    shutil.copytree(ROOT, root)
    p = root / "rules/fighter/core/second-wind.rule.json"
    duplicate = root / "rules/fighter/champion/duplicate.rule.json"
    duplicate.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(p, duplicate)
    with pytest.raises(ValueError, match="Duplicate"):
        Library(root)


def test_passives_declare_sync_and_cannot_be_activated_by_player():
    room, c, _ = build("fighter", 3)
    c["dnd"]["rule_selections"] = {"origin": dict(entry_id="feat:tough", level=1)}
    lib = library()
    definition = lib.definitions["feat.tough"]
    assert definition.triggers[0].event == "passive_sync"
    before = copy.deepcopy(room)
    with pytest.raises(ValueError, match="服务器派发"):
        runtime.execute(
            room,
            dict(
                schema_version="0.2.0",
                request_id="no-manual-passive",
                definition_id="feat.tough",
                trigger_id="grant",
                actor_id=c["id"],
                expected_revision=room["revision"],
                expected_control_version=c.get("control_version", 0),
                selections=[],
            ),
        )
    assert room == before
    passives.sync(room, c)
    assert c["max_hp"] == before["characters"][0]["max_hp"] + 6


def test_defense_refreshes_when_armor_changes_without_double_native_bonus():
    room, c, _ = build("fighter", 3)
    c["dnd"].update(
        detailed_rules=True,
        rule_selections={"fighting-style": dict(entry_id="feat:defense", level=1)},
    )
    dnd.refresh(c)
    old_ac = c["ac"]
    passives.sync(room, c)
    for _ in range(3):
        dnd.refresh(c)
        passives.sync(room, c)
    assert c["ac"] == old_ac
    assert (
        len(
            [
                e
                for e in c["dnd"]["rule_derived"]
                if e["definition_id"] == "feat.defense"
            ]
        )
        == 1
    )
    c["dnd"]["armor"] = "none"
    dnd.refresh(c)
    assert c["ac"] == 10 + dnd.modifier(c["dnd"]["abilities"]["dex"]) + (
        2 if c["dnd"]["shield"] else 0
    )
    c["dnd"]["armor"] = "chain-mail"
    dnd.refresh(c)
    assert c["ac"] == 16 + 1 + (2 if c["dnd"]["shield"] else 0)
    c["dnd"]["rule_selections"] = {}
    passives.sync(room, c)
    dnd.refresh(c)
    assert c["ac"] == 16 + (2 if c["dnd"]["shield"] else 0)


def test_passive_event_is_rejected_for_active_binding(tmp_path):
    root = tmp_path / "copy"
    shutil.copytree(ROOT, root)
    path = root / "rules/fighter/core/second-wind.rule.json"
    doc = json.loads(path.read_text())
    doc["definition"]["triggers"][0]["event"] = "passive_sync"
    path.write_text(json.dumps(doc))
    assert not Library(root).status["feature.second_wind"]["execution_ready"]
