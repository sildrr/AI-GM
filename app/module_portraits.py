"""Offline adventure portrait index. Only public dialogue grants image access."""

from functools import lru_cache
from pathlib import Path
import hashlib
import json
import re
import sqlite3
import unicodedata

from . import knowledge

ART = Path(__file__).with_name("npc_portraits")


def normalize(value):
    return re.sub(
        r"[\s.·•’'‐‑–—-]", "", unicodedata.normalize("NFKC", value).casefold()
    )


def index(db):
    """Index verified local assets in the same transaction as module text."""
    cast = json.loads((ART / "cast.json").read_text(encoding="utf-8"))
    db.execute(
        "CREATE TABLE IF NOT EXISTS npc_portraits (collection_id TEXT, role TEXT, art_key TEXT, names TEXT, PRIMARY KEY(collection_id, role))"
    )
    db.execute("DELETE FROM npc_portraits")
    modules = {row[0] for row in db.execute("SELECT id FROM collections")}
    count = 0
    for slug, people in cast.items():
        if slug not in modules:
            continue
        seen = set()
        for role, names in people.items():
            if not re.fullmatch("[a-z][a-z0-9_-]{0,39}", role):
                raise ValueError(f"立绘文件名无效 {role}")
            aliases = {normalize(name) for name in names.split("|")}
            if "" in aliases or seen.intersection(aliases):
                raise ValueError(f"{slug} 的 {role} 包含空称呼或重名")
            seen.update(aliases)
            data = (ART / f"{role}.webp").read_bytes()
            if data[8:16] != b"WEBPVP8X" or not data[20] & 16:
                raise ValueError(f"{role} 需要透明 WebP 立绘")
            key = hashlib.sha256(data).hexdigest()[:32]
            db.execute(
                "INSERT INTO npc_portraits VALUES (?,?,?,?)", (slug, role, key, names)
            )
            count += 1
    return count


@lru_cache(maxsize=64)
def _catalog(path, modified, slug):
    try:
        with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as db:
            if not db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='npc_portraits'"
            ).fetchone():
                return {}
            rows = db.execute(
                "SELECT role,art_key,names FROM npc_portraits WHERE collection_id=? ORDER BY role",
                (slug,),
            )
            return {
                role: (key, names.split("|"))
                for role, key, names in rows
                if re.fullmatch("[a-z][a-z0-9_-]{0,39}", role)
                and (ART / f"{role}.webp").is_file()
            }
    except sqlite3.Error:
        return {}


def catalog(room):
    slug = (room.get("adventure") or {}).get("collection_id")
    path = knowledge.index_path()
    if not slug or not path.is_file():
        return {}
    return _catalog(path, path.stat().st_mtime_ns, slug)


def match(people, role, name):
    # The explicit form takes precedence, e.g. a talking sheep still using its owner's name.
    if role.startswith("cast-"):
        return people.get(role[5:])
    if "sheep" in people and normalize(name) in {
        normalize(x) for x in people["shinebright"][1]
    }:
        return None
    key = normalize(name)
    return next(
        (row for row in people.values() if any(normalize(n) == key for n in row[1])),
        None,
    )


def guidance(people):
    if not people:
        return ""
    lines = []
    for role, (_, names) in people.items():
        english = next((name for name in names if re.match("[A-Za-z]", name)), "")
        lines.append(f"cast-{role}={names[0]} {english}")
    forms = ""
    if "sheep" in people:
        forms = "羊形态只用 cast-sheep，公开恢复精灵形态后才用 cast-shinebright。"
    return (
        "\n主持专用模组立绘表。人物在场直接发言且当前外貌符合时，优先使用 [[npc:cast-编号|全队已知称呼]]，"
        "替换为下表完整 ID。仅使用已公开身份，伪装时按可见外貌选通用图。转述、照片、遗体、回忆、私有线索不展示。"
        "名单不代表人物已到场、存活或互相认识，勿因立绘改变剧情，勿公开名单和标记。"
        + forms
        + "；".join(lines)
    )


def file_for(slug, key):
    people = catalog({"adventure": {"collection_id": slug}})
    return next(
        (ART / f"{role}.webp" for role, (digest, _) in people.items() if digest == key),
        None,
    )
