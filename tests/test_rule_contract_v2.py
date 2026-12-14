"""Structural and protocol contracts; no assertion of live interpreter execution."""

import copy
import json
from pathlib import Path

import pytest
from pydantic import ValidationError
from app import rule_contract_v2 as v2, rule_mechanics as m
from app.rule_protocol import SuspendedIntent, validate_resume
from scripts.build_rule_contract_v2 import (
    probes,
    composites,
    basic_templates,
    build,
    c,
    r,
)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def probe_data():
    return probes()


@pytest.mark.parametrize("kind", list(m.MECHANISM_MODELS))
def test_each_mechanism_has_real_typed_structure_and_valid_operation(probe_data, kind):
    raw = probe_data[kind]
    pack = v2.RulePack.model_validate(raw)
    spec = next(s for s in pack.mechanics if s.kind == kind)
    assert len(type(spec).model_fields) > 3
    steps = [s for p in pack.definitions[0].programs for s in v2.v1.walk_steps(p.steps)]
    assert any(
        isinstance(s, v2.STEP_MODELS[kind]) and s.spec_id == spec.id for s in steps
    )
    report = v2.inspect_pack(raw)
    assert (
        report["context_types_validated"]
        and not report["context_runtime_bindings_verified"]
    )
    assert (
        not report["execution_ready"]
        and report["definitions"][0]["whole_rule_verified"] is False
    )


def test_five_base_templates_and_six_source_composites_validate():
    assert set(basic_templates()) == {"action", "feature", "feat", "subclass", "spell"}
    assert set(composites()) == {
        "portent",
        "wild_shape",
        "familiar",
        "ready_spell",
        "counterspell",
        "revivify",
    }
    for raw in list(basic_templates().values()) + list(composites().values()):
        assert v2.inspect_pack(raw)["schema_valid"]
    assert build(check=True) == 45


def test_schema_contains_structures_for_all_24_mechanisms():
    schema = v2.RulePack.model_json_schema()
    assert set(m.MECHANISM_MODELS) == set(probes())
    assert all(cls.__name__ in schema["$defs"] for cls in m.MECHANISM_MODELS.values())


def test_v1_schema_and_examples_remain_unchanged():
    from scripts.build_rule_contract import build as build_v1

    assert build_v1(check=True) == 7


def spec(raw, kind):
    return next(s for s in raw["mechanics"] if s["kind"] == kind)


INVALIDS = [
    (
        "derived_statistics",
        lambda s: s["nodes"][0].update(depends_on=["unarmored_ac"]),
        "Cyclic",
    ),
    ("decision_windows", lambda s: s.update(decline="not_offered"), "decline"),
    ("damage_pipeline", lambda s: s["stages"].reverse(), "ordering"),
    (
        "attack_replacement",
        lambda s: s["replacements"][0].update(program="missing"),
        "callback",
    ),
    ("action_restrictions", lambda s: s.update(amount=c("one")), "numeric"),
    (
        "spellcasting_scaling",
        lambda s: s.update(maximum_level=0, minimum_level=1),
        "bounds",
    ),
    (
        "material_casting",
        lambda s: s["requirements"][0].update(allow_focus=True),
        "Focus",
    ),
    (
        "long_workflows",
        lambda s: s["transitions"][0].update(destination="missing"),
        "transition",
    ),
    (
        "persistent_zones",
        lambda s: s["callbacks"][0].update(program="missing"),
        "callback",
    ),
    ("summoned_entities", lambda s: s.update(catalogue_ids=["unknown"]), "template"),
    ("transformation", lambda s: s.update(end_on_buffer_depleted=True), "buffer"),
    (
        "perception_knowledge",
        lambda s: s.update(illusion_check_program="missing"),
        "callback",
    ),
    ("objects_inventory", lambda s: s.update(operations=["unlock"]), "operation"),
    ("topology_planes", lambda s: s.update(return_on=["effect_end"]), "anchor"),
    ("effect_dependencies", lambda s: s.pop("save_dc"), "Repeated"),
    ("dispel_suppression", lambda s: s.update(preserves_instance=False), "preserve"),
    ("stored_rolls", lambda s: s.pop("dice_sides"), "parameters"),
    ("random_tables", lambda s: s["rows"][1].update(low=2), "overlap"),
    ("death_restoration", lambda s: s.update(ordinary_healing_revives=True), "literal"),
    (
        "resource_conversion",
        lambda s: s["recipes"][0].update(input_pool="unknown"),
        "pool",
    ),
    (
        "growth_retraining",
        lambda s: s["grants"][0].update(definition_ids=["missing"]),
        "grant",
    ),
    (
        "narrative_adjudication",
        lambda s: s["outcomes"][0].update(program="missing"),
        "callback",
    ),
    (
        "exploration_environment",
        lambda s: s["rules"][0].update(program="missing"),
        "callback",
    ),
    (
        "external_statblocks",
        lambda s: s["entries"][0].update(id="different"),
        "undeclared",
    ),
]


