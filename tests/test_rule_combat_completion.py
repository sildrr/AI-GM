"""Real combat intents for geometry, attacks, source-owned conditions and movement."""

import copy
import pytest
from app import dnd2024 as dnd, rule_runtime as runtime, rules
from test_rule_lifecycles import (
    fixture,
    definition,
    const,
    ref,
    use,
    position,
    summon_spec,
)
from test_rule_adapters import spec


def test_point_area_checks_origin_range_instead_of_every_affected_creature(fixture):
    room, c, install = fixture
    enemy = room["combat"]["enemies"][0]
    edge = room["combat"]["enemies"][1]
    room["combat"]["positions"].update(
        {
            c["id"]: dict(x=1, y=1),
            enemy["id"]: dict(x=3, y=1),
            edge["id"]: dict(x=4, y=1),
        }
    )
    doc = definition(
        [
            dict(
                id="each",
                type="for_each_target",
                steps=[
                    dict(
                        id="hurt",
                        type="damage",
                        subject="target",
                        amount=const(1),
                        damage_type="force",
                    )
                ],
            )
        ],
        parameters=[dict(id="point", kind="point", label="落点")],
        target=dict(
            entity="area",
            minimum=0,
            maximum=const(100),
            range_ft=const(10),
            area=dict(
                shape="sphere",
                origin="point",
                radius_ft=5,
                point_parameter="point",
                include_origin=True,
            ),
        ),
    )
    install(doc)
    a, b, hp = enemy["hp"], edge["hp"], c["hp"]
    use(room, c, [position(room, 3, 1)])
    assert enemy["hp"] == a - 1 and edge["hp"] == b - 1 and c["hp"] == hp


@pytest.mark.parametrize(
    "shape,extra",
    [
        ("cone", dict(length_ft=15)),
        ("line", dict(length_ft=15, width_ft=5)),
        ("cube", dict(length_ft=10)),
        ("cylinder", dict(radius_ft=5, height_ft=10)),
    ],
)
def test_all_directional_and_volume_area_shapes_use_map_geometry(fixture, shape, extra):
    from app.rule_protocol import RuleIntent
    from app.rule_runtime import Execution

    room, c, install = fixture
    enemy = room["combat"]["enemies"][0]
    room["combat"]["positions"][c["id"]] = dict(x=1, y=1)
    room["combat"]["positions"][enemy["id"]] = dict(x=2, y=1)
    params = []
    choices = {}
    area = dict(shape=shape, origin="actor", include_origin=False, **extra)
    if shape in {"cone", "line"}:
        params = [dict(id="direction", kind="direction", label="方向")]
        choices = {"direction": dict(x=1, y=0, z=0)}
        area["direction_parameter"] = "direction"
    doc = definition(
        [dict(id="done", type="complete", outcome="completed")],
        parameters=params,
        target=dict(entity="area", minimum=0, maximum=const(100), area=area),
    )
    lib = install(doc)
    targets = Execution(
        room, c, lib.definitions["test.mechanism"], choices, lib
    ).target_ids(lib.definitions["test.mechanism"].programs[0])
    assert enemy["id"] in targets and c["id"] not in targets


def test_spell_attack_uses_ac_natural_twenty_and_doubles_damage_dice(
    fixture, monkeypatch
):
    room, c, install = fixture
    enemy = room["combat"]["enemies"][0]
    before = enemy["hp"]
    doc = definition(
        [
            dict(
                id="attack",
                type="test",
                kind="attack",
                subject="actor",
                ability="str",
                dc=const(0),
                tags=["ranged"],
            ),
            dict(
                id="hit",
                type="branch",
                condition=ref("roll.attack.success"),
                then=[
                    dict(id="dice", type="roll", count=const(1), sides=6),
                    dict(
                        id="hurt",
                        type="damage",
                        subject="target",
                        amount=ref("roll.dice.total"),
                        damage_type="force",
                    ),
                ],
            ),
        ],
        parameters=[dict(id="target", kind="actor", label="目标")],
        target=dict(
            entity="creature", parameter="target", relation="enemy", range_ft=const(100)
        ),
    )
    install(doc)
    monkeypatch.setattr(
        rules.dice, "roll_dice", lambda n, s: [20 if s == 20 else 3] * n
    )
    result = use(
        room, c, [dict(id="target", value=dict(kind="actor", actor_ids=[enemy["id"]]))]
    )
    attack = next(v["result"] for v in result["trace"] if v["type"] == "test")
    assert (
        attack["critical"] and attack["dc"] == enemy["ac"] and enemy["hp"] == before - 6
    )
    assert next(v for v in result["trace"] if v["type"] == "roll")["rolls"] == [[3, 3]]


