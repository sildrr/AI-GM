"""Catalog user-saved Huiji directory pages, without fetching linked content."""
import argparse
import hashlib
import json
from pathlib import Path
from urllib.parse import unquote, urlsplit, parse_qs

if __package__:
    from .prepare_wiki_reference import prepare
else:
    from prepare_wiki_reference import prepare

ROOT = Path(__file__).resolve().parents[1] / "adventures"


def build(saved_dir, root=ROOT):
    registry_path = root / "wiki-sources.json"
    registry = json.loads(registry_path.read_text())
    records = {}
    snapshots = []
    for source in registry["sources"]:
        matches = sorted(saved_dir.glob(source["title"] + "*.html"))
        if len(matches) != 1:
            raise ValueError(f"Expected one saved directory for {source['title']}, got {len(matches)}")
        path = matches[0]
        checksum = hashlib.sha256(path.read_bytes()).hexdigest()
        folder = root / "wiki" / source["id"] / checksum
        if not folder.exists():
            prepare(path, source["id"], root / "wiki", source["url"], scope="navigation")
        manifest = json.loads((folder / "manifest.json").read_text())
        if manifest["content_scope"] != "navigation":
            raise ValueError("Snapshot was not classified as navigation")
        pages = json.loads((folder / "pages.json").read_text())
        count = 0
        for page in pages:
            ref = dict(source_file=str((folder / "source.html").relative_to(root)),
                       sha256=checksum, url=page["source_url"], revision_id=page["revision_id"])
            for link in page["links"]:
                parts = urlsplit(link["url"])
                if not link["same_wiki"] or parts.path not in {"/index.php"} and not parts.path.startswith("/wiki/"):
                    continue
                if parts.path.startswith("/wiki/"):
                    target_title = unquote(parts.path[len("/wiki/"):]).replace("_", " ")
                else:
                    target_title = parse_qs(parts.query).get("title", [""])[0].replace("_", " ")
                if not target_title or target_title.startswith(("文件:", "File:", "特殊:", "Special:", "分类:", "Category:", "用户:", "User:", "模板:", "Template:")):
                    continue
                if target_title == source["title"]:
                    continue
                # One page can have many links to different anchors. They share a
                # retrieval target but preserve all labels and exact original URLs.
                identity = source["id"] + ":" + target_title
                record = records.setdefault(identity, dict(
                    id="wiki-nav:" + hashlib.sha256(identity.encode()).hexdigest()[:24],
                    collection_id=source["id"], collection_title=source["title"],
                    title=target_title, labels=[], links=[], kind="wiki_navigation",
                    content_status="redlink_in_saved_directory" if link["redlink"] else "linked_not_acquired",
                    content_acquired=False, audience="gm_only", language="zh-CN", source_refs=[],
                ))
                if link["title"] not in record["labels"]:
                    record["labels"].append(link["title"])
                if link["url"] not in record["links"]:
                    record["links"].append(link["url"])
                if not link["redlink"]:
                    record["content_status"] = "linked_not_acquired"
                if ref not in record["source_refs"]:
                    record["source_refs"].append(ref)
                count += 1
        source.update(status="local_navigation_acquired", local_snapshot=str(folder.relative_to(root)),
                      local_file_name=path.name, local_sha256=checksum, content_scope="navigation_only",
                      content_verified=True, full_text_acquired=False, chapters_discovered=True,
                      remote_access_status="blocked_http_403_cloudflare_challenge")
        snapshots.append(dict(id=source["id"], revision_id=pages[0]["revision_id"],
                              chunks=manifest["chunks"], unique_link_targets=sum(r["collection_id"] == source["id"] for r in records.values())))
    output = root / "wiki" / "navigation.jsonl"
    output.write_text("".join(json.dumps(record, ensure_ascii=False)+"\n" for record in records.values()))
    queue = []
    for record in records.values():
        if record["content_status"] == "redlink_in_saved_directory":
            continue
        cid = record["collection_id"]
        priority = {"lost-mine-of-phandelver": 1, "sunless-citadel": 2,
                    "curse-of-strahd": 4}.get(cid, 5)
        if cid == "ghosts-of-saltmarsh":
            priority = 3 if any(chapter in record["title"] for chapter in
                                ["第二章：盐沼诡秘", "第一章：盐沼"]) else 6
        queue.append(dict(collection_id=cid, title=record["title"], labels=record["labels"],
                          urls=record["links"], priority=priority, status="pending_content",
                          source_refs=record["source_refs"]))
    queue.sort(key=lambda r: (r["priority"], r["title"].count("/"), r["title"]))
    (root / "wiki" / "pending-pages.json").write_text(json.dumps(dict(
        note="Candidate links from saved directories; not fetched or verified live; redlinks excluded. Priority 6 is other Saltmarsh adventures.",
        pages=queue), ensure_ascii=False, indent=2)+"\n")
    summary = dict(snapshots=snapshots, total_targets=len(records),
                   missing_in_saved_directories=sum(r["content_status"] == "redlink_in_saved_directory" for r in records.values()),
                   full_text_acquired=False, main_index_modified=False)
    (root / "wiki" / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2)+"\n")
    registry["local_intake"] = summary
    registry_path.write_text(json.dumps(registry, ensure_ascii=False, indent=2)+"\n")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("saved_directory", type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.saved_directory), ensure_ascii=False, indent=2))
