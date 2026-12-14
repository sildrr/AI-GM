"""Prepare XPHB rule facts/indexes from the user-selected public 5etools source.

Keeps names, levels, references, spell/option progressions, numerical tables and
short rule summaries. Descriptive book prose stays on its linked source page.
"""

import argparse
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
CLASSES = [
    "barbarian",
    "bard",
    "cleric",
    "druid",
    "fighter",
    "monk",
    "paladin",
    "ranger",
    "rogue",
    "sorcerer",
    "warlock",
    "wizard",
]
FEATS = {
    "Tough": dict(
        key="tough",
        summary="选取时，生命值上限增加角色等级的两倍；此后每升一级，上限额外增加2。",
    ),
    "Piercer": dict(
        key="piercer",
        summary="力量或敏捷提高1点，上限20。每回合一次，穿刺攻击命中时可重掷其中一枚伤害骰，并使用新结果；穿刺攻击重击时额外掷一枚伤害骰。",
    ),
    "Resilient": dict(
        key="resilient",
        summary="从尚未具有豁免熟练的属性中选一项：该属性提高1点，上限20，并获得对应的豁免熟练。",
    ),
    "Sentinel": dict(
        key="sentinel",
        summary="力量或敏捷提高1点，上限20。5英尺内的生物撤离，或攻击命中你以外的目标后，可对它进行借机攻击。借机攻击命中后，它本回合剩余时间的速度变为0。",
    ),
}


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower().replace("’", "'")).strip("-")


def text_tag(tag):
    parts = tag.group(2).split("|")
    return parts[2] if len(parts) > 2 and parts[2] else parts[0]


def plain(value):
    return re.sub(r"\{@(\w+)\s+([^{}]+)}", text_tag, str(value))


def source(raw, path, page, url):
    return dict(
        file=url,
        url=url,
        data_url="https://5e.kiwee.top/data/" + path,
        sha256=hashlib.sha256(raw).hexdigest(),
        pages=[page] if page else [],
        book="XPHB",
        locator=dict(kind="5etools_entry"),
    )


def uid(f):
    return "|".join(
        str(f[k])
        for k in [
            "name",
            "className",
            "classSource",
            "subclassShortName",
            "subclassSource",
            "level",
        ]
    ).lower()


def inspect_entries(node):
    refs = []
    options = []
    terms = []
    tables = []

    def walk(x):
        if isinstance(x, list):
            for v in x:
                walk(v)
        elif isinstance(x, dict):
            if x.get("type") == "refSubclassFeature":
                refs.append(("subclassFeature", x["subclassFeature"]))
            if x.get("type") == "refOptionalfeature":
                refs.append(("optionalfeature", x["optionalfeature"]))
            if x.get("name") and x.get("type") in ("entries", "item"):
                options.append(plain(x["name"]))
            if x.get("type") == "table":
                rows = x.get("rows", [])
                if all(
                    isinstance(row, list)
                    and all(
                        isinstance(cell, (str, int, float)) and len(str(cell)) <= 100
                        for cell in row
                    )
                    for row in rows
                ):
                    tables.append(
                        dict(
                            labels=[plain(v) for v in x.get("colLabels", [])],
                            rows=[[plain(v) for v in row] for row in rows],
                        )
                    )
            for v in x.values():
                walk(v)
        elif isinstance(x, str):
            for m in re.finditer(
                r"\{@(spell|condition|action|skill|sense|itemMastery|damage|dice|dc)\s+([^{}]+)}",
                x,
            ):
                p = m[2].split("|")
                if len(p) > 1 and p[1] not in ("", "XPHB"):
                    continue
                terms.append(dict(type=m[1], name=p[0]))

    walk(node)
    return dict(
        references=refs,
        options=list(dict.fromkeys(options)),
        terms=[dict(t) for t in dict.fromkeys(tuple(d.items()) for d in terms)],
        tables=tables,
    )