def test_timed_condition_ends_on_successful_repeat_save_without_clearing_other_source(
    fixture, monkeypatch
):
    room, c, install = fixture
    doc = definition(
        [
            dict(
                id="poison",
                type="condition",
                subject="actor",
                condition="poisoned",
                operation="add",
            )
        ]
    )
    doc["programs"][0]["duration"] = dict(
        kind="rounds",
        amount=const(5),
        tick="owner_turn_end",
        repeat_save=dict(
            at="owner_turn_end", ability="con", dc=const(10), end_on_success=True
        ),
    )
    doc["programs"][0]["stacking"] = dict(
        group="test.conditions",
        policy="replace_same_source",
        identity=["definition_id", "source_id", "target_id"],
    )
    install(doc)
    use(room, c)
    assert (
        "poisoned" in c["conditions"]
        and c["dnd"]["effects"][-1]["type"] == "rule_condition"
    )
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, s: [20] * n)
    room["combat"]["serial"] += 1
    runtime.on_turn(room, "turn_end", c["id"])
    assert "poisoned" not in c["conditions"]


def test_concentration_loss_removes_timed_condition_but_preserves_preexisting_condition(
    fixture,
):
    room, c, install = fixture
    c["conditions"].append("poisoned")
    doc = definition(
        [
            dict(
                id="poison",
                type="condition",
                subject="actor",
                condition="poisoned",
                operation="add",
            ),
            dict(
                id="blind",
                type="condition",
                subject="actor",
                condition="blinded",
                operation="add",
            ),
        ]
    )
    doc["programs"][0]["duration"] = dict(
        kind="rounds", amount=const(5), tick="owner_turn_end", concentration=True
    )
    doc["programs"][0]["stacking"] = dict(
        group="test.conditions",
        policy="replace_same_source",
        identity=["definition_id", "source_id", "target_id"],
    )
    install(doc)
    use(room, c)
    dnd.drop_concentration(room, c)
    assert "poisoned" in c["conditions"] and "blinded" not in c["conditions"]


def test_forced_movement_is_validated_does_not_spend_target_movement(fixture):
    room, c, install = fixture
    enemy = room["combat"]["enemies"][0]
    room["combat"]["positions"][enemy["id"]] = dict(x=2, y=1)
    doc = definition(
        [
            dict(
                id="push",
                type="move",
                subject="target",
                mode="forced",
                distance_ft=const(5),
                destination_parameter="point",
                provokes_opportunity=False,
                uses_movement_budget=False,
            )
        ],
        parameters=[
            dict(id="target", kind="actor", label="目标"),
            dict(id="point", kind="point", label="落点"),
        ],
        target=dict(entity="creature", parameter="target", range_ft=const(100)),
    )
    install(doc)
    movement = room["combat"]["budgets"][enemy["id"]]["movement"]
    use(
        room,
        c,
        [
            dict(id="target", value=dict(kind="actor", actor_ids=[enemy["id"]])),
            position(room, 3, 1),
        ],
    )
    assert (
        room["combat"]["positions"][enemy["id"]] == dict(x=3, y=1)
        and room["combat"]["budgets"][enemy["id"]]["movement"] == movement
    )


def test_summon_attack_and_damage_scale_from_declared_values(fixture):
    room, c, install = fixture
    m = summon_spec(
        scaling=[
            dict(statistic="attack", value=const(8)),
            dict(statistic="damage_bonus", value=const(3)),
        ]
    )
    install(
        definition(
            [
                dict(
                    id="summon",
                    type="spawn_entity",
                    spec_id=m["id"],
                    template_id="test.beast",
                    point_parameter="point",
                )
            ],
            parameters=[dict(id="point", kind="point", label="落点")],
        ),
        [m],
    )
    use(room, c, [position(room, 3, 3)])
    attack = room["rule_runtime"]["entities"][0]["summon"]["block"]["attacks"][0]
    assert attack["bonus"] == 8 and attack["damage"] == "1d6+5"


