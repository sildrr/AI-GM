"""Reviewed 2024 fighting styles, authored as passive weapon policies and an event."""

import argparse, json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.build_rule_batch01 import feature, c, r, op, program
from app.rule_paths import relative_path

ROOT = Path(__file__).resolve().parents[1] / "rules/dnd2024/executor/live/rules"


def documents():
    policies = {
        "archery": dict(selector=dict(category="ranged_weapon"), attack_bonus=c(2)),
        "dueling": dict(
            selector=dict(category="melee_weapon", hands="one", no_other_weapon=True),
            damage_bonus=c(2),
        ),
        "great-weapon-fighting": dict(
            selector=dict(category="melee_weapon", hands="two"), damage_die_floor=3
        ),
        "thrown-weapon-fighting": dict(
            selector=dict(ranged_attack=True, properties=["thrown"]), damage_bonus=c(2)
        ),
        "two-weapon-fighting": dict(
            selector=dict(category="light_extra"), add_light_ability=True
        ),
        "unarmed-fighting": dict(
            selector=dict(category="unarmed"), unarmed_die=6, empty_hands_die=8
        ),
        "protection": dict(
            selector={}, reaction="protection", reaction_requires="shield"
        ),
        "interception": dict(
            selector={},
            reaction="interception",
            reaction_requires="shield_or_weapon",
            reduction_sides=10,
            reduction_bonus=r("actor.proficiency"),
        ),
    }
    result = {}
    for key, values in policies.items():
        identifier = "feat." + key.replace("-", "_")
        spec = dict(
            id=identifier + ".policy",
            kind="combat_style",
            applies_to=[identifier],
            **values
        )
        doc = feature(
            "feat:" + key,
            identifier,
            [dict(id="install", type="apply_combat_style", spec_id=spec["id"])],
            mechanics=[spec],
            duration=dict(kind="permanent"),
            passive=True,
        )
        if key == "unarmed-fighting":
            doc["binding"]["source_group"] = [
                identifier,
                "feat.unarmed_fighting_grapple",
            ]
        result[relative_path(doc)] = doc
    identifier = "feat.unarmed_fighting_grapple"
    doc = feature(
        "feat:unarmed-fighting",
        identifier,
        [
            dict(id="damage_roll", type="roll", count=c(1), sides=4, add=c(0)),
            dict(
                id="damage",
                type="damage",
                subject="target",
                amount=r("roll.damage_roll.total"),
                damage_type="bludgeoning",
            ),
        ],
        parameters=[
            dict(
                id="target",
                kind="actor",
                label="因你受擒的生物",
                minimum=1,
                maximum=1,
                supply_at="window",
            )
        ],
        target=dict(
            entity="creature",
            parameter="target",
            relation="other",
            range_ft=c(5),
            predicates=[op("contains", r("target.grapple_sources"), r("actor.id"))],
        ),
        display_name="徒手战斗·擒抱伤害",
    )
    doc["definition"]["triggers"] = [
        dict(
            id="use",
            event="turn_start",
            subject="owner",
            phase="after",
            optional=True,
            limit=dict(count=1, scope="turn"),
            information="public_event",
            conditions=[op("gt", op("count", r("actor.grappled_targets")), c(0))],
        )
    ]
    doc["binding"].update(
        op="event", source_group=["feat.unarmed_fighting", identifier]
    )
    result[relative_path(doc)] = doc
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    for name, doc in documents().items():
        p = ROOT / name
        value = json.dumps(doc, ensure_ascii=False, indent=2) + "\n"
        if args.check:
            if not p.exists() or p.read_text() != value:
                raise SystemExit("Outdated fighting style: " + name)
        else:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(value)
    print(json.dumps(dict(definitions=len(documents()), check=args.check)))
