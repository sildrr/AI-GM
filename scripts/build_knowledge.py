"""Build the local GM library from downloaded sources without network access."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import tempfile

from scripts.adventure_visuals import VisualIndex
from app import module_portraits

PROJECT = Path(__file__).resolve().parents[1]
SOURCES = [
    ("lost-mine-of-phandelver", "凡戴尔的失落矿坑", "adventure", "2014", "*.pdf"),
    ("sunless-citadel", "哈欠传送门故事集：暗无天日", "adventure", "2014", "*.md"),
    ("curse-of-strahd", "施特拉徳的诅咒", "adventure", "2014", "*.md"),
    ("ghosts-of-saltmarsh", "盐沼幽魂", "adventure", "2014", "*.md"),
    ("players-handbook-2024", "玩家手册", "rules", "2024", "*.md"),
    ("dungeon-masters-guide-2024", "地下城主指南", "rules", "2024", "*.md"),
    ("monster-manual-2025", "怪物图鉴", "rules", "2025", "*.md"),
]


def markdown_sections(path):
    sections, headings, buffer = [], [], []
    start = 1

    def flush(end):
        if "\n".join(buffer).strip():
            sections.append(dict(title=headings[-1][1] if headings else path.stem,
                                 heading_path=[heading[1] for heading in headings],
                                 text="\n".join(buffer), locator=dict(kind="markdown_lines", start_line=start, end_line=end)))

    lines = path.read_text(encoding="utf-8").splitlines()
    for number, line in enumerate(lines, 1):
        match = re.match(r"^(#{1,6})\s+(.+)", line)
        if match:
            flush(number - 1)
            depth = len(match[1])
            headings = [heading for heading in headings if heading[0] < depth]
            headings.append((depth, match[2]))
            buffer, start = [], number
        buffer.append(line)
    flush(len(lines))
    return sections


def coc_sources(data_root):
    root = data_root / "CoC7"
    catalog = root / "catalog.json"
    if not catalog.exists():
        return
    for entry in json.loads(catalog.read_text(encoding="utf-8"))["collections"]:
        if entry["kind"] != "adventure" or entry["ruleset"] != "coc7":
            continue
        manifest_path = root / entry["manifest"]
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        slug = entry["id"]
        if manifest["id"] != slug or manifest["status"] != "reviewed_navigation":
            raise ValueError(f"Run scripts.build_coc_sources to prepare {slug}")
        source_assets = []
        for item in manifest["files"]:
            path = manifest_path.parent / item["path"]
            if hashlib.sha256(path.read_bytes()).hexdigest() != item["sha256"]:
                raise ValueError(f"Asset checksum mismatch: {path}")
            primary = path.name == "source.pdf"
            source_assets.append(dict(id=f"{slug}:source-pdf" if primary else f"{slug}:{path.stem}",
                                      collection_id=slug, title="原版模组 PDF" if primary else f"玩家资料原件 · {path.name}",
                                      path=str(path.relative_to(data_root)), root="data",
                                      kind="source_pdf" if primary else "player_handouts", sha256=item["sha256"]))
        original = next(item for item in source_assets if item["kind"] == "source_pdf")
        index_path = manifest_path.parent / "chunks.jsonl"
        chunks = [dict(json.loads(line), source=original["path"], source_sha256=original["sha256"])
                  for line in index_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        if (len(chunks) != manifest["count"] or not any(item["id"] == manifest["opening_document"] for item in chunks)
                or any(item["collection_id"] != slug or item["audience"] != "gm_only" for item in chunks)):
            raise ValueError(f"Invalid CoC index: {index_path}")
        yield dict(id=slug, title=f"{manifest['working_title_zh']}（{manifest['title']}）",
                   kind="adventure", ruleset="coc7", edition=manifest["edition"], source=original["path"],
                   source_sha256=original["sha256"], source_page=manifest["source_page"], audience="gm_only",
                   chunks=len(chunks), status=manifest["status"], opening_document=manifest["opening_document"]), chunks, source_assets, manifest


def indexed_title(item):
    title = " / ".join(item["heading_path"]) or item["title"]
    return f"{title} {item['aliases']}" if item.get("aliases") else title


def build(data_root=PROJECT.parent / "Data", output=PROJECT / "knowledge", *, fetch_visuals=False):
    data_root, output = Path(data_root).resolve(), Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    collections, documents, assets = [], [], []
    art = VisualIndex(output)

    def add_sections(collection, source, sections, source_hash):
        for number, section in enumerate(sections):
            for offset in range(0, len(section["text"]), 1600):
                text = section["text"][offset:offset + 1800]
                document = dict(id=f"{collection}:s{number:05}:c{offset:06}", collection_id=collection,
                                source=source, source_sha256=source_hash, audience="gm_only",
                                title=section["title"], heading_path=section["heading_path"],
                                locator=section["locator"], text=text, offset=offset)
                documents.append(document)

    for slug, folder, kind, edition, pattern in SOURCES:
        directory = data_root / folder
        candidates = sorted(directory.glob(pattern))
        if len(candidates) != 1:
            raise ValueError(f"Expected one source for {slug}, found {len(candidates)}")
        source = candidates[0]
        source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
        if pattern == "*.pdf":
            from scripts.build_adventure_index import extract_pdf
            raw_sections, _ = extract_pdf(source)
            sections = [dict(section, text=section["text"]) for section in raw_sections]
            assets.append(dict(id=slug + ":source-pdf", collection_id=slug, title="原始剧本（含地图）",
                               path=str(source.relative_to(data_root)), root="data", kind="source_pdf", sha256=source_hash))
        else:
            sections = markdown_sections(source)
        relative = str(source.relative_to(data_root))
        if kind == "adventure" and pattern == "*.pdf":
            art.pdf(slug, source, relative)
        before = len(documents)
        add_sections(slug, relative, sections, source_hash)
        dependencies = []
        reference_dir = directory / "references"
        for reference in sorted(reference_dir.glob("bestiary-*.json")):
            records = json.loads(reference.read_text())["monster"]
            unresolved = [record["name"] for record in records if "_copy" in record]
            dependencies.append(dict(source=reference.name, records=len(records), unresolved_copy_records=len(unresolved)))
            for index, record in enumerate(records):
                title = record["name"]
                section = dict(title=title, heading_path=["原始怪物数据", title],
                               locator=dict(kind="json_record", index=index, source=record.get("source")),
                               text=("未解析依赖，不能直接作为完整属性块。\n" if "_copy" in record else "") + json.dumps(record, ensure_ascii=False, indent=2))
                add_sections(slug, str(reference.relative_to(data_root)), [section], hashlib.sha256(reference.read_bytes()).hexdigest())
                for document in documents[-((len(section["text"]) - 1) // 1600 + 1):]:
                    document["id"] = f"{slug}:monster{index:04}:c{document['offset']:06}"
        manifest_path = directory / "assets-manifest.json"
        manifest = {"assets": []}
        if manifest_path.exists():
            manifest = json.loads(manifest_path.read_text())
            for index, asset in enumerate(manifest["assets"]):
                if asset["status"] != "downloaded":
                    continue
                filename = Path(asset["path"].replace("\\", "/")).name
                asset_path = directory / ("references" if filename.endswith(".pdf") else "images") / filename
                if hashlib.sha256(asset_path.read_bytes()).hexdigest() != asset["sha256"]:
                    raise ValueError(f"Asset checksum mismatch: {asset_path}")
                assets.append(dict(id=f"{slug}:asset{index:04}", collection_id=slug,
                                   title=asset.get("caption") or filename, section=asset.get("section", ""),
                                   kind=asset["kind"], variant=asset.get("variant", "unspecified"),
                                   path=str(asset_path.relative_to(data_root)), root="data", url=asset["url"], sha256=asset["sha256"]))
        if kind == "adventure" and pattern == "*.md":
            art.markdown(slug, source, relative, manifest["assets"], fetch=fetch_visuals)
        collections.append(dict(id=slug, title=source.stem, kind=kind, edition=edition,
                                source=relative, source_sha256=source_hash, audience="gm_only",
                                chunks=len(documents) - before, sections=len(sections),
                                dependencies=dependencies, status="indexed_with_unverified_dependencies",
                                opening_document=next(document["id"] for document in documents if document["collection_id"] == slug)))

    legacy_root = PROJECT / "adventures"
    catalog = json.loads((legacy_root / "catalog.json").read_text())
    for entry in catalog["adventures"]:
        if entry["status"] != "acquired":
            continue
        slug = entry["id"]
        directory = legacy_root / slug
        source = f"adventures/{slug}/source.{entry['format']}"
        chunks = [json.loads(line) for line in (directory / "chunks.jsonl").read_text().splitlines()]
        for chunk in chunks:
            documents.append(dict(id=chunk["id"], collection_id=slug, title=chunk["title"],
                                  heading_path=chunk["heading_path"], text=chunk["text"], locator=chunk["locator"],
                                  source=source, audience="gm_only"))
        collections.append(dict(id=slug, title=entry["name_zh"], kind="adventure", edition="2014", chunks=len(chunks),
                                audience="gm_only", status="indexed_with_unverified_dependencies", opening_document=chunks[0]["id"]))
        if entry["format"] == "pdf":
            art.pdf(slug, directory / "source.pdf", source)
        else:
            art.html(slug, directory, entry["source_url"])

    for collection, chunks, source_assets, manifest in coc_sources(data_root):
        collections.append(collection)
        documents.extend(chunks)
        assets.extend(source_assets)
        for asset in source_assets:
            source = asset["path"]
            if asset["kind"] == "source_pdf":
                pages = sorted({number for kind, (first, last) in manifest["page_ranges"].items()
                                if kind in {"keeper", "maps", "handouts"} for number in range(first, last + 1)})
                art.pdf(collection["id"], data_root / source, source, pages=pages)
            elif Path(source).suffix.lower() == ".pdf":
                art.pdf(collection["id"], data_root / source, source, label="handouts")

    with tempfile.NamedTemporaryFile(dir=output, suffix=".sqlite3", delete=False) as temporary:
        temporary_path = Path(temporary.name)
    try:
        with sqlite3.connect(temporary_path) as database:
            database.executescript("""
                CREATE TABLE collections (id TEXT PRIMARY KEY, data TEXT NOT NULL);
                CREATE TABLE documents (id TEXT PRIMARY KEY, collection_id TEXT, title TEXT, body TEXT, data TEXT NOT NULL);
                CREATE INDEX document_collection ON documents(collection_id);
                CREATE VIRTUAL TABLE documents_fts USING fts5(id UNINDEXED, title, body, tokenize='trigram');
                CREATE TABLE assets (id TEXT PRIMARY KEY, collection_id TEXT, data TEXT NOT NULL);
                CREATE TABLE visuals (id TEXT PRIMARY KEY, collection_id TEXT, data TEXT NOT NULL);
                CREATE INDEX visuals_collection ON visuals(collection_id);
            """)
            database.executemany("INSERT INTO collections VALUES (?, ?)", [(item["id"], json.dumps(item, ensure_ascii=False)) for item in collections])
            database.executemany("INSERT INTO documents VALUES (?, ?, ?, ?, ?)", [(item["id"], item["collection_id"], indexed_title(item), item["text"], json.dumps(item, ensure_ascii=False)) for item in documents])
            database.executemany("INSERT INTO documents_fts VALUES (?, ?, ?)", [(item["id"], indexed_title(item), item["text"]) for item in documents])
            database.executemany("INSERT INTO assets VALUES (?, ?, ?)", [(item["id"], item["collection_id"], json.dumps(item, ensure_ascii=False)) for item in assets])
            database.executemany("INSERT INTO visuals VALUES (?, ?, ?)", [(item["id"], item["collection_id"], json.dumps(item, ensure_ascii=False)) for item in art.records])
            portrait_count = module_portraits.index(database)
        temporary_path.replace(output / "search.sqlite3")
    finally:
        temporary_path.unlink(missing_ok=True)
    summary = dict(collections=collections, npc_portraits=portrait_count, documents=len(documents), assets=len(assets),
                   visuals=len(art.records), missing_visuals=art.missing)
    (output / "manifest.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, default=PROJECT.parent / "Data")
    parser.add_argument("--output", type=Path, default=PROJECT / "knowledge")
    parser.add_argument("--fetch-visuals", action="store_true", help="Cache referenced images missing from the local Markdown sources")
    arguments = parser.parse_args()
    summary = build(arguments.data_root, arguments.output, fetch_visuals=arguments.fetch_visuals)
    print(json.dumps(dict(collections=len(summary["collections"]), documents=summary["documents"], assets=summary["assets"],
                          visuals=summary["visuals"], npc_portraits=summary["npc_portraits"], missing_visuals=len(summary["missing_visuals"])), ensure_ascii=False))
