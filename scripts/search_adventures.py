"""Offline GM research search. No model calls, game imports, or runtime writes."""
import argparse
import json
from pathlib import Path
import re
import sqlite3

ROOT = Path(__file__).resolve().parents[1] / "adventures"


def search(query, adventure=None, limit=5, root=ROOT):
    query = query.strip()
    if not query or not 1 <= limit <= 50:
        raise ValueError("Use a nonempty query and a limit between 1 and 50")
    # mode=ro: browsing can never create an empty index or modify existing data.
    with sqlite3.connect((root / 'search.sqlite3').resolve().as_uri() + '?mode=ro', uri=True) as db:
        where, params = (" AND adventure_id=?", [adventure]) if adventure else ("", [])
        # Chinese aliases and literal phrases work without a Chinese tokenizer.
        literal = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        rows = db.execute("SELECT id, data FROM documents WHERE (body LIKE ? ESCAPE '\\' OR title LIKE ? ESCAPE '\\')" + where + " ORDER BY CASE kind WHEN 'editorial_index' THEN 0 ELSE 1 END, id LIMIT ?", [literal, literal, *params, limit]).fetchall()
        hits = dict(rows)
        # Expand a matched bilingual entity into its English name for source hits.
        expansions = [json.loads(data)["name_en"] for _, data in rows if json.loads(data)["kind"] == "editorial_index"]
        terms = re.findall(r"[^\W_]+", query, re.UNICODE)
        expressions = [' AND '.join('"' + t + '"' for t in terms)] if terms else []
        expressions += ['"' + name.replace('"', '""') + '"' for name in expansions]
        for expression in expressions:
            rows = db.execute("SELECT d.id, d.data FROM documents_fts JOIN documents d ON d.id=documents_fts.id WHERE documents_fts MATCH ?" + (" AND d.adventure_id=?" if adventure else "") + " ORDER BY bm25(documents_fts), d.id LIMIT ?", [expression, *params, limit]).fetchall()
            for key, data in rows:
                hits.setdefault(key, data)
        results = []
        for data in list(hits.values())[:limit]:
            item = json.loads(data)
            body = item.get("text", item.get("summary_zh", ""))
            at = body.casefold().find(query.casefold())
            start = max(0, at - 100) if at >= 0 else 0
            result = {k: item[k] for k in ("id", "adventure_id", "kind", "audience")}
            result.update(title=item.get("name_zh", item.get("title")), snippet=body[start:start+900],
                          source_refs=item.get("source_refs", [{"source_id": item.get("source_id"), "locator": item.get("locator"), "segment_id": item.get("segment_id")}]))
            results.append(result)
        return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query")
    parser.add_argument("--adventure")
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    print(json.dumps(search(args.query, args.adventure, args.limit, args.root), ensure_ascii=False, indent=2))
