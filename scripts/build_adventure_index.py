"""Build an offline, DM-only research index; never imports campaigns or calls models.

Optional extraction dependencies: scripts/requirements-adventures.txt.
Original files must already exist in adventures/<id>/source.pdf or source.html.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sqlite3

ROOT = Path(__file__).resolve().parents[1] / "adventures"


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def normalize(text):
    text = re.sub(r"(?<=\w)-\n(?=\w)", "", text)
    return re.sub(r"\s+", " ", text).strip()


def extract_pdf(path):
    import pymupdf

    segments, assets = [], []
    with pymupdf.open(path) as doc:
        for number, page in enumerate(doc, 1):
            # These source PDFs have two-column text. Do not interleave rows.
            blocks = [b for b in page.get_text("blocks") if b[6] == 0]
            midpoint = page.rect.width / 2
            blocks.sort(key=lambda b: (int(b[0] >= midpoint), b[1], b[0]))
            text = "\n\n".join(b[4].strip() for b in blocks)
            drawings = len(page.get_images()) + len(page.get_drawings())
            low_text = len(normalize(text)) < 100
            segments.append(dict(
                id=f"page-{number:03}", title=f"PDF page {number}", text=text,
                locator={"kind": "pdf_page", "page": number},
                heading_path=[f"PDF page {number}"],
                low_text=low_text,
            ))
            if drawings:
                assets.append(dict(kind="pdf_page_visuals", page=number,
                                   image_only_or_low_text=low_text,
                                   note="Open original PDF; visual geometry is not indexed."))
    return segments, assets


def extract_html(path, source_url):
    from bs4 import BeautifulSoup, NavigableString, Tag

    soup = BeautifulSoup(path.read_text(), "html.parser")
    main = soup.select_one(".p-article-content")
    if main is None:
        raise ValueError("Expected D&D Beyond adventure article not found")
    for node in main.select("script, style, .nav-back-to-top"):
        node.decompose()
    assets = [dict(kind="image", url=n.get("src"), alt=n.get("alt", ""))
              for n in main.find_all("img")]
    # Keep heading ownership, including repeated Treasure/Development headings.
    segments, stack, buffer = [], [], []
    current = {"anchor": "FrozenSick", "title": "Frozen Sick"}

    def flush():
        text = "".join(buffer).strip()
        if text:
            anchor = current["anchor"]
            segments.append(dict(
                id=f"section-{len(segments)+1:03}", title=current["title"], text=text,
                heading_path=[v[1] for v in stack],
                locator={"kind": "html_anchor", "anchor": anchor,
                         "url": source_url + "#" + anchor}, low_text=False,
            ))
        buffer.clear()

    def walk(node):
        if isinstance(node, NavigableString):
            # Ignore HTML comments; they are NavigableString subclasses.
            if type(node) is NavigableString:
                buffer.append(str(node))
            return
        if not isinstance(node, Tag):
            return
        if re.fullmatch(r"h[1-6]", node.name or ""):
            flush()
            level, title = int(node.name[1]), node.get_text(" ", strip=True)
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, title))
            current.update(anchor=node.get("id", "FrozenSick"), title=title)
            return
        block = node.name in {"p", "div", "li", "tr", "blockquote", "table", "ul", "ol"}
        if block:
            buffer.append("\n")
        for child in node.children:
            walk(child)
        if node.name in {"td", "th"}:
            buffer.append(" | ")
        if block or node.name == "br":
            buffer.append("\n")

    walk(main)
    flush()
    return segments, assets


def slices(text, size=1800, overlap=200):
    """Exact normalized-text offsets, including overlap; no source tail is lost."""
    start = 0
    while start < len(text):
        end = min(len(text), start + size)
        if end < len(text):
            boundary = text.rfind(" ", start + size // 2, end)
            if boundary > start:
                end = boundary
        yield start, end, text[start:end]
        if end == len(text):
            break
        start = end - overlap


def build(root):
    catalog = json.loads((root / "catalog.json").read_text())
    chunks, entities = [], []
    for entry in catalog["adventures"]:
        if entry["status"] != "acquired":
            continue
        folder = root / entry["id"]
        download = json.loads((folder / "download.json").read_text())
        path = folder / ("source." + entry["format"])
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != download["sha256"]:
            raise ValueError(f"Source checksum changed: {entry['id']}")
        if entry["format"] == "pdf":
            segments, assets = extract_pdf(path)
        else:
            segments, assets = extract_html(path, download["requested_url"])
        image_log = folder / "image-downloads.json"
        if image_log.exists():
            downloads = json.loads(image_log.read_text())
            for asset in assets:
                local = next((x for x in downloads if x["url"] == asset.get("url")), None)
                if local:
                    asset.update(local)
                    if local["status"] == "downloaded":
                        if hashlib.sha256((folder / local["file"]).read_bytes()).hexdigest() != local["sha256"]:
                            raise ValueError(f"Image checksum changed: {local['file']}")
        source_id = entry["id"] + ":source"
        local_chunks = []
        for segment in segments:
            segment["normalized_text"] = normalize(segment["text"])
            for index, (start, end, text) in enumerate(slices(segment["normalized_text"]), 1):
                item = dict(
                    id=f"{entry['id']}:{segment['id']}:{index:03}",
                    adventure_id=entry["id"], source_id=source_id,
                    title=segment["title"], heading_path=segment["heading_path"],
                    segment_id=segment["id"], locator=segment["locator"],
                    start=start, end=end, text=text,
                    audience="gm_only", language="en", kind="source_text",
                    low_text=segment["low_text"],
                )
                local_chunks.append(item)
        write_json(folder / "segments.json", segments)
        write_json(folder / "assets.json", assets)
        (folder / "chunks.jsonl").write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in local_chunks))
        (folder / "text.md").write_text("\n\n".join(
            f"## {s['title']}\n\nSource: {json.dumps(s['locator'], ensure_ascii=False)}\n\n{s['text']}"
            for s in segments) + "\n")
        seed = json.loads((folder / "entities.json").read_text())
        for entity in seed:
            entity.update(adventure_id=entry["id"], audience="gm_only",
                          language="zh-CN", kind="editorial_index",
                          review=entity.get("curation", "manually curated; verify original before play"))
            # Evidence terms must be found verbatim in the source, not inferred.
            refs = []
            for evidence in entity["evidence"]:
                found = [s for s in segments if normalize(evidence).casefold() in
                         normalize(s["title"] + " " + s["text"]).casefold()]
                if not found:
                    raise ValueError(f"Unresolved evidence: {entity['id']}: {evidence}")
                refs.extend(dict(source_id=source_id, segment_id=s["id"], locator=s["locator"], evidence=evidence) for s in found)
            entity["source_refs"] = refs
        write_json(folder / "index.json", seed)
        write_json(folder / "manifest.json", dict(
            schema_version=1, **entry, audience="gm_only", source=download,
            source_id=source_id, segments=len(segments), chunks=len(local_chunks),
            indexed_entities=len(seed),
            extraction={"method": "PyMuPDF text blocks, left column then right" if entry["format"] == "pdf" else "BeautifulSoup article DOM headings",
                        "ocr": False, "maps_semantically_indexed": False,
                        "chunk_size_chars": 1800, "overlap_chars": 200,
                        "page_numbers": "1-based physical PDF pages"},
            rules_conversion="2014 5e source; no automatic conversion to 2024",
        ))
        chunks.extend(local_chunks)
        entities.extend(seed)
    ids = {e["id"] for e in entities}
    if len(ids) != len(entities):
        raise ValueError("Duplicate entity IDs")
    for entity in entities:
        for edge in entity.get("links", []):
            if edge["target"] not in ids:
                raise ValueError(f"Dangling entity link: {edge}")
    # Rebuild derived database transactionally, avoiding stale records on rebuild.
    target = root / "search.sqlite3"
    temp = root / "search.build.sqlite3"
    if temp.exists():
        temp.unlink()
    with sqlite3.connect(temp) as db:
        db.execute("CREATE TABLE documents (id TEXT PRIMARY KEY, adventure_id TEXT, kind TEXT, title TEXT, body TEXT, data TEXT)")
        db.execute("CREATE VIRTUAL TABLE documents_fts USING fts5(id UNINDEXED, title, body, tokenize='unicode61')")
        for item in chunks + entities:
            title = item.get("name_zh", item.get("title", ""))
            body = item.get("text") or " ".join([item["name_en"], *item["aliases"], item["summary_zh"], item.get("trigger_zh", "")])
            db.execute("INSERT INTO documents VALUES (?,?,?,?,?,?)", (item["id"], item["adventure_id"], item["kind"], title, body, json.dumps(item, ensure_ascii=False)))
            db.execute("INSERT INTO documents_fts VALUES (?,?,?)", (item["id"], title, body))
        db.execute("CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT)")
        db.execute("INSERT INTO metadata VALUES ('schema_version','1')")
    temp.replace(target)
    return {"adventures": sum(x["status"] == "acquired" for x in catalog["adventures"]), "chunks": len(chunks), "entities": len(entities)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    print(json.dumps(build(args.root), ensure_ascii=False))
