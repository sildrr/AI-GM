"""Author EK features and the reviewed 2024 wizard-list casting progression."""

import json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.build_rule_batch01 import feature, c, r, op, cost
from app.rule_paths import relative_path

ROOT = Path(__file__).resolve().parents[1] / "rules/dnd2024/executor/live/rules"


def documents():
    out = {}

    def add(
        level,
        source,
        key,
        operation,
        *,
        parameters=(),
        costs=(),
        passive=False,
        name=None,
    ):
        identifier = "feature." + key
        sid = identifier + ".policy"
        d = feature(
            f"feature:eldritch-knight-{level}-{source}",
            identifier,
            [dict(id="resolve_knight", type="eldritch_knight", spec_id=sid)],
            mechanics=[
                dict(
                    id=sid,
                    kind="eldritch_knight",
                    applies_to=[identifier],
                    operation=operation,
                )
            ],
            parameters=list(parameters),
            costs=list(costs),
            passive=passive,
            display_name=name,
        )
        if passive:
            d["definition"]["programs"][0]["duration"] = dict(kind="permanent")
        else:
            d["binding"]["combat_only"] = True
        out[relative_path(d)] = d
        return d

    d = add(3, "spellcasting", "eldritch_knight_spellcasting", "spellcasting", passive=True)
    # XPHB Eldritch Knight, p96, class-fighter.json (not the PHB rows).
    cantrips = [0,0,2,2,2,2,2,2,2,3,3,3,3,3,3,3,3,3,3,3]
    prepared = [0,0,3,4,4,4,5,6,6,7,8,8,9,10,10,11,11,11,12,13]
    slots = [[0,0,0,0],[0,0,0,0],[2,0,0,0],[3,0,0,0],[3,0,0,0],
             [3,0,0,0],[4,2,0,0],[4,2,0,0],[4,2,0,0],[4,3,0,0],
             [4,3,0,0],[4,3,0,0],[4,3,2,0],[4,3,2,0],[4,3,2,0],
             [4,3,3,0],[4,3,3,0],[4,3,3,0],[4,3,3,1],[4,3,3,1]]
    d["mechanics"][0]["spellcasting"] = dict(
        ability="int", spell_list="wizard", cantrip_replacements_per_level=1,
        prepared_replacements_per_level=1, restore_slots="long_rest",
        progression=[dict(level=i+1, cantrips=cantrips[i], prepared=prepared[i], slots=slots[i])
                     for i in range(20)],
    )
    add(3, "war-bond", "war_bond", "training", passive=True)
    d = add(
        3,
        "war-bond",
        "bond_weapon",
        "bond_weapon",
        parameters=[
            dict(id="item", kind="text", label="联结武器"),
            dict(id="replace", kind="text", label="解除旧联结", required=False),
            dict(
                id="rest", kind="option", label="仪式方式", options=["ritual", "short"]
            ),
        ],
        name="战争联结：一小时仪式",
    )
    d["binding"].pop("combat_only")
    d["binding"]["out_of_combat"] = True
    d = add(
        3,
        "war-bond",
        "summon_bonded_weapon",
        "summon_weapon",
        parameters=[
            dict(id="item", kind="text", label="召回武器"),
            dict(
                id="hand",
                kind="option",
                label="空闲手",
                options=["main_hand", "off_hand"],
            ),
        ],
        costs=[cost("bonus")],
        name="战争联结：召回武器",
    )
    d["binding"].pop("combat_only")
    for level, key, count in [(7, "war_magic", 1), (18, "improved_war_magic", 2)]:
        add(
            level,
            "war-magic" if level == 7 else "improved-war-magic",
            key,
            key,
            parameters=[
                dict(id="spell", kind="text", label="法师法术"),
                dict(
                    id="slot",
                    kind="integer",
                    label="法术位环阶",
                    minimum=1 if level == 18 else 0,
                    maximum=2 if level == 18 else 0,
                ),
                dict(
                    id="recipients",
                    kind="actor",
                    label="法术目标",
                    minimum=1,
                    maximum=20,
                    required=False,
                ),
                dict(
                    id="x",
                    kind="integer",
                    label="区域格X",
                    minimum=0,
                    maximum=31,
                    required=False,
                ),
                dict(
                    id="y",
                    kind="integer",
                    label="区域格Y",
                    minimum=0,
                    maximum=31,
                    required=False,
                ),
                dict(
                    id="spell_parameters", kind="text", label="法术选项", required=False
                ),
            ],
        )["binding"]["target_ui"] = "optional_multiple"
    add(10, "eldritch-strike", "eldritch_strike", "eldritch_strike", passive=True)
    d = add(
        15,
        "arcane-charge",
        "arcane_charge_window",
        "grant_charge",
        parameters=[
            dict(
                id="destination",
                kind="point",
                label="传送落点",
                supply_at="window",
                required=False,
            )
        ],
    )
    d["binding"]["op"] = "event"
    d["definition"]["triggers"] = [
        dict(
            id="use",
            event="feature_used",
            subject="owner",
            conditions=[op("eq", r("event.feature_id"), c("feature.action_surge"))],
        )
    ]
    add(
        15,
        "arcane-charge",
        "arcane_charge",
        "arcane_charge",
        parameters=[
            dict(id="x", kind="integer", label="传送格X", minimum=0, maximum=31),
            dict(id="y", kind="integer", label="传送格Y", minimum=0, maximum=31),
        ],
        name="奥能冲锋：稍后传送",
    )
    groups = {}
    for d in out.values():
        groups.setdefault(d["source_entry"], []).append(d["definition"]["id"])
    for d in out.values():
        d["binding"]["source_group"] = groups[d["source_entry"]]
    return out


if __name__ == "__main__":
    docs = documents()
    for path, d in docs.items():
        p = ROOT / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n")
    print(
        f"Authored {len(docs)} EK feature definitions, including spellcasting progression."
    )
