"""Author the 2024 Psi Warrior. Writes definitions; tests remain deferred."""

import json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.build_rule_batch01 import feature, c, r, op, cost
from app.rule_paths import relative_path

ROOT = Path(__file__).resolve().parents[1] / "rules/dnd2024/executor/live"


def scale(rows):
    return dict(
        type="scale",
        input=r("actor.class_levels.fighter"),
        thresholds=[dict(at_least=n, value=c(v)) for n, v in rows],
        default=c(0),
    )


def number(key, label, maximum=31, required=True, window=False):
    return dict(
        id=key,
        label=label,
        kind="integer",
        minimum=0,
        maximum=maximum,
        required=required,
        **(dict(supply_at="window") if window else {}),
    )


def option(key, label, options, **extra):
    return dict(id=key, label=label, kind="option", options=options, **extra)


def recipient(many=False):
    return dict(
        id="recipients" if many else "recipient",
        kind="actor",
        label="生物目标",
        minimum=1,
        maximum=10 if many else 1,
        required=many,
    )


def coordinates(window=False):
    return [
        number("x", "落点格X", window=window, required=not window),
        number("y", "落点格Y", window=window, required=not window),
        number("height", "离地高度（尺）", 300, required=False, window=window),
    ]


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
        target=None,
        event=None,
        display=None,
        **values,
    ):
        identifier = "feature." + key
        sid = identifier + ".policy"
        spec = dict(
            id=sid,
            kind="psionic_power",
            applies_to=[identifier],
            operation=operation,
            **values,
        )
        d = feature(
            "feature:psi-warrior-" + source,
            identifier,
            [dict(id="resolve_power", type="psionic_power", spec_id=sid)],
            mechanics=[spec],
            passive=passive,
            parameters=list(parameters),
            costs=list(costs),
            target=target,
            display_name=display,
        )
        if passive:
            d["definition"]["programs"][0]["duration"] = dict(kind="permanent")
        if any(v["kind"] == "action" for v in costs):
            d["definition"]["tags"] = ["magic"]
        if event:
            d["definition"]["triggers"] = [dict(id="use", **event)]
            d["binding"]["op"] = "event"
        elif not passive:
            d["binding"]["combat_only"] = True
        out[relative_path(d)] = d
        return d

    add(
        "3-psionic-power",
        "psionic_power",
        "training",
        passive=True,
        dice_sides=scale([(3, 6), (5, 8), (11, 10), (17, 12)]),
    )
    add(
        "3-protective-field",
        "protective_field",
        "protective_field",
        costs=[cost("reaction"), cost("resource", resource="psi.energy")],
        event=dict(
            event="damage_incoming",
            phase="before",
            subject="any",
            optional=True,
            priority=20,
        ),
    )
    add(
        "3-psionic-strike",
        "psionic_strike",
        "psionic_strike",
        costs=[cost("resource", resource="psi.energy")],
        event=dict(
            event="weapon_damage_dealt",
            subject="owner",
            optional=True,
            limit=dict(count=1, scope="owner_turn"),
        ),
    )
    movement_params = [
        option("mode", "目标种类", ["creature", "object"]),
        recipient(),
        option("object_interaction", "物件操作", ["move", "take", "give"]),
        dict(id="object_id", kind="text", label="已登记物件", required=False),
        *coordinates(),
    ]
    d = add(
        "3-telekinetic-movement",
        "telekinetic_movement",
        "telekinetic_movement",
        parameters=movement_params,
        costs=[cost("action")],
        recharge_id="psi.movement",
    )
    d["binding"]["target_ui"] = "optional"
    add(
        "3-telekinetic-movement",
        "reset_telekinetic_movement",
        "reset",
        recharge_id="psi.movement",
        display="重置念力控物",
    )
    add(
        "7-psi-powered-leap",
        "psi_powered_leap",
        "psi_powered_leap",
        costs=[cost("bonus")],
        recharge_id="psi.leap",
    )
    add(
        "7-psi-powered-leap",
        "psi_fly_move",
        "fly_move",
        parameters=coordinates(),
        display="灵力跃动：飞行移动",
    )
    add(
        "7-telekinetic-thrust",
        "telekinetic_thrust",
        "telekinetic_thrust",
        parameters=[
            option("effect", "豁免失败后的效果", ["prone", "move"], supply_at="window"),
            *coordinates(window=True),
        ],
        event=dict(event="psionic_strike_dealt", subject="owner", optional=True),
    )
    add("7-telekinetic-adept", "telekinetic_adept", "training", passive=True)
    add(
        "10-guarded-mind",
        "guarded_mind_training",
        "training",
        passive=True,
        psychic_resistance=True,
    )
    d = add(
        "10-guarded-mind",
        "guarded_mind",
        "guarded_mind",
        costs=[cost("resource", resource="psi.energy")],
        event=dict(
            event="turn_start", subject="owner", optional=True, allow_incapacitated=True
        ),
    )
    d["definition"]["programs"][0]["target"]["life_states"] = ["alive", "zero_hp"]
    d = add(
        "15-bulwark-of-force",
        "bulwark_of_force",
        "bulwark_of_force",
        parameters=[recipient(True)],
        costs=[cost("bonus")],
        target=dict(
            entity="creature",
            parameter="recipients",
            range_ft=c(30),
            life_states=["alive", "zero_hp"],
            maximum=op(
                "max",
                c(1),
                op(
                    "subtract",
                    op("floor", op("divide", r("actor.abilities.int"), c(2))),
                    c(5),
                ),
            ),
        ),
        recharge_id="psi.bulwark",
    )
    d["binding"]["target_ui"] = "multiple"
    add(
        "15-bulwark-of-force",
        "reset_bulwark",
        "reset",
        recharge_id="psi.bulwark",
        display="重置力场壁垒",
    )
    add(
        "18-telekinetic-master",
        "telekinetic_master_training",
        "training",
        passive=True,
        always_prepared=["telekinesis"],
    )
    for key, operation, name in [
        ("telekinetic_master", "telekinetic_master", "念力宗师：施展心灵遥控"),
        ("telekinetic_control", "telekinetic_control", "心灵遥控：持续操纵"),
    ]:
        d = add(
            "18-telekinetic-master",
            key,
            operation,
            parameters=[
                option("mode", "目标种类", ["creature", "object"]),
                recipient(),
                option(
                    "object_interaction", "物件操作", ["move", "open", "close", "pour"]
                ),
                dict(id="object_id", kind="text", label="已登记物件", required=False),
                *coordinates(),
            ],
            costs=[cost("action")],
            range_ft=60,
            display=name,
            **(
                dict(recharge_id="psi.telekinesis")
                if key == "telekinetic_master"
                else {}
            ),
        )
        d["binding"]["target_ui"] = "optional"
    d = add(
        "18-telekinetic-master",
        "telekinetic_attack",
        "telekinetic_attack",
        parameters=[
            recipient(),
            dict(id="weapon", kind="text", label="使用武器"),
        ],
        costs=[cost("bonus")],
        range_ft=600,
        display="念力宗师：附赠武器攻击",
    )
    d["binding"]["target_ui"] = "optional"
    add(
        "18-telekinetic-master",
        "reset_telekinesis",
        "reset",
        recharge_id="psi.telekinesis",
        display="重置心灵遥控",
    )
    groups = {}
    for doc in out.values():
        groups.setdefault(doc["source_entry"], []).append(doc["definition"]["id"])
    for doc in out.values():
        doc["binding"]["source_group"] = groups[doc["source_entry"]]
    adept = [
        "feature.psi_powered_leap",
        "feature.psi_fly_move",
        "feature.telekinetic_thrust",
        "feature.telekinetic_adept",
    ]
    out["fighter/psi-warrior/telekinetic-adept.rule.json"]["binding"][
        "source_group"
    ] = adept
    out["fighter/psi-warrior/psionic-power.rule.json"]["binding"]["source_group"] = [
        "feature.psionic_power",
        "feature.protective_field",
        "feature.psionic_strike",
        "feature.telekinetic_movement",
        "feature.reset_telekinetic_movement",
    ]
    return out


