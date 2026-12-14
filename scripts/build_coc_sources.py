"""Prepare page-addressable CoC adventure searches from the official local PDFs."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import unicodedata

PROJECT = Path(__file__).resolve().parents[1]
# Physical PDF pages. Titles are anchors reviewed against the PDF, with searchable aliases.
NAVIGATION = {
    "the-haunting": {
        18: ("Introduction", "开场 波士顿 Boston 房东 老宅"),
        19: ("The Boston Globe", "波士顿环球报 报社 Boston Globe"),
        20: ("The Central Library", "中央图书馆 图书馆"),
        21: ("Hall of Records and higher courts", "档案馆 法院"),
        22: ("The Chapel of Contemplation", "沉思礼拜堂 教堂"),
        23: ("The Old Corbitt Place", "科比特老宅 科比特宅"),
        25: ("House floor plans", "老宅地图 一楼 二楼"),
        27: ("The Basement", "地下室 地下层"),
        31: ("Conclusion", "结局 理智 奖励"),
    },
    "the-dead-boarder": {
        4: ("Extended Demo", "扩展演示 规则说明"),
        5: ("Introduction and Keeper advice", "简介 主持指引"),
        6: ("Scenario Background", "背景 寄宿屋 Ma Shanks"),
        7: ("Player Characters", "调查员 角色"),
        9: ("Opening Scene", "开场 房客 加德纳 Gardiner 遗体"),
        10: ("Looking Around", "房间 现场搜查"),
        13: ("Gardiner’s Dream Journal", "梦境日记 梦之书"),
        14: ("Speaking to Mrs. Madeira", "马德拉夫人 询问 Madeira"),
        16: ("Combat", "战斗 冲突"),
        17: ("Conclusion and NPCs", "结局 非玩家角色"),
    },
    "the-lightless-beacon": {
        6: ("Introduction", "简介 主持指引"),
        7: ("Scenario Overview", "概要 场景结构"),
        9: ("Background", "背景 灯塔"),
        10: ("Setting Up / Choppy Waters", "开场 海上风浪 渡船"),
        11: ("Dead Beacon", "灯塔岛 登岛"),
        14: ("The Lighthouse Cottage", "灯塔小屋 灯塔住宅 房间"),
        16: ("Beacon Island Lighthouse map", "灯塔地图 平面图 立面图 楼层"),
        21: ("An Amphibious Assault", "袭击 冲突"),
        22: ("Conclusion", "结局 撤离"),
        23: ("Rewards and Epilogue", "奖励 尾声 生物"),
    },
    "scritch-scratch": {
        4: ("Getting Ready to Play", "准备 主持指引"),
        6: ("Introduction", "背景 开场选项"),
        8: ("Keeper’s Background", "秘密背景"),
        9: ("Dramatis Personae", "NPC 人物"),
        10: ("Muscoby / Lucy’s Tea Shoppe", "穆斯科比 马斯科比 露西茶馆 村庄 进村 开场"),
        12: ("Muscoby Village Church", "村庄教堂 教堂"),
        14: ("Old Gurteen’s Cottage", "老古尔廷小屋 老乔治"),
        17: ("The Woods", "树林 林地"),
        18: ("Appleford", "苹果福德 金羊酒馆"),
        19: ("Appleford Library and Museum", "图书馆 博物馆"),
        20: ("End Game", "冲突 医院"),
        21: ("Conclusion", "结局"),
        22: ("Characters and Monsters", "人物 怪物"),
    },
}
OPENINGS = {
    "the-haunting": (18, r"LOCATION\s*1\s*:"),
    "the-dead-boarder": (9, r"OPENING\s+SCENE"),
    "the-lightless-beacon": (10, r"SETTING\s+UP"),
    "scritch-scratch": (10, r"\bMUSCOBY\b"),
}
MAPS = {
    "the-haunting": {24, 25},
    "the-lightless-beacon": {16, 17, 18},
    "scritch-scratch": {11, 16},
}


def page_text(page, opener=None):
    import pymupdf

    blocks = []
    for x0, y0, x1, y1, raw, _, kind in page.get_text(
        "blocks", flags=pymupdf.TEXTFLAGS_BLOCKS | pymupdf.TEXT_DEHYPHENATE
    ):
        if kind or y1 < page.rect.height * .045 or y0 > page.rect.height * .95:
            continue
        clean = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", raw).replace("\u00ad", "")).strip()
        if len(clean) > 2 and not clean.isdigit():
            blocks.append((x0, y0, x1, clean))
    middle = page.rect.width / 2
    columns = [[], [], []]
    for x0, y0, x1, text in blocks:
        column = 0 if x0 < middle - 24 and x1 > middle + 24 else 1 if x0 < middle else 2
        columns[column].append((y0, text))
    # Common full-width headings are retained. Paragraphs in columns read left to right.
    ordered = [text for column in columns for _, text in sorted(column, key=lambda row: row[0])]
    if opener:
        match = next((i for i, text in enumerate(ordered) if re.search(opener, text, re.I) and len(text) < 75), None)
        if match is None:
            match = next((i for i, text in enumerate(ordered) if re.search(opener, text, re.I)), None)
        if match is not None:
            return "\n\n".join(ordered[match:]), "\n\n".join(ordered[:match])
    return "\n\n".join(ordered), ""


def segments(text):
    start = 0
    while start < len(text):
        end = min(start + 1800, len(text))
        if end < len(text):
            boundary = text.rfind("\n\n", start + 900, end)
            if boundary < 0:
                boundary = text.rfind(" ", start + 900, end)
            if boundary > start:
                end = boundary
        yield text[start:end].strip()
        start = end


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def build(root):
    import pymupdf

    catalog_file = root / "catalog.json"
    catalog = read_json(catalog_file)
    for entry in catalog["collections"]:
        if entry["kind"] != "adventure":
            continue
        manifest_file = root / entry["manifest"]
        manifest = read_json(manifest_file)
        slug = manifest["id"]
        original = manifest_file.parent / "source.pdf"
        for asset in manifest["files"]:
            path = manifest_file.parent / asset["path"]
            if sha256(path.read_bytes()).hexdigest() != asset["sha256"]:
                raise ValueError(f"CoC 原件校验失败：{path}")
        chunks = []
        opening_page, opening_marker = OPENINGS[slug]
        title, aliases = manifest["title"], ""
        first, last = manifest["page_ranges"]["keeper"]
        with pymupdf.open(original) as pdf:
            for page in range(first, last + 1):
                nav = NAVIGATION[slug].get(page)
                if nav:
                    title, aliases = nav
                marker = opening_marker if page == opening_page else None
                is_haunting_continuation = slug == "the-haunting" and page == opening_page + 1
                if is_haunting_continuation:
                    marker = r"LOCATION\s*2\s*:"
                text, prefix = page_text(pdf[page - 1], marker)
                if page in MAPS.get(slug, ()):
                    text = (f"原件第 {page} 页含地图或图示。需要核对布局、标签与路线时，请打开 PDF 对应页。\n\n"
                            + text)
                def add(body, section, indexed, *, heading=title, keywords=aliases):
                    for i, fragment in enumerate(segments(body), 1):
                        if not fragment:
                            continue
                        chunks.append(dict(
                            id=f"{slug}:page-{page:03d}:{section}-{i:03d}",
                            collection_id=slug, title=heading, heading_path=[manifest["title"], heading],
                            aliases=keywords, locator={"kind": "pdf_page", "page": page},
                            navigation=indexed and i == 1, offset=(i - 1),
                            text=fragment, audience="gm_only",
                        ))
                if page == opening_page:
                    entry["opening_document"] = f"{slug}:page-{page:03d}:text-001"
                add(text, "text", bool(nav))
                if is_haunting_continuation:
                    add(prefix, "context", True, heading="Introduction / Handout 1", keywords="开场 委托 诺特 Knott 资料一")
                else:
                    add(prefix, "context", False)
        if slug == "the-haunting":
            opening = next(row for row in chunks if row["id"] == entry["opening_document"])
            opening["next_document"] = f"{slug}:page-{opening_page + 1:03d}:context-001"
        assert any(row["id"] == entry["opening_document"] for row in chunks)
        output = manifest_file.parent / "chunks.jsonl"
        output.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in chunks), encoding="utf-8")
        entry["count"] = len(chunks)
        manifest.update(opening_document=entry["opening_document"], count=len(chunks),
                        status="reviewed_navigation", map_pages=sorted(MAPS.get(slug, ())),
                        notes="开场、章节导航和地图页经过对照。检索块保留英文原文，手写图文以 PDF 为准。")
        manifest.pop("low_text_pages", None)
        write_json(manifest_file, manifest)
        print(f"{slug}: {len(chunks)} 个检索块，开场第 {opening_page} 页")
    catalog["runtime_connected"] = True
    write_json(catalog_file, catalog)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=PROJECT.parent / "Data" / "CoC7")
    build(parser.parse_args().root.resolve())
