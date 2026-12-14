"""Prepare saved MediaWiki HTML/XML as cited GM-only reference chunks.

Offline only. Does not fetch chapters, modify the game or merge the main index.
HTML requires beautifulsoup4; XML uses only the standard library. Wikitext exports
are preserved as wikitext: templates and transclusions are NOT silently resolved.
"""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import quote, urljoin, urlsplit
import xml.etree.ElementTree as ET

BASE = "https://dnd.huijiwiki.com"
ROOT = Path(__file__).resolve().parents[1] / "adventures" / "wiki"


def wiki_url(title):
    return BASE + "/wiki/" + quote(title)


def normalize(value):
    return re.sub(r"\s+", " ", value).strip()


def html_pages(data, source_url):
    from bs4 import BeautifulSoup, Comment, NavigableString, Tag

    soup = BeautifulSoup(data, "html.parser")
    main = soup.select_one(".mw-parser-output")
    if main is None or not main.get_text(strip=True):
        raise ValueError("No MediaWiki article body; challenge/login/error pages are not content")
    heading = soup.select_one("#firstHeading")
    if heading is None or not heading.get_text(strip=True):
        raise ValueError("Missing article title; cannot verify source identity")
    # Huiji uses a header#firstHeading containing h1 AND editor metadata.
    title_node = heading.find("h1") or heading
    title = title_node.get_text(" ", strip=True)
    if not source_url:
        canonical = soup.select_one('link[rel="canonical"]')
        source_url = canonical.get("href") if canonical else None
    if not source_url or urlsplit(source_url).hostname != "dnd.huijiwiki.com":
        raise ValueError("Use a verified dnd.huijiwiki.com source URL")
    revision = re.search(r'"wgRevisionId"\s*:\s*(\d+)', str(soup))
    revision_id = revision.group(1) if revision else None
    for n in main.select("script, style, .mw-editsection, .toc, #toc, .noprint"):
        n.decompose()
    links = []
    for a in main.find_all("a", href=True):
        href = urljoin(source_url, a["href"])
        if urlsplit(href).scheme in {"https", "http"}:
            missing = "new" in a.get("class", []) or "redlink=1" in href
            links.append(dict(title=a.get_text(" ", strip=True), url=href,
                              same_wiki=urlsplit(href).hostname == "dnd.huijiwiki.com",
                              redlink=missing,
                              content_acquired=False))
    images = [dict(url=urljoin(source_url, n.get("src", "")), alt=n.get("alt", ""))
              for n in main.find_all("img", src=True)]
    segments, stack, buffer = [], [], []
    current = {"title": title, "anchor": ""}

    def flush():
        text = normalize("".join(buffer))
        buffer.clear()
        if text:
            segments.append(dict(title=current["title"], heading_path=[v[1] for v in stack], text=text,
                                 locator=dict(kind="wiki_anchor", url=source_url,
                                              anchor=current["anchor"], revision_id=revision_id)))

    def walk(node):
        if isinstance(node, Comment):
            return
        if isinstance(node, NavigableString):
            buffer.append(str(node))
            return
        if not isinstance(node, Tag):
            return
        # Modern MediaWiki wraps headings in .mw-heading; recurse into that div.
        if re.fullmatch(r"h[1-6]", node.name or ""):
            flush()
            level, label = int(node.name[1]), node.get_text(" ", strip=True)
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, label))
            anchor = node.get("id")
            if not anchor:
                child = node.find(id=True)
                anchor = child.get("id") if child else ""
            current.update(title=label, anchor=anchor)
            return
        block = node.name in {"div", "p", "li", "tr", "table", "blockquote", "ul", "ol"}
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
    if not segments:
        raise ValueError("Article contains no indexed body text")
    return [dict(title=title, source_url=source_url, revision_id=revision_id,
                 content_format="rendered_html", segments=segments, links=links, images=images)]


