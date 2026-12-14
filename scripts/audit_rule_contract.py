"""Inventory and conservative mechanism scan of all local 2024 rule content.

No LLM judgement is inferred from regex matches. Every record retains a semantic
review requirement, even if no extension pattern matched. Private source prose
is read locally and never copied into the public report.
"""

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re
import sys
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import rules_content as content, dnd_catalog as cat
from app import class_abilities

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "rules/dnd2024/executor/mechanisms.json"
CLASSES = (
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
)


def normal(value):
    return re.sub(
        r"[^a-z0-9\u4e00-\u9fff]+", " ", unicodedata.normalize("NFKC", value).lower()
    ).strip()


def flatten(node):
    if isinstance(node, str):
        return node
    if isinstance(node, list):
        return "\n".join(flatten(x) for x in node)
    if isinstance(node, dict):
        return "\n".join(
            flatten(v)
            for k, v in node.items()
            if k
            not in {
                "source",
                "page",
                "classSource",
                "subclassSource",
                "className",
                "subclassShortName",
                "ENG_name",
            }
        )
    return ""


def source_records(cache):
    raw = []
    missing = []
    excluded = Counter()
    subkeys = {
        (e["class_id"], normal(e["english_name"])): e["key"]
        for e in content.find("subclass")
    }

    def add_file(path, kind, cls=None):
        if not path.exists():
            missing.append(path.name)
            return
        data = json.loads(path.read_text())
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        aliases = {}
        for s in data.get("subclass", []):
            if s.get("source") == "XPHB" and s.get("classSource") == "XPHB":
                aliases[s.get("shortName")] = (
                    subkeys.get((cls, normal(s.get("ENG_name", "")))),
                    s.get("ENG_name"),
                )
        for bucket in (
            ["classFeature", "subclassFeature"]
            if cls
            else ["feat" if kind == "feat" else "optionalfeature"]
        ):
            for index, e in enumerate(data.get(bucket, [])):
                if (
                    e.get("source") != "XPHB"
                    or e.get("classSource", "XPHB") != "XPHB"
                    or e.get("subclassSource", "XPHB") != "XPHB"
                ):
                    excluded["non_XPHB_records"] += 1
                    continue
                # Two non-mechanical category titles in the public feat dataset.
                if kind == "feat" and e.get("ENG_name") in {
                    "Origin Feats",
                    "General Feats",
                    "Fighting Style Feats",
                    "Epic Boon Feats",
                }:
                    excluded["category_titles"] += 1
                    continue
                sub, subname = aliases.get(e.get("subclassShortName"), (None, None))
                record_kind = (
                    "subclass"
                    if cls
                    and bucket == "subclassFeature"
                    and normal(e.get("ENG_name", "")) == normal(subname or "\0")
                    else kind
                )
                raw.append(
                    dict(
                        kind=record_kind,
                        class_id=cls,
                        subclass_id=sub if record_kind != "subclass" else None,
                        parent_subclass=sub,
                        level=e.get("level"),
                        english_name=e.get("ENG_name") or e.get("name", ""),
                        name=e.get("name", ""),
                        body=flatten(e.get("entries", [])),
                        source=dict(
                            file=path.name,
                            bucket=bucket,
                            index=index,
                            sha256=sha,
                            page=e.get("page"),
                        ),
                        source_category=e.get("category"),
                        source_id=f"source:{path.stem}:{bucket}:{index}",
                    )
                )

    for cls in CLASSES:
        add_file(cache / ("kiwee-class-" + cls + ".json"), "feature", cls)
    add_file(cache / "kiwee-data-feats.json", "feat")
    add_file(cache / "kiwee-data-optionalfeatures.json", "feature")
    return raw, missing, dict(excluded)


def signature(e):
    return (
        e["kind"],
        e.get("class_id"),
        e.get("subclass_id"),
        normal(e.get("english_name", "")),
        e.get("level") if e["kind"] == "feature" and e.get("class_id") else None,
    )


