"""Generate 0.2 schemas, typed mechanism probes and source-linked composite examples."""

import argparse
import copy
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import rule_contract_v2 as v2, rule_mechanics as m
from app.rule_protocol import SuspendedIntent, RuleIntent
from scripts.build_rule_contract import c, r, op, provenance, examples as old_examples
from app import rule_contract as v1

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "rules/dnd2024/executor/v0.2"


def context():
    values = {
        "actor.id": "actor_id",
        "target.id": "actor_id",
        "actor.level": "integer",
        "actor.int_mod": "integer",
        "actor.dex_mod": "integer",
        "actor.con_mod": "integer",
        "actor.spell_dc": "integer",
        "actor.speed.current": "integer",
        "actor.speed.maximum": "integer",
        "target.speed.current": "integer",
        "actor.save_proficiencies": "string_list",
        "actor.spellcasting.slot_table": "slot_table",
        "actor.arcane_recovery_window": "boolean",
        "event.ability_scores_before_grant": "map_number",
        "event.id": "event_id",
        "event.actor_id": "actor_id",
        "event.sequence.id": "event_id",
        "event.roll.handle": "event_id",
        "event.window.accepted": "boolean",
        "event.rest_kind": "string",
        "instance.active_effect_id": "effect_id",
        "target.dead_seconds": "integer",
        "target.is_flammable": "boolean",
        "target.is_worn_or_carried": "boolean",
        "event.trigger_observed": "boolean",
        "world.clock.seconds": "integer",
    }
    for cls in (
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
    ):
        values["actor.class_levels." + cls] = "integer"
    return [
        dict(path=r(path), value_type=kind, visibility="public", available_at="always")
        for path, kind in values.items()
    ]


def design_provenance(code):
    return dict(
        edition="2024",
        srd_version="5.2.1",
        content_ids=["design:" + code],
        sources=[
            dict(
                document="scripts/build_rule_contract_v2.py",
                locator="probe:" + code,
                sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            )
        ],
        review="draft",
        revision=1,
    )


def definition(code, steps=None, source=None):
    return dict(
        id="probe." + code,
        kind="feature",
        name=code + "：结构验证探针",
        authoring_scope="mechanism_probe",
        provenance=provenance(source) if source else design_provenance(code),
        parameters=[],
        triggers=[dict(id="use", event="activate")],
        mechanic_ids=[],
        programs=[
            dict(
                id="main",
                trigger="use",
                target=dict(entity="self", relation="self"),
                steps=steps or [dict(id="end", type="complete", outcome="completed")],
            )
        ],
    )


def pool(identifier):
    return dict(
        id=identifier, name=identifier, kind="counter", maximum=c(20), recoveries=[]
    )


def cost_ids(raw):
    for d in raw["definitions"]:
        for program in d.get("programs", []):
            for index, cost in enumerate(program.get("costs", [])):
                cost.setdefault("id", "cost_" + str(index))
    return raw


def pack(name, definitions, mechanics=None, resources=None, imports=None):
    return dict(
        schema_version="0.2.0",
        id=name,
        execution=v1.ExecutionPolicy().model_dump(),
        context=context(),
        resources=resources or [],
        imports=imports or [],
        mechanics=mechanics or [],
        definitions=definitions,
    )


def done(d):
    d["programs"].append(
        dict(
            id="done",
            trigger="use",
            target=dict(entity="self", relation="self"),
            steps=[dict(id="done_step", type="complete", outcome="completed")],
        )
    )


def param(d, key, kind="point", **kw):
    d["parameters"].append(dict(id=key, kind=kind, label=key, **kw))


def spec(d, code, **kw):
    x = dict(id="mechanic." + code, kind=code, applies_to=[d["id"]], **kw)
    d["mechanic_ids"].append(x["id"])
    return x


def step(d, code, **kw):
    d["programs"][0]["steps"] = [
        dict(
            id="effect",
            type=v2.STEP_MODELS[code].model_fields["type"].annotation.__args__[0],
            spec_id="mechanic." + code,
            **kw
        )
    ]