def xml_pages(data):
    if b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper():
        raise ValueError("DTD/entity declarations are not accepted")
    tree = ET.fromstring(data)
    if tree.tag.split("}")[-1] != "mediawiki":
        raise ValueError("Expected a MediaWiki export")
    namespace = tree.tag.split("}")[0] + "}" if "}" in tree.tag else ""
    pages = []
    for page in tree.findall(namespace + "page"):
        title = page.findtext(namespace + "title")
        revisions = page.findall(namespace + "revision")
        if not title or not revisions:
            continue
        # Exports may include history. Select by timestamp, not by file order.
        revision = max(revisions, key=lambda n: n.findtext(namespace + "timestamp", ""))
        text = revision.findtext(namespace + "text")
        if not text or not text.strip():
            continue
        revision_id = revision.findtext(namespace + "id")
        url = wiki_url(title)
        segments = [dict(title=title, heading_path=[title], text=text,
                         locator=dict(kind="wiki_revision", url=url, revision_id=revision_id))]
        # Preserve all wikitext, including citations, tables and templates.
        links = [dict(title=m, url=wiki_url(m.split("|", 1)[0]), same_wiki=True)
                 for m in re.findall(r"\[\[([^\]]+)\]\]", text)]
        pages.append(dict(title=title, source_url=url, revision_id=revision_id,
                          content_format="raw_wikitext", segments=segments, links=links, images=[],
                          warning="Templates/transclusions, Lua, file links and maps are not resolved; export dependencies separately."))
    if not pages:
        raise ValueError("Export contains no page text")
    return pages


def prepare(path, collection_id, output=ROOT, source_url=None, scope="article"):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", collection_id):
        raise ValueError("Collection ID must be a lowercase ASCII slug")
    if scope not in {"article", "navigation"}:
        raise ValueError("Scope must be article or navigation")
    data = path.read_bytes()
    checksum = hashlib.sha256(data).hexdigest()
    is_xml = path.suffix.lower() == ".xml"
    pages = xml_pages(data) if is_xml else html_pages(data, source_url)
    # Immutable intake: content hash avoids overwriting prior revisions.
    folder = output / collection_id / checksum
    if folder.exists():
        raise FileExistsError(f"This intake already exists: {folder}")
    folder.mkdir(parents=True)
    (folder / ("source.xml" if is_xml else "source.html")).write_bytes(data)
    chunks = []
    for pi, page in enumerate(pages, 1):
        for si, segment in enumerate(page["segments"], 1):
            text = normalize(segment["text"])
            for index, start in enumerate(range(0, len(text), 1600), 1):
                chunks.append(dict(id=f"wiki:{collection_id}:{checksum[:12]}:{pi}:{si}:{index}",
                                   collection_id=collection_id, page_title=page["title"],
                                   title=segment["title"], heading_path=segment["heading_path"],
                                   text=text[start:start+1800], start=start, end=min(start+1800, len(text)),
                                   locator=segment["locator"], language="zh-CN", audience="gm_only",
                                   kind="navigation_text" if scope == "navigation" else "source_text",
                                   content_scope=scope, content_format=page["content_format"]))
                if start + 1800 >= len(text):
                    break
    manifest = dict(schema_version=1, collection_id=collection_id, sha256=checksum,
                    prepared_at=datetime.now().astimezone().isoformat(), pages=len(pages), chunks=len(chunks),
                    content_scope=scope,
                    acquired_scope="Only supplied file; linked chapters and rules are not automatically acquired",
                    attribution="Community Chinese translation from DND Huiji Wiki; original copyright and translator credits retained in source",
                    license_verified=False, audience="gm_only", merged_into_main_index=False,
                    rule_effects_converted=False)
    for name, obj in [("manifest.json", manifest), ("pages.json", pages)]:
        (folder / name).write_text(json.dumps(obj, ensure_ascii=False, indent=2)+"\n")
    (folder / "chunks.jsonl").write_text("".join(json.dumps(x, ensure_ascii=False)+"\n" for x in chunks))
    return folder, manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--id", required=True, help="Reference collection ID, e.g. lost-mine-of-phandelver")
    parser.add_argument("--url", help="Original article URL for saved HTML")
    parser.add_argument("--output", type=Path, default=ROOT)
    parser.add_argument("--scope", choices=["article", "navigation"], default="article")
    args = parser.parse_args()
    folder, manifest = prepare(args.file, args.id, args.output, args.url, args.scope)
    print(json.dumps(dict(output=str(folder), **manifest), ensure_ascii=False, indent=2))