def main():
    docs = documents()
    for name, d in docs.items():
        p = ROOT / "rules" / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n")
    p = ROOT / "common.json"
    raw = json.loads(p.read_text())
    wanted = {
        "psi.energy": dict(
            name="灵能骰",
            maximum=scale([(3, 4), (5, 6), (9, 8), (13, 10), (17, 12)]),
            recoveries=[
                dict(event="short_rest", mode="add", amount=c(1)),
                dict(event="long_rest", mode="fill"),
            ],
        ),
        **{
            key: dict(
                name=name,
                maximum=c(1),
                recoveries=[dict(event=e, mode="fill") for e in events],
            )
            for key, name, events in [
                ("psi.movement", "念力控物使用权", ["short_rest", "long_rest"]),
                ("psi.leap", "灵力跃动使用权", ["short_rest", "long_rest"]),
                ("psi.bulwark", "力场壁垒使用权", ["long_rest"]),
                ("psi.telekinesis", "心灵遥控使用权", ["long_rest"]),
            ]
        },
    }
    raw["resources"] = [r for r in raw["resources"] if r["id"] not in wanted]
    for key, data in wanted.items():
        raw["resources"].append(dict(id=key, kind="counter", **data))
        raw["resource_bindings"][key] = dict(
            kind="counter",
            key={
                "psi.energy": "psi_energy",
                "psi.movement": "psi_movement",
                "psi.leap": "psi_leap",
                "psi.bulwark": "psi_bulwark",
                "psi.telekinesis": "psi_telekinesis",
            }[key],
        )
    p.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n")
    print(f"Authored {len(docs)} Psi Warrior definitions; no tests run.")


if __name__ == "__main__":
    main()
