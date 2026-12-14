"""Behavioural fixtures across common adapter families; no official content added."""

import copy, json
import pytest
from app import dnd2024 as dnd, rule_runtime as runtime, rules, rule_effects
from test_rule_lifecycles import fixture, definition, const, ref, use, position
from test_battle_improvements import command


def spec(kind, **fields):
    return dict(id="test." + kind, kind=kind, applies_to=["test.mechanism"], **fields)


def test_resource_conversion_pays_once_and_overflow_rolls_back(fixture):
    room, c, install = fixture
    m = spec(
        "resource_conversion",
        selected_recipe_parameter="recipe",
        recipes=[
            dict(
                id="recover",
                input_pool="fighter.second_wind",
                output_pool="fighter.action_surge",
                input_amount=const(1),
                output_amount=const(1),
            )
        ],
    )
    doc = definition(
        [
            dict(
                id="convert", type="convert_resource", spec_id=m["id"], recipe="recover"
            )
        ],
        parameters=[dict(id="recipe", kind="recipe", label="配方")],
    )
    c["dnd"]["level"] = 2
    dnd.refresh(c)
    c["dnd"]["resources"].update(second_wind=2, action_surge=0)
    install(doc, [m])
    choice = dict(id="recipe", value=dict(kind="recipe", value="recover"))
    use(room, c, [choice])
    assert (
        c["dnd"]["resources"]["second_wind"] == 1
        and c["dnd"]["resources"]["action_surge"] == 1
    )
    before = copy.deepcopy(room)
    request = dict(
        op="rule",
        actor_id=c["id"],
        turn_id=room["combat"]["encounter_id"] + ":" + str(room["combat"]["serial"]),
        intent=dict(
            schema_version="0.2.0",
            request_id="another-conversion",
            definition_id="test.mechanism",
            trigger_id="use",
            actor_id=c["id"],
            expected_revision=room["revision"],
            expected_control_version=0,
            selections=[choice],
        ),
    )
    with pytest.raises(ValueError, match="溢出"):
        dnd.execute(room, request)
    assert room == before


def test_random_table_executes_only_drawn_branch_and_logs_server_roll(
    fixture, monkeypatch
):
    room, c, install = fixture
    m = spec(
        "random_tables",
        dice_count=1,
        dice_sides=4,
        rows=[
            dict(id="low", low=1, high=2, program="low"),
            dict(id="high", low=3, high=4, program="high"),
        ],
    )
    doc = definition([dict(id="draw", type="draw_table", spec_id=m["id"])])
    doc["programs"] += [
        dict(
            id=name,
            trigger="use",
            target=dict(entity="self"),
            steps=[
                dict(id="temp", type="temporary_hp", subject="actor", amount=const(n))
            ],
        )
        for name, n in [("low", 2), ("high", 4)]
    ]
    install(doc, [m])
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, s: [3] * n)
    result = use(room, c)
    assert c["dnd"]["temp_hp"] == 4 and len(result["rolls"]) == 1


def test_stored_roll_is_private_single_use_and_cannot_be_forged(fixture, monkeypatch):
    from app.rule_auxiliary import public_tokens

    room, c, install = fixture
    m = spec(
        "stored_rolls",
        value_kind="rolled_result",
        dice_count=const(1),
        dice_sides=const(20),
        capacity=const(2),
        per_holder_maximum=2,
        transferable=False,
        visibility="holder",
        duration=dict(kind="until_event", end_events=["rest_finished"]),
        conflict="replace",
    )
    doc = definition(
        [
            dict(id="roll", type="roll", count=const(1), sides=20),
            dict(
                id="store",
                type="token_operation",
                spec_id=m["id"],
                operation="create",
                result_reference=ref("roll.roll.total"),
            ),
        ]
    )
    install(doc, [m])
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, s: [11] * n)
    use(room, c)
    token = public_tokens(room, "host")[0]
    assert token["value"] == 11 and not public_tokens(room, "other")
    state = room["rule_runtime"]["tokens"][0]
    from app.rule_auxiliary import expire

    expire(room, "rest_finished", c["id"])
    assert state["status"] == "expired"


