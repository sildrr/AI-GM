"""Write the complete XPHB Battle Master catalogue. No test/validation runner."""

import json, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.build_rule_batch01 import feature, c, r, cost
from app.rule_paths import relative_path
from app.battle_master_catalog import MANEUVERS

ROOT = Path(__file__).resolve().parents[1] / "rules/dnd2024/executor/live"


def scale(rows):
    return dict(
        type="scale",
        input=r("actor.class_levels.fighter"),
        thresholds=[dict(at_least=n, value=c(v)) for n, v in rows],
        default=c(0),
    )


def actor():
    return dict(id="recipient", kind="actor", label="目标生物", minimum=1, maximum=1)


def documents():
    out = {}

    def add(
        source,
        key,
        operation,
        *,
        passive=False,
        parameters=(),
        costs=(),
        name=None,
        **fields,
    ):
        identifier = "feature." + key
        sid = identifier + ".policy"
        d = feature(
            source,
            identifier,
            [dict(id="execute_maneuver", type="battle_maneuver", spec_id=sid)],
            mechanics=[
                dict(
                    id=sid,
                    kind="battle_maneuver",
                    applies_to=[identifier],
                    operation=operation,
                    **fields,
                )
            ],
            passive=passive,
            parameters=list(parameters),
            costs=list(costs),
            display_name=name,
        )
        if passive:
            d["definition"]["programs"][0]["duration"] = dict(kind="permanent")
        else:
            d["binding"]["combat_only"] = True
        out[relative_path(d)] = d
        return d

    add(
        "feature:battle-master-3-combat-superiority",
        "combat_superiority",
        "training",
        passive=True,
        dice_sides=c(8),
    )
    add(
        "feature:battle-master-3-student-of-war",
        "student_of_war",
        "training",
        passive=True,
        student_of_war=True,
    )
    add(
        "feature:battle-master-10-improved-combat-superiority",
        "improved_combat_superiority",
        "training",
        passive=True,
        dice_sides=c(10),
    )
    add(
        "feature:battle-master-15-relentless",
        "relentless",
        "training",
        passive=True,
        relentless=True,
    )
    add(
        "feature:battle-master-18-ultimate-combat-superiority",
        "ultimate_combat_superiority",
        "training",
        passive=True,
        dice_sides=c(12),
    )
    for key, operation, name in [
        ("know_your_enemy", "know_your_enemy", "料敌机先"),
        ("reset_know_your_enemy", "reset_know_your_enemy", "重置料敌机先"),
    ]:
        d = add(
            "feature:battle-master-7-know-your-enemy",
            key,
            operation,
            parameters=[actor()] if key == "know_your_enemy" else [],
            costs=[cost("bonus")] if key == "know_your_enemy" else [],
            name=name,
        )
        if key == "know_your_enemy":
            d["definition"]["programs"][0]["target"] = dict(
                entity="creature",
                parameter="recipient",
                relation="other",
                range_ft=c(30),
                requires_sight=True,
            )
            d["binding"]["target_ui"] = "single"
        d["binding"]["source_group"] = [
            "feature.know_your_enemy",
            "feature.reset_know_your_enemy",
        ]
    for key, (name, english, kind) in MANEUVERS.items():
        params = (
            [actor()]
            if key
            in {"bait_and_switch", "commanders_strike", "rally", "feinting_attack"}
            else []
        )
        if key == "maneuvering_attack":
            params.append(
                dict(
                    id="destination",
                    kind="point",
                    label="伙伴移动落点",
                    supply_at="window",
                    required=False,
                )
            )
        costs = (
            [cost("bonus")]
            if key in {"evasive_footwork", "feinting_attack", "lunging_attack", "rally"}
            else []
        )
        d = add(
            "feature:battle-master-3-combat-superiority",
            "maneuver_" + key,
            "maneuver",
            maneuver=key,
            parameters=params,
            costs=costs,
            name=name,
        )
        slug = re.sub("[^a-z0-9]+", "-", english.lower().replace("’", "'")).strip("-")
        d["source_entry"] = "feature:wiki-option-" + slug
        # Optional-feature source entries have no class metadata; bind execution explicitly.
        d["definition"].update(
            class_id="fighter", subclass_id="battle-master", minimum_class_level=3
        )
        if kind != "active":
            d["binding"].update(op="maneuver")
            d["binding"].pop("combat_only", None)
            d["definition"]["triggers"] = [
                dict(
                    id="use",
                    event={
                        "check": "check_declared",
                        "hit": "attack_hit",
                        "miss": "attack_miss",
                        "damage": "damage_incoming",
                    }[kind],
                    phase="before" if kind in {"check", "damage"} else "after",
                )
            ]
        elif params:
            d["binding"]["target_ui"] = "optional"
        if key == "bait_and_switch":
            d["binding"][
                "description"
            ] = "自己回合中，消耗至少5尺移动力及一枚卓越骰，与5尺内自愿且未失能的生物换位；选择一人获得AC加值。"
        if key == "commanders_strike":
            d["binding"][
                "description"
            ] = "替换攻击动作中的一次攻击，耗一枚卓越骰；伙伴自主选择用反应发动一次武器或徒手攻击，不额外消耗附赠动作。"
        if key == "rally":
            d["binding"][
                "description"
            ] = "附赠动作，30尺内能看见你或听到你的伙伴获得卓越骰+战士等级一半（向下取整）的临时HP。"
        out[relative_path(d)] = d
    d = add(
        "feature:battle-master-3-maneuver-options",
        "maneuver_options",
        "training",
        passive=True,
    )
    d["binding"]["source_group"] = ["feature.maneuver_" + key for key in MANEUVERS] + [
        "feature.maneuver_options"
    ]
    out["fighter/battle-master/combat-superiority.rule.json"]["binding"][
        "source_group"
    ] = ["feature.combat_superiority"] + [
        "feature.maneuver_" + key for key in MANEUVERS
    ]
    return out


def main():
    docs = documents()
    for path, d in docs.items():
        target = ROOT / "rules" / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n")
    p = ROOT / "common.json"
    data = json.loads(p.read_text())
    data["resources"] = [
        s
        for s in data["resources"]
        if s["id"] not in {"battle.superiority", "battle.knowledge"}
    ]
    data["resources"] += [
        dict(
            id="battle.superiority",
            name="卓越骰",
            kind="counter",
            maximum=scale([(3, 4), (7, 5), (15, 6)]),
            recoveries=[
                dict(event=e, mode="fill") for e in ("short_rest", "long_rest")
            ],
        ),
        dict(
            id="battle.knowledge",
            name="料敌机先使用权",
            kind="counter",
            maximum=c(1),
            recoveries=[dict(event="long_rest", mode="fill")],
        ),
    ]
    data["resource_bindings"].update(
        {
            "battle.superiority": dict(kind="counter", key="superiority"),
            "battle.knowledge": dict(kind="counter", key="know_your_enemy"),
        }
    )
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    print(
        f"Authored {len(docs)} Battle Master definitions including 20 XPHB maneuvers. Tests deferred."
    )


if __name__ == "__main__":
    main()
