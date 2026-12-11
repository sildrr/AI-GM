"""Canonical authoring paths; stable rule IDs never depend on file location."""

from pathlib import PurePosixPath


def relative_path(document):
    definition = document["definition"]
    key = definition["id"].split(".", 1)[-1].replace("_", "-")
    kind = definition["kind"]
    if kind == "spell":
        folder = "shared/spells"
    elif kind == "action":
        folder = "shared/actions"
    elif kind == "feat":
        folder = (
            "shared/fighting-styles"
            if definition.get("category") == "fighting"
            else "shared/feats"
        )
    else:
        class_id = definition.get("class_id")
        if not class_id:
            raise ValueError("职业能力缺少 class_id，不能自动归档")
        folder = class_id + "/" + (definition.get("subclass_id") or "core")
    return str(PurePosixPath(folder) / (key + ".rule.json"))