ACTIVITIES = [
    ("move", "移动", "Movement", "exploration_environment"),
    ("stand", "起立", "Prone", "action_restrictions"),
    ("drop_prone", "主动卧倒", "Prone", "action_restrictions"),
    ("jump", "跳跃", "Jumping", "exploration_environment"),
    ("climb", "攀爬", "Climbing", "exploration_environment"),
    ("swim", "游泳", "Swimming", "exploration_environment"),
    ("crawl", "爬行", "Crawling", "exploration_environment"),
    ("grapple", "擒抱", "Unarmed Strike", "effect_dependencies"),
    ("shove", "推撞", "Unarmed Strike", "attack_replacement"),
    ("escape_grapple", "挣脱擒抱", "Grappled", "effect_dependencies"),
    ("opportunity_attack", "借机攻击", "Opportunity Attack", "decision_windows"),
    ("two_weapon_fighting", "双武器攻击", "Light", "attack_replacement"),
    ("draw_stow_weapon", "拔出／收起武器", "Attack [Action]", "objects_inventory"),
    ("equip_armor", "穿脱护甲", "Getting Into and Out of Armor", "long_workflows"),
    ("stabilize", "稳定濒死者", "Stabilizing a Character", "death_restoration"),
    ("death_save", "死亡豁免", "Death Saving Throw", "death_restoration"),
    ("use_consumable", "使用消耗品", "Potion of Healing", "objects_inventory"),
]
ACTION_NOTES = {
    "attack": ["attack_replacement", "damage_pipeline", "action_restrictions"],
    "dash": ["action_restrictions"],
    "disengage": ["action_restrictions", "decision_windows"],
    "dodge": ["action_restrictions", "derived_statistics"],
    "help": ["decision_windows", "effect_dependencies"],
    "hide": ["perception_knowledge", "narrative_adjudication"],
    "influence": ["narrative_adjudication"],
    "magic": ["spellcasting_scaling", "material_casting", "long_workflows"],
    "ready": ["long_workflows", "decision_windows"],
    "search": ["perception_knowledge", "narrative_adjudication"],
    "study": ["narrative_adjudication"],
    "utilize": ["objects_inventory"],
}


ACTION_NAMES = {
    "attack": "攻击",
    "dash": "疾走",
    "disengage": "撤离",
    "dodge": "闪避",
    "help": "协助",
    "hide": "躲藏",
    "influence": "交涉",
    "magic": "魔法",
    "ready": "准备",
    "search": "搜索",
    "study": "研究",
    "utilize": "使用物件",
}


def common_records():
    ref = cat.reference()
    items = []
    for page in ref["pages"]:
        for match in re.finditer(
            r"(?m)^([A-Za-z][A-Za-z ]{1,35}) \[Action\]", page["text"]
        ):
            name = match[1]
            key = normal(name).replace(" ", "_")
            items.append(
                dict(
                    id="action:" + key,
                    kind="action",
                    name=ACTION_NAMES[key],
                    english_name=name,
                    body="",
                    evidence_quality="srd_action_heading",
                    source=dict(
                        document="SRD_CC_v5.2.1.pdf",
                        page=page["page"],
                        sha256=ref["sha256"],
                    ),
                    curated_mechanisms=ACTION_NOTES[key],
                )
            )
    for key, name, term, mechanism in ACTIVITIES:
        pages = [
            p["page"]
            for p in ref["pages"]
            if re.search(r"(?im)^" + re.escape(term) + r"(?:\s*\[|\s*$)", p["text"])
        ]
        if not pages:
            pages = [
                p["page"] for p in ref["pages"] if term.lower() in p["text"].lower()
            ]
        items.append(
            dict(
                id="activity:" + key,
                kind="activity",
                name=name,
                english_name=term,
                body="",
                evidence_quality=(
                    "srd_locator_candidate" if pages else "locator_needs_review"
                ),
                source=dict(
                    document="SRD_CC_v5.2.1.pdf", pages=pages, sha256=ref["sha256"]
                ),
                curated_mechanisms=[mechanism],
            )
        )
    masteries = {
        "cleave": ("顺劈", ["attack_replacement", "action_restrictions"]),
        "graze": ("擦伤", ["damage_pipeline"]),
        "nick": ("迅击", ["attack_replacement", "action_restrictions"]),
        "push": ("推离", []),
        "sap": ("削弱", ["effect_dependencies"]),
        "slow": ("缓速", ["effect_dependencies"]),
        "topple": ("倾覆", []),
        "vex": ("侵扰", ["effect_dependencies"]),
    }
    page = next(p for p in ref["pages"] if p["page"] == 90)
    for key, (zh, mechanisms) in masteries.items():
        if not re.search(r"(?m)^" + key.title() + r"\s*$", page["text"]):
            raise ValueError("Missing SRD mastery heading: " + key)
        items.append(
            dict(
                id="weapon_mastery:" + key,
                kind="weapon_mastery",
                name=zh,
                english_name=key.title(),
                body="",
                evidence_quality="srd_mastery_heading",
                source=dict(
                    document="SRD_CC_v5.2.1.pdf", page=90, sha256=ref["sha256"]
                ),
                curated_mechanisms=mechanisms,
            )
        )
    return items