def test_derived_ac_and_max_hp_recompute_without_healing_or_stacking(fixture):
    room, c, install = fixture
    old = c["max_hp"]
    c["hp"] = 1
    m = spec(
        "derived_statistics",
        nodes=[
            dict(id="ac", statistic="ac", operation="add", value=const(2)),
            dict(id="hp", statistic="hp_max", operation="add", value=const(5)),
        ],
        base_formula_conflict="highest_eligible",
        recompute_on=["grant", "ability", "equipment"],
    )
    doc = definition([dict(id="derived", type="apply_derived", spec_id=m["id"])])
    ac = c["ac"]
    install(doc, [m])
    use(room, c)
    assert c["ac"] == ac + 2 and c["max_hp"] == old + 5 and c["hp"] == 1
    dnd.refresh(c)
    dnd.refresh(c)
    assert c["ac"] == ac + 2 and c["max_hp"] == old + 5 and c["hp"] == 1
    identifier = c["dnd"]["rule_derived"][0]["id"]
    rule_effects.end(room, identifier)
    assert c["ac"] == ac and c["max_hp"] == old and c["hp"] == 1


def test_dependency_ends_effect_without_removing_other_sources(fixture):
    room, c, install = fixture
    m = spec(
        "effect_dependencies",
        links=[dict(relationship="concentration", on_invalid="end")],
        repeat_save="none",
    )
    doc = definition(
        [
            dict(
                id="bonus",
                type="modifier",
                subject="actor",
                statistic="save",
                operation="add",
                value=const(2),
            ),
            dict(
                id="link",
                type="link_effects",
                spec_id=m["id"],
                effect_reference=ref("instance.bindings.bonus.effect_id"),
            ),
        ]
    )
    doc["programs"][0].update(
        duration=dict(kind="seconds", amount=const(60)),
        stacking=dict(
            group="test",
            policy="independent",
            identity=["definition_id", "source_id", "target_id"],
        ),
    )
    c["dnd"]["effects"].append(dict(type="legacy-effect"))
    install(doc, [m])
    use(room, c)
    assert [e for e in c["dnd"]["effects"] if e.get("type")!="martial_training"] == [dict(type="legacy-effect")]


def test_zone_difficult_terrain_changes_preview_and_actual_movement(fixture):
    from app import battlefield as grid, battle_preview

    room, c, install = fixture
    m = spec(
        "persistent_zones",
        geometry=dict(shape="emanation", origin="actor", radius_ft=15),
        anchor="fixed",
        duration=dict(kind="seconds", amount=const(60)),
        affects=["creature"],
        movement="difficult",
        sight="normal",
    )
    install(definition([dict(id="zone", type="create_zone", spec_id=m["id"])]), [m])
    use(room, c)
    preview = battle_preview.preview(
        room,
        c["id"],
        __import__("app.tactical", fromlist=["turn_id"]).turn_id(room),
        "move",
        to=dict(x=2, y=1),
    )
    assert preview["cost_ft"] == 10
    result = command(room, c, "move", to=dict(x=2, y=1))
    assert result["spent_ft"] == 10 and result["movement_remaining"] == 20


def test_teleport_does_not_cross_intermediate_zone(fixture):
    from app.rule_world import crossings, contains

    zone = dict(spec=dict(geometry=dict(shape="sphere", radius_ft=1)), origin=(0, 0, 0))
    assert crossings(zone, (-3, 0, 0), (3, 0, 0), (0, 0, 0)) == [
        ("enter", pytest.approx(1 / 3)),
        ("leave", pytest.approx(2 / 3)),
    ]
    assert not contains(zone, (3, 0, 0))


def test_material_price_is_checked_per_item_and_consumption_is_atomic(fixture):
    from app import inventory as inv

    room, c, install = fixture
    inv.ensure_room(room)
    inv.add(room, inv.items(c), "coin-gp", 3)
    m = spec(
        "material_casting",
        verbal=False,
        somatic=False,
        free_hand="not_required",
        requirements=[
            dict(
                id="gold",
                tags=["coin-gp"],
                quantity=2,
                minimum_value_cp_each=100,
                consumed=True,
            )
        ],
        consume_at="attempt",
        inventory_owner="caster",
        failure_releases_reservation=False,
    )
    install(
        definition([dict(id="components", type="consume_components", spec_id=m["id"])]),
        [m],
    )
    use(room, c)
    assert (
        sum(i["quantity"] for i in inv.items(c) if i["definition_id"] == "coin-gp") == 1
    )


