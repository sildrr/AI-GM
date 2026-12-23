import asyncio
import json
import sqlite3
import zlib

from scripts.theater.analysis.__main__ import build
from scripts.theater.analysis.analyze import analyze
from scripts.theater.analysis.source import extract
from scripts.theater.analysis.editor import review

PLAYERS = [dict(name="甲", id="a"), dict(name="乙", id="b")]


def frame(n, *events, **extra):
    return dict(revision=n, party=PLAYERS, events=list(events), **extra)


def sample():
    return [
        frame(
            1,
            dict(seq=1, kind="narration", text="有一封信", round=1),
            cast={"dm": "demo"},
        ),
        frame(
            2,
            dict(
                seq=2,
                kind="action",
                text="我拆信\n角色台词：「请看」",
                character_id="b",
                round=2,
            ),
            table_talk=[
                dict(
                    after_seq=1,
                    round=2,
                    player="甲",
                    character_id="a",
                    phase="提议",
                    text="拆开吧",
                )
            ],
        ),
    ]


def test_talk_and_roleplay_are_distinct():
    cast, rows, battles = extract(sample())
    assert [r["id"] for r in rows] == ["E1", "T2.0", "E2"]
    assert rows[2]["roleplay"] == "请看" and rows[2]["text"] == "我拆信"
    item = dict(
        type="interaction",
        title="拆信",
        why="提议得到采纳",
        importance=4,
        refs=["T2.0", "E2"],
        adoptions=[["T2.0", "E2"]],
    )
    story, stats, clips, dropped = analyze(
        cast,
        rows,
        battles,
        [item, dict(item, refs=["E1", "E999"]), dict(item, type="callback")],
    )
    assert len(dropped) == 2 and len(clips) == 1
    assert stats["a"]["adopted"] == item["adoptions"]
    assert clips[0]["participants"] == ["a", "b"]
    assert story[-1]["refs"] == item["refs"]


def test_frame_only_export(tmp_path):
    db = tmp_path / "game.sqlite3"
    with sqlite3.connect(db) as connection:
        connection.execute("create table frames(revision integer, payload blob)")
        for f in sample():
            connection.execute(
                "insert into frames values(?,?)",
                (f["revision"], zlib.compress(json.dumps(f).encode())),
            )
    before = db.read_bytes()
    out = asyncio.run(build(tmp_path))
    assert "1 条桌上发言" in out.read_text()
    assert "请看" in (out.parent / "evidence.md").read_text()
    assert before == db.read_bytes()


def test_battle_credit_and_fallback():
    def board(n, hp, *events):
        return dict(
            state=dict(
                id="x",
                revision=n,
                round=1,
                creatures={
                    k: dict(
                        name=k,
                        side="party" if k == "a" else "enemy",
                        hp=10 if k == "a" else hp,
                    )
                    for k in ("a", "w", "z")
                },
            ),
            events=events,
            active=True,
        )

    hits = [
        dict(
            kind="damage", actor_id="a", target=k, amount=29, hp_lost=11, attack_id="s"
        )
        for k in ("w", "z")
    ]
    frames = sample() + [
        frame(3, battle=board(1, 11)),
        frame(4, battle=board(2, 0, *hits)),
    ]
    _, stats, clips, _ = analyze(*extract(frames), [])
    assert stats["a"]["counters"]["damage"] == 22
    assert stats["a"]["counters"]["downs"] == 2
    assert clips[0]["type"] == "multi"
    frames[-1]["events"] = [
        dict(seq=3, kind="battle", operation="fallback", text="接管")
    ]
    _, stats, clips, _ = analyze(*extract(frames), [])
    assert not clips and not stats["a"]["counters"]["damage"]


def test_editor_cache(tmp_path, monkeypatch):
    calls = []

    async def complete(profile, messages, **kw):
        calls.append(messages)
        return {"content": '{"clips":[]}'}

    monkeypatch.setattr("app.models.complete", complete)
    rows = extract(sample())[1]
    profile = dict(model="model", id="editor")
    for _ in range(2):
        assert asyncio.run(review(rows, profile, tmp_path)) == []
    assert len(calls) == 1
    rows[-1]["text"] = "没有拆信"
    asyncio.run(review(rows, profile, tmp_path))
    assert len(calls) == 2