def scan(cache):
    catalog = json.loads(CATALOG.read_text())
    mechanisms = catalog["mechanisms"]
    source, missing, excluded = source_records(cache)
    indexed = defaultdict(list)
    for row in source:
        indexed[signature(row)].append(row)
    used = set()
    records = []
    for e in content.entries().values():
        if e["kind"] not in {"subclass", "feat", "feature", "spell"}:
            continue
        matches = indexed.get(signature(e), [])
        # The subclass document itself aggregates its intro plus related features.
        if e["kind"] == "subclass":
            matches = [
                s
                for s in source
                if s["kind"] == "subclass"
                and s["class_id"] == e["class_id"]
                and s.get("parent_subclass") == e["key"]
            ]
        used.update(s["source_id"] for s in matches)
        body = e["text"]
        quality = "catalog_full_text"
        if e.get("documentation") == "structured_index":
            quality = "index_only"
        if matches:
            body += "\n" + "\n".join(s["body"] for s in matches)
            quality = "full_cached_source"
        quality_issues = []
        if e["kind"] == "spell":
            base = next((s for s in cat.spells() if s["id"] == e["key"]), None)
            # Prefer the independently delimited local entry, not unreviewed
            # multi-column PDF extraction. Do not silently rewrite live data.
            if (
                base
                and e["key"] == "fireball"
                and "Otherworldly Steed" in base.get("text", "")
            ):
                quality_issues.append(
                    dict(
                        code="srd_cross_entry_text",
                        note="SRD提取正文混入异界坐骑数据卡；本次仅分析本地独立法术条目。",
                        source="rules/dnd2024/spells.json",
                    )
                )
        records.append(
            dict(
                id=e["id"],
                kind=e["kind"],
                name=e["name"],
                english_name=e["english_name"],
                class_id=e.get("class_id"),
                subclass_id=e.get("subclass_id"),
                level=e.get("level"),
                body=body,
                evidence_quality=quality,
                source=e["source"],
                source_records=[s["source"] for s in matches],
                source_quality_issues=quality_issues,
                srd_text_used_for_analysis=False if e["kind"] == "spell" else None,
                legacy_implementation=class_abilities.coverage(e),
                catalogued=True,
            )
        )
    source_only = []
    for row in source:
        if row["source_id"] in used:
            continue
        item = dict(
            row,
            id=row["source_id"],
            evidence_quality="full_cached_source",
            catalogued=False,
        )
        records.append(item)
        source_only.append(row["source_id"])
    records += common_records()
    for e in records:
        body = e.pop("body", "")
        norm = normal(e["english_name"])
        matched = []
        curated = []
        for m in mechanisms:
            pattern_hit = any(
                (
                    re.search(
                        r"(?<![a-z])" + re.escape(term) + r"(?![a-z])", body, re.I
                    )
                    if term.isascii()
                    else term in body
                )
                for term in m["patterns"]
            )
            # Curated probes supplement term matching, never certify a whole rule.
            name_hit = norm in {normal(n) for n in m["examples"]} or m["id"] in e.get(
                "curated_mechanisms", []
            )
            if pattern_hit or name_hit:
                matched.append(m["id"])
            if name_hit:
                curated.append(m["id"])
        e["candidate_mechanisms"] = matched
        e["curated_probe_mechanisms"] = curated
        e["semantic_review"] = "required"
        e["template_conversion"] = "not_converted"
        e["contract_assessment"] = (
            "extension_review_required" if matched else "core_candidate_needs_review"
        )
        e["interpreter_execution"] = "not_connected"
        if body:
            e["analysis_text_sha256"] = hashlib.sha256(body.encode()).hexdigest()
        e.pop("curated_mechanisms", None)
    by_kind = Counter(e["kind"] for e in records)
    canonical = Counter(e["kind"] for e in records if e.get("catalogued"))
    summary = dict(
        total_records=len(records),
        catalogue_records=sum(canonical.values()),
        catalogue_by_kind=dict(canonical),
        source_only_or_unmatched=len(source_only),
        source_only_by_kind=dict(
            Counter(e["kind"] for e in records if e.get("catalogued") is False)
        ),
        common_actions=by_kind["action"],
        additional_activities=by_kind["activity"],
        weapon_masteries=by_kind["weapon_mastery"],
        evidence_quality=dict(Counter(e["evidence_quality"] for e in records)),
        source_quality_findings=[
            dict(id=e["id"], issues=e["source_quality_issues"])
            for e in records
            if e.get("source_quality_issues")
        ],
        semantic_review_required=len(records),
        converted_definitions=0,
        interpreter_executable=0,
        mechanisms=[
            dict(
                id=m["id"],
                name=m["name"],
                contract_support=m["contract_support"],
                candidate_count=sum(
                    m["id"] in e["candidate_mechanisms"] for e in records
                ),
                curated_probe_ids=[
                    e["id"] for e in records if m["id"] in e["curated_probe_mechanisms"]
                ],
                description=m["description"],
            )
            for m in mechanisms
        ],
    )
    return dict(
        format_version=1,
        scope="Local D&D 2024 catalogue, available XPHB cache, SRD general actions, listed activities and weapon masteries; gear and magic items are outside this audit.",
        method="Exhaustive inventory plus conservative keyword candidates and named design probes. This is not an exhaustive semantic proof; no-hit entries still require review. Source-only records may be alias/index mismatches and are not automatically missing content.",
        inputs=dict(
            auditor_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            contract_code_sha256=hashlib.sha256(
                (ROOT / "app/rule_contract.py").read_bytes()
            ).hexdigest(),
            schema_sha256=hashlib.sha256(
                (ROOT / "rules/dnd2024/executor/rule-pack.schema.json").read_bytes()
            ).hexdigest(),
            reference_json_sha256=hashlib.sha256(
                (cat.ROOT / "reference.json").read_bytes()
            ).hexdigest(),
            spells_json_sha256=hashlib.sha256(
                (cat.ROOT / "spells.json").read_bytes()
            ).hexdigest(),
            legacy_registry_sha256=hashlib.sha256(
                (ROOT / "app/class_abilities.py").read_bytes()
            ).hexdigest(),
            content_sha256=hashlib.sha256(
                (cat.ROOT / "content.json").read_bytes()
            ).hexdigest(),
            mechanisms_sha256=hashlib.sha256(CATALOG.read_bytes()).hexdigest(),
            missing_cache_files=missing,
            excluded=excluded,
        ),
        summary=summary,
        entries=records,
    )


