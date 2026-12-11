"""Shared Chinese display labels; stable protocol IDs remain unchanged."""

import json
from pathlib import Path

LABELS = json.loads(
    (Path(__file__).resolve().parents[1] / "shared/battle-labels.json").read_text()
)
SPELLS = LABELS["spells"]
ACTIONS = LABELS["actions"]


def localize_events(events):
    for event in events:
        if event.get("kind") != "rules":
            continue
        result = event.get("result") or {}
        if event.get("operation") == "action":
            action = result.get("action")
            if action in ACTIONS:
                event["text"] = event["text"].replace(
                    "执行 " + action, "执行" + ACTIONS[action]
                )
        for spell in SPELLS.values():
            event["text"] = event["text"].replace(spell["english"], spell["name"])
            if result.get("spell") == spell["english"]:
                result["spell"] = spell["name"]
