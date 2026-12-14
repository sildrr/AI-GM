"""Offline source provenance, citation coverage and GM-only retrieval checks."""
import hashlib
import json
from pathlib import Path
import sqlite3

from scripts.search_adventures import search

ROOT = Path(__file__).resolve().parents[1] / "adventures"


def acquired():
    return [r for r in json.loads((ROOT / "catalog.json").read_text())["adventures"] if r["status"] == "acquired"]


def test_sources_and_chunk_offsets_cover_every_extracted_segment():
    for entry in acquired():
        folder = ROOT / entry["id"]
        manifest = json.loads((folder / "manifest.json").read_text())
        source = folder / ("source." + entry["format"])
        assert hashlib.sha256(source.read_bytes()).hexdigest() == manifest["source"]["sha256"]
        segments = json.loads((folder / "segments.json").read_text())
        chunks = [json.loads(line) for line in (folder / "chunks.jsonl").read_text().splitlines()]
        for segment in segments:
            text = segment["normalized_text"]
            parts = [c for c in chunks if c["segment_id"] == segment["id"]]
            assert parts and parts[0]["start"] == 0 and parts[-1]["end"] == len(text)
            covered_until = 0
            for chunk in parts:
                assert chunk["start"] <= covered_until
                assert text[chunk["start"]:chunk["end"]] == chunk["text"]
                assert chunk["locator"] == segment["locator"]
                assert chunk["audience"] == "gm_only"
                covered_until = chunk["end"]


def test_all_entity_evidence_and_relationships_resolve():
    entities = []
    for entry in acquired():
        folder = ROOT / entry["id"]
        segments = {s["id"]: s for s in json.loads((folder / "segments.json").read_text())}
        local = json.loads((folder / "index.json").read_text())
        for entity in local:
            assert entity["audience"] == "gm_only" and entity["source_refs"]
            for ref in entity["source_refs"]:
                segment = segments[ref["segment_id"]]
                assert ref["locator"] == segment["locator"]
                assert " ".join(ref["evidence"].split()).casefold() in " ".join((segment["title"] + " " + segment["text"]).split()).casefold()
        entities.extend(local)
    ids = {e["id"] for e in entities}
    assert len(ids) == len(entities)
    assert all(edge["target"] in ids for e in entities for edge in e["links"])


def test_bilingual_search_returns_cited_results_scoped_to_selected_adventure():
    for query, adventure, expected in [
        ("解药", "frozen-sick", "frozen-sick:antidote"),
        ("说话的狼", "wolves-of-welton", "wolves-of-welton:talking-wolves"),
        ("床龙", "wild-sheep-chase", "wild-sheep-chase:dragon"),
        ("20号房间", "death-house", "death-house:area-20"),
        ("C6", "frozen-sick", "frozen-sick:area-c6"),
    ]:
        hits = search(query, adventure, limit=20)
        assert expected in {h["id"] for h in hits}
        assert all(h["adventure_id"] == adventure and h["source_refs"] for h in hits)
    assert any(h["kind"] == "source_text" for h in search("frigid woe", "frozen-sick", 20))
    assert search("notpresentzzzzzz") == []
    assert search('" OR 1=1 -- notpresentzzzzzz') == []


def test_paid_catalog_entries_are_not_misrepresented_as_acquired_sources():
    entries = json.loads((ROOT / "catalog.json").read_text())["adventures"]
    with sqlite3.connect((ROOT / "search.sqlite3").as_uri() + "?mode=ro", uri=True) as db:
        present = {r[0] for r in db.execute("SELECT DISTINCT adventure_id FROM documents")}
    assert present == {e["id"] for e in entries if e["status"] == "acquired"}
    assert not any(e["rights"]["open_license"] for e in entries)


def test_maps_are_preserved_as_visual_references_not_claimed_as_text():
    for slug, pages in [("wolves-of-welton", {12, 13}), ("death-house", {8})]:
        assets = json.loads((ROOT / slug / "assets.json").read_text())
        assert pages <= {a["page"] for a in assets if a["image_only_or_low_text"]}
    assets = json.loads((ROOT / "frozen-sick/assets.json").read_text())
    assert len(assets) == 3
    for asset in assets:
        assert asset["status"] == "downloaded"
        assert hashlib.sha256((ROOT / "frozen-sick" / asset["file"]).read_bytes()).hexdigest() == asset["sha256"]
