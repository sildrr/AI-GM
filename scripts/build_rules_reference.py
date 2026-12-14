"""Build the complete offline SRD reference from the unmodified official PDF.
Requires pypdf only for regeneration; the app reads the generated JSON.
"""

from pathlib import Path
import hashlib, json, re
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parent.parent
path = ROOT / "rules/dnd2024/SRD_CC_v5.2.1.pdf"
reader = PdfReader(path)
sections = [
    (1, "legal", "署名与许可"),
    (2, "contents", "目录"),
    (5, "playing", "游戏基础"),
    (19, "creation", "创建角色"),
    (28, "classes", "职业"),
    (83, "origins", "背景与物种"),
    (87, "feats", "专长"),
    (89, "equipment", "装备"),
    (104, "spells", "施法与法术"),
    (176, "glossary", "规则术语"),
    (192, "toolbox", "主持工具箱"),
    (204, "magic-items", "魔法物品"),
    (254, "monsters", "怪物"),
    (344, "animals", "动物"),
]
pages = []
for i, page in enumerate(reader.pages, 1):
    text = page.extract_text() or ""
    text = re.sub(r"\u00ad", "", text)
    text = re.sub(r"\s*\d+\s+System Reference Document 5\.2\.1\s*", "\n", text)
    section = next(x for x in reversed(sections) if i >= x[0])
    pages.append(
        {
            "page": i,
            "section": section[1],
            "section_label": section[2],
            "text": text.strip(),
        }
    )
out = {
    "version": "5.2.1",
    "ruleset": "2024",
    "source": "https://media.dndbeyond.com/compendium-images/srd/5.2/SRD_CC_v5.2.1.pdf",
    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    "sections": [{"page": p, "id": s, "label": l} for p, s, l in sections],
    "pages": pages,
}
(ROOT / "rules/dnd2024/reference.json").write_text(
    json.dumps(out, ensure_ascii=False, indent=2) + "\n"
)
print("Indexed", len(pages), "pages")
for p in [90, 91, 106, 107, 108, 181, 185, 259]:
    print("\nPAGE", p, "\n", pages[p - 1]["text"][:2000])
# Structured spell records are supplemental; all source pages remain accessible.
spell_pages = pages[106:175]
joined = "\n".join(p["text"] for p in spell_pages)
pattern = re.compile(
    r"(?m)^([A-Za-z][A-Za-z’' -]+)\n((?:Level [1-9] \w+|\w+ Cantrip) \([^)]+\))\s*\nCasting Time:"
)
matches = list(pattern.finditer(joined))
spells = []
for n, m in enumerate(matches):
    body = joined[
        m.start() : matches[n + 1].start() if n + 1 < len(matches) else len(joined)
    ]
    heading = m[2].replace("\n", " ")
    level = (
        int(re.search(r"Level (\d)", heading)[1]) if heading.startswith("Level") else 0
    )

    def field(key):
        if key == "Components":
            extended = re.search(r"Components: ([\s\S]+?)\nDuration:", body)
            if extended:
                return re.sub(r"\s+", " ", extended[1]).strip()
        found = re.search(r"(?m)^" + key + r": ([^\n]+)", body)
        return found[1].strip() if found else ""

    name = m[1].strip().title()
    offset = 0
    page_number = 107
    for p in spell_pages:
        if offset <= m.start():
            page_number = p["page"]
        offset += len(p["text"]) + 1
    spells.append(
        {
            "id": re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-"),
            "name": name,
            "level": level,
            "classes": [
                x.strip().lower()
                for x in re.search(r"\(([^)]+)\)", heading)[1].split(",")
            ],
            "casting_time": field("Casting Time"),
            "range": field("Range"),
            "components": field("Components"),
            "duration": field("Duration"),
            "concentration": "Concentration" in field("Duration"),
            "page": page_number,
            "text": body.strip(),
        }
    )
(ROOT / "rules/dnd2024/spells.json").write_text(
    json.dumps(spells, ensure_ascii=False, indent=2) + "\n"
)
print("Structured spells:", len(spells))
