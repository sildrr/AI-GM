"""Read-only GM library. Raw adventure sources never enter player contexts."""

import base64
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import sqlite3

PROJECT = Path(__file__).resolve().parents[1]


def connect():
    path = index_path()
    if not path.is_file():
        raise ValueError("资料库尚未构建，请运行 python -m scripts.build_knowledge")
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)


def index_path():
    return Path(os.environ.get("GM_LIBRARY_INDEX", PROJECT / "knowledge/search.sqlite3"))


def collections():
    if not index_path().is_file():
        return []
    with connect() as database:
        return [json.loads(row[0]) for row in database.execute("SELECT data FROM collections ORDER BY id")]


def collection(slug):
    return next((item for item in collections() if item["id"] == slug), None)


# Opening levels, not the full progression range. Source: each adventure's
# introduction, or the first scenario for anthologies.
START_LEVELS = {
    "wolves-of-welton": [2, 3],
    "wild-sheep-chase": [4, 5],
    "curse-of-strahd": [1, 3],  # Appendix B: Death House takes the party from 1 to 3.
    "death-house": [1],
    "frozen-sick": [1],
    "ghosts-of-saltmarsh": [1],
    "lost-mine-of-phandelver": [1],
    "sunless-citadel": [1],
}


def adventure_matches(item, ruleset):
    return item["kind"] == "adventure" and item.get("ruleset", "dnd2024") == (ruleset or "dnd2024")


def selection(slug, ruleset="dnd2024"):
    if not slug:
        return None
    item = collection(slug)
    if not item or not adventure_matches(item, ruleset):
        raise ValueError("找不到适用于当前规则集的模组")
    return {key: item[key] for key in ("title", "edition", "opening_document")} | {"collection_id": slug}


def document(identifier, allowed=None):
    with connect() as database:
        row = database.execute("SELECT data FROM documents WHERE id=?", [identifier]).fetchone()
    result = json.loads(row[0]) if row else None
    return result if result and (allowed is None or result["collection_id"] in allowed) else None


def search(query, selected=None, limit=5):
    query = query.strip()
    if not query or len(query) > 200 or not 1 <= limit <= 20:
        raise ValueError("查询须为1—200字符，limit须为1—20")
    if selected == []:
        return []
    clause, params = "", []
    if selected is not None:
        clause = " AND d.collection_id IN (" + ",".join("?" for item in selected) + ")"
        params = list(selected)
    with connect() as database:
        escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        rows = database.execute("SELECT d.data FROM documents d WHERE (d.title LIKE ? ESCAPE '\\' OR d.body LIKE ? ESCAPE '\\')" + clause + " ORDER BY CASE WHEN d.title LIKE ? ESCAPE '\\' THEN 0 ELSE 1 END, d.id LIMIT ?", ["%" + escaped + "%", "%" + escaped + "%", *params, "%" + escaped + "%", limit]).fetchall()
        if not rows:
            terms = [term for term in re.findall(r"[^\W_]+", query) if len(term) >= 3]
            if terms:
                expression = " AND ".join('"' + term + '"' for term in terms)
                rows = database.execute("SELECT d.data FROM documents_fts JOIN documents d ON d.id=documents_fts.id WHERE documents_fts MATCH ?" + clause + " ORDER BY bm25(documents_fts), d.id LIMIT ?", [expression, *params, limit]).fetchall()
    return [json.loads(row[0]) for row in rows]


def assets(slug):
    with connect() as database:
        rows = database.execute("SELECT data FROM assets WHERE collection_id=? ORDER BY id", [slug]).fetchall()
    return [{key: value for key, value in json.loads(row[0]).items() if key not in ("root", "path")} for row in rows]


def asset_file(identifier):
    with connect() as database:
        row = database.execute("SELECT data FROM assets WHERE id=?", [identifier]).fetchone()
    if not row:
        return None
    asset = json.loads(row[0])
    root = Path(os.environ.get("GM_LIBRARY_DATA", PROJECT.parent / "Data")).resolve()
    path = (root / asset["path"]).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        return None
    return asset, path


def allowed_collections(room):
    rules = ([] if room.get("ruleset") == "coc7" else
             ["players-handbook-2024", "dungeon-masters-guide-2024", "monster-manual-2025"])
    selected = (room.get("adventure") or {}).get("collection_id")
    return rules + ([selected] if selected else [])


def lookup(room, args):
    allowed = allowed_collections(room)
    selected = args.get("collection_id")
    if selected and selected not in allowed:
        return {"error": "只能查询当前战役可用的模组和规则资料"}
    if args.get("document_id"):
        return {"document": document(str(args["document_id"]), [selected] if selected else allowed)}
    return {"results": search(str(args.get("query", "")), [selected] if selected else allowed, 4)}