def external(d, identifier="catalogue.wolf", kind="statblock"):
    return spec(
        d,
        "external_statblocks",
        entries=[
            dict(
                id=identifier,
                kind=kind,
                content_id="srd:" + identifier.split(".")[-1],
                sources=d["provenance"]["sources"],
                resolution="unresolved",
            )
        ],
    )


def probes():
    result = {}

    def save(code, d, mechanics, resources=None, imports=None):
        result[code] = pack("probe_pack." + code, [d], mechanics, resources, imports)

    code = "derived_statistics"
    d = definition(code)
    s = spec(
        d,
        code,
        nodes=[
            dict(
                id="unarmored_ac",
                statistic="ac",
                operation="base_formula",
                value=op("add", c(10), r("actor.dex_mod"), r("actor.con_mod")),
            )
        ],
        base_formula_conflict="controller_choice",
        recompute_on=["ability", "equipment", "grant"],
    )
    step(d, code)
    save(code, d, [s])
    code = "decision_windows"
    d = definition(code)
    done(d)
    s = spec(
        d,
        code,
        authority="owner",
        information="before_roll",
        ordering="priority_then_active_controller",
        resolution="last_in_first_out",
        choices=["use", "decline"],
        decline="decline",
        resume_program="done",
    )
    step(d, code, event_reference=r("event.id"))
    save(code, d, [s])
    code = "damage_pipeline"
    d = definition(code)
    s = spec(d, code, stages=list(m.DAMAGE_STAGES), rounding="floor_at_each_division")
    step(d, code, parts=[dict(damage_type="fire", amount=c(8), tags=["spell"])])
    save(code, d, [s])
    code = "attack_replacement"
    d = definition(code)
    done(d)
    s = spec(
        d,
        code,
        attack_count=c(2),
        scope="attack_action",
        replacements=[
            dict(
                id="cantrip",
                consume_attacks=1,
                effect="cast_cantrip",
                spell_max_level=0,
                program="done",
            )
        ],
    )
    step(d, code, replacement="cantrip", sequence_reference=r("event.sequence.id"))
    save(code, d, [s])
    code = "action_restrictions"
    d = definition(code)
    s = spec(
        d,
        code,
        budget="action",
        amount=c(1),
        allowed_tags=["attack", "utilize", "movement"],
        forbidden_tags=["magic"],
        expires="owner_turn_end",
        limit=dict(count=1, scope="owner_turn"),
    )
    step(d, code)
    save(code, d, [s])
    code = "spellcasting_scaling"
    d = definition(code)
    s = spec(
        d,
        code,
        authorization="feature_list",
        spell_ids=["spell.fire_bolt"],
        maximum_level=0,
        ability="int",
        cantrip_scaling="character_level",
        overrides=dict(action="as_part_of_parent", spend_slot=False),
    )
    step(d, code, spell="spell.fire_bolt", rank=c(0))
    save(
        code,
        d,
        [s],
        imports=[
            dict(id="spell.fire_bolt", kind="spell", content_id="spell:fire-bolt")
        ],
    )
    code = "material_casting"
    d = definition(code)
    s = spec(
        d,
        code,
        verbal=True,
        somatic=True,
        free_hand="required",
        requirements=[
            dict(
                id="diamond",
                tags=["diamond"],
                quantity=1,
                minimum_value_cp_each=30000,
                consumed=True,
                allow_focus=False,
            )
        ],
        consume_at="attempt",
        inventory_owner="caster",
        failure_releases_reservation=False,
    )
    step(d, code)
    save(code, d, [s])
    code = "long_workflows"
    d = definition(code)
    s = spec(
        d,
        code,
        phases=[
            dict(id="hold", concentration=True),
            dict(id="released"),
            dict(id="lost"),
        ],
        start="hold",
        terminals=["released", "lost"],
        held_spell=True,
        release_cost="reaction",
        deadline="owner_next_turn_start",
        transitions=[
            dict(
                source="hold",
                event="controller_release",
                destination="released",
                cost_policy="commit_reserved",
            ),
            dict(
                source="hold",
                event="turn_deadline",
                destination="lost",
                cost_policy="keep_committed_release_reserved",
            ),
            dict(
                source="hold",
                event="concentration_lost",
                destination="lost",
                cost_policy="keep_committed_release_reserved",
            ),
        ],
    )
    step(d, code)
    save(code, d, [s])
    code = "ongoing_effects"
    d = definition(code)
    done(d)
    s = spec(d, code, source_definition_id=d["id"],
             duration=dict(kind="rounds", amount=c(1), tick="target_turn_end"),
             callbacks=[dict(event="turn_end", program="done")])
    step(d, code, operation="install", subject="actor")
    save(code, d, [s])
    code = "persistent_zones"
    d = definition(code)
    done(d)
    s = spec(
        d,
        code,
        geometry=dict(shape="emanation", origin="actor", radius_ft=15),
        anchor="owner",
        duration=dict(kind="seconds", amount=c(600), concentration=True),
        affects=["creature"],
        movement="difficult",
        sight="normal",
        callbacks=[
            dict(
                event="enter",
                program="done",
                limit=dict(count=1, scope="turn", key_by=[r("target.id")]),
            )
        ],
    )
    step(d, code)
    save(code, d, [s])
    code = "summoned_entities"
    d = definition(code)
    param(d, "position")
    e = external(d)
    s = spec(
        d,
        code,
        catalogue_ids=["catalogue.wolf"],
        maximum_count=c(1),
        control=dict(
            controller="owner",
            initiative="independent",
            command_cost="none",
            uncommanded="defend_self",
        ),
        duration=dict(kind="until_dispelled"),
        on_replaced="dismiss_previous",
        on_owner_incapacitated="remain",
    )
    step(d, code, template_id="catalogue.wolf", point_parameter="position")
    save(code, d, [s, e])
    code = "transformation"
    d = definition(code)
    e = external(d)
    s = spec(
        d,
        code,
        catalogue_ids=["catalogue.wolf"],
        retain=[
            "identity",
            "hp",
            "mental_abilities",
            "features",
            "saves",
            "skills",
            "concentration",
            "creature_type",
            "hit_dice",
            "languages",
            "feats",
            "proficiency",
        ],
        replace=["size", "physical_abilities", "movement", "ac", "senses", "attacks"],
        hp_model="temporary_buffer",
        temporary_hp=r("actor.class_levels.druid"),
        overflow="not_applicable",
        end_on_buffer_depleted=False,
        equipment="merge_drop_or_wear_choice",
        proficiency_merge="higher_own_or_form",
        speech="retain",
        casting="prohibited",
        end_when=["duration", "incapacitated", "dead", "dismissed"],
        duration=dict(
            kind="seconds",
            amount=op("multiply", r("actor.class_levels.druid"), c(1800)),
        ),
    )
    step(d, code, template_id="catalogue.wolf")
    save(code, d, [s, e])
    code = "perception_knowledge"
    d = definition(code)
    s = spec(
        d,
        code,
        senses=[dict(kind="blindsight", range_ft=c(10), blocked_by=["total_cover"])],
        tracks=["visible", "located"],
        audience="observer_controller",
    )
    step(d, code)
    save(code, d, [s])
    code = "objects_inventory"
    d = definition(code)
    s = spec(
        d,
        code,
        object_kind="flammable",
        operations=["ignite"],
        quantity=c(1),
        ownership="preserve",
        trade="gm_review",
        duration=dict(kind="instant"),
        expiration="remain",
    )
    step(d, code, operation="ignite")
    save(code, d, [s])
    code = "topology_planes"
    d = definition(code)
    param(d, "destination")
    s = spec(
        d,
        code,
        travel="teleport",
        destination="visible_point",
        same_plane_only=True,
        range_ft=c(30),
        occupied="reject",
        unknown_destination="reject",
        return_anchor="none",
    )
    step(d, code, destination_parameter="destination")
    save(code, d, [s])
    code = "effect_dependencies"
    d = definition(code)
    s = spec(
        d,
        code,
        links=[
            dict(relationship="source_actor", on_invalid="end"),
            dict(relationship="concentration", on_invalid="end"),
        ],
        repeat_save="target_turn_end",
        save_ability="wis",
        save_dc=r("actor.spell_dc"),
    )
    step(d, code, effect_reference=r("instance.active_effect_id"))
    save(code, d, [s])
    code = "dispel_suppression"
    d = definition(code)
    s = spec(
        d,
        code,
        operation="suppress_effect",
        suppressed_clock="continues",
        preserves_instance=True,
    )
    step(d, code, effect_reference=r("instance.active_effect_id"))
    save(code, d, [s])
    code = "stored_rolls"
    d = definition(code)
    s = spec(
        d,
        code,
        value_kind="rolled_result",
        dice_count=c(1),
        dice_sides=c(20),
        capacity=c(2),
        per_holder_maximum=2,
        transferable=False,
        visibility="holder",
        duration=dict(kind="until_event", end_events=["rest_finished"]),
        conflict="replace",
        quota=dict(count=1, scope="turn"),
    )
    d["programs"][0]["steps"] = [
        dict(id="foretelling", type="roll", count=c(1), sides=20),
        dict(
            id="store",
            type="token_operation",
            spec_id=s["id"],
            operation="create",
            result_reference=r("roll.foretelling.total"),
        ),
    ]
    save(code, d, [s])
    code = "random_tables"
    d = definition(code)
    done(d)
    s = spec(
        d,
        code,
        dice_count=1,
        dice_sides=6,
        rows=[
            dict(id="low", low=1, high=2, program="done"),
            dict(id="middle", low=3, high=4, program="done"),
            dict(id="high", low=5, high=6, program="done"),
        ],
    )
    step(d, code)
    save(code, d, [s])
    code = "death_restoration"
    d = definition(code)
    s = spec(
        d,
        code,
        maximum_dead_seconds=60,
        body="present",
        willing_soul=True,
        excludes_old_age=True,
        restore_hp=c(1),
    )
    param(d, "recipient", "actor")
    d["programs"][0]["target"] = dict(
        entity="creature", parameter="recipient", range_ft=c(5), life_states=["dead"]
    )
    step(d, code)
    save(code, d, [s])
    code = "resource_conversion"
    d = definition(code)
    param(d, "recipe", "option", options=["slot_to_points"])
    s = spec(
        d,
        code,
        selected_recipe_parameter="recipe",
        recipes=[
            dict(
                id="slot_to_points",
                input_pool="caster.slots",
                output_pool="sorcerer.points",
                input_amount=c(1),
                input_rank=c(2),
                output_amount=c(2),
            )
        ],
    )
    step(d, code, recipe="slot_to_points")
    save(
        code,
        d,
        [s],
        [
            dict(
                id="caster.slots",
                name="法术位",
                kind="spell_slots",
                slot_table=r("actor.spellcasting.slot_table"),
                recoveries=[],
            ),
            pool("sorcerer.points"),
        ],
    )
    code = "growth_retraining"
    d = definition(code)
    s = spec(
        d,
        code,
        grants=[
            dict(
                class_id="fighter",
                at_level=3,
                definition_ids=["feature.champion.critical"],
            )
        ],
        retrain_at=["class_level"],
        retrain_count=1,
    )
    step(d, code)
    save(
        code,
        d,
        [s],
        imports=[
            dict(
                id="feature.champion.critical",
                kind="feature",
                content_id="feature:champion-3-improved-critical",
            )
        ],
    )
    code = "narrative_adjudication"
    d = definition(code)
    done(d)
    s = spec(
        d,
        code,
        authority="gm",
        question="目标是否能理解所描述的建议？",
        inputs=[r("target.id")],
        outcomes=[
            dict(id="yes", label="能够理解", program="done"),
            dict(id="no", label="无法理解", program="done"),
        ],
        private_to="gm",
    )
    step(d, code)
    save(code, d, [s])
    code = "exploration_environment"
    d = definition(code)
    done(d)
    s = spec(
        d,
        code,
        world_clock="monotonic_seconds",
        rules=[
            dict(
                id="travel_interval",
                kind="travel",
                threshold_seconds=c(3600),
                program="done",
            )
        ],
    )
    step(d, code, seconds=c(3600))
    save(code, d, [s])
    code = "external_statblocks"
    d = definition(code)
    s = external(d)
    step(d, code, catalogue_id="catalogue.wolf")
    save(code, d, [s])
    code = "combat_style"
    d = definition(code)
    s = spec(d, code, selector=dict(category="ranged_weapon"), attack_bonus=c(2))
    step(d, code)
    save(code, d, [s])
    code = "martial_training"
    d = definition(code)
    s = spec(d, code, attack_count=c(2), mastery_limit=c(3))
    step(d, code)
    save(code, d, [s])
    for code, values in [
        ("psionic_power", dict(operation="training", dice_sides=c(6))),
        ("battle_maneuver", dict(operation="training", dice_sides=c(8))),
        ("eldritch_knight", dict(operation="training")),
    ]:
        d = definition(code)
        s = spec(d, code, **values)
        step(d, code)
        save(code, d, [s])
    return {key: cost_ids(value) for key, value in result.items()}