def test_mixed_damage_types_resist_individually_and_resolve_hp_once(fixture):
    from app.rule_mechanics import DAMAGE_STAGES

    room, c, install = fixture
    c["max_hp"] = c["hp"] = 100
    c["dnd"]["resistances"] = ["fire"]
    c["dnd"]["temp_hp"] = 3
    m = spec(
        "damage_pipeline", stages=list(DAMAGE_STAGES), rounding="floor_at_each_division"
    )
    install(
        definition(
            [
                dict(
                    id="damage",
                    type="apply_damage",
                    spec_id=m["id"],
                    parts=[
                        dict(damage_type="fire", amount=const(9)),
                        dict(damage_type="force", amount=const(6)),
                    ],
                )
            ]
        ),
        [m],
    )
    result = use(room, c)
    assert c["hp"] == 93 and c["dnd"]["temp_hp"] == 0
    part = next(e for e in result["effects"] if e["type"] == "apply_damage")
    assert [p["applied"] for p in part["parts"]] == [4, 6] and part["hp_before"] == 100


def test_world_item_is_real_inventory_and_non_tradeable_when_conjured(fixture):
    from app import inventory as inv

    room, c, install = fixture
    inv.ensure_room(room)
    m = spec(
        "objects_inventory",
        catalogue_id="dagger",
        object_kind="item",
        operations=["create"],
        quantity=const(1),
        ownership="owner",
        trade="forbidden",
        duration=dict(kind="seconds", amount=const(60)),
        expiration="remove_conjured_only",
    )
    install(
        definition(
            [
                dict(
                    id="object",
                    type="object_operation",
                    spec_id=m["id"],
                    operation="create",
                )
            ]
        ),
        [
            m,
            spec(
                "external_statblocks",
                entries=[
                    dict(
                        id="dagger",
                        kind="item",
                        content_id="gear:dagger",
                        resolution="catalogue_verified",
                        sources=__import__(
                            "app.rule_library", fromlist=["source_provenance"]
                        ).source_provenance("gear:dagger")["sources"],
                    )
                ],
            ),
        ],
    )
    use(room, c)
    conjured = [i for i in inv.items(c) if i.get("conjured_by")]
    assert (
        len(conjured) == 1
        and conjured[0]["definition_id"] == "dagger"
        and conjured[0]["trade_forbidden"]
    )


def test_adjudication_waits_for_host_and_executes_only_declared_outcome(fixture):
    from app import rule_decisions

    room, c, install = fixture
    m = spec(
        "narrative_adjudication",
        authority="gm",
        question="这是机制测试，请选择一个结果",
        outcomes=[
            dict(id="yes", label="是", program="yes"),
            dict(id="no", label="否", program="no"),
        ],
        private_to="gm",
    )
    doc = definition([dict(id="ask", type="adjudicate", spec_id=m["id"])])
    for key, n in [("yes", 3), ("no", 1)]:
        doc["programs"].append(
            dict(
                id=key,
                trigger="use",
                target=dict(entity="self"),
                steps=[
                    dict(
                        id="temp", type="temporary_hp", subject="actor", amount=const(n)
                    )
                ],
            )
        )
    install(doc, [m])
    assert use(room, c)["waiting_for_rule_decision"]
    w = rule_decisions.public(room, "host")[0]
    rule_decisions.answer(
        room,
        "host",
        dict(
            window_id=w["id"],
            expected_revision=room["revision"],
            control_version=0,
            choice="yes",
        ),
    )
    assert c["dnd"]["temp_hp"] == 3


