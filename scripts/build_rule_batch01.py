"""Reviewed first content batch. Authored formulas, never regex-to-executable rules."""

import argparse, copy, json, sys, hashlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import rules_content as rc, dnd_catalog as cat
from app.rule_paths import relative_path

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT / "rules/dnd2024/executor/live"


def c(value):
    return dict(type="constant", value=value)


def r(path):
    return dict(type="reference", path=path)


def op(name, *args):
    return dict(type="operation", op=name, args=list(args))


def scale(path, rows):
    return dict(
        type="scale",
        input=r(path),
        thresholds=[dict(at_least=a, value=c(b)) for a, b in rows],
        default=c(rows[0][1]),
    )


def cost(kind, amount=None, resource=None):
    out = dict(
        id=kind, type_unused=None, kind=kind, amount=c(1) if amount is None else amount
    )
    out.pop("type_unused")
    if resource:
        out["resource_id"] = resource
    if kind == "spell_slot":
        out["rank"] = r("choice.slot")
    return out


def stack(group):
    return dict(group=group, policy="no_stack", identity=["definition_id", "target_id"])


def program(steps, target=None, costs=(), duration=None, group=None):
    out = dict(
        id="resolve",
        trigger="use",
        target=target or dict(entity="self"),
        costs=list(costs),
        steps=steps,
    )
    if duration:
        out["duration"] = duration
    if group:
        out["stacking"] = stack(group)
    return out


def spell(
    key,
    name,
    level,
    school,
    classes,
    steps,
    target=None,
    parameters=(),
    action="action",
    components=(True, True, False),
    duration=None,
    mechanics=(),
    group=None,
):
    params = list(parameters)
    if level:
        params.append(
            dict(
                id="slot", kind="integer", label="法术位环阶", minimum=level, maximum=9
            )
        )
    costs = [cost(action)] + (
        [cost("spell_slot", resource="spellcasting.slots")] if level else []
    )
    definition = dict(
        id="spell." + key.replace("-", "_"),
        kind="spell",
        name=name,
        level=level,
        school=school,
        classes=classes,
        components=dict(
            verbal=components[0],
            somatic=components[1],
            material=components[2],
            focus_substitution=components[2],
        ),
        tags=["magic", "spell"],
        parameters=params,
        triggers=[dict(id="use", event="activate")],
        programs=[program(steps, target, costs, duration, group)],
        mechanic_ids=[m["id"] for m in mechanics],
    )
    return dict(
        source_entry="spell:" + key,
        definition=definition,
        mechanics=list(mechanics),
        binding=dict(op="cast", key=key, description=name, source_complete=True),
    )


def recipient(maximum=1, **extra):
    return dict(entity="creature", parameter="recipient", maximum=c(maximum), **extra)


def actor_param(maximum=1):
    return dict(id="recipient", kind="actor", label="目标", minimum=1, maximum=maximum)


def each(steps):
    return dict(id="each", type="for_each_target", steps=steps)


def roll(key, n, sides, add=None, **extra):
    return dict(
        id=key,
        type="roll",
        count=n,
        sides=sides,
        add=c(0) if add is None else add,
        **extra
    )


def heal(amount):
    return dict(id="heal", type="heal", subject="target", amount=amount)


def condition(name, operation="remove", key=None):
    return dict(
        id=key or name,
        type="condition",
        subject="target",
        condition=name,
        operation=operation,
    )


def derived(identifier, applies, nodes):
    return dict(
        id=identifier,
        kind="derived_statistics",
        applies_to=[applies],
        nodes=nodes,
        base_formula_conflict="highest_eligible",
        recompute_on=["grant", "level", "ability", "equipment", "effect", "form"],
    )