def basic_templates():
    result = {}
    for name, raw in old_examples().items():
        if name == "advanced":
            continue
        p = copy.deepcopy(raw)
        p["schema_version"] = "0.2.0"
        p["id"] = "v2." + p["id"]
        p["context"] = context()
        p["mechanics"] = []
        for d in p["definitions"]:
            d["mechanic_ids"] = []
            for index, program in enumerate(d.get("programs", [])):
                program["id"] = "program_" + str(index)
            if name == "spell":
                d["external_mechanisms"] = []
                s = spec(
                    d,
                    "objects_inventory",
                    object_kind="flammable",
                    operations=["ignite"],
                    quantity=c(1),
                    ownership="preserve",
                    trade="gm_review",
                    duration=dict(kind="instant"),
                    expiration="remain",
                )
                p["mechanics"].append(s)
                target = copy.deepcopy(d["programs"][0]["target"])
                target["affected_entities"] = ["object"]
                target["predicates"] = [
                    r("target.is_flammable"),
                    op("not", r("target.is_worn_or_carried")),
                ]
                d["programs"].append(
                    dict(
                        id="ignite",
                        trigger="use",
                        target=target,
                        steps=[
                            dict(
                                id="ignite_objects",
                                type="object_operation",
                                spec_id=s["id"],
                                operation="ignite",
                            )
                        ],
                    )
                )
        result[name] = p
    return {key: cost_ids(value) for key, value in result.items()}