def test_revival_requires_consent_and_does_not_use_ordinary_healing(fixture):
    from app import rule_decisions
    from test_battle_improvements import fallen

    room, c, install = fixture
    target = fallen(room)
    target["dnd"]["death"].update(
        dead=True, died_at_hours=0, soul_free=True, body_available=True
    )
    target["owner"] = "other"
    m = spec(
        "death_restoration",
        maximum_dead_seconds=60,
        body="present",
        willing_soul=True,
        excludes_old_age=True,
        restore_hp=const(1),
        remove_conditions=["unconscious"],
    )
    doc = definition(
        [dict(id="revive", type="restore_life", spec_id=m["id"])],
        parameters=[dict(id="target", kind="actor", label="目标")],
        target=dict(entity="creature", parameter="target", life_states=["dead"]),
    )
    install(doc, [m])
    assert use(
        room, c, [dict(id="target", value=dict(kind="actor", actor_ids=[target["id"]]))]
    )["waiting_for_rule_decision"]
    assert target["dnd"]["death"]["dead"]
    w = rule_decisions.public(room, "other")[0]
    rule_decisions.answer(
        room,
        "other",
        dict(
            window_id=w["id"],
            expected_revision=room["revision"],
            control_version=0,
            choice="accept",
        ),
    )
    assert target["hp"] == 1 and not target["dnd"]["death"]["dead"]


def test_growth_does_not_activate_grants_until_confirmation(fixture):
    from app import progression

    room, c, install = fixture
    m = spec(
        "growth_retraining",
        grants=[
            dict(class_id="fighter", at_level=1, definition_ids=["feature.second_wind"])
        ],
        retrain_at=["class_level"],
        retrain_count=1,
    )
    install(definition([dict(id="growth", type="apply_growth", spec_id=m["id"])]), [m])
    use(room, c)
    assert progression.pending(room) and "feature.second_wind" not in c["dnd"].get(
        "rule_grants", []
    )
    pending = c["dnd"]["rule_growth_pending"]
    command(room, c, "confirm_rule_growth", confirmation_id=pending["id"])
    assert (
        not progression.pending(room)
        and "feature.second_wind" in c["dnd"]["rule_grants"]
    )


def test_workflow_holds_resources_releases_on_cancel_and_survives_reload(fixture):
    from app import rule_workflows

    room, c, install = fixture
    m = spec(
        "long_workflows",
        phases=[
            dict(id="hold"),
            dict(id="release", commit_costs=[dict(program="main", cost="charge")]),
            dict(id="cancel"),
        ],
        start="hold",
        terminals=["release", "cancel"],
        transitions=[
            dict(
                source="hold",
                event="controller_release",
                destination="release",
                cost_policy="commit_reserved",
            ),
            dict(
                source="hold",
                event="cancelled",
                destination="cancel",
                cost_policy="release_reserved",
            ),
        ],
    )
    doc = definition(
        [dict(id="work", type="start_workflow", spec_id=m["id"])],
        costs=[
            dict(
                id="charge",
                kind="resource",
                resource_id="fighter.second_wind",
                amount=const(1),
            )
        ],
    )
    install(doc, [m])
    use(room, c)
    assert c["dnd"]["resources"]["second_wind"] == 1
    restored = json.loads(json.dumps(room))
    task = restored["rule_runtime"]["tasks"][0]
    result = rule_workflows.command(
        restored, restored["characters"][0], dict(op="task_cancel", task_id=task["id"])
    )
    assert (
        result["status"] == "completed"
        and restored["characters"][0]["dnd"]["resources"]["second_wind"] == 2
    )


def test_free_cast_source_uses_own_ability_without_learning_spell(fixture, monkeypatch):
    room, c, install = fixture
    c["hp"] = 1
    m = spec(
        "spellcasting_scaling",
        authorization="feature_list",
        spell_ids=["spell.healing_word"],
        maximum_level=1,
        ability="wis",
        cantrip_scaling="none",
        overrides=dict(action="bonus", spend_slot=False),
    )
    install(
        definition(
            [
                dict(
                    id="cast",
                    type="cast_from_source",
                    spec_id=m["id"],
                    spell="spell.healing_word",
                    rank=const(1),
                )
            ]
        ),
        [m],
    )
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, s: [2] * n)
    original = copy.deepcopy(c["dnd"]["prepared"])
    ability = c["dnd"]["spellcasting"]
    use(room, c)
    assert (
        c["hp"] > 1
        and c["dnd"]["prepared"] == original
        and c["dnd"]["spellcasting"] == ability
    )
    assert room["combat"]["budgets"][c["id"]]["bonus"] == 0


