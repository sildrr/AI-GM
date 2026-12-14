"""Authoring safety and semantic consistency, not a claim of runtime coverage."""

import copy
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app import rules_content
from app.rule_contract import RulePack, inspect_pack, read_pack
from scripts.build_rule_contract import build, examples, c, r
from scripts.audit_rule_contract import scan, source_records, signature, common_records

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def feature():
    return copy.deepcopy(examples()["feature"])


def test_all_five_authoring_templates_validate_and_remain_unconnected():
    packs = examples()
    assert {d["kind"] for p in packs.values() for d in p["definitions"]} == {
        "action",
        "subclass",
        "feat",
        "feature",
        "spell",
    }
    for raw in packs.values():
        report = inspect_pack(raw)
        assert report["schema_valid"] and report["semantic_validation"]
        assert (
            report["runtime_binding"] == "not_connected"
            and not report["execution_ready"]
        )
        for d in raw["definitions"]:
            for key in d["provenance"]["content_ids"]:
                if not key.startswith("action:"):
                    assert rules_content.get(key)
    assert build(check=True) == 7


def test_fireball_shared_damage_is_bound_before_per_target_save_branch():
    pack = RulePack.model_validate(examples()["spell"])
    program = pack.definitions[0].programs[0]
    assert program.steps[0].type == "roll" and program.steps[0].sharing == "per_cast"
    assert program.steps[1].type == "for_each_target"
    # Taking a per-target save outside the loop must not make its result reusable.
    bad = examples()["spell"]
    bad["definitions"][0]["programs"][0]["steps"].append(
        dict(id="bad", type="heal", subject="actor", amount=r("roll.save.total"))
    )
    with pytest.raises(ValidationError, match="out-of-scope"):
        RulePack.model_validate(bad)


@pytest.mark.parametrize(
    "mutation",
    [
        lambda p: p.update(schema_version="2014"),
        lambda p: p.update(execute_python="print(1)"),
        lambda p: p["definitions"][0]["programs"][0]["steps"][0].update(
            type="arbitrary_code"
        ),
        lambda p: p["definitions"][0]["programs"][0]["steps"][1].update(
            amount='__import__("os").system("echo bad")'
        ),
        lambda p: p["definitions"][0]["conditions"][0]["args"][0].update(
            path="actor.__class__"
        ),
        lambda p: p["definitions"][0]["programs"][0]["costs"][0].update(amount=c(-1)),
        lambda p: p["definitions"][0]["programs"][0]["costs"][0].update(amount=c(True)),
        lambda p: p["definitions"][0]["conditions"][0]["args"][1].update(
            value=float("nan")
        ),
        lambda p: p["definitions"][0]["provenance"]["sources"][0].update(
            sha256="not-a-hash"
        ),
    ],
)
def test_rejects_unsafe_unknown_and_invalid_data(feature, mutation):
    mutation(feature)
    with pytest.raises(ValidationError):
        RulePack.model_validate(feature)


def test_duplicate_ids_unresolved_resources_and_forward_rolls_are_rejected(feature):
    duplicate = copy.deepcopy(feature)
    duplicate["definitions"].append(copy.deepcopy(duplicate["definitions"][0]))
    with pytest.raises(ValidationError, match="Duplicate"):
        RulePack.model_validate(duplicate)
    missing = copy.deepcopy(feature)
    missing["resources"] = []
    with pytest.raises(ValidationError, match="resource"):
        RulePack.model_validate(missing)
    feature["definitions"][0]["programs"][0]["steps"].reverse()
    with pytest.raises(ValidationError, match="forward"):
        RulePack.model_validate(feature)


def test_branch_local_rolls_cannot_leak(feature):
    p = feature["definitions"][0]["programs"][0]
    p["steps"] = [
        dict(
            id="branch",
            type="branch",
            condition=c(True),
            then=[dict(id="inside", type="roll", count=c(1), sides=10)],
        ),
        dict(id="outside", type="heal", subject="actor", amount=r("roll.inside.total")),
    ]
    with pytest.raises(ValidationError, match="out-of-scope"):
        RulePack.model_validate(feature)


def test_choices_are_declared_and_dependency_cycles_rejected(feature):
    d = feature["definitions"][0]
    d["programs"][0]["target"] = dict(entity="creature", parameter="undeclared")
    with pytest.raises(ValidationError, match="parameter"):
        RulePack.model_validate(feature)
    d["parameters"] = [
        dict(id="a", kind="integer", label="A", depends_on=["b"]),
        dict(id="b", kind="integer", label="B", depends_on=["a"]),
    ]
    with pytest.raises(ValidationError, match="Cyclic choice"):
        RulePack.model_validate(feature)


def test_grants_resolve_and_cannot_cycle():
    raw = examples()["subclass"]
    d = raw["definitions"][0]
    d["grants"][0]["definition_id"] = "missing.definition"
    with pytest.raises(ValidationError, match="Unresolved"):
        RulePack.model_validate(raw)
    d["grants"][0]["definition_id"] = d["id"]
    with pytest.raises(ValidationError, match="Cyclic definition"):
        RulePack.model_validate(raw)


def test_costs_and_conditions_cannot_read_future_rolls(feature):
    feature["definitions"][0]["programs"][0]["costs"][0]["amount"] = r(
        "roll.healing.total"
    )
    with pytest.raises(ValidationError, match="future"):
        RulePack.model_validate(feature)


