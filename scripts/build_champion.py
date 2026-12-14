"""Author Champion rules from the locally available SRD 5.2.1, page 49.

Writes content only. Integration testing is deferred until all four fighter subclasses.
"""

import json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.build_rule_batch01 import feature, c, r, op
from app.rule_paths import relative_path

ROOT = Path(__file__).resolve().parents[1] / "rules/dnd2024/executor/live/rules"


def documents():
    result = {}
    policies = [
        (3, "improved-critical", dict(weapon_critical_threshold=19)),
        (
            3,
            "remarkable-athlete",
            dict(initiative_advantage=True, strength_athletics_advantage=True),
        ),
        (7, "additional-fighting-style", dict(additional_fighting_styles=1)),
        (10, "heroic-warrior", dict(turn_start_inspiration=True)),
        (15, "superior-critical", dict(weapon_critical_threshold=18)),
        (
            18,
            "survivor",
            dict(
                death_save_advantage=True,
                death_save_restore_threshold=18,
                bloodied_turn_start_healing=op(
                    "max", c(0), op("add", c(5), r("actor.con_mod"))
                ),
            ),
        ),
    ]
    for level, key, values in policies:
        identifier = "feature." + key.replace("-", "_")
        sid = identifier + ".policy"
        doc = feature(
            f"feature:champion-{level}-{key}",
            identifier,
            [dict(id="install", type="apply_martial_training", spec_id=sid)],
            mechanics=[
                dict(id=sid, kind="martial_training", applies_to=[identifier], **values)
            ],
            duration=dict(kind="permanent"),
            passive=True,
        )
        if key == "remarkable-athlete":
            doc["binding"]["source_group"] = [
                identifier,
                "feature.remarkable_athlete_movement",
            ]
        result[relative_path(doc)] = doc
    doc = feature(
        "feature:champion-3-remarkable-athlete",
        "feature.remarkable_athlete_movement",
        [
            dict(
                id="move",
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
                label="重击后移动落点",
                supply_at="window",
            )
        ],
        display_name="运动健将：重击后移动",
    )
    doc["binding"].update(
        op="event",
        key="remarkable_athlete_movement",
        combat_only=True,
        source_group=[
            "feature.remarkable_athlete",
            "feature.remarkable_athlete_movement",
        ],
    )
    doc["definition"]["triggers"] = [
        dict(
            id="use",
            event="critical_hit",
            subject="owner",
            optional=True,
            conditions=[
                op("gt", r("actor.speed.current"), c(0)),
                op("eq", r("event.map_combat"), c(True)),
            ],
        )
    ]
    result[relative_path(doc)] = doc
    return result


def main():
    for name, doc in documents().items():
        path = ROOT / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n")
    print("Authored 7 Champion definitions; tests deferred.")


if __name__ == "__main__":
    main()