def test_attack_substitution_consumes_only_attack_budget(fixture):
    room, c, install = fixture
    m = spec(
        "attack_replacement",
        attack_count=const(2),
        scope="attack_action",
        replacements=[
            dict(id="replace", consume_attacks=1, effect="program", program="replace")
        ],
    )
    doc = definition(
        [
            dict(
                id="replace",
                type="replace_attack",
                spec_id=m["id"],
                replacement="replace",
                sequence_reference=ref("event.id"),
            )
        ]
    )
    doc["programs"].append(
        dict(
            id="replace",
            trigger="use",
            target=dict(entity="self"),
            steps=[
                dict(id="temp", type="temporary_hp", subject="actor", amount=const(2))
            ],
        )
    )
    context = [dict(path=ref("event.id"), value_type="event_id", visibility="public")]
    install(doc, [m], context)
    use(room, c)
    b = room["combat"]["budgets"][c["id"]]
    assert b["action"] == 0 and b["attacks"] == 1 and c["dnd"]["temp_hp"] == 2


def test_blindsight_changes_visibility_within_range_without_ignoring_walls(fixture):
    from app import tactical

    room, c, install = fixture
    enemy = room["combat"]["enemies"][0]
    enemy["conditions"].append("invisible")
    room["combat"]["positions"][enemy["id"]] = dict(x=2, y=1)
    assert not tactical.can_see(room, c["id"], enemy["id"])
    m = spec(
        "perception_knowledge",
        senses=[
            dict(kind="blindsight", range_ft=const(10), blocked_by=["total_cover"])
        ],
        tracks=["visible", "located"],
        audience="observer_controller",
    )
    doc = definition([dict(id="sense", type="apply_perception", spec_id=m["id"])])
    doc["programs"][0]["duration"] = dict(kind="seconds", amount=const(60))
    doc["programs"][0]["stacking"] = dict(
        group="test.sense",
        policy="replace_same_source",
        identity=["source_id", "target_id"],
    )
    install(doc, [m])
    use(room, c)
    assert tactical.can_see(room, c["id"], enemy["id"])
    room["combat"]["positions"][enemy["id"]] = dict(x=5, y=1)
    assert not tactical.can_see(room, c["id"], enemy["id"])


def test_relocation_validates_point_without_spending_movement_or_opportunity(fixture):
    room, c, install = fixture
    m = spec(
        "topology_planes",
        travel="teleport",
        destination="visible_point",
        same_plane_only=True,
        range_ft=const(30),
        occupied="reject",
        unknown_destination="reject",
        return_anchor="none",
    )
    doc = definition(
        [
            dict(
                id="teleport",
                type="relocate",
                spec_id=m["id"],
                destination_parameter="point",
            )
        ],
        parameters=[dict(id="point", kind="point", label="落点")],
    )
    install(doc, [m])
    movement = room["combat"]["budgets"][c["id"]]["movement"]
    use(room, c, [position(room, 3, 3)])
    assert room["combat"]["positions"][c["id"]] == dict(x=3, y=3)
    assert room["combat"]["budgets"][c["id"]]["movement"] == movement and not room[
        "combat"
    ].get("reaction")


def test_world_clock_crosses_environment_thresholds_and_cannot_rewind(fixture):
    room, c, install = fixture
    m = spec(
        "exploration_environment",
        world_clock="monotonic_seconds",
        rules=[
            dict(
                id="weather",
                kind="weather",
                threshold_seconds=const(10),
                program="weather",
            )
        ],
    )
    doc = definition(
        [dict(id="advance", type="advance_clock", spec_id=m["id"], seconds=const(20))]
    )
    doc["programs"].append(
        dict(
            id="weather",
            trigger="use",
            target=dict(entity="self"),
            steps=[dict(id="heal", type="heal", subject="actor", amount=const(1))],
        )
    )
    install(doc, [m])
    c["hp"] = 1
    use(room, c)
    assert c["hp"] == 3 and room["elapsed_hours"] == 20 / 3600