def feature(
    source,
    identifier,
    steps,
    *,
    parameters=(),
    mechanics=(),
    target=None,
    costs=(),
    duration=None,
    passive=False,
    display_name=None,
    **binding
):
    entry = rc.entries()[source]
    definition = dict(
        id=identifier,
        kind="feat" if entry["kind"] == "feat" else "feature",
        name=display_name or entry["name"],
        parameters=list(parameters),
        triggers=[
            dict(
                id="grant" if passive else "use",
                event="passive_sync" if passive else "activate",
            )
        ],
        programs=[
            program(steps, target, costs, duration, identifier)
            | ({"trigger": "grant"} if passive else {})
        ],
        mechanic_ids=[m["id"] for m in mechanics],
    )
    if entry["kind"] == "feature":
        definition.update(
            class_id=entry["class_id"],
            minimum_class_level=entry["level"],
            **(
                {"subclass_id": entry["subclass_id"]}
                if entry.get("subclass_id")
                else {}
            )
        )
    else:
        definition.update(
            category=entry["category"],
            minimum_character_level=entry.get("minimum_level", 1),
            repeatable=entry.get("repeatable", False),
        )
    return dict(
        source_entry=source,
        definition=definition,
        mechanics=list(mechanics),
        binding=dict(
            op="passive" if passive else "feature",
            key=binding.pop("key", identifier.split(".", 1)[-1]),
            description=display_name or entry["name"],
            source_complete=True,
            **binding
        ),
    )


