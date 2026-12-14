"""Export mechanical data without the private rulebook descriptions."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "rules/dnd2024"


def export(source):
    result = dict(version=source["version"], report={"counts": source["report"]["counts"]}, entries=[])
    for raw in source["entries"]:
        entry = raw.copy()
        if not str(entry["source"].get("file", "")).startswith("SRD_CC_v5.2.1.pdf"):
            entry["text"] = ""
            entry.pop("header", None)
            if entry["kind"] == "spell":
                fields = []
                for label, key in (("施法时间", "casting_time_zh"), ("施法距离", "range_zh"),
                                   ("法术成分", "components_zh"), ("持续时间", "duration_zh")):
                    value = (entry.get(key) or "").split("\n")[0]
                    if len(value) > 80:
                        value = value.split("，")[0][:40]
                    entry[key] = value
                    fields.append(f"**{label}:** {value}")
                entry["text"] = "\n".join(fields)
        result["entries"].append(entry)
    return result


if __name__ == "__main__":
    source = json.loads((ROOT / "content.json").read_text(encoding="utf-8"))
    (ROOT / "content.public.json").write_text(
        json.dumps(export(source), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