def test_reaction_can_counter_a_legacy_spell_and_refunds_slot_without_refunding_action(
    fixture, monkeypatch
):
    from test_battle_improvements import command

    room, c, install = fixture
    m = spec(
        "dispel_suppression",
        operation="interrupt_cast",
        slot_on_interrupt="refund_to_caster",
        preserves_instance=False,
    )
    doc = definition(
        [
            dict(
                id="save",
                type="test",
                kind="save",
                subject="target",
                subject_reference=ref("event.actor_id"),
                ability="con",
                dc=const(30),
            ),
            dict(
                id="failed",
                type="branch",
                condition=dict(
                    type="operation", op="not", args=[ref("roll.save.success")]
                ),
                then=[
                    dict(
                        id="interrupt",
                        type="alter_effect",
                        spec_id=m["id"],
                        effect_reference=ref("event.id"),
                    )
                ],
            ),
        ],
        costs=[dict(id="reaction", kind="reaction", amount=const(1))],
        trigger=dict(id="use", event="spell_declared", phase="before", subject="any"),
    )
    install(doc, [m])
    enemy = room["combat"]["enemies"][0]
    enemy["dnd"].update(
        prepared=["guiding-bolt"],
        spellcasting="wis",
        slots={"1": dict(remaining=1, max=1)},
    )
    room["combat"]["index"] = room["combat"]["order"].index(enemy["id"])
    room["combat"]["positions"][enemy["id"]] = dict(x=2, y=1)
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, s: [1] * n)
    hp = c["hp"]
    result = command(
        room, enemy, "cast", spell="guiding-bolt", targets=[c["id"]], slot_level=1
    )
    assert result["interrupted"] and c["hp"] == hp
    assert enemy["dnd"]["slots"]["1"]["remaining"] == 1
    assert (
        room["combat"]["budgets"][enemy["id"]]["action"] == 0
        and room["combat"]["budgets"][c["id"]]["reaction"] == 0
    )


def test_new_template_area_spell_preview_and_map_command_share_targets(
    fixture, monkeypatch
):
    import json
    from app.rule_library import Library
    from app import battle_preview, tactical
    from test_battle_improvements import command

    room, c, install = fixture
    lib = install(definition([dict(id="done", type="complete", outcome="completed")]))
    path = lib.root / "rules/shared/spells/bless.rule.json"
    raw = json.loads(path.read_text())
    raw["definition"]["parameters"] = [
        dict(id="point", kind="point", label="落点"),
        dict(id="slot", kind="integer", label="环阶", minimum=1, maximum=9),
    ]
    p = raw["definition"]["programs"][0]
    p["target"] = dict(
        entity="area",
        minimum=0,
        maximum=const(100),
        range_ft=const(30),
        area=dict(
            shape="sphere",
            origin="point",
            radius_ft=5,
            point_parameter="point",
            include_origin=True,
        ),
    )
    p["duration"] = dict(kind="instant")
    p.pop("stacking", None)
    p["steps"] = [
        dict(
            id="each",
            type="for_each_target",
            steps=[
                dict(
                    id="hurt",
                    type="damage",
                    subject="target",
                    amount=const(1),
                    damage_type="force",
                )
            ],
        )
    ]
    path.write_text(json.dumps(raw))
    loaded = Library(lib.root)
    monkeypatch.setattr(runtime, "default_library", lambda: loaded)
    c["dnd"].update(
        prepared=["bless"], spellcasting="wis", slots={"1": dict(remaining=1, max=1)}
    )
    enemy = room["combat"]["enemies"][0]
    room["combat"]["positions"][enemy["id"]] = dict(x=3, y=1)
    room["combat"]["positions"][room["combat"]["enemies"][1]["id"]] = dict(x=5, y=1)
    before = copy.deepcopy(room)
    view = battle_preview.preview(
        room,
        c["id"],
        tactical.turn_id(room),
        "cast",
        to=dict(x=3, y=1),
        spell="bless",
        slot_level=1,
    )
    assert (
        enemy["id"] in view["targets"]
        and dict(x=3, y=1) in view["area_cells"]
        and room == before
    )
    hp = enemy["hp"]
    command(room, c, "cast", spell="bless", slot_level=1, target_point=dict(x=3, y=1))
    assert enemy["hp"] == hp - 1 and c["dnd"]["slots"]["1"]["remaining"] == 0