@pytest.mark.parametrize("kind,mutate,reason", INVALIDS)
def test_every_mechanism_rejects_an_inconsistent_contract(
    probe_data, kind, mutate, reason
):
    raw = copy.deepcopy(probe_data[kind])
    mutate(spec(raw, kind))
    with pytest.raises(ValidationError):
        v2.RulePack.model_validate(raw)


def test_context_registry_rejects_unknown_paths_and_wrong_types(probe_data):
    raw = copy.deepcopy(probe_data["exploration_environment"])
    raw["definitions"][0]["programs"][0]["steps"][0]["seconds"] = r(
        "actor.unregistered"
    )
    with pytest.raises(ValidationError, match="Undeclared context"):
        v2.RulePack.model_validate(raw)
    raw["definitions"][0]["programs"][0]["steps"][0]["seconds"] = r("actor.id")
    with pytest.raises(ValidationError, match="Wrong expression type"):
        v2.RulePack.model_validate(raw)


def test_result_scope_and_property_types_are_checked(probe_data):
    raw = copy.deepcopy(probe_data["stored_rolls"])
    raw["definitions"][0]["programs"][0]["steps"].reverse()
    with pytest.raises(ValidationError):
        v2.RulePack.model_validate(raw)
    raw = copy.deepcopy(probe_data["stored_rolls"])
    raw["definitions"][0]["programs"][0]["steps"][1]["result_reference"] = r(
        "roll.foretelling.unknown"
    )
    with pytest.raises(ValidationError, match="property"):
        v2.RulePack.model_validate(raw)


def test_portent_records_server_rolls_and_consumes_one_before_replacement():
    raw = composites()["portent"]
    pack = v2.RulePack.model_validate(raw)
    prepare = next(p for p in pack.definitions[0].programs if p.id == "prepare")
    assert (
        sum(
            isinstance(s, v2.TokenOperation) and s.operation == "create"
            for s in prepare.steps
        )
        == 2
    )
    replace = next(p for p in pack.definitions[0].programs if p.id == "replace")
    assert replace.steps[0].then[0].operation == "consume"
    assert (
        replace.steps[0].then[1].replacement.path == "instance.bindings.consume.value"
    )
    assert spec(raw, "stored_rolls")["quota"]["scope"] == "turn"
    raw["definitions"][0]["programs"][0]["steps"][1]["result_reference"] = r(
        "actor.level"
    )
    with pytest.raises(ValidationError, match="server roll"):
        v2.RulePack.model_validate(raw)


def test_2024_wild_shape_hp_and_counterspell_semantics_are_explicit():
    shape = spec(composites()["wild_shape"], "transformation")
    assert (
        shape["hp_model"] == "temporary_buffer"
        and "hp" in shape["retain"]
        and not shape["end_on_buffer_depleted"]
    )
    counter = m.Dispel.model_validate(
        spec(composites()["counterspell"], "dispel_suppression")
    )
    assert (
        counter.slot_on_interrupt == "refund_to_caster"
        and counter.action_on_interrupt == "keep_spent"
    )
    program = composites()["counterspell"]["definitions"][0]["programs"][0]
    assert (
        program["steps"][0]["ability"] == "con"
        and program["steps"][0]["kind"] == "save"
    )
    assert spec(composites()["familiar"], "summoned_entities")["control"][
        "forbidden_action_tags"
    ] == ["attack"]