def documents():
    out = {}

    def save(key, doc):
        out[relative_path(doc)] = doc

    # Instantaneous healing/temporary HP.
    save(
        "false-life",
        spell(
            "false-life",
            "虚假生命",
            1,
            "necromancy",
            ["sorcerer", "wizard"],
            [
                roll(
                    "buffer",
                    c(2),
                    4,
                    op(
                        "add",
                        c(4),
                        op("multiply", c(5), op("subtract", r("choice.slot"), c(1))),
                    ),
                ),
                dict(
                    id="temp",
                    type="temporary_hp",
                    subject="actor",
                    amount=r("roll.buffer.total"),
                ),
            ],
            components=(True, True, True),
        ),
    )
    save(
        "mass-healing-word",
        spell(
            "mass-healing-word",
            "群体治疗真言",
            3,
            "abjuration",
            ["bard", "cleric"],
            [
                roll(
                    "healing",
                    op("subtract", r("choice.slot"), c(1)),
                    4,
                    r("actor.spellcasting.modifier"),
                    sharing="per_cast",
                ),
                each([heal(op("max", c(0), r("roll.healing.total")))]),
            ],
            target=recipient(6, range_ft=c(60), requires_sight=True),
            parameters=[actor_param(6)],
            action="bonus",
            components=(True, False, False),
        ),
    )
    save(
        "heal",
        spell(
            "heal",
            "医疗术",
            6,
            "abjuration",
            ["cleric", "druid"],
            [
                heal(
                    op(
                        "add",
                        c(70),
                        op("multiply", c(10), op("subtract", r("choice.slot"), c(6))),
                    )
                ),
                *[condition(k) for k in ["blinded", "deafened", "poisoned"]],
            ],
            target=recipient(range_ft=c(60), requires_sight=True),
            parameters=[actor_param()],
        ),
    )
    options = ["blinded", "deafened", "paralyzed", "poisoned"]
    save(
        "lesser-restoration",
        spell(
            "lesser-restoration",
            "次级复原术",
            2,
            "abjuration",
            ["bard", "cleric", "druid", "paladin", "ranger"],
            [
                dict(
                    id="choose_" + k,
                    type="branch",
                    condition=op("eq", r("choice.condition"), c(k)),
                    then=[condition(k)],
                )
                for k in options
            ],
            target=recipient(range_ft=c(5)),
            parameters=[
                actor_param(),
                dict(id="condition", kind="option", label="移除状态", options=options),
            ],
            action="bonus",
        ),
    )
    # Unambiguous saving throw and attack spells.
    save(
        "inflict-wounds",
        spell(
            "inflict-wounds",
            "致伤术",
            1,
            "necromancy",
            ["cleric"],
            [
                dict(
                    id="save",
                    type="test",
                    kind="save",
                    subject="target",
                    ability="con",
                    dc=r("actor.spell_dc"),
                    tags=["spell"],
                ),
                roll("damage", op("add", r("choice.slot"), c(1)), 10),
                dict(
                    id="result",
                    type="branch",
                    condition=r("roll.save.success"),
                    then=[
                        dict(
                            id="half",
                            type="damage",
                            subject="target",
                            damage_type="necrotic",
                            amount=op(
                                "floor", op("divide", r("roll.damage.total"), c(2))
                            ),
                        )
                    ],
                    otherwise=[
                        dict(
                            id="full",
                            type="damage",
                            subject="target",
                            damage_type="necrotic",
                            amount=r("roll.damage.total"),
                        )
                    ],
                ),
            ],
            target=recipient(range_ft=c(5)),
            parameters=[actor_param()],
        ),
    )
    upgrade = scale("actor.level", [(1, 1), (5, 2), (11, 3), (17, 4)])
    save(
        "acid-splash",
        spell(
            "acid-splash",
            "酸液飞溅",
            0,
            "evocation",
            ["sorcerer", "wizard"],
            [
                roll("damage_roll", upgrade, 6, sharing="per_cast"),
                each(
                    [
                        dict(
                            id="save",
                            type="test",
                            kind="save",
                            subject="target",
                            ability="dex",
                            dc=r("actor.spell_dc"),
                            tags=["spell"],
                        ),
                        dict(
                            id="failed",
                            type="branch",
                            condition=op("not", r("roll.save.success")),
                            then=[
                                dict(
                                    id="damage",
                                    type="damage",
                                    subject="target",
                                    amount=r("roll.damage_roll.total"),
                                    damage_type="acid",
                                )
                            ],
                            otherwise=[
                                dict(
                                    id="potent_cantrip",
                                    type="branch",
                                    condition=op(
                                        "all",
                                        op("eq", r("actor.class_id"), c("wizard")),
                                        op("eq", r("actor.subclass"), c("evoker")),
                                        op("ge", r("actor.level"), c(3)),
                                    ),
                                    then=[
                                        dict(
                                            id="half_damage",
                                            type="damage",
                                            subject="target",
                                            amount=op(
                                                "floor",
                                                op(
                                                    "divide",
                                                    r("roll.damage_roll.total"),
                                                    c(2),
                                                ),
                                            ),
                                            damage_type="acid",
                                        )
                                    ],
                                )
                            ],
                        ),
                    ]
                ),
            ],
            target=dict(
                entity="area",
                minimum=0,
                maximum=c(100),
                range_ft=c(60),
                area=dict(
                    shape="sphere",
                    origin="point",
                    point_parameter="point",
                    radius_ft=5,
                    include_origin=True,
                ),
            ),
            parameters=[dict(id="point", kind="point", label="爆发中心")],
        ),
    )
    save(
        "ray-of-sickness",
        spell(
            "ray-of-sickness",
            "致病射线",
            1,
            "necromancy",
            ["sorcerer", "wizard"],
            [
                dict(
                    id="attack",
                    type="test",
                    kind="attack",
                    subject="actor",
                    ability=None,
                    dc=r("target.ac"),
                    tags=["spell", "ranged"],
                ),
                dict(
                    id="hit",
                    type="branch",
                    condition=r("roll.attack.success"),
                    then=[
                        roll("damage", op("add", r("choice.slot"), c(1)), 8),
                        dict(
                            id="hurt",
                            type="damage",
                            subject="target",
                            damage_type="poison",
                            amount=r("roll.damage.total"),
                        ),
                        condition("poisoned", "add"),
                    ],
                ),
            ],
            target=recipient(range_ft=c(60)),
            parameters=[actor_param()],
            duration=dict(kind="rounds", amount=c(1), tick="owner_turn_end"),
            group="spell.ray_of_sickness",
        ),
    )
    # Persistent effects use real instance lifetimes and named stacking.
    m = derived(
        "spell.longstrider.stats",
        "spell.longstrider",
        [dict(id="speed", statistic="speed", operation="add", value=c(10))],
    )
    save(
        "longstrider",
        spell(
            "longstrider",
            "大步奔行",
            1,
            "transmutation",
            ["bard", "druid", "ranger", "wizard"],
            [
                each(
                    [
                        dict(
                            id="speed",
                            type="apply_derived",
                            spec_id=m["id"],
                            subject="target",
                        )
                    ]
                )
            ],
            target=(recipient(9, range_ft=c(5)) | dict(maximum=r("choice.slot"))),
            parameters=[actor_param(9)],
            components=(True, True, True),
            duration=dict(kind="seconds", amount=c(3600)),
            mechanics=[m],
            group="spell.longstrider",
        ),
    )
    save(
        "guidance",
        spell(
            "guidance",
            "神导术",
            0,
            "divination",
            ["cleric", "druid"],
            [
                dict(
                    id="skill",
                    type="modifier",
                    subject="target",
                    statistic="skill",
                    selector=r("choice.skill"),
                    operation="add",
                    dice=dict(count=c(1), sides=4),
                )
            ],
            target=recipient(range_ft=c(5), willing=True),
            parameters=[
                actor_param(),
                dict(
                    id="skill",
                    kind="option",
                    label="受助技能",
                    options=list(cat.SKILLS),
                ),
            ],
            duration=dict(kind="seconds", amount=c(60), concentration=True),
            group="spell.guidance",
        ),
    )
    m = dict(
        id="spell.misty_step.space",
        kind="topology_planes",
        applies_to=["spell.misty_step"],
        travel="teleport",
        destination="visible_point",
        same_plane_only=True,
        range_ft=c(30),
        occupied="reject",
        unknown_destination="reject",
        return_anchor="none",
    )
    doc = spell(
        "misty-step",
        "迷踪步",
        2,
        "conjuration",
        ["sorcerer", "warlock", "wizard"],
        [
            dict(
                id="teleport",
                type="relocate",
                spec_id=m["id"],
                destination_parameter="point",
            )
        ],
        target=dict(entity="self", range_ft=c(30)),
        parameters=[dict(id="point", kind="point", label="传送落点")],
        action="bonus",
        components=(True, False, False),
        mechanics=[m],
    )
    doc["binding"]["combat_only"] = True
    save("misty-step", doc)
    save(
        "blindness-deafness",
        spell(
            "blindness-deafness",
            "目盲术／耳聋术",
            2,
            "transmutation",
            ["bard", "cleric", "sorcerer", "wizard"],
            [
                each(
                    [
                        dict(
                            id="save",
                            type="test",
                            kind="save",
                            subject="target",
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
                                    id="blind",
                                    type="branch",
                                    condition=op(
                                        "eq", r("choice.condition"), c("blinded")
                                    ),
                                    then=[condition("blinded", "add")],
                                    otherwise=[condition("deafened", "add")],
                                )
                            ],
                        ),
                    ]
                )
            ],
            target=(
                recipient(8, range_ft=c(120), requires_sight=True)
                | dict(maximum=op("subtract", r("choice.slot"), c(1)))
            ),
            parameters=[
                actor_param(8),
                dict(
                    id="condition",
                    kind="option",
                    label="施加状态",
                    options=["blinded", "deafened"],
                ),
            ],
            components=(True, False, False),
            duration=dict(
                kind="seconds",
                amount=c(60),
                repeat_save=dict(
                    at="target_turn_end",
                    ability="con",
                    dc=r("actor.spell_dc"),
                    end_on_success=True,
                ),
            ),
            group="spell.blindness_deafness",
        ),
    )
    # Passive feats. ASIs still use the existing one-time character choice workflow.
    for key, nodes in [
        (
            "tough",
            [
                dict(
                    id="hp",
                    statistic="hp_max",
                    operation="add",
                    value=op("multiply", c(2), r("actor.level")),
                )
            ],
        ),
        (
            "resilient",
            [
                dict(
                    id="save",
                    statistic="save",
                    selector=r("choice.ability"),
                    operation="proficiency",
                    value=c(1),
                )
            ],
        ),
    ]:
        identifier = "feat." + key
        m = derived(identifier + ".stats", identifier, nodes)
        save(
            key,
            feature(
                "feat:" + key,
                identifier,
                [dict(id="grant", type="apply_derived", spec_id=m["id"])],
                parameters=(
                    [dict(id="ability", kind="ability", label="强健属性")]
                    if key == "resilient"
                    else []
                ),
                mechanics=[m],
                duration=dict(kind="permanent"),
                passive=True,
            ),
        )
    m = dict(
        id="feat.blind_fighting.sense",
        kind="perception_knowledge",
        applies_to=["feat.blind_fighting"],
        senses=[dict(kind="blindsight", range_ft=c(10), blocked_by=["total_cover"])],
        tracks=["visible", "located"],
        audience="observer_controller",
    )
    save(
        "blind-fighting",
        feature(
            "feat:blind-fighting",
            "feat.blind_fighting",
            [dict(id="sense", type="apply_perception", spec_id=m["id"])],
            mechanics=[m],
            duration=dict(kind="permanent"),
            passive=True,
        ),
    )
    # Wizard class choice uses a permanent, source-scoped expertise grant.
    m = derived(
        "feature.scholar.stats",
        "feature.scholar",
        [
            dict(
                id="expertise",
                statistic="skill",
                selector=r("choice.skill"),
                operation="expertise",
                value=c(1),
            )
        ],
    )
    save(
        "scholar",
        feature(
            "feature:wizard-2-scholar",
            "feature.scholar",
            [dict(id="expertise", type="apply_derived", spec_id=m["id"])],
            parameters=[
                dict(
                    id="skill",
                    kind="option",
                    label="学者专精",
                    options=[
                        "arcana",
                        "history",
                        "investigation",
                        "medicine",
                        "nature",
                        "religion",
                    ],
                )
            ],
            mechanics=[m],
            duration=dict(kind="permanent"),
            passive=True,
        ),
    )
    # Fighter Tactical Mind: unsuccessful attempts refund Second Wind, with no HP recovery.
    doc = feature(
        "feature:fighter-2-tactical-mind",
        "feature.tactical_mind",
        [
            roll("insight", c(1), 10),
            dict(
                id="adjust",
                type="replace_roll",
                roll_reference=r("event.roll.handle"),
                replacement=op("add", r("event.result.total"), r("roll.insight.total")),
            ),
            dict(
                id="refund",
                type="branch",
                condition=op(
                    "lt",
                    op("add", r("event.result.total"), r("roll.insight.total")),
                    r("event.result.dc"),
                ),
                then=[
                    dict(
                        id="restore",
                        type="restore_resource",
                        resource_id="fighter.second_wind",
                        amount=c(1),
                    )
                ],
            ),
        ],
        costs=[cost("resource", resource="fighter.second_wind")],
    )
    doc["definition"]["triggers"] = [
        dict(
            id="use",
            event="check_resolved",
            phase="after",
            subject="owner",
            optional=True,
            information="after_result",
            conditions=[op("not", r("event.result.success"))],
        )
    ]
    doc["definition"]["conditions"] = [op("eq", r("actor.detailed_rules"), c(True))]
    doc["binding"]["op"] = "event"
    save("tactical-mind", doc)
    # Cleric Trickery: source-wide replacement and long-rest cleanup, not short rest.
    save(
        "blessing-of-the-trickster",
        feature(
            "feature:trickery-domain-3-blessing-of-the-trickster",
            "feature.blessing_of_the_trickster",
            [
                dict(
                    id="stealth",
                    type="modifier",
                    subject="target",
                    statistic="skill",
                    selector="stealth",
                    operation="advantage",
                )
            ],
            parameters=[actor_param()],
            target=recipient(range_ft=c(30), willing=True),
            costs=[cost("action")],
            duration=dict(kind="permanent"),
            target_ui="single",
            end_on_rest="long",
            replace_previous_targets=True,
            key="blessing_of_trickster",
            legacy_effect_type="trickster-blessing",
        ),
    )
    # Lay on Hands: one shared points pool for healing and cleansing poison.
    for key, steps, params, amount in [
        (
            "lay_on_hands",
            [heal(r("choice.amount"))],
            [
                actor_param(),
                dict(
                    id="amount", kind="integer", label="治疗量", minimum=1, maximum=100
                ),
            ],
            r("choice.amount"),
        ),
        ("lay_on_hands_poison", [condition("poisoned")], [actor_param()], c(5)),
    ]:
        doc = feature(
            "feature:paladin-1-lay-on-hands",
            "feature." + key,
            steps,
            parameters=params,
            target=recipient(range_ft=c(5)),
            costs=[cost("bonus"), cost("resource", amount, "paladin.lay_on_hands")],
            target_ui="single",
        )
        doc["definition"]["name"] = (
            "圣疗·治疗" if key == "lay_on_hands" else "圣疗·祛毒"
        )
        doc["binding"]["source_group"] = [
            "feature.lay_on_hands",
            "feature.lay_on_hands_poison",
        ]
        save(key, doc)
    # Open Hand subclass: all Martial Arts die tiers, Wisdom-limited long-rest pool.
    dice_steps = [
        dict(
            id="tier17",
            type="branch",
            condition=op("ge", r("actor.class_levels.monk"), c(17)),
            then=[
                roll("healing12", c(1), 12, r("actor.modifiers.wis")),
                dict(
                    id="heal12",
                    type="heal",
                    subject="actor",
                    amount=op("max", c(1), r("roll.healing12.total")),
                ),
            ],
            otherwise=[
                dict(
                    id="tier11",
                    type="branch",
                    condition=op("ge", r("actor.class_levels.monk"), c(11)),
                    then=[
                        roll("healing10", c(1), 10, r("actor.modifiers.wis")),
                        dict(
                            id="heal10",
                            type="heal",
                            subject="actor",
                            amount=op("max", c(1), r("roll.healing10.total")),
                        ),
                    ],
                    otherwise=[
                        roll("healing8", c(1), 8, r("actor.modifiers.wis")),
                        dict(
                            id="heal8",
                            type="heal",
                            subject="actor",
                            amount=op("max", c(1), r("roll.healing8.total")),
                        ),
                    ],
                )
            ],
        )
    ]
    save(
        "wholeness-of-body",
        feature(
            "feature:warrior-of-the-open-hand-6-wholeness-of-body",
            "feature.wholeness_of_body",
            dice_steps,
            display_name="混元体",
            costs=[cost("bonus"), cost("resource", resource="monk.wholeness_of_body")],
        ),
    )
    for doc in out.values():
        if doc["source_entry"] == "feature:trickery-domain-3-blessing-of-the-trickster":
            doc["definition"]["tags"] = ["magic"]
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    docs = documents()
    report = []
    for name, doc in docs.items():
        entry = rc.entries()[doc["source_entry"]]
        report.append(
            dict(
                source_entry=entry["id"],
                name=doc["definition"]["name"],
                definition_id=doc["definition"]["id"],
                source=entry["source"],
                state="authored",
                semantic_review="manual",
                scope=(
                    "complete_source_entry"
                    if not doc["binding"].get("source_group")
                    else "complete_when_group_present"
                ),
            )
        )
        text = json.dumps(doc, ensure_ascii=False, indent=2) + "\n"
        p = LIVE / "rules" / name
        if args.check:
            if not p.exists() or p.read_text() != text:
                raise SystemExit("Outdated reviewed rule: " + name)
        else:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
    path = ROOT / "docs/examples/rule-batch01.json"
    text = (
        json.dumps(
            dict(
                batch="2024-01",
                definitions=report,
                deferred=[
                    "Unsupported mechanics are not inferred from names. See RULE-BATCH01.zh-CN.md."
                ],
            ),
            ensure_ascii=False,
            indent=2,
        )
        + "\n"
    )
    if args.check:
        if not path.exists() or path.read_text() != text:
            raise SystemExit("Outdated batch report")
    else:
        path.write_text(text)
    print(json.dumps(dict(definitions=len(docs), check=args.check)))


if __name__ == "__main__":
    main()
