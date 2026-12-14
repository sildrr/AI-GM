"""Search saved Wiki chapter/monster/rule navigation, not unacquired full text."""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "adventures" / "wiki"


def search(query, collection=None, limit=10, include_missing=False, root=ROOT):
    terms = query.casefold().split()
    if not terms or not 1 <= limit <= 100:
        raise ValueError("Use a nonempty query and limit 1–100")
    rows = []
    for line in (root / "navigation.jsonl").read_text().splitlines():
        item = json.loads(line)
        if collection and item["collection_id"] != collection:
            continue
        if not include_missing and item["content_status"] == "redlink_in_saved_directory":
            continue
        text = " ".join([item["title"], *item["labels"], item["collection_title"]]).casefold()
        if all(term in text for term in terms):
            rows.append(item)
    rows.sort(key=lambda r: (query not in r["labels"], len(r["title"]), r["title"]))
    return rows[:limit]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query")
    parser.add_argument("--collection")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--include-missing", action="store_true")
    args = parser.parse_args()
    print(json.dumps(search(args.query, args.collection, args.limit, args.include_missing), ensure_ascii=False, indent=2))