def test_dead_targets_and_costly_materials_are_explicit(probe_data):
    raw = composites()["revivify"]
    assert spec(raw, "death_restoration")["maximum_dead_seconds"] == 60
    requirement = spec(raw, "material_casting")["requirements"][0]
    assert (
        requirement["minimum_value_cp_each"] == 30000
        and requirement["consumed"]
        and not requirement["allow_focus"]
    )
    raw["definitions"][0]["programs"][0]["target"]["life_states"] = ["alive"]
    with pytest.raises(ValidationError, match="dead targets"):
        v2.RulePack.model_validate(raw)


def test_random_table_must_cover_domain_and_leave_some_result_eligible(probe_data):
    raw = copy.deepcopy(probe_data["random_tables"])
    spec(raw, "random_tables")["rows"][-1]["high"] = 5
    with pytest.raises(ValidationError, match="cover"):
        v2.RulePack.model_validate(raw)
    raw = copy.deepcopy(probe_data["random_tables"])
    for row in spec(raw, "random_tables")["rows"]:
        row["exclude_on_reroll"] = True
    with pytest.raises(ValidationError, match="exclude"):
        v2.RulePack.model_validate(raw)


def test_callback_references_and_mechanic_ownership_are_not_free_text(probe_data):
    raw = copy.deepcopy(probe_data["decision_windows"])
    raw["definitions"][0]["mechanic_ids"] = []
    with pytest.raises(ValidationError):
        v2.RulePack.model_validate(raw)
    raw = copy.deepcopy(probe_data["decision_windows"])
    raw["definitions"][0]["programs"][0]["steps"][0]["type"] = "apply_perception"
    raw["definitions"][0]["programs"][0]["steps"][0].pop("event_reference")
    with pytest.raises(ValidationError, match="disagree"):
        v2.RulePack.model_validate(raw)


def snapshot():
    return dict(
        protocol_version="0.2.0",
        request_id="request",
        room_id="room",
        root_event_id="event",
        frames=[
            dict(
                id="event",
                event="check_declared",
                stage="before",
                status="waiting",
                source_actor_id="actor",
                definition_id="feature.portent",
                definition_revision=1,
            )
        ],
        reservations=[
            dict(
                id="reservation",
                actor_id="actor",
                pool_id="portent.tokens",
                amount=1,
                state="reserved",
                commit_at="resolution",
            )
        ],
        rolls=[
            dict(
                id="prediction",
                origin_event_id="prior_rest",
                sides=20,
                faces=[17],
                total=17,
                visibility="owner",
                visible_to_controller_ids=["controller"],
            )
        ],
        windows=[
            dict(
                id="window",
                spec_id="portent.window",
                event_id="event",
                actor_id="actor",
                eligible_controller_ids=["controller"],
                offered_choices=["use", "decline"],
                decline_choice="decline",
                information="before_roll",
                visible_roll_ids=["prediction"],
                expected_revision=7,
                expected_control_version=3,
                status="pending",
                resume_program="replace",
            )
        ],
        state="waiting",
    )


def accept(raw):
    new = copy.deepcopy(raw)
    new["windows"][0].update(
        status="answered",
        answer=dict(
            controller_id="controller", choice="use", at_revision=7, control_version=3
        ),
    )
    new["state"] = "resolving"
    return new


def test_resume_preserves_dice_costs_identity_and_checks_live_versions():
    before = SuspendedIntent.model_validate(snapshot())
    after = SuspendedIntent.model_validate(accept(snapshot()))
    assert validate_resume(before, after, live_revision=7, live_control_version=3)
    with pytest.raises(ValueError, match="Live state"):
        validate_resume(before, after, live_revision=8, live_control_version=3)
    with pytest.raises(ValueError, match="Live state"):
        validate_resume(before, after, live_revision=7, live_control_version=4)
    changed = accept(snapshot())
    changed["rolls"][0].update(faces=[20], total=20)
    with pytest.raises(ValueError, match="dice"):
        validate_resume(
            before,
            SuspendedIntent.model_validate(changed),
            live_revision=7,
            live_control_version=3,
        )


def test_before_roll_can_show_private_stored_prediction_but_not_current_roll():
    assert SuspendedIntent.model_validate(snapshot())
    raw = snapshot()
    raw["rolls"][0]["origin_event_id"] = "event"
    with pytest.raises(ValidationError, match="current test"):
        SuspendedIntent.model_validate(raw)
    raw = snapshot()
    raw["rolls"][0]["visible_to_controller_ids"] = ["other"]
    with pytest.raises(ValidationError, match="private roll"):
        SuspendedIntent.model_validate(raw)