def prepare(cache):
    records = []
    blocked = []
    unresolved = []
    snapshots = []
    features = {}
    root_features = set()
    subclasses = []
    for cls in CLASSES:
        path = "class/class-" + cls + ".json"
        raw = (cache / ("kiwee-class-" + cls + ".json")).read_bytes()
        data = json.loads(raw)
        subs = [
            s
            for s in data.get("subclass", [])
            if s.get("source") == "XPHB" and s.get("classSource") == "XPHB"
        ]
        if len(subs) != 4:
            raise ValueError("Expected exactly four XPHB subclasses: " + cls)
        snapshots.append(dict(path=path, sha256=hashlib.sha256(raw).hexdigest()))
        for sc in subs:
            key = slug(sc["ENG_name"])
            class_hash = quote(sc["className"].lower(), safe="") + "_xphb"
            state = (
                "sub_"
                + quote(sc.get("shortName", sc["name"]).lower(), safe="")
                + "_xphb=b1"
            )
            url = "https://5e.kiwee.top/classes.html#" + class_hash + ",state:" + state
            subclasses.append((cls, key, sc, raw, path, url))
            for ref in sc.get("subclassFeatures", []):
                ref = ref.get("subclassFeature") if isinstance(ref, dict) else ref
                if ref.split("|")[0] == sc["name"]:
                    root_features.add(ref.lower())
        for f in data.get("subclassFeature", []):
            if (
                f.get("source") == "XPHB"
                and f.get("classSource") == "XPHB"
                and f.get("subclassSource") == "XPHB"
            ):
                if f.get("_copy"):
                    raise ValueError("Unresolved copy dependency")
                features[uid(f)] = (f, raw, path)
    optional_raw = (cache / "kiwee-data-optionalfeatures.json").read_bytes()
    optional_data = json.loads(optional_raw)
    optional = {
        f["name"].lower() + "|xphb": f
        for f in optional_data["optionalfeature"]
        if f.get("source") == "XPHB"
    }
    optional_ids = {
        key: "feature:wiki-option-" + slug(f.get("ENG_name") or f["name"])
        for key, f in optional.items()
    }
    feature_ids = {}
    feature_subclasses = {}
    for cls, key, sc, raw, path, url in subclasses:
        for fuid, (f, _, _) in features.items():
            if f["className"] == sc["className"] and f["subclassShortName"] == sc.get(
                "shortName", sc["name"]
            ):
                feature_ids[fuid] = (
                    "feature:"
                    + key
                    + "-"
                    + str(f["level"])
                    + "-"
                    + slug(f.get("ENG_name") or f["name"])
                )
                feature_subclasses[fuid] = (cls, key, url)
    if set(features) != set(feature_ids):
        raise ValueError("Unassigned subclass features")

    def resolve(facts, owner):
        ids = []
        for kind, ref in facts["references"]:
            if kind == "optionalfeature" and ref.split("|")[-1] != "XPHB":
                blocked.append(dict(owner=owner, reference=ref))
                continue
            target = (feature_ids if kind == "subclassFeature" else optional_ids).get(
                ref.lower()
            )
            if target is None:
                unresolved.append(dict(owner=owner, reference=ref))
            else:
                ids.append(target)
        return list(dict.fromkeys(ids))

    for fuid, (f, raw, path) in features.items():
        cls, key, url = feature_subclasses[fuid]
        facts = inspect_entries(f.get("entries", []))
        related = resolve(facts, feature_ids[fuid])
        # Intro/root records supply links to actual features, not another automatic ability.
        intro = fuid in root_features
        body = f"{f['name']}\n职业：{cls}；子职：{key}；获得等级：{f['level']}。\n"
        if facts["options"]:
            body += "条目中的选项／分项：" + "、".join(facts["options"]) + "。\n"
        if facts["terms"]:
            body += (
                "关联规则："
                + "；".join(
                    t["name"]
                    for t in sorted(
                        facts["terms"], key=lambda t: (t["type"], t["name"])
                    )
                )
                + "。\n"
            )
        body += "这是结构化资料索引；完整触发条件、资源与例外请打开来源网页核对。"
        records.append(
            dict(
                id=feature_ids[fuid],
                key=feature_ids[fuid].split(":", 1)[1],
                kind="feature",
                name=f["name"],
                english_name=f.get("ENG_name", f["name"]),
                class_id=cls,
                subclass_id=key,
                level=f["level"],
                text=body,
                source=source(raw, path, f.get("page"), url),
                automation="reference",
                documentation="structured_index",
                intro=intro,
                related_entries=related,
                rule_facts={k: v for k, v in facts.items() if k != "references"},
            )
        )
    for key, f in optional.items():
        facts = inspect_entries(f.get("entries", []))
        identifier = optional_ids[key]
        records.append(
            dict(
                id=identifier,
                key=identifier.split(":", 1)[1],
                kind="feature",
                name=f["name"],
                english_name=f.get("ENG_name", f["name"]),
                level=0,
                text=f"{f['name']}\n分类："
                + ", ".join(f.get("featureType", []))
                + "。\n此为2024版可选特性的资料索引，不代表角色自动获得。具体条件与效果请打开来源网页。",
                source=source(
                    optional_raw,
                    "optionalfeatures.json",
                    f.get("page"),
                    "https://5e.kiwee.top/optionalfeatures.html#"
                    + quote(f["name"].lower(), safe="")
                    + "_xphb",
                ),
                automation="reference",
                documentation="structured_index",
                option_types=f.get("featureType", []),
                related_entries=resolve(facts, identifier),
                rule_facts={k: v for k, v in facts.items() if k != "references"},
            )
        )
    for cls, key, sc, raw, path, url in subclasses:
        children = [
            r for r in records if r.get("subclass_id") == key and not r.get("intro")
        ]
        body = (
            f"{sc['name']}（{sc['ENG_name']}）\n2024版职业：{cls}。\n特性等级索引：\n"
            + "\n".join(
                f"{r['level']}级：{r['name']}"
                for r in sorted(children, key=lambda r: r["level"])
            )
        )
        body += "\n\n关联法术与可选能力进度保存在结构化资料中；完整规则说明请打开来源网页。尚未实现的效果不会自动执行。"
        records.append(
            dict(
                id="subclass:" + key,
                key=key,
                kind="subclass",
                name=sc["name"],
                english_name=sc["ENG_name"],
                class_id=cls,
                level=3,
                text=body,
                source=source(raw, path, sc.get("page"), url),
                automation="reference",
                documentation="structured_index",
                related_entries=[r["id"] for r in children],
                additional_spells=sc.get("additionalSpells", []),
                optional_progression=sc.get("optionalfeatureProgression", []),
                caster_progression=sc.get("casterProgression"),
            )
        )
    raw = (cache / "kiwee-data-feats.json").read_bytes()
    feats = json.loads(raw)["feat"]
    for en, meta in FEATS.items():
        selected = [
            f for f in feats if f.get("source") == "XPHB" and f.get("ENG_name") == en
        ]
        if len(selected) != 1 or not selected[0].get("entries"):
            raise ValueError("Missing XPHB feat: " + en)
        f = selected[0]
        attrs = f.get("ability", [{}])[0].get("choose", {}).get("from", [])
        prereq = f.get("prerequisite", [])
        minimum = max(
            (p.get("level", 0) for p in prereq if type(p.get("level")) is int),
            default=1,
        )
        pre = "等级 " + str(minimum) + "+" if minimum > 1 else ""
        if en == "Sentinel":
            pre += "，力量或敏捷 13+"
        text = f["name"] + "\n" + meta["summary"]
        records.append(
            dict(
                id="feat:" + meta["key"],
                key=meta["key"],
                kind="feat",
                name=f["name"],
                english_name=en,
                text=text,
                source=source(
                    raw,
                    "feats.json",
                    f.get("page"),
                    "https://5e.kiwee.top/feats.html#"
                    + quote(f["name"].lower(), safe="")
                    + "_xphb",
                ),
                automation="reference",
                documentation="rule_summary",
                category={"O": "origin", "G": "general"}[f["category"]],
                minimum_level=minimum,
                prerequisites=pre,
                repeatable=False,
                ability_points=1 if attrs else 0,
                ability_choices=attrs,
                ability_excludes_saves=en == "Resilient",
            )
        )
    if unresolved:
        raise ValueError("Unresolved XPHB references: " + str(unresolved))
    return dict(
        version=1,
        source_book="XPHB",
        entries=records,
        report=dict(
            subclasses=48,
            subclass_feature_records=len(features),
            optional_features=len(optional),
            feats=4,
            excluded_external_references=blocked,
            unresolved_references=unresolved,
            snapshots=snapshots,
        ),
    )