def composites():
    p = probes()
    out = {}
    # Portent: private results, explicit pre-roll choice, exactly one consumption.
    d = definition("portent", source="feature:diviner-3-portent")
    d["name"] = "预兆：跨事件组合探针"
    d["parameters"] = [
        dict(
            id="token",
            kind="token",
            label="选择预存骰",
            for_triggers=["test"],
            supply_at="window",
        )
    ]
    d["triggers"] = [
        dict(
            id="rest",
            event="rest_finished",
            conditions=[op("eq", r("event.rest_kind"), c("long"))],
        ),
        dict(
            id="test",
            event="check_declared",
            phase="before",
            optional=True,
            information="before_roll",
            window="interrupt",
        ),
    ]
    s = copy.deepcopy(p["stored_rolls"]["mechanics"][0])
    w = copy.deepcopy(p["decision_windows"]["mechanics"][0])
    for spec_data in (s, w):
        spec_data["applies_to"] = [d["id"]]
    d["mechanic_ids"] = [s["id"], w["id"]]
    w["resume_program"] = "replace"
    d["programs"] = [
        dict(
            id="prepare",
            trigger="rest",
            target=dict(entity="self"),
            steps=[
                dict(id="first", type="roll", count=c(1), sides=20),
                dict(
                    id="first_token",
                    type="token_operation",
                    spec_id=s["id"],
                    operation="create",
                    result_reference=r("roll.first.total"),
                ),
                dict(id="second", type="roll", count=c(1), sides=20),
                dict(
                    id="second_token",
                    type="token_operation",
                    spec_id=s["id"],
                    operation="create",
                    result_reference=r("roll.second.total"),
                ),
            ],
        ),
        dict(
            id="offer",
            trigger="test",
            target=dict(entity="self"),
            steps=[
                dict(
                    id="offer",
                    type="open_window",
                    spec_id=w["id"],
                    event_reference=r("event.id"),
                )
            ],
        ),
        dict(
            id="replace",
            trigger="test",
            target=dict(entity="self"),
            steps=[
                dict(
                    id="accepted",
                    type="branch",
                    condition=r("event.window.accepted"),
                    then=[
                        dict(
                            id="consume",
                            type="token_operation",
                            spec_id=s["id"],
                            operation="consume",
                            token_reference=r("choice.token"),
                        ),
                        dict(
                            id="replace_roll",
                            type="replace_roll",
                            roll_reference=r("event.roll.handle"),
                            replacement=r("instance.bindings.consume.value"),
                            use="new",
                        ),
                    ],
                    otherwise=[dict(id="decline", type="complete", outcome="declined")],
                )
            ],
        ),
    ]
    out["portent"] = pack("example.portent", [d], [s, w])
    # Wild Shape uses 2024 temporary HP; depletion alone does not end the form.
    x = copy.deepcopy(p["transformation"])
    x["id"] = "example.wild_shape"
    d = x["definitions"][0]
    d["name"] = "荒野形态：形态覆盖组合探针"
    d["provenance"] = provenance("feature:druid-2-wild-shape")
    x["resources"] = [
        dict(
            id="druid.wild_shape",
            name="荒野形态",
            kind="counter",
            maximum=c(2),
            recoveries=[
                dict(event="short_rest", mode="add", amount=c(1)),
                dict(event="long_rest", mode="fill"),
            ],
        )
    ]
    d["programs"][0]["costs"] = [
        dict(kind="bonus", amount=c(1)),
        dict(kind="resource", resource_id="druid.wild_shape", amount=c(1)),
    ]
    out["wild_shape"] = x
    # Familiar: spawning is one part of the source spell, not a claim of full conversion.
    x = copy.deepcopy(p["summoned_entities"])
    x["id"] = "example.familiar"
    d = x["definitions"][0]
    d["name"] = "寻获魔宠：控制权与实体组合探针"
    d["provenance"] = provenance("spell:find-familiar")
    entity = next(s for s in x["mechanics"] if s["kind"] == "summoned_entities")
    entity["catalogue_ids"] = ["catalogue.owl"]
    entity["control"]["forbidden_action_tags"] = ["attack"]
    entity["at_zero_hp"] = "disappear"
    entity["duration"] = dict(kind="until_dispelled")
    d["programs"][0]["steps"][0]["template_id"] = "catalogue.owl"
    catalogue = next(s for s in x["mechanics"] if s["kind"] == "external_statblocks")
    catalogue["entries"][0].update(id="catalogue.owl", content_id="srd:owl")
    out["familiar"] = x
    x = copy.deepcopy(p["long_workflows"])
    x["id"] = "example.ready_spell"
    x["definitions"][0]["name"] = "准备法术：保持、释放与失效组合探针"
    x["definitions"][0]["programs"][0]["costs"] = [
        dict(id="prepare_action", kind="action", amount=c(1)),
        dict(
            id="held_slot",
            kind="spell_slot",
            resource_id="caster.held_slots",
            rank=c(1),
            amount=c(1),
            commit_at="attempt",
        ),
    ]
    x["resources"] = [
        dict(
            id="caster.held_slots",
            name="法术位",
            kind="spell_slots",
            slot_table=r("actor.spellcasting.slot_table"),
            recoveries=[],
        )
    ]
    x["mechanics"][0]["phases"][0]["commit_costs"] = [
        dict(program="main", cost="prepare_action"),
        dict(program="main", cost="held_slot"),
    ]
    out["ready_spell"] = x
    # Constitution save, no 2014 spell-level ability check; caster slot is refunded.
    d = definition("counterspell", source="spell:counterspell")
    d["name"] = "法术反制：2024豁免与中断组合探针"
    d["triggers"] = [
        dict(id="use", event="spell_declared", phase="before", window="reaction")
    ]
    param(d, "caster", "actor")
    d["programs"][0]["target"] = dict(
        entity="creature", parameter="caster", range_ft=c(60), requires_sight=True
    )
    s = copy.deepcopy(p["dispel_suppression"]["mechanics"][0])
    s.update(
        applies_to=[d["id"]],
        operation="interrupt_cast",
        preserves_instance=False,
        slot_on_interrupt="refund_to_caster",
    )
    d["mechanic_ids"] = [s["id"]]
    d["programs"][0]["steps"] = [
        dict(
            id="save",
            type="test",
            kind="save",
            subject="target",
            subject_reference=r("event.actor_id"),
            ability="con",
            dc=r("actor.spell_dc"),
            tags=["spell"],
        ),
        dict(
            id="failed",
            type="branch",
            condition=op("not", r("roll.save.success")),
            then=[
                dict(
                    id="interrupt",
                    type="alter_effect",
                    spec_id=s["id"],
                    effect_reference=r("event.id"),
                )
            ],
            otherwise=[dict(id="no_effect", type="complete", outcome="no_effect")],
        ),
    ]
    out["counterspell"] = pack("example.counterspell", [d], [s])
    # Revivify joins material consumption, body/death age and explicit dead targets.
    x = copy.deepcopy(p["death_restoration"])
    x["id"] = "example.revivify"
    d = x["definitions"][0]
    d["name"] = "回生术：死亡状态与材料组合探针"
    d["provenance"] = provenance("spell:revivify")
    material = copy.deepcopy(p["material_casting"]["mechanics"][0])
    material["applies_to"] = [d["id"]]
    d["mechanic_ids"].append(material["id"])
    x["mechanics"].append(material)
    d["programs"][0]["steps"].insert(
        0, dict(id="diamond", type="consume_components", spec_id=material["id"])
    )
    out["revivify"] = x
    return {key: cost_ids(value) for key, value in out.items()}