def test_unoffered_and_unauthorized_answers_cannot_resume():
    raw = accept(snapshot())
    raw["windows"][0]["answer"]["choice"] = "invented"
    with pytest.raises(ValidationError):
        SuspendedIntent.model_validate(raw)
    raw = accept(snapshot())
    raw["windows"][0]["answer"]["controller_id"] = "other"
    with pytest.raises(ValidationError, match="Controller"):
        SuspendedIntent.model_validate(raw)


def test_committed_or_released_resources_cannot_become_reserved_again():
    old = snapshot()
    old["reservations"][0]["state"] = "committed"
    after = accept(old)
    after["reservations"][0]["state"] = "reserved"
    with pytest.raises(ValueError, match="reservation"):
        validate_resume(
            SuspendedIntent.model_validate(old),
            SuspendedIntent.model_validate(after),
            live_revision=7,
            live_control_version=3,
        )


def test_event_cycles_and_terminal_unresolved_costs_are_rejected():
    raw = snapshot()
    raw["frames"][0]["parent_id"] = "event"
    with pytest.raises(ValidationError, match="Cyclic"):
        SuspendedIntent.model_validate(raw)
    raw = accept(snapshot())
    raw["state"] = "committed"
    with pytest.raises(ValidationError, match="Terminal"):
        SuspendedIntent.model_validate(raw)


def test_damage_dice_trade_has_explicit_payment_and_callback(probe_data):
    raw = copy.deepcopy(probe_data["attack_replacement"])
    s = spec(raw, "attack_replacement")
    s["replacements"] = []
    s["damage_dice_payment"] = True
    s["dice_trades"] = [
        dict(
            id="poison",
            pool_reference=r("actor.available_sneak_dice"),
            amount=c(1),
            sides=6,
            program="done",
        )
    ]
    raw["context"].append(
        dict(
            path=r("actor.available_sneak_dice"),
            value_type="integer",
            visibility="owner",
        )
    )
    raw["definitions"][0]["programs"][0]["steps"][0] = dict(
        id="trade",
        type="trade_damage_dice",
        spec_id=s["id"],
        trade_id="poison",
        sequence_reference=r("event.sequence.id"),
    )
    assert v2.inspect_pack(raw)["schema_valid"]
    s["dice_trades"][0]["amount"] = c(0)
    with pytest.raises(ValidationError):
        v2.RulePack.model_validate(raw)


def test_context_cannot_spoof_step_results(probe_data):
    raw = copy.deepcopy(probe_data["stored_rolls"])
    raw["context"].append(
        dict(
            path=r("instance.bindings.fake.value"),
            value_type="integer",
            visibility="owner",
        )
    )
    with pytest.raises(ValidationError, match="shadow"):
        v2.RulePack.model_validate(raw)


def test_information_after_roll_cannot_be_read_by_pre_roll_program():
    raw = composites()["portent"]
    raw["context"].append(
        dict(
            path=r("event.current_total"),
            value_type="integer",
            visibility="public",
            available_at="after_roll",
        )
    )
    p = next(p for p in raw["definitions"][0]["programs"] if p["id"] == "offer")
    p["steps"].append(
        dict(id="leak", type="heal", subject="actor", amount=r("event.current_total"))
    )
    with pytest.raises(ValidationError, match="unavailable"):
        v2.RulePack.model_validate(raw)


