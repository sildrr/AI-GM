import json
import pytest

from scripts.prepare_wiki_reference import prepare


def test_saved_html_preserves_headings_tables_revision_and_link_scope(tmp_path):
    pytest.importorskip("bs4")
    source = tmp_path / "page.html"
    source.write_text('''<html><script>{"wgRevisionId":123}</script>
    <h1 id="firstHeading">示例冒险</h1><div class="mw-parser-output">
    <div id="toc">不要索引目录</div><p>开场正文</p>
    <h2><span class="mw-headline" id="秘密">秘密</span><span class="mw-editsection">编辑</span></h2>
    <p>主持者秘密</p><table><tr><td>目标</td><td>难度12</td></tr></table>
    <a href="/wiki/下一章">下一章</a><img src="/map.png">
    </div></html>''')
    folder, manifest = prepare(source, "sample", tmp_path / "output", "https://dnd.huijiwiki.com/wiki/示例冒险")
    pages = json.loads((folder / "pages.json").read_text())
    assert manifest["pages"] == 1 and not manifest["merged_into_main_index"]
    assert pages[0]["revision_id"] == "123"
    assert pages[0]["segments"][1]["locator"]["anchor"] == "秘密"
    assert "目标 | 难度12" in pages[0]["segments"][1]["text"]
    assert "不要索引目录" not in str(pages) and "编辑" not in str(pages)
    assert pages[0]["links"][0]["same_wiki"]
    assert pages[0]["images"][0]["url"] == "https://dnd.huijiwiki.com/map.png"
    with pytest.raises(FileExistsError):
        prepare(source, "sample", tmp_path / "output", "https://dnd.huijiwiki.com/wiki/示例冒险")


def test_cloudflare_page_is_rejected_without_creating_intake(tmp_path):
    pytest.importorskip("bs4")
    source = tmp_path / "challenge.html"
    source.write_text('<html><title>请稍候</title><script src="challenge.js"></script></html>')
    with pytest.raises(ValueError, match="No MediaWiki article"):
        prepare(source, "sample", tmp_path / "output")
    assert not (tmp_path / "output").exists()


def test_xml_selects_latest_revision_preserves_wikitext_and_covers_all_text(tmp_path):
    text = '这是一段原文[[下一章]]{{模板}}' * 300
    source = tmp_path / "export.xml"
    source.write_text(f'''<mediawiki xmlns="http://www.mediawiki.org/xml/export-0.11/">
    <page><title>示例章节</title>
    <revision><id>2</id><timestamp>2026-11-10T00:00:00Z</timestamp><text>{text}</text></revision>
    <revision><id>1</id><timestamp>2025-01-01T00:00:00Z</timestamp><text>旧稿</text></revision>
    </page></mediawiki>''')
    folder, _ = prepare(source, "sample", tmp_path / "output")
    pages = json.loads((folder / "pages.json").read_text())
    assert pages[0]["content_format"] == "raw_wikitext"
    assert pages[0]["revision_id"] == "2" and "not resolved" in pages[0]["warning"]
    chunks = [json.loads(line) for line in (folder / "chunks.jsonl").read_text().splitlines()]
    end = 0
    for c in chunks:
        assert c["audience"] == "gm_only" and c["start"] <= end
        assert text[c["start"]:c["end"]] == c["text"]
        end = c["end"]
    assert end == len(text)


def test_export_rejects_entity_definitions_and_path_traversal(tmp_path):
    source = tmp_path / "export.xml"
    source.write_text('<!DOCTYPE mediawiki [<!ENTITY x "bad">]><mediawiki/>')
    with pytest.raises(ValueError, match="DTD/entity"):
        prepare(source, "sample", tmp_path / "output")
    with pytest.raises(ValueError, match="slug"):
        prepare(source, "../outside", tmp_path / "output")


def test_directory_intake_is_not_marked_as_full_text_and_tracks_missing_links(tmp_path):
    pytest.importorskip("bs4")
    source = tmp_path / "directory.html"
    source.write_text('''<header id="firstHeading"><h1>示例书</h1><div>编辑者信息</div></header>
    <div class="mw-parser-output"><p>目录</p>
    <a href="/wiki/示例书/第一章">第一章</a>
    <a class="new" href="/index.php?title=未建页&amp;action=edit&amp;redlink=1">未建页</a></div>''')
    folder, manifest = prepare(source, "sample", tmp_path / "output", "https://dnd.huijiwiki.com/wiki/示例书", scope="navigation")
    page = json.loads((folder / "pages.json").read_text())[0]
    chunks = [json.loads(line) for line in (folder / "chunks.jsonl").read_text().splitlines()]
    assert page["title"] == "示例书"
    assert manifest["content_scope"] == "navigation"
    assert all(c["kind"] == "navigation_text" for c in chunks)
    assert page["links"][1]["redlink"] and not page["links"][1]["content_acquired"]


def test_wiki_navigation_search_keeps_scope_and_excludes_redlinks_by_default(tmp_path):
    from scripts.search_wiki_references import search

    rows = [dict(title="示例书/精通", labels=["精通词条"], collection_title="示例书",
                 collection_id="phb", content_status=status, content_acquired=False)
            for status in ["linked_not_acquired", "redlink_in_saved_directory"]]
    (tmp_path / "navigation.jsonl").write_text("\n".join(json.dumps(r) for r in rows))
    assert len(search("精通", "phb", root=tmp_path)) == 1
    assert len(search("精通", "phb", include_missing=True, root=tmp_path)) == 2
    assert search("精通", "other-book", root=tmp_path) == []