def test_casting_source_duration_override_changes_real_effect_expiry(fixture):
    room, c, install = fixture
    m = spec(
        "spellcasting_scaling",
        authorization="feature_list",
        spell_ids=["spell.bless"],
        maximum_level=1,
        ability="wis",
        cantrip_scaling="none",
        overrides=dict(
            action="bonus",
            spend_slot=False,
            duration_multiplier=const(2),
            range_multiplier=const(2),
            target_count_bonus=const(1),
        ),
    )
    install(
        definition(
            [
                dict(
                    id="cast",
                    type="cast_from_source",
                    spec_id=m["id"],
                    spell="spell.bless",
                    rank=const(1),
                )
            ]
        ),
        [m],
    )
    use(room, c)
    effects = [
        e for e in c["dnd"]["effects"] if e.get("definition_id") == "spell.bless"
    ]
    assert len(effects) == 2 and all(e["expires_hours"] == 120 / 3600 for e in effects)
    assert c["dnd"]["spellcasting"] is None and "bless" not in c["dnd"]["prepared"]
    assert room["combat"]["budgets"][c["id"]]["bonus"] == 0


def test_shape_casting_exception_uses_declared_conditions_and_components(fixture):
    from test_rule_lifecycles import form_spec
    from app.rule_entities import check_cast

    room, c, install = fixture
    m = form_spec(
        casting="feature_exception",
        casting_exception_conditions=[const(True)],
        casting_ignores=["verbal"],
    )
    install(
        definition(
            [
                dict(
                    id="form",
                    type="transform",
                    spec_id=m["id"],
                    template_id="test.beast",
                )
            ]
        ),
        [m],
    )
    use(room, c)
    check_cast(c, True)
    c["dnd"]["rule_form"]["spec"]["casting_exception_conditions"] = [const(False)]
    with pytest.raises(ValueError, match="特性例外"):
        check_cast(c, False)


def test_dispel_check_is_executed_once_and_only_success_ends_the_chosen_instance(
    fixture, monkeypatch
):
    from test_battle_improvements import command

    room, c, install = fixture
    m = spec(
        "dispel_suppression",
        operation="end_effect",
        preserves_instance=False,
        check_program="check",
    )
    doc = definition(
        [
            dict(
                id="dispel",
                type="alter_effect",
                spec_id=m["id"],
                effect_reference=ref("choice.effect"),
            )
        ],
        parameters=[dict(id="effect", kind="effect", label="效果")],
    )
    doc["programs"].append(
        dict(
            id="check",
            trigger="use",
            target=dict(entity="self"),
            steps=[
                dict(
                    id="test",
                    type="test",
                    kind="check",
                    subject="actor",
                    ability="wis",
                    dc=const(10),
                )
            ],
        )
    )
    install(doc, [m])
    c["dnd"].update(
        prepared=["bless"], spellcasting="wis", slots={"1": dict(remaining=1, max=1)}
    )
    command(room, c, "cast", spell="bless", targets=[c["id"]], slot_level=1)
    effect = next(e["id"] for e in c["dnd"]["effects"] if e.get("type")=="rule_modifier")
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, s: [20] * n)
    result = use(room, c, [dict(id="effect", value=dict(kind="effect", value=effect))])
    assert not any(e["id"] == effect for e in c["dnd"]["effects"])
    assert len(result["rolls"]) == 1 and len([e for e in c["dnd"]["effects"] if e.get("type")=="rule_modifier"]) == 1


def test_point_zone_uses_declared_range_and_sight(fixture):
    room, c, install = fixture
    m = spec(
        "persistent_zones",
        geometry=dict(
            shape="sphere", origin="point", point_parameter="point", radius_ft=5
        ),
        anchor="fixed",
        duration=dict(kind="seconds", amount=const(60)),
        affects=["creature"],
        movement="difficult",
        sight="normal",
    )
    install(
        definition(
            [
                dict(
                    id="zone",
                    type="create_zone",
                    spec_id=m["id"],
                    point_parameter="point",
                )
            ],
            parameters=[dict(id="point", kind="point", label="落点")],
            target=dict(entity="self", range_ft=const(30), requires_sight=True),
        ),
        [m],
    )
    use(room, c, [position(room, 3, 1)])
    assert len(room["rule_runtime"]["zones"]) == 1


def test_summon_save_dc_survives_sheet_refresh(fixture):
    room, c, install = fixture
    m = summon_spec(scaling=[dict(statistic="save_dc", value=const(17))])
    install(
        definition(
            [
                dict(
                    id="summon",
                    type="spawn_entity",
                    spec_id=m["id"],
                    template_id="test.beast",
                    point_parameter="point",
                )
            ],
            parameters=[dict(id="point", kind="point", label="落点")],
        ),
        [m],
    )
    use(room, c, [position(room, 3, 3)])
    summoned = room["rule_runtime"]["entities"][0]
    dnd.refresh(summoned)
    assert summoned["dnd"]["spell_dc"] == 17
