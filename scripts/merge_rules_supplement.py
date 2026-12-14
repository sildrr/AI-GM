"""Merge supplemental rule facts while preserving existing canonical IDs and prose."""

import copy


def merge(entries, supplement):
    output = {e["id"]: copy.deepcopy(e) for e in entries}
    intro_redirect = {
        e["id"]: "subclass:" + e["subclass_id"]
        for e in supplement["entries"]
        if e.get("intro")
    }
    for incoming in supplement["entries"]:
        if incoming.get("intro"):
            continue
        e = copy.deepcopy(incoming)
        e["related_entries"] = list(
            dict.fromkeys(
                intro_redirect.get(k, k) for k in e.get("related_entries", [])
            )
        )
        old = output.get(e["id"])
        if old:
            if old["kind"] != e["kind"]:
                raise ValueError("Supplement kind mismatch")
            if e["source"] != old["source"]:
                old.setdefault("source_refs", [])
                if e["source"] not in old["source_refs"]:
                    old["source_refs"].append(e["source"])
            old["related_entries"] = list(
                dict.fromkeys(
                    old.get("related_entries", []) + e.get("related_entries", [])
                )
            )
            for key in [
                "additional_spells",
                "optional_progression",
                "caster_progression",
                "rule_facts",
            ]:
                if key in e:
                    old[key] = e[key]
        else:
            output[e["id"]] = e
    for e in output.values():
        for target in e.get("related_entries", []):
            if target not in output:
                raise ValueError("Missing supplemental rule reference: " + target)
    return list(output.values())