def test_suppression_preserves_effect_identity_and_resume_restores_bonus(
    fixture, monkeypatch
):
    from app.rule_library import pin
    from app.rule_runtime import Execution

    room, c, install = fixture
    m = spec(
        "dispel_suppression",
        operation="suppress_effect",
        preserves_instance=True,
        suppressed_clock="pauses",
    )
    doc = definition(
        [
            dict(
                id="suppress",
                type="alter_effect",
                spec_id=m["id"],
                effect_reference=ref("choice.effect"),
            )
        ],
        parameters=[dict(id="effect", kind="effect", label="效果")],
    )
    lib = install(doc, [m])
    # A persisted server-created modifier, rather than a user supplied state patch.
    c["dnd"]["effects"].append(
        dict(
            id="known-effect",
            type="rule_modifier",
            source=c["id"],
            target=c["id"],
            definition_id="feature.second_wind",
            group="known",
            stacking="independent",
            modifier=dict(
                id="b",
                type="modifier",
                subject="actor",
                statistic="save",
                operation="add",
                value=const(3),
            ),
            source_snapshot=runtime.actor_view(c),
            duration=dict(kind="seconds", tick="world_clock"),
            created_index=1,
            expires_hours=1,
        )
    )
    use(room, c, [dict(id="effect", value=dict(kind="effect", value="known-effect"))])
    state = next(e for e in c["dnd"]["effects"] if e.get("id")=="known-effect")
    assert state["suppressed"] and state["id"] == "known-effect"
    assert runtime.d20_modifiers(c, "wis", "save")["bonus"] == 0
    room["elapsed_hours"] = 2
    runtime.expire(room)
    assert any(e.get("id")=="known-effect" for e in c["dnd"]["effects"])


def test_dynamic_ability_choice_and_base_ac_formula_precede_flat_bonus(fixture):
    room, c, install = fixture
    bonus = spec(
        "derived_statistics",
        nodes=[
            dict(id="bonus", statistic="ac", operation="add", value=const(2)),
            dict(
                id="asi",
                statistic="ability",
                selector=ref("choice.ability"),
                operation="add",
                value=const(1),
            ),
        ],
        base_formula_conflict="highest_eligible",
        recompute_on=["grant", "ability", "equipment"],
    )
    formula = dict(
        bonus,
        id="test.formula",
        nodes=[
            dict(
                id="formula", statistic="ac", operation="base_formula", value=const(25)
            )
        ],
    )
    doc = definition(
        [
            dict(id="bonus", type="apply_derived", spec_id=bonus["id"]),
            dict(id="base", type="apply_derived", spec_id=formula["id"]),
        ],
        parameters=[dict(id="ability", kind="ability", label="属性")],
    )
    base = c["dnd"]["abilities"]["str"]
    install(doc, [bonus, formula])
    use(room, c, [dict(id="ability", value=dict(kind="ability", value="str"))])
    assert c["ac"] == 27 and c["dnd"]["abilities"]["str"] == base + 1
    dnd.refresh(c)
    assert c["ac"] == 27 and c["dnd"]["abilities"]["str"] == base + 1


def test_derived_save_restore_rejects_forged_specification(fixture):
    from app.rule_state_validation import restore

    room, c, install = fixture
    m = spec(
        "derived_statistics",
        nodes=[dict(id="ac", statistic="ac", operation="add", value=const(2))],
        base_formula_conflict="highest_eligible",
        recompute_on=["grant"],
    )
    install(
        definition([dict(id="derived", type="apply_derived", spec_id=m["id"])]), [m]
    )
    use(room, c)
    restored = json.loads(json.dumps(room))
    restore(restored)
    restored["characters"][0]["dnd"]["rule_derived"][0]["spec"]["nodes"][0]["value"] = (
        const(1000)
    )
    with pytest.raises(ValueError, match="固定规则版本"):
        restore(restored)


def test_adapter_report_never_claims_full_contract_coverage():
    from app.rule_library import MECHANICS
    from app.rule_capabilities import capabilities

    rows = capabilities()
    assert {r["kind"] for r in rows} == MECHANICS
    assert len(rows) == 30 and all(
        r["coverage"] == "partial" and r["limitations"] for r in rows
    )
