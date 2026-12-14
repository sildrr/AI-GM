"""Reviewed fighter core policies and optional reactions, D&D 2024."""

import argparse, json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.build_rule_batch01 import feature, c, r, op, cost
from app.rule_paths import relative_path

ROOT = Path(__file__).resolve().parents[1] / "rules/dnd2024/executor/live/rules"


def scale(rows):
    return dict(
        type="scale",
        input=r("actor.class_levels.fighter"),
        thresholds=[dict(at_least=n, value=c(v)) for n, v in rows],
        default=c(0),
    )


def documents():
    out = {}
    policies = [
        (
            "weapon-mastery",
            1,
            dict(mastery_limit=scale([(1, 3), (4, 4), (10, 5), (16, 6)])),
        ),
        ("extra-attack", 5, dict(attack_count=c(2))),
        ("two-extra-attacks", 11, dict(attack_count=c(3))),
        ("three-extra-attacks", 20, dict(attack_count=c(4))),
        ("tactical-master", 9, dict(mastery_replacements=["push", "sap", "slow"])),
        ("studied-attacks", 13, dict(miss_advantage=True)),
    ]
    for key, level, values in policies:
        identifier = "feature." + key.replace("-", "_")
        sid = identifier + ".policy"
        doc = feature(
            f"feature:fighter-{level}-{key}",
            identifier,
            [dict(id="install", type="apply_martial_training", spec_id=sid)],
            mechanics=[
                dict(id=sid, kind="martial_training", applies_to=[identifier], **values)
            ],
            duration=dict(kind="permanent"),
            passive=True,
        )
        if key == "weapon-mastery":
            doc["binding"]["source_complete"] = False
        out[relative_path(doc)] = doc
    doc = feature(
        "feature:fighter-9-indomitable",
        "feature.indomitable",
        [
            dict(
                id="retry",
                type="reroll",
                roll_reference=r("event.roll.handle"),
                use="new",
                add=r("actor.class_levels.fighter"),
            )
        ],
        costs=[cost("resource", resource="fighter.indomitable")],
    )
    doc["binding"].update(op="event", key="indomitable")
    doc["definition"]["triggers"] = [
        dict(
            id="use",
            event="save_failed",
            allow_incapacitated=True,
            subject="owner",
            optional=True,
            information="after_result",
        )
    ]
    doc["definition"]["programs"][0]["target"]["life_states"] = ["alive", "zero_hp"]
    out[relative_path(doc)] = doc
    doc = feature(
        "feature:fighter-5-tactical-shift",
        "feature.tactical_shift",
        [
            dict(
                id="shift",
                type="move",
                subject="actor",
                mode="walk",
                distance_ft=op("divide", r("actor.speed.current"), c(2)),
                destination_parameter="destination",
                provokes_opportunity=False,
                uses_movement_budget=False,
            )
        ],
        parameters=[
            dict(
                id="destination",
                kind="point",
                label="战术转进落点（坐标）",
                supply_at="window",
            )
        ],
    )
    doc["binding"].update(op="event", key="tactical_shift")
    doc["definition"]["triggers"] = [
        dict(
            id="use",
            event="feature_used",
            subject="owner",
            optional=True,
            conditions=[
                op("eq", r("event.feature_id"), c("feature.second_wind")),
                op("gt", r("actor.speed.current"), c(0)),
            ],
        )
    ]
    out[relative_path(doc)] = doc
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    for path, doc in documents().items():
        target = ROOT / path
        data = json.dumps(doc, ensure_ascii=False, indent=2) + "\n"
        if args.check:
            if not target.exists() or target.read_text() != data:
                raise SystemExit("Generated file differs: " + path)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(data)
    print(json.dumps(dict(definitions=len(documents()), check=args.check)))


if __name__ == "__main__":
    main()