def test_task_phase_transition_and_token_ownership_are_bound_to_specs():
    from app.rule_protocol import TokenState

    raw = probes()["long_workflows"]
    pack = v2.RulePack.model_validate(raw)
    before = snapshot()
    before["frames"][0]["definition_id"] = pack.definitions[0].id
    before["frames"][0]["trigger_id"] = pack.definitions[0].triggers[0].id
    before["windows"] = []
    before["tasks"] = [
        dict(
            id="task",
            spec_id="mechanic.long_workflows",
            phase="hold",
            status="waiting",
            started_at_seconds=0,
            progress_seconds=0,
        )
    ]
    after = copy.deepcopy(before)
    after["state"] = "resolving"
    after["tasks"][0].update(
        phase="released", status="completed", last_transition="controller_release"
    )
    assert v2.validate_bound_resume(
        pack,
        SuspendedIntent.model_validate(before),
        SuspendedIntent.model_validate(after),
        live_revision=7,
        live_control_version=3,
    )
    after["tasks"][0]["last_transition"] = "duration_elapsed"
    with pytest.raises(ValueError, match="phase transition"):
        v2.validate_bound_resume(
            pack,
            SuspendedIntent.model_validate(before),
            SuspendedIntent.model_validate(after),
            live_revision=7,
            live_control_version=3,
        )
    token = dict(
        id="token",
        spec_id="mechanic.stored_rolls",
        kind="rolled_result",
        grantor_actor_id="actor",
        holder_actor_id="actor",
        source_event_id="prior_rest",
        state="available",
        created_at_seconds=0,
        source_roll_id="prediction",
    )
    pack = v2.RulePack.model_validate(probes()["stored_rolls"])
    before = snapshot()
    before["frames"][0]["definition_id"] = pack.definitions[0].id
    before["frames"][0]["trigger_id"] = pack.definitions[0].triggers[0].id
    before["windows"] = []
    before["state"] = "resolving"
    before["tokens"] = [token]
    after = copy.deepcopy(before)
    after["tokens"][0]["holder_actor_id"] = "other"
    with pytest.raises(ValueError, match="transfer"):
        v2.validate_bound_resume(
            pack,
            SuspendedIntent.model_validate(before),
            SuspendedIntent.model_validate(after),
            live_revision=7,
            live_control_version=3,
        )


def test_consumed_token_cannot_return_to_available():
    from app.rule_protocol import TokenState

    before = snapshot()
    before["tokens"] = [
        dict(
            id="token",
            spec_id="mechanic.stored_rolls",
            kind="rolled_result",
            grantor_actor_id="actor",
            holder_actor_id="actor",
            source_event_id="prior_rest",
            state="consumed",
            created_at_seconds=0,
            source_roll_id="prediction",
            consumed_by_event_id="older_test",
        )
    ]
    after = accept(before)
    after["tokens"][0].update(state="available", consumed_by_event_id=None)
    with pytest.raises(ValueError, match="reused"):
        validate_resume(
            SuspendedIntent.model_validate(before),
            SuspendedIntent.model_validate(after),
            live_revision=7,
            live_control_version=3,
        )


def test_workflow_can_wait_without_a_fictitious_player_prompt():
    raw = snapshot()
    raw["windows"] = []
    raw["tasks"] = [
        dict(
            id="task",
            spec_id="mechanic.long_workflows",
            phase="hold",
            status="waiting",
            started_at_seconds=0,
            progress_seconds=0,
        )
    ]
    assert SuspendedIntent.model_validate(raw)


def test_nullable_value_cannot_be_used_as_an_unconditional_number(probe_data):
    raw = copy.deepcopy(probe_data["exploration_environment"])
    raw["context"].append(
        dict(
            path=r("world.optional_seconds"),
            value_type="integer",
            visibility="public",
            nullable=True,
        )
    )
    raw["definitions"][0]["programs"][0]["steps"][0]["seconds"] = r(
        "world.optional_seconds"
    )
    with pytest.raises(ValidationError):
        v2.RulePack.model_validate(raw)


def test_bound_windows_cannot_invent_their_specification_or_pinned_version():
    pack = v2.RulePack.model_validate(composites()["portent"])
    before = snapshot()
    before["frames"][0]["definition_id"] = pack.definitions[0].id
    before["windows"][0]["spec_id"] = "mechanic.decision_windows"
    before["tokens"] = [
        dict(
            id="chosen",
            spec_id="mechanic.stored_rolls",
            kind="rolled_result",
            grantor_actor_id="actor",
            holder_actor_id="actor",
            source_event_id="prior_rest",
            state="available",
            created_at_seconds=0,
            source_roll_id="prediction",
        )
    ]
    after = accept(before)
    after["windows"][0]["answer"]["selections"] = [
        dict(id="token", value=dict(kind="token", value="chosen"))
    ]
    assert v2.validate_bound_resume(
        pack,
        SuspendedIntent.model_validate(before),
        SuspendedIntent.model_validate(after),
        live_revision=7,
        live_control_version=3,
    )
    bad = copy.deepcopy(after)
    bad["windows"][0]["spec_id"] = "invented"
    with pytest.raises(ValueError):
        v2.validate_bound_resume(
            pack,
            SuspendedIntent.model_validate(before),
            SuspendedIntent.model_validate(bad),
            live_revision=7,
            live_control_version=3,
        )
    before["frames"][0]["definition_revision"] = 2
    after = accept(before)
    with pytest.raises(ValueError, match="Pinned"):
        v2.validate_bound_resume(
            pack,
            SuspendedIntent.model_validate(before),
            SuspendedIntent.model_validate(after),
            live_revision=7,
            live_control_version=3,
        )


