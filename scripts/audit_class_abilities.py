"""Write factual execution coverage, without duplicating source rule prose."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import rules_content, class_abilities

entries = []
for entry in rules_content.find("feature"):
    if entry.get("class_id") not in ("fighter", "cleric", "wizard"):
        continue
    entries.append(
        dict(
            id=entry["id"],
            name=entry["name"],
            english_name=entry["english_name"],
            class_id=entry["class_id"],
            subclass_id=entry.get("subclass_id"),
            level=entry["level"],
            **class_abilities.coverage(entry)
        )
    )
counts = {
    state: sum(e["state"] == state for e in entries)
    for state in ("executable", "partial", "reference")
}
path = Path(__file__).resolve().parents[1] / "docs/examples/class-ability-coverage.json"
path.write_text(
    json.dumps(
        dict(scope=["fighter", "cleric", "wizard"], counts=counts, entries=entries),
        ensure_ascii=False,
        indent=2,
    )
    + "\n"
)
print(json.dumps(counts, ensure_ascii=False))
