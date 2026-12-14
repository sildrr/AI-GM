"""Compile verifiable local PHB/DMG entries and SRD subclasses, with provenance."""

import hashlib
import json
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import dnd_catalog as cat
from scripts.merge_rules_supplement import merge

CLASSES = {v["name"]: k for k, v in cat.CLASSES.items()}
CLASSES.update({"魔契师": "warlock"})
SUBCLASSES = [
    ("barbarian", "Path of the Berserker", "狂战士道途"),
    ("bard", "College of Lore", "逸闻学院"),
    ("cleric", "Life Domain", "生命领域"),
    ("druid", "Circle of the Land", "大地结社"),
    ("fighter", "Champion", "勇士"),
    ("monk", "Warrior of the Open Hand", "散打宗师"),
    ("paladin", "Oath of Devotion", "奉献之誓"),
    ("ranger", "Hunter", "猎人"),
    ("rogue", "Thief", "盗贼"),
    ("sorcerer", "Draconic Sorcery", "龙族术法"),
    ("warlock", "Fiend Patron", "邪魔宗主"),
    ("wizard", "Evoker", "塑能师"),
]


def slug(s):
    s = s.lower().replace("’", "'")
    return (
        re.sub(r"[^a-z0-9]+", "-", s).strip("-")
        or hashlib.sha256(s.encode()).hexdigest()[:12]
    )


def names(title):
    m = re.search(r"([+\d]*\s*[A-Za-z][A-Za-z0-9 ’\x27/(),+−-]*)$", title)
    if m:
        return title[: m.start()].strip(), m[0].strip()
    return re.sub(r"[（(].*", "", title).strip(), ""


def clean(text):
    return re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text).strip()