def test_persistent_effects_require_stack_policy_and_tick_basis():
    raw = examples()["advanced"]
    program = raw["definitions"][0]["programs"][0]
    assert program["duration"]["tick"] == "owner_turn_end"
    assert program["stacking"]["on_conflict"] == "suppress"
    assert all(
        s["dice"]["roll_when"] == "each_qualifying_event"
        for s in program["steps"][0]["steps"]
    )
    program.pop("stacking")
    with pytest.raises(ValidationError, match="stacking"):
        RulePack.model_validate(raw)


def test_slot_table_is_not_a_scalar_resource_and_focus_cannot_replace_paid_material():
    raw = examples()["spell"]
    raw["resources"][0]["maximum"] = c(9)
    with pytest.raises(ValidationError, match="rank-indexed"):
        RulePack.model_validate(raw)
    raw = examples()["spell"]
    raw["definitions"][0]["components"]["material_cost_cp"] = 100
    with pytest.raises(ValidationError, match="focus"):
        RulePack.model_validate(raw)


def test_geometry_requires_dimensions_and_declared_direction():
    raw = examples()["spell"]
    area = raw["definitions"][0]["programs"][0]["target"]["area"]
    area.pop("radius_ft")
    with pytest.raises(ValidationError, match="dimensions"):
        RulePack.model_validate(raw)
    area.update(shape="cone", length_ft=15)
    with pytest.raises(ValidationError, match="direction"):
        RulePack.model_validate(raw)


def test_source_review_is_not_execution_permission():
    raw = examples()["advanced"]
    for d in raw["definitions"]:
        d["provenance"]["review"] = "verified"
    result = inspect_pack(raw)
    assert (
        not result["execution_ready"]
        and result["definitions"][1]["adjudication_required"]
    )
    assert "stored_rolls" in result["definitions"][1]["external_mechanisms"]


def test_read_pack_rejects_duplicate_fields_and_nonfinite_json(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text('{"schema_version":"0.1.0","schema_version":"future"}')
    with pytest.raises(ValueError, match="Duplicate JSON"):
        read_pack(path)
    path.write_text('{"value":NaN}')
    with pytest.raises(ValueError, match="Non-finite"):
        read_pack(path)


def test_general_actions_and_weapon_masteries_are_all_enumerated():
    rows = common_records()
    assert {e["id"] for e in rows if e["kind"] == "action"} == {
        "action:" + k
        for k in [
            "attack",
            "dash",
            "disengage",
            "dodge",
            "help",
            "hide",
            "influence",
            "magic",
            "ready",
            "search",
            "study",
            "utilize",
        ]
    }
    assert len([e for e in rows if e["kind"] == "weapon_mastery"]) == 8
    assert len([e for e in rows if e["kind"] == "activity"]) == 17


def test_scan_is_exhaustive_without_claiming_no_hit_is_coverage(tmp_path):
    result = scan(tmp_path / "missing-cache")
    catalogue = {
        e["id"]
        for e in rules_content.entries().values()
        if e["kind"] in {"feature", "feat", "subclass", "spell"}
    }
    assert {e["id"] for e in result["entries"] if e.get("catalogued")} == catalogue
    assert len(catalogue) == 1110 and result["inputs"]["missing_cache_files"]
    assert all(
        e["semantic_review"] == "required"
        and e["template_conversion"] == "not_converted"
        for e in result["entries"]
    )
    no_hit = [e for e in result["entries"] if not e["candidate_mechanisms"]]
    assert no_hit and all(
        e["contract_assessment"] == "core_candidate_needs_review" for e in no_hit
    )
    assert (
        result["summary"]["converted_definitions"] == 0
        and result["summary"]["interpreter_executable"] == 0
    )
    assert len(result["summary"]["mechanisms"]) == 24
    assert all("body" not in e and "text" not in e for e in result["entries"])


def test_optional_features_link_without_fabricated_level(tmp_path):
    sample = dict(
        optionalfeature=[
            dict(
                source="XPHB",
                name="苦痛魔爆",
                ENG_name="Agonizing Blast",
                entries=["测试来源"],
            )
        ]
    )
    (tmp_path / "kiwee-data-optionalfeatures.json").write_text(json.dumps(sample))
    rows, _, _ = source_records(tmp_path)
    canonical = rules_content.get("feature:wiki-option-agonizing-blast")
    assert signature(rows[0]) == signature(canonical)


def test_spell_audit_excludes_known_cross_entry_pdf_text(tmp_path):
    import hashlib
    from app import dnd_catalog

    report = scan(tmp_path / "empty-cache")
    fireball = next(e for e in report["entries"] if e["id"] == "spell:fireball")
    assert (
        fireball["analysis_text_sha256"]
        == hashlib.sha256(
            rules_content.get("spell:fireball")["text"].encode()
        ).hexdigest()
    )
    assert not fireball["srd_text_used_for_analysis"]
    assert "summoned_entities" not in fireball["candidate_mechanisms"]
    raw = next(e for e in dnd_catalog.spells() if e["id"] == "fireball")["text"]
    assert bool(fireball["source_quality_issues"]) == ("Otherworldly Steed" in raw)


@pytest.mark.parametrize(
    "field,value", [("dice_count", 0), ("healing", "many"), ("condition", 1)]
)
def test_statically_wrong_value_types_do_not_pass_as_generic_expressions(
    feature, field, value
):
    d = feature["definitions"][0]
    if field == "dice_count":
        d["programs"][0]["steps"][0]["count"] = c(value)
    elif field == "healing":
        d["programs"][0]["steps"][1]["amount"] = c(value)
    else:
        d["conditions"] = [c(value)]
    with pytest.raises(ValidationError):
        RulePack.model_validate(feature)
