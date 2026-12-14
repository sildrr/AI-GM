"""Generate the JSON Schema and source-linked authoring examples; no game writes."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.rule_contract import RulePack, ExecutionPolicy, inspect_pack
from app import rules_content as content, dnd_catalog as cat

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "rules/dnd2024/executor"


def c(value):
    return dict(type="constant", value=value)


def r(path):
    return dict(type="reference", path=path)


def op(name, *args):
    return dict(type="operation", op=name, args=list(args))


def scale(path, rows, default):
    return dict(
        type="scale",
        input=r(path),
        thresholds=[dict(at_least=n, value=c(v)) for n, v in rows],
        default=c(default),
    )


def provenance(key):
    entry = content.get(key)
    s = entry["source"]
    return dict(
        edition="2024",
        srd_version="5.2.1",
        content_ids=[key],
        sources=[
            dict(
                document=s["file"],
                locator=(
                    "pages:" + ",".join(map(str, s.get("pages", [])))
                    if s.get("pages")
                    else json.dumps(s.get("locator", {}))
                ),
                sha256=s["sha256"],
                **({"url": s["url"]} if s.get("url") else {})
            )
        ],
        review="draft",
        revision=1,
    )


def action_provenance(name, page):
    ref = cat.reference()
    return dict(
        edition="2024",
        srd_version="5.2.1",
        content_ids=["action:" + name],
        sources=[
            dict(
                document="SRD_CC_v5.2.1.pdf",
                locator="page:" + str(page),
                sha256=ref["sha256"],
                url=ref["source"],
            )
        ],
        review="draft",
        revision=1,
    )


def trigger(event="activate", **kw):
    return dict(id="use" if event == "activate" else event, event=event, **kw)


def self_target():
    return dict(entity="self", relation="self")


def cost(kind, **kw):
    return dict(kind=kind, amount=c(1), **kw)


def pack(name, definitions, resources=None, imports=None):
    return dict(
        schema_version="0.1.0",
        id=name,
        execution=ExecutionPolicy().model_dump(),
        resources=resources or [],
        imports=imports or [],
        definitions=definitions,
    )


def examples():
    wind = dict(
        id="feature.fighter.second_wind",
        kind="feature",
        name="回气",
        class_id="fighter",
        minimum_class_level=1,
        provenance=provenance("feature:fighter-1-second-wind"),
        conditions=[op("ge", r("actor.class_levels.fighter"), c(1))],
        triggers=[trigger()],
        programs=[
            dict(
                trigger="use",
                costs=[
                    cost("bonus"),
                    cost("resource", resource_id="fighter.second_wind"),
                ],
                target=self_target(),
                steps=[
                    dict(
                        id="healing",
                        type="roll",
                        count=c(1),
                        sides=10,
                        add=r("actor.class_levels.fighter"),
                    ),
                    dict(
                        id="restore_hp",
                        type="heal",
                        subject="actor",
                        amount=r("roll.healing.total"),
                    ),
                ],
            )
        ],
    )
    wind_pool = dict(
        id="fighter.second_wind",
        name="回气",
        kind="counter",
        maximum=scale("actor.class_levels.fighter", [(1, 2), (4, 3), (10, 4)], 0),
        recoveries=[
            dict(event="short_rest", mode="add", amount=c(1)),
            dict(event="long_rest", mode="fill"),
        ],
    )
    dash = dict(
        id="action.dash",
        kind="action",
        name="疾走",
        tags=["action", "movement"],
        provenance=action_provenance("dash", 180),
        triggers=[trigger()],
        programs=[
            dict(
                trigger="use",
                costs=[cost("action")],
                target=self_target(),
                steps=[
                    dict(
                        id="grant_movement",
                        type="grant_budget",
                        subject="actor",
                        budget="movement",
                        amount=r("actor.speed.maximum"),
                        allowed_actions=["move"],
                    )
                ],
            )
        ],
    )
    feat = dict(
        id="feat.resilient",
        kind="feat",
        name="强健身心",
        category="general",
        minimum_character_level=4,
        provenance=provenance("feat:resilient"),
        conditions=[
            op("ge", r("actor.level"), c(4)),
            op(
                "not",
                op("contains", r("actor.save_proficiencies"), r("choice.ability")),
            ),
        ],
        parameters=[
            dict(
                id="ability",
                kind="option",
                label="选择尚未获得豁免熟练的属性",
                options=["str", "dex", "con", "int", "wis", "cha"],
            )
        ],
        triggers=[trigger("grant_added")],
        programs=[
            dict(
                trigger="grant_added",
                target=self_target(),
                duration=dict(kind="permanent", end_events=["grant_removed"]),
                stacking=dict(
                    group="feat.resilient",
                    policy="no_stack",
                    identity=["definition_id", "source_id", "target_id"],
                ),
                steps=[
                    dict(
                        id="ability_bonus",
                        type="modifier",
                        subject="actor",
                        statistic="ability",
                        selector=r("choice.ability"),
                        operation="add",
                        value=op(
                            "min",
                            c(1),
                            op(
                                "max",
                                c(0),
                                op(
                                    "subtract",
                                    c(20),
                                    op(
                                        "lookup",
                                        r("event.ability_scores_before_grant"),
                                        r("choice.ability"),
                                    ),
                                ),
                            ),
                        ),
                        evaluation="snapshot_on_grant",
                        stage="base",
                    ),
                    dict(
                        id="save_proficiency",
                        type="modifier",
                        subject="actor",
                        statistic="save",
                        selector=r("choice.ability"),
                        operation="grant_proficiency",
                    ),
                ],
            )
        ],
    )
    subclass_imports = []
    grants = []
    for name, level in [
        ("Improved Critical", 3),
        ("Remarkable Athlete", 3),
        ("Additional Fighting Style", 7),
        ("Heroic Warrior", 10),
        ("Superior Critical", 15),
        ("Survivor", 18),
    ]:
        e = next(
            e
            for e in content.find("feature", class_id="fighter")
            if e.get("subclass_id") == "champion" and e["english_name"] == name
        )
        identifier = "feature.champion." + e["key"].replace("-", "_")
        subclass_imports.append(dict(id=identifier, kind="feature", content_id=e["id"]))
        grants.append(dict(definition_id=identifier, at_class_level=level))
    subclass = dict(
        id="subclass.fighter.champion",
        kind="subclass",
        name="勇士",
        class_id="fighter",
        minimum_class_level=3,
        provenance=provenance("subclass:champion"),
        grants=grants,
    )
    fireball = dict(
        id="spell.fireball",
        kind="spell",
        tags=["magic", "spell"],
        name="火球术",
        external_mechanisms=["objects_inventory"],
        level=3,
        school="evocation",
        classes=["wizard", "sorcerer"],
        components=dict(
            verbal=True, somatic=True, material=True, focus_substitution=True
        ),
        provenance=provenance("spell:fireball"),
        parameters=[
            dict(id="center", kind="point", label="选择爆炸中心"),
            dict(
                id="slot", kind="integer", label="选择法术位环阶", minimum=3, maximum=9
            ),
        ],
        triggers=[trigger()],
        programs=[
            dict(
                trigger="use",
                costs=[
                    cost("action"),
                    cost(
                        "spell_slot",
                        resource_id="spellcasting.slots",
                        rank=r("choice.slot"),
                    ),
                ],
                target=dict(
                    entity="area",
                    selection="all_eligible",
                    minimum=0,
                    maximum=c(100),
                    range_ft=c(150),
                    area=dict(
                        shape="sphere",
                        origin="point",
                        point_parameter="center",
                        radius_ft=20,
                    ),
                ),
                steps=[
                    dict(
                        id="blast",
                        type="roll",
                        count=op("add", c(8), op("subtract", r("choice.slot"), c(3))),
                        sides=6,
                        sharing="per_cast",
                    ),
                    dict(
                        id="targets",
                        type="for_each_target",
                        steps=[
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
                                id="save_branch",
                                type="branch",
                                condition=r("roll.save.success"),
                                then=[
                                    dict(
                                        id="half",
                                        type="damage",
                                        subject="target",
                                        damage_type="fire",
                                        amount=op(
                                            "floor",
                                            op("divide", r("roll.blast.total"), c(2)),
                                        ),
                                        tags=["spell"],
                                    )
                                ],
                                otherwise=[
                                    dict(
                                        id="full",
                                        type="damage",
                                        subject="target",
                                        damage_type="fire",
                                        amount=r("roll.blast.total"),
                                        tags=["spell"],
                                    )
                                ],
                            ),
                        ],
                    ),
                ],
            )
        ],
    )
    slots = dict(
        id="spellcasting.slots",
        name="施法法术位",
        kind="spell_slots",
        slot_table=r("actor.spellcasting.slot_table"),
        recoveries=[dict(event="long_rest", mode="fill")],
    )
    bless = dict(
        id="spell.bless",
        kind="spell",
        name="祝福术",
        level=1,
        school="enchantment",
        classes=["cleric", "paladin"],
        components=dict(
            verbal=True, somatic=True, material=True, focus_substitution=True
        ),
        provenance=provenance("spell:bless"),
        parameters=[
            dict(id="targets", kind="actor", label="选择目标", minimum=1, maximum=3)
        ],
        triggers=[trigger()],
        external_mechanisms=["spellcasting_scaling"],
        programs=[
            dict(
                trigger="use",
                costs=[
                    cost("action"),
                    cost("spell_slot", resource_id="spellcasting.slots", rank=c(1)),
                ],
                target=dict(
                    entity="creature", parameter="targets", range_ft=c(30), maximum=c(3)
                ),
                duration=dict(
                    kind="rounds",
                    amount=c(10),
                    tick="owner_turn_end",
                    concentration=True,
                ),
                stacking=dict(
                    group="spell.bless",
                    policy="no_stack",
                    identity=["definition_id", "target_id"],
                    on_conflict="suppress",
                ),
                steps=[
                    dict(
                        id="each",
                        type="for_each_target",
                        steps=[
                            dict(
                                id="attack_bonus",
                                type="modifier",
                                subject="target",
                                statistic="attack",
                                operation="add",
                                dice=dict(
                                    count=c(1),
                                    sides=4,
                                    roll_when="each_qualifying_event",
                                ),
                                stage="pre_roll",
                            ),
                            dict(
                                id="save_bonus",
                                type="modifier",
                                subject="target",
                                statistic="save",
                                operation="add",
                                dice=dict(
                                    count=c(1),
                                    sides=4,
                                    roll_when="each_qualifying_event",
                                ),
                                stage="pre_roll",
                            ),
                        ],
                    )
                ],
            )
        ],
    )
    portent = dict(
        id="feature.diviner.portent",
        kind="feature",
        name="预兆（扩展需求样例）",
        class_id="wizard",
        subclass_id="diviner",
        minimum_class_level=3,
        provenance=provenance("feature:diviner-3-portent"),
        external_mechanisms=["decision_windows", "stored_rolls"],
        triggers=[
            trigger(
                "check_declared",
                phase="before",
                optional=True,
                information="before_roll",
                window="interrupt",
            )
        ],
        programs=[
            dict(
                trigger="check_declared",
                target=self_target(),
                steps=[
                    dict(
                        id="pending_design",
                        type="adjudicate",
                        reason="需要长休预存骰池、可见目标及掷骰前结果替换的选择窗口；本例不是可执行预兆。",
                        required_mechanisms=["decision_windows", "stored_rolls"],
                    )
                ],
            )
        ],
    )
    return {
        "feature": pack("template.feature", [wind], [wind_pool]),
        "action": pack("template.action", [dash]),
        "feat": pack("template.feat", [feat]),
        "subclass": pack("template.subclass", [subclass], imports=subclass_imports),
        "spell": pack("template.spell", [fireball], [slots]),
        "advanced": pack("examples.advanced", [bless, portent], [slots]),
    }


def build(check=False):
    outputs = {
        DEST
        / "rule-pack.schema.json": dict(
            RulePack.model_json_schema(),
            **{
                "$schema": "https://json-schema.org/draft/2020-12/schema",
                "$id": "urn:ai-gm:rule-pack:0.1.0",
            }
        )
    }
    for name, raw in examples().items():
        inspect_pack(raw)
        outputs[
            DEST
            / (
                "examples/advanced.json"
                if name == "advanced"
                else "templates/" + name + ".json"
            )
        ] = raw
    for path, raw in outputs.items():
        text = json.dumps(raw, ensure_ascii=False, indent=2) + "\n"
        if check:
            if not path.exists() or path.read_text() != text:
                raise ValueError(
                    "Generated file differs: " + str(path.relative_to(ROOT))
                )
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
    return len(outputs)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    print(json.dumps(dict(files=build(args.check), execution_ready=False)))