def markdown(report):
    s = report["summary"]
    lines = [
        "# 执行器模板 v0.1：全目录机制审计",
        "",
        "> 这是全目录清点、关键词候选扫描与定点设计核对，不是逐条规则已完整形式化的证明。无命中同样需要语义复核。模板样例不是已转换的生产目录，当前执行器尚未接线。",
        "",
        "## 范围",
        "",
        f"- 当前目录：{s['catalogue_records']} 条，分布："
        + "、".join(f"{k} {v}" for k, v in s["catalogue_by_kind"].items())
        + "。",
        f"- SRD通用动作：{s['common_actions']} 项；另列移动、擒抱、借机、装备等活动：{s['additional_activities']} 项。",
        f"- 武器精通：{s['weapon_masteries']} 项（SRD第90页）。",
        f"- 缓存来源中另有 {s['source_only_or_unmatched']} 条未与现有目录精确关联，可能涉及别名、章节拆分或未索引子条目，列入逐条复核，不能直接认定缺资料。",
        f"- 正式目录转换：{s['converted_definitions']} 条；新解释器可执行：{s['interpreter_executable']} 条。现有硬编码能力仍保留原状态。",
        "",
        "## 七大类之下需要补足的机制",
        "",
        "|机制|v0.1合同|候选记录数（可重叠，非已覆盖数）|需要补足|",
        "|---|---|---:|---|",
    ]
    for m in s["mechanisms"]:
        lines.append(
            f"|{m['name']}|{'部分可表达' if m['contract_support']=='partial' else '需要扩展'}|{m['candidate_count']}|{m['description']}|"
        )
    lines += ["", "## 定点核对样例", "", "|机制|已定位的代表条目|", "|---|---|"]
    names = {e["id"]: e["name"] for e in report["entries"]}
    for m in s["mechanisms"]:
        examples = list(dict.fromkeys(names[key] for key in m["curated_probe_ids"]))[:6]
        lines.append(
            "|" + m["name"] + "|" + ("、".join(examples) or "待人工定位") + "|"
        )
    lines += [
        "",
        "## 来源与目录待对齐的记录",
        "",
        "这里只报告精确关联未成功的原始记录；其中可能是父条目内的子动作，或归类为职业选项的内容，不会自动导入为重复能力。",
        "",
        "|名称|来源职业／分类|等级|",
        "|---|---|---:|",
    ]
    for e in report["entries"]:
        if e.get("catalogued") is False:
            lines.append(
                f"|{e['name']} / {e['english_name']}|{e.get('class_id') or e.get('source_category') or '选项'}|{e.get('level') or '—'}|"
            )
    lines += ["", "## 已确认的来源质量问题", ""]
    for finding in s["source_quality_findings"]:
        for issue in finding["issues"]:
            lines.append(f"- `{finding['id']}`：{issue['note']}（{issue['source']}）")
    if not s["source_quality_findings"]:
        lines.append("本次定点检查未检出已知串文；这不代表全部来源已校对。")
    lines += [
        "",
        "## 资料和复核边界",
        "",
        "- 缓存缺失："
        + ("、".join(report["inputs"]["missing_cache_files"]) or "无")
        + "。",
        "- 资料等级分布："
        + "、".join(f"{k} {v}" for k, v in s["evidence_quality"].items())
        + "。",
        "- `index_only` 不足以证明机制覆盖；`srd_locator_candidate` 只表示来源页候选，仍需核对具体段落。",
        "- `source_only_or_unmatched` 明细保存在JSON中。来源索引为缓存文件、集合及记录下标，附文件哈希；报告不复制规则正文。",
        "- 每条记录都保留 `semantic_review=required`；定点样例只验证设计缺口，不等同整条内容已转换或通过规则测试。",
        "- 目录版本与来源哈希会写入JSON；本报告只覆盖当前本地资料，不声称覆盖未来扩展书或所有规则例外。",
        "",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--cache-dir", type=Path, default=ROOT / ".runtime/rules-source-cache"
    )
    parser.add_argument("--output-dir", type=Path, default=ROOT / "docs/examples")
    args = parser.parse_args()
    result = scan(args.cache_dir)
    args.output_dir.mkdir(exist_ok=True, parents=True)
    (args.output_dir / "rule-contract-audit.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    )
    (args.output_dir / "rule-contract-audit.zh-CN.md").write_text(markdown(result))
    print(
        json.dumps(
            {k: v for k, v in result["summary"].items() if k != "mechanisms"},
            ensure_ascii=False,
        )
    )