def test_held_spell_cost_references_are_real_and_attempt_costs_are_retained():
    raw = composites()["ready_spell"]
    pack = v2.RulePack.model_validate(raw)
    workflow = next(s for s in pack.mechanics if isinstance(s, m.Workflow))
    costs = {c.id: c for c in pack.definitions[0].programs[0].costs}
    assert costs["held_slot"].commit_at == "attempt"
    assert {ref.cost for ref in workflow.phases[0].commit_costs} == {
        "prepare_action",
        "held_slot",
    }
    raw["mechanics"][0]["phases"][0]["commit_costs"][0]["cost"] = "nonexistent"
    with pytest.raises(ValidationError, match="undeclared cost"):
        v2.RulePack.model_validate(raw)


def test_typed_intent_uses_declared_parameters_without_accepting_effect_results():
    from app.rule_protocol import RuleIntent

    pack = v2.RulePack.model_validate(basic_templates()["spell"])
    d = pack.definitions[0]
    raw = dict(
        schema_version="0.2.0",
        request_id="req",
        definition_id=d.id,
        trigger_id="use",
        actor_id="actor",
        expected_revision=1,
        expected_control_version=1,
        selections=[
            dict(
                id="center",
                value=dict(
                    kind="point",
                    position=dict(
                        plane_id="material",
                        map_id="map",
                        x_ft=10.0,
                        y_ft=10.0,
                        z_ft=0.0,
                    ),
                ),
            ),
            dict(id="slot", value=dict(kind="integer", value=3)),
        ],
    )
    assert v2.validate_intent(pack, RuleIntent.model_validate(raw))
    raw["selections"][1]["value"]["value"] = 2
    with pytest.raises(ValueError, match="bounds"):
        v2.validate_intent(pack, RuleIntent.model_validate(raw))
    raw["damage"] = 100
    with pytest.raises(ValidationError):
        RuleIntent.model_validate(raw)


def test_portent_acceptance_requires_a_real_token_selection():
    pack = v2.RulePack.model_validate(composites()["portent"])
    before = snapshot()
    before["frames"][0]["definition_id"] = pack.definitions[0].id
    before["windows"][0]["spec_id"] = "mechanic.decision_windows"
    after = accept(before)
    with pytest.raises(ValueError, match="Required parameters"):
        v2.validate_bound_resume(
            pack,
            SuspendedIntent.model_validate(before),
            SuspendedIntent.model_validate(after),
            live_revision=7,
            live_control_version=3,
        )
    after["windows"][0]["answer"]["selections"] = [
        dict(id="token", value=dict(kind="token", value="fake"))
    ]
    with pytest.raises(ValueError, match="not held"):
        v2.validate_bound_resume(
            pack,
            SuspendedIntent.model_validate(before),
            SuspendedIntent.model_validate(after),
            live_revision=7,
            live_control_version=3,
        )


@pytest.mark.parametrize("version", ["0.1.0", "0.2.0"])
def test_validator_cli_dispatches_both_contract_versions(
    tmp_path, monkeypatch, capsys, version
):
    import sys
    from scripts.validate_rule_pack import main
    from scripts.build_rule_contract import examples as old

    raw = old()["feature"] if version == "0.1.0" else composites()["portent"]
    path = tmp_path / "pack.json"
    path.write_text(json.dumps(raw))
    monkeypatch.setattr(sys, "argv", ["validate_rule_pack.py", str(path)])
    assert main() == 0
    result = json.loads(capsys.readouterr().out)
    assert result["schema_version"] == version and not result["execution_ready"]