def build(check=False):
    paths = {
        DEST
        / "rule-pack.schema.json": dict(
            v2.RulePack.model_json_schema(),
            **{
                "$schema": "https://json-schema.org/draft/2020-12/schema",
                "$id": "urn:ai-gm:rule-pack:0.2.0",
            }
        ),
        DEST
        / "suspended-intent.schema.json": dict(
            SuspendedIntent.model_json_schema(),
            **{"$schema": "https://json-schema.org/draft/2020-12/schema"}
        ),
    }
    paths[DEST / "rule-intent.schema.json"] = dict(
        RuleIntent.model_json_schema(),
        **{"$schema": "https://json-schema.org/draft/2020-12/schema"}
    )
    probes_data = probes()
    for group, values in [
        ("templates", basic_templates()),
        ("probes", probes_data),
        ("examples", composites()),
    ]:
        for name, raw in values.items():
            v2.inspect_pack(raw)
            paths[DEST / group / (name + ".json")] = raw
    taxonomy = json.loads(
        (ROOT / "rules/dnd2024/executor/mechanisms.json").read_text()
    )["mechanisms"]
    matrix = []
    for row in taxonomy:
        probe = probes_data[row["id"]]
        model = m.MECHANISM_MODELS[row["id"]]
        matrix.append(
            dict(
                id=row["id"],
                name=row["name"],
                previous_state=row["contract_support"],
                structural_change=(
                    "refined" if row["contract_support"] == "partial" else "new"
                ),
                model=model.__name__,
                operation=v2.STEP_MODELS[row["id"]]
                .model_fields["type"]
                .annotation.__args__[0],
                structure_status="defined",
                probe="probes/" + row["id"] + ".json",
                probe_validated=True,
                whole_rule_verified=False,
                runtime_binding="not_connected",
            )
        )
    paths[DEST / "mechanism-matrix.json"] = dict(
        schema_version="0.2.0", mechanisms=matrix
    )
    for path, raw in paths.items():
        text = json.dumps(raw, ensure_ascii=False, indent=2) + "\n"
        if check:
            if not path.exists() or path.read_text() != text:
                raise ValueError(
                    "Generated file differs: " + str(path.relative_to(ROOT))
                )
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
    return len(paths)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    print(json.dumps(dict(files=build(args.check), execution_ready=False)))
