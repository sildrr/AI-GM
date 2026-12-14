"""Inventory wizard levels 0–4, including PHB spells absent from the SRD.

The audit deliberately retains utility spells as candidates until individually
reviewed: lack of a damage roll does not mean lack of a combat use.
"""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import dnd_catalog, rules_content
from app.rule_library import library


def report():
    lib = library()
    entries = rules_content.entries()
    rows = []
    for spell in dnd_catalog.spells():
        if spell["level"] > 4:
            continue
        source = entries.get("spell:" + spell["id"], {})
        classes = re.search(r"\*\*职业[:：]\*\*([^\n]+)", source.get("text", ""))
        if "wizard" not in spell.get("classes", []) and not (classes and "法师" in classes[1]):
            continue
        identifier = lib.alias("cast", spell["id"])
        ready = bool(identifier and lib.status[identifier]["execution_ready"])
        complete = bool(identifier and lib.bindings[identifier].get("source_complete"))
        rows.append(dict(
            spell=spell["id"], name=spell.get("name_zh") or spell["name"], level=spell["level"],
            source_entry=source.get("id"), definition_id=identifier,
            state="source_complete" if ready and complete else "partial" if ready else "missing",
        ))
    rows.sort(key=lambda row: (row["level"], row["spell"]))
    return dict(
        scope="Wizard levels 0–4; all utility spells retained pending combat-use review; aliases may overlap",
        total_candidates=len(rows),
        counts={state: sum(row["state"] == state for row in rows) for state in ("source_complete", "partial", "missing")},
        spells=rows,
    )


if __name__ == "__main__":
    print(json.dumps(report(), ensure_ascii=False, indent=2))