def fetch(cache):
    """Download only fixed public source endpoints; never send campaign data."""
    import urllib.request
    from concurrent.futures import ThreadPoolExecutor

    paths = [
        ("data/feats.json", "kiwee-data-feats.json"),
        ("data/optionalfeatures.json", "kiwee-data-optionalfeatures.json"),
    ] + [(f"data/class/class-{cls}.json", f"kiwee-class-{cls}.json") for cls in CLASSES]
    cache.mkdir(parents=True, exist_ok=True, mode=0o700)

    def download(pair):
        endpoint, filename = pair
        error = None
        for suffix in ("", "?source_check=2024"):
            try:
                request = urllib.request.Request(
                    "https://5e.kiwee.top/" + endpoint + suffix,
                    headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
                )
                with urllib.request.urlopen(request, timeout=25) as response:
                    raw = response.read(10_000_001)
                if len(raw) > 10_000_000:
                    raise ValueError("Source response too large")
                json.loads(raw)
                target = cache / filename
                target.write_bytes(raw)
                target.chmod(0o600)
                return
            except Exception as exc:
                error = exc
        raise RuntimeError(
            "Cannot download public rules source: " + endpoint
        ) from error

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(download, paths))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cache-dir", type=Path, default=ROOT / ".runtime/rules-source-cache"
    )
    parser.add_argument("--fetch", action="store_true", help="下载固定公开来源后再整理")
    parser.add_argument(
        "--output", type=Path, default=ROOT / "rules/dnd2024/wiki-supplement.json"
    )
    args = parser.parse_args()
    if args.fetch:
        fetch(args.cache_dir)
    output = prepare(args.cache_dir)
    args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(output["report"], ensure_ascii=False, indent=2))