def visual_summary(item):
    return {key: item[key] for key in
            ("id", "title", "kind", "section", "locator", "source", "width", "height")}


def lookup_visual(room, args):
    if not isinstance(args, dict):
        return {"error": "图像查询参数须为对象。"}
    slug = (room.get("adventure") or {}).get("collection_id")
    if not slug:
        return {"error": "请先绑定一个模组。"}
    query, identifier, page = args.get("query"), args.get("image_id"), args.get("page")
    if identifier:
        if not isinstance(identifier, str) or len(identifier) > 200:
            return {"error": "图片 ID 无效。"}
        image = visual(identifier, slug)
        if not image:
            return {"error": "当前模组没有这张图。"}
        return {"image": visual_summary(image)}
    if query is not None and (not isinstance(query, str) or len(query) > 200):
        return {"error": "查询关键词最多 200 字符。"}
    if page is not None and (type(page) is not int or page < 1):
        return {"error": "请使用从 1 开始的 PDF 物理页码。"}
    query = (query or "").strip().casefold()
    if not query and page is None:
        return {"error": "请提供章节、地点、图名或 PDF 页码。"}
    with connect() as database:
        if not has_visual_index(database):
            return {"error": "图像索引尚未构建。"}
        rows = database.execute("SELECT data FROM visuals WHERE collection_id=?", [slug]).fetchall()
    tokens = re.findall(r"[^\W_]+", query)
    matches = []
    for (raw,) in rows:
        item = json.loads(raw)
        if page is not None and page != item["locator"].get("page"):
            continue
        title = (item["title"] + " " + item["keywords"]).casefold()
        section = item["section"].casefold()
        nearby = item["nearby"].casefold()
        if query and not (query in title or query in section or query in nearby or
                          tokens and all(word in f"{title} {section} {nearby}" for word in tokens)):
            continue
        score = (12 * bool(query and query in title) + 6 * bool(query and query in section)
                 + 2 * bool(query and query in nearby) + sum(3 for word in tokens if word in title))
        matches.append((-score, item["kind"] != "map", "bounds" not in item["locator"], item["id"], item))
    return {"results": [visual_summary(entry[-1]) for entry in sorted(matches)[:6]],
            "hint": "使用 image_id 打开一张图。PDF 页码从原件封面起算。"}


def has_visual_index(database):
    return database.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='visuals'").fetchone()


def visual(identifier, collection_id=None):
    with connect() as database:
        if not has_visual_index(database):
            return None
        row = database.execute("SELECT data FROM visuals WHERE id=?", [identifier]).fetchone()
    item = json.loads(row[0]) if row else None
    return item if item and (collection_id is None or item["collection_id"] == collection_id) else None


def read_visual(identifier):
    item = visual(identifier)
    if not item or not re.fullmatch(r"[a-f0-9]{64}", item["sha256"]):
        return None
    path = index_path().resolve().parent / "visuals" / (item["sha256"] + ".jpg")
    try:
        with path.open("rb") as file:
            data = file.read(4_000_001)
    except OSError:
        return None
    return base64.b64encode(data).decode("ascii") if len(data) <= 4_000_000 else None


@lru_cache(maxsize=1)
def story_frameworks():
    return json.loads((PROJECT / "knowledge/story-frameworks.json").read_text(encoding="utf-8"))


def gm_context(room):
    selection = room.get("adventure")
    if not selection:
        return None
    is_coc = room.get("ruleset") == "coc7"
    opening = None
    if not is_coc or not any(event["kind"] == "narration" for event in room.get("events", [])):
        opening = document(selection["opening_document"], [selection["collection_id"]])
        if opening and opening.get("next_document"):
            opening["continuation"] = document(opening["next_document"], [selection["collection_id"]])
    with connect() as database:
        rows = database.execute("SELECT data FROM documents WHERE collection_id=? ORDER BY id", [selection["collection_id"]]).fetchall()
    headings = []
    for row in rows:
        item = json.loads(row[0])
        if item.get("offset", 0) == 0 and ":monster" not in item["id"]:
            if not is_coc or item.get("navigation", False):
                headings.append(dict(id=item["id"], title=" / ".join(item["heading_path"]),
                                     **({"locator": item["locator"]} if is_coc else {})))
        if len(headings) >= 100:
            break
    instruction = "这是主持专用参考资料。用 lookup_library 查询当前场景，只公开调查员已经获得的信息。"
    if not is_coc:
        instruction += "旧版数值不自动替代 2024 规则。"
    context = dict(selection=selection, opening=opening, contents=headings, instruction=instruction)
    if not is_coc:
        from . import encounter_xp
        if xp := encounter_xp.plan(room):
            context["主持专用经验计划"] = xp
    if not is_coc and (framework := story_frameworks().get(selection["collection_id"])):
        context["主持专用模组框架"] = framework
    return context