def main():
    with sqlite3.connect(ROOT / "knowledge/search.sqlite3") as db:
        docs = [
            json.loads(r[0])
            for r in db.execute(
                "select data from documents where collection_id in ('players-handbook-2024','dungeon-masters-guide-2024')"
            )
        ]
    groups = {}
    for d in docs:
        groups.setdefault((d["collection_id"], tuple(d["heading_path"])), []).append(d)
    nodes = []
    for (collection, path), chunks in groups.items():
        chunks.sort(key=lambda d: d.get("offset", 0))
        first = chunks[0]
        nodes.append(
            dict(
                collection=collection,
                path=list(path),
                title=path[-1],
                line=first["locator"]["start_line"],
                text=clean("\n".join(d["text"] for d in chunks)),
                source=dict(
                    collection_id=collection,
                    document_ids=[d["id"] for d in chunks],
                    file=first["source"],
                    sha256=first["source_sha256"],
                    locator=first["locator"],
                ),
            )
        )

    def body(node):
        children = [
            n
            for n in nodes
            if n["collection"] == node["collection"]
            and n["path"][: len(node["path"])] == node["path"]
            and len(n["path"]) > len(node["path"])
        ]
        return (
            node["text"]
            + "\n\n"
            + "\n\n".join(n["text"] for n in sorted(children, key=lambda n: n["line"]))
        )

    entries = []
    for n in nodes:
        path = n["path"]
        title = n["title"]
        zh, en = names(title)
        text = body(n)
        kind = None
        extra = {}
        if n["collection"] == "players-handbook-2024":
            if (
                len(path) == 3
                and path[0] == "第三章：角色职业"
                and re.match(r"等级\s*\d+", title)
            ):
                kind = "feature"
                lv = int(re.search(r"等级\s*(\d+)", title)[1])
                cls = CLASSES.get(path[1].split()[0])
                extra = dict(class_id=cls, level=lv)
                zh, en = names(re.sub(r"^等级\s*\d+\s*[:：]\s*", "", title))
                identifier = f"{cls}-{lv}-{slug(en or zh)}"
            elif (
                len(path) == 2
                and re.search(
                    r"(?:起源|通用|战斗风格|传奇恩惠)\s*专长", n["text"][:200]
                )
                and en
                and 4700 <= n["line"] < 5650
            ):
                kind = "feat"
                identifier = slug(en or zh)
                category = (
                    "origin"
                    if "起源 专长" in text
                    else (
                        "fighting"
                        if "战斗风格 专长" in text
                        else (
                            "epic"
                            if "传奇恩惠" in text.split("\n")[0:4].__str__()
                            else "general"
                        )
                    )
                )
                prereq = re.search(r"先决条件[:：]\s*([^\n]+)", text)
                prereq = prereq[1].rstrip(")）") if prereq else ""
                match = re.search(r"(?:等级|Level)\s*(\d+)\+", prereq)
                extra = dict(
                    category=category,
                    minimum_level=(
                        int(match[1])
                        if match
                        else (
                            19
                            if category == "epic"
                            else 4 if category == "general" else 1
                        )
                    ),
                    prerequisites=prereq,
                    repeatable="可重复选择" in text,
                )
            elif len(path) == 4 and path[:2] == ["第七章：法术", "法术描述"] and en:
                kind = "spell"
                identifier = slug(en)
                lv = re.search(r"\*\s*(\d)\s*环|\*\s*(?:[^\n*]*?戏法)", text)
                if not lv:
                    continue
                extra["level"] = int(lv[1]) if lv[1] else 0
                for label, key in [
                    ("施法时间", "casting_time_zh"),
                    ("施法距离", "range_zh"),
                    ("法术成分", "components_zh"),
                    ("持续时间", "duration_zh"),
                ]:
                    m = re.search(r"\*\*" + label + r"[:：]\*\*\s*([^\n]+)", text)
                    extra[key] = m[1] if m else ""
            elif (
                len(path) >= 3
                and path[0] == "第六章：装备"
                and (
                    re.search(r"[（(][^）)]*(?:GP|SP|CP|多种|不固定)", title, re.I)
                    or path[1] == "工具"
                    and len(path) == 3
                )
            ):
                kind = "gear"
                identifier = "phb-" + slug(zh)
                extra = dict(
                    section=path[1], reference_only=not bool(re.search(r"[（(]", title))
                )
        elif len(path) == 4 and path[1] == "魔法物品 A-Z" and en:
            kind = "magic_item"
            identifier = "magic-" + slug(
                (re.search(r"\+\d+", zh)[0] + " " + en)
                if re.search(r"\+\d+", zh) and not re.search(r"\d", en)
                else en
            )
            header = n["text"].split("---")[0].split("\n", 2)[-1].strip()
            rarities = [
                r
                for r in [
                    "神器",
                    "传说",
                    "非常珍稀",
                    "极珍稀",
                    "珍稀",
                    "不常见",
                    "常见",
                ]
                if r in header
            ]
            rarity = next(
                (
                    r
                    for r in rarities
                    if not (
                        r == "珍稀" and any(x in header for x in ["非常珍稀", "极珍稀"])
                    )
                    and not (r == "常见" and "不常见" in header)
                ),
                None,
            )
            extra = dict(
                header=header,
                rarity=rarity,
                requires_attunement="同调" in header,
                attunement_requirement=(
                    re.search(r"[（(]([^）)]*同调[^）)]*)", header)[1]
                    if re.search(r"[（(]([^）)]*同调[^）)]*)", header)
                    else ""
                ),
                variant="通用变体" in header,
            )
        if kind:
            entries.append(
                dict(
                    id=f"{kind}:{identifier}",
                    key=identifier,
                    kind=kind,
                    name=zh or en,
                    english_name=en,
                    text=text,
                    source=n["source"],
                    automation="reference",
                    **extra,
                )
            )
    for key, weapon in cat.WEAPONS.items():
        if weapon.get("magic_bonus"):
            continue
        entries.append(
            dict(
                id="gear:" + key,
                key=key,
                kind="gear",
                name=weapon["name"],
                english_name=key.replace("-", " ").title(),
                text="SRD结构化武器参数（词条正文见SRD装备章节）：\n"
                + json.dumps(weapon, ensure_ascii=False, indent=2),
                source=dict(
                    file="SRD_CC_v5.2.1.pdf",
                    pages=[91, 92],
                    sha256=cat.reference()["sha256"],
                ),
                automation="automatic",
                section="武器",
            )
        )
    for key, armor in cat.ARMOR.items():
        if key == "none":
            continue
        entries.append(
            dict(
                id="gear:" + key,
                key=key,
                kind="gear",
                name=armor["name"],
                english_name=key.replace("-", " ").title(),
                text="SRD结构化护甲参数：\n"
                + json.dumps(armor, ensure_ascii=False, indent=2),
                source=dict(
                    file="SRD_CC_v5.2.1.pdf",
                    pages=[93],
                    sha256=cat.reference()["sha256"],
                ),
                automation="automatic",
                section="护甲",
            )
        )
    entries.append(
        dict(
            id="gear:shield",
            key="shield",
            kind="gear",
            name="盾牌",
            english_name="Shield",
            text="SRD盾牌：持用时护甲等级+2；须具有盾牌训练，装备与卸下按当前规则引擎校验。完整说明见SRD护甲章节。",
            source=dict(
                file="SRD_CC_v5.2.1.pdf", pages=[93], sha256=cat.reference()["sha256"]
            ),
            automation="automatic",
            section="护甲",
        )
    )
    # SRD subclasses: use actual labeled subclass boundaries, not mentions in class introductions.
    pages = cat.reference()["pages"][27:82]
    parts = []
    offsets = []
    offset = 0
    for p in pages:
        offsets.append((offset, p["page"]))
        parts.append(p["text"])
        offset += len(p["text"]) + 1
    full = "\n".join(parts)
    for cls, en, zh in SUBCLASSES:
        pattern = rf"(?m)^{cls.title()} Subclass:\s*" + r"\s+".join(
            re.escape(w) for w in en.split()
        )
        m = re.search(pattern, full)
        if not m:
            raise ValueError(f"Missing SRD subclass: {en}")
        nxt = re.search(
            r"(?m)^(?:Barbarian|Bard|Cleric|Druid|Fighter|Monk|Paladin|Ranger|Rogue|Sorcerer|Warlock|Wizard)\nCore ",
            full[m.end() :],
        )
        end = m.end() + nxt.start() if nxt else len(full)
        text = full[m.start() : end].strip()
        start_page = max(p for o, p in offsets if o <= m.start())
        end_page = max(p for o, p in offsets if o < end)
        key = slug(en)
        entries.append(
            dict(
                id="subclass:" + key,
                key=key,
                kind="subclass",
                name=zh,
                english_name=en,
                class_id=cls,
                level=3,
                text=text,
                source=dict(
                    file="SRD_CC_v5.2.1.pdf",
                    pages=list(range(start_page, end_page + 1)),
                    sha256=cat.reference()["sha256"],
                ),
                automation="reference",
            )
        )
        matches = list(re.finditer(r"(?m)^Level (\d+): ([^\n]+)", text))
        for i, f in enumerate(matches):
            lv = int(f[1])
            fn = f[2].strip()
            keyf = f"{key}-{lv}-{slug(fn)}"
            entries.append(
                dict(
                    id="feature:" + keyf,
                    key=keyf,
                    kind="feature",
                    name=fn,
                    english_name=fn,
                    class_id=cls,
                    subclass_id=key,
                    level=lv,
                    text=text[
                        f.start() : (
                            matches[i + 1].start()
                            if i + 1 < len(matches)
                            else len(text)
                        )
                    ].strip(),
                    source=dict(
                        file="SRD_CC_v5.2.1.pdf",
                        pages=list(range(start_page, end_page + 1)),
                        sha256=cat.reference()["sha256"],
                    ),
                    automation="reference",
                )
            )
    if not any(e["id"] == "feat:tough" for e in entries):
        page = cat.reference()["pages"][86]["text"]
        m = re.search(r"(?m)^Tough\nOrigin Feat\n", page)
        if m:
            end = re.search(
                r"(?m)^General Feats|^Fighting Style Feats", page[m.end() :]
            )
            body = page[m.start() : m.end() + end.start() if end else len(page)]
            entries.append(
                dict(
                    id="feat:tough",
                    key="tough",
                    kind="feat",
                    name="健壮",
                    english_name="Tough",
                    category="origin",
                    minimum_level=1,
                    prerequisites="",
                    repeatable=False,
                    text=body,
                    source=dict(
                        file="SRD_CC_v5.2.1.pdf",
                        pages=[87],
                        sha256=cat.reference()["sha256"],
                    ),
                    automation="automatic",
                )
            )
    for spell in json.loads((cat.ROOT / "spells.json").read_text()):
        identifier = "spell:" + spell["id"]
        if not any(e["id"] == identifier for e in entries):
            entries.append(
                dict(
                    id=identifier,
                    key=spell["id"],
                    kind="spell",
                    name=spell["name"],
                    english_name=spell["name"],
                    text=spell["text"],
                    level=spell["level"],
                    classes=spell["classes"],
                    source=dict(
                        file="SRD_CC_v5.2.1.pdf",
                        pages=[spell["page"]],
                        sha256=cat.reference()["sha256"],
                    ),
                    automation="reference",
                )
            )
    # Normal equipment prices/masses from the source tables, not inferred from prose.
    tables = {}
    for n in nodes:
        if n["collection"] != "players-handbook-2024" or n["path"][0] != "第六章：装备":
            continue
        for line in n["text"].splitlines():
            if not line.startswith("|"):
                continue
            cells = [v.strip().replace("*", "") for v in line.strip("|").split("|")]
            if len(cells) < 3:
                continue
            price = re.fullmatch(r"([\d,.]+)\s*(GP|SP|CP)", cells[-1], re.I)
            weight = re.search(r"([\d,.]+)\s*磅", cells[-2])
            if price:
                tables.setdefault(
                    cells[0],
                    dict(
                        base_price_cp=round(
                            float(price[1].replace(",", ""))
                            * {"GP": 100, "SP": 10, "CP": 1}[price[2].upper()]
                        ),
                        unit_weight_g=(
                            round(float(weight[1].replace(",", "")) * 453.59237)
                            if weight
                            else 0
                        ),
                    ),
                )
    for entry in entries:
        if entry["kind"] == "gear" and entry["source"].get("collection_id"):
            values = tables.get(entry["name"])
            entry.update(values or {})
            if values is not None:
                entry["reference_only"] = False
            if values is None:
                match = re.search(
                    r"[（(]([\d,.]+)\s*(GP|SP|CP)",
                    next(n["title"] for n in nodes if n["source"] == entry["source"]),
                    re.I,
                )
                entry.update(
                    base_price_cp=(
                        round(
                            float(match[1].replace(",", ""))
                            * {"GP": 100, "SP": 10, "CP": 1}[match[2].upper()]
                        )
                        if match
                        else None
                    ),
                    unit_weight_g=0,
                    weight_unknown=True,
                )
        if entry["kind"] == "magic_item":
            h = entry["header"]
            price = re.search(r"([\d,]+)\s*GP", h)
            weight = re.search(r"(\d+(?:\.\d+)?|½)\s*磅", h)
            prices = {
                "常见": 10000,
                "不常见": 40000,
                "珍稀": 400000,
                "非常珍稀": 4000000,
                "极珍稀": 4000000,
                "传说": 20000000,
            }
            value = prices.get(entry["rarity"])
            if value and any(k in h for k in ["药水", "卷轴"]) and "卷轴" not in h:
                value //= 2
            entry.update(
                base_price_cp=int(price[1].replace(",", "")) * 100 if price else value,
                price_basis=(
                    "explicit"
                    if price
                    else "DMG rarity guideline" if value else "unpriced"
                ),
                unit_weight_g=round(
                    (
                        0.5
                        if weight and weight[1] == "½"
                        else float(weight[1]) if weight else 0
                    )
                    * 453.59237
                ),
                weight_unknown=not bool(weight),
            )
    unique = {}
    collisions = []
    for e in entries:
        if e["id"] in unique and unique[e["id"]]["text"] != e["text"]:
            collisions.append(
                dict(original=e["id"], names=[unique[e["id"]]["name"], e["name"]])
            )
            e["key"] += "-" + hashlib.sha256(e["name"].encode()).hexdigest()[:10]
            e["id"] = e["kind"] + ":" + e["key"]
            assert e["id"] not in unique
        unique[e["id"]] = e
    supplement_path = cat.ROOT / "wiki-supplement.json"
    supplement = (
        json.loads(supplement_path.read_text()) if supplement_path.exists() else None
    )
    if supplement:
        unique = {e["id"]: e for e in merge(list(unique.values()), supplement)}
    counts = {
        k: sum(e["kind"] == k for e in unique.values())
        for k in ["subclass", "feat", "feature", "spell", "gear", "magic_item"]
    }
    report = dict(
        counts=counts,
        source_translation_collisions=collisions,
        source_collections=["players-handbook-2024", "dungeon-masters-guide-2024"]
        + (["kiwee-xphb-2024"] if supplement else []),
        supplement=supplement["report"] if supplement else None,
        missing=(
            []
            if supplement
            else [
                "本地玩家手册缺少子职章节；已补入SRD每职业1个子职，其余PHB子职未伪造录入。",
                "本地专长目录中有健壮、穿刺者、强健身心、哨兵，但缺少正文；可核验SRD条目另行补充。",
            ]
        ),
        notes=[
            "新增Wiki资料包含结构化规则摘要、特性等级和关联索引，完整描述可打开对应来源网页；没有自动实现新增能力。",
            "来源存在译名/职业列表质量问题；已有SRD法术的职业与施法元数据继续以SRD为准。",
            "魔法物品稀有度价格是DMG指导价格，非无条件购买许可；未定价及变体必须先由DM明确。",
        ],
    )
    out = dict(version=1, report=report, entries=list(unique.values()))
    target = ROOT / "rules/dnd2024/content.json"
    target.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
