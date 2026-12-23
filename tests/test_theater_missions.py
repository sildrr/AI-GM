import asyncio
import json
from types import SimpleNamespace
import pytest
from app import theater, theater_table as table
from app.engine import dm_context_messages, pc_messages
from scripts.theater import show as program
from scripts.theater.analysis.source import extract, frames
from scripts.theater.analysis.analyze import analyze
from scripts.theater.transcript import write
from test_theater import show


@pytest.fixture
def game(show):
    store, r = show
    with store.edit(r["id"]) as room:
        room["player_table"] = True
        program.configure(room)
        for c in room["characters"]:
            c["name"] = table.name(c)
    for p in store.profiles.values():
        p["demo"] = False
    return store, store.get("rooms", r["id"])


def test_private_context(game, monkeypatch):
    monkeypatch.setattr("app.knowledge.gm_context", lambda room: "sample")
    store, r = game
    specs = r["theater_show"]["missions"]
    assert "天然呆" in theater.PLAYERS["deepseek"]["personality"]
    for actor in r["characters"]:
        card = table.private_card(r, actor, 2)
        for k, s in specs.items():
            assert (s["goal"] in card) == (k == actor["companion_id"])
        assert table.reveals_card(r, actor, "我的秘密任务是……")
        assert not table.reveals_card(r, actor, "这次谁来开门？")
        messages, _ = pc_messages(r, actor, store.profiles[actor["profile_id"]], False)
        assert all(s["goal"] not in str(messages) for s in specs.values())
    for protocol in ("openai", "responses"):
        prompt = dm_context_messages(r, dict(protocol=protocol), "DM")
        assert all(s["goal"] not in str(prompt) for s in specs.values())


def test_evidence_and_targets(game):
    _, r = game
    missions = r["theater_show"]["missions"]
    lines = {
        i: dict(scene=2, player=p)
        for i, p in enumerate(
            ["gemini", "claude", "claude", "gpt", "deepseek", "gpt"], 1
        )
    }

    def judge(owner, refs):
        return program.verdicts(
            json.dumps(
                dict(
                    decisions=[
                        dict(
                            owner=owner,
                            status="completed",
                            evidence=refs,
                            reason="确有发言",
                        )
                    ]
                )
            ),
            missions,
            lines,
            0,
        )

    assert not judge("gemini", [1, 2, 3])
    assert judge("gemini", [1, 2, 4])
    assert not judge("deepseek", [4, 5])
    assert not judge("deepseek", [5, 2])
    assert judge("deepseek", [5, 6])
    with pytest.raises(ValueError):
        judge("gemini", [1, 2, 99])


def test_interviews_judge_resume_and_credits(game):
    store, r = game
    calls = []
    decisions = []

    async def complete(rid, purpose, profile, messages, **kw):
        calls.append(purpose)
        if purpose == "show_judge":
            return dict(content=json.dumps(dict(decisions=decisions)))
        assert all(
            m["goal"] not in str(messages)
            for m in r["theater_show"]["missions"].values()
        )
        if purpose == "show_intro":
            return dict(content="我是" + profile["id"])
        others = [k for k in r["theater_show"]["missions"] if k != profile["id"]]
        return dict(
            content=json.dumps(
                dict(
                    guesses={k: "让大家鼓掌" for k in others},
                    votes={k: others[0] for k in program.AWARDS},
                )
            )
        )

    engine = SimpleNamespace(store=store, complete=complete)

    def live():
        return store.get("rooms", r["id"])

    for _ in range(2):
        asyncio.run(program.introduce(engine, live()))
    assert calls.count("show_intro") == 4

    def speak(key, text, turn):
        with store.edit(r["id"]) as room:
            c = next(c for c in room["characters"] if c["companion_id"] == key)
            room.update(round=turn)
            table.comment(room, c, text, None)

    speak("deepseek", "你说我这脑瓜怎么样？", 2)
    decisions.append(
        dict(owner="deepseek", status="progress", evidence=[1], reason="主动试探")
    )
    asyncio.run(program.judge(engine, live()))
    actor = live()["characters"][0]
    assert "先别" in table.private_card(live(), actor, 3)
    assert "仅你可见" in table.private_card(live(), actor, 5)
    speak("gpt", "你确实比我聪明。", 3)
    decisions[0].update(status="completed", evidence=[1, 2], reason="明确比较")
    for _ in range(2):
        asyncio.run(program.judge(engine, live()))
    assert calls.count("show_judge") == 2
    assert "已结束" in table.private_card(live(), actor, 4)
    assert not any(x["phase"] == "任务揭晓" for x in program.program(live()))
    for _ in range(2):
        asyncio.run(program.close(engine, live()))
    assert calls.count("show_ballot") == 4
    rows = program.program(live())
    assert sum(x["phase"] == "匿名票数" for x in rows) == 5
    assert sum(x["phase"] == "赛后猜测" for x in rows) == 12
    assert not any("votes" in x for x in rows)
    assert live()["events"] == r["events"]
    write(store, live(), "finished")
    text = store.path.with_name("transcript.md").read_text()
    assert text.index("赛后猜测") < text.index("任务揭晓") < text.index("匿名票数")
    data = extract(frames(store.path.parent))
    _, _, clips, _ = analyze(*data, [])
    assert len([x for x in clips if x["type"] == "mission"]) == 2
    assert len(clips[-1]["refs"]) == 3
    from scripts.theater.analysis.__main__ import build
    from scripts.theater.editorial import inputs, compile_script

    asyncio.run(build(store.path.parent))
    units, _ = inputs(store.path.parent / "production")
    assert units["G-gpt-claude"]["subject"] == "Claude"
    opening = [k for k in units if k.startswith(("I-", "M-"))]
    assert len(opening) == 8

    def compile_beats(beats):
        return compile_script(
            units, dict(title="节目", chapters=[dict(title="正片", beats=beats)])
        )

    assert compile_beats(opening + ["G-gpt-claude", "R-claude", "V-0"])
    with pytest.raises(ValueError):
        compile_beats(opening[1:])
    with pytest.raises(ValueError):
        compile_beats(opening + ["R-claude", "G-gpt-claude"])


def test_intro_identity(game):
    store, r = game
    actor = next(c for c in r["characters"] if c["companion_id"] == "gpt")
    replies = iter(["我是Codex，演GPT", "我是GPT，游荡者。"])

    async def complete(*args, **kwargs):
        return dict(content=next(replies))

    engine = SimpleNamespace(store=store, complete=complete)
    assert asyncio.run(program.intro_line(engine, r, actor)) == "我是GPT，游荡者。"


def test_overrides(game):
    _, r = game
    program.configure(r, {"claude": "bold"})
    assert r["theater_show"]["missions"]["claude"]["id"] == "bold"
    with pytest.raises(ValueError):
        program.configure(r, {"gpt": "bold"})


def test_fact_and_reminder(game):
    from app.store import emit

    _, r = game
    emit(r, "action", "现在就请您念吧。", "Claude", round=5)
    emit(r, "narration", "羊开口了", "DM", round=5)
    emit(r, "narration", "未公开", audience="gm", round=5)
    facts = table.public_facts(r, 9)
    assert "现在就请您念吧" in str(facts) and "未公开" not in str(facts)
    missions = r["theater_show"]["missions"]
    line = {1: dict(player="claude", scene=8)}

    def judge(refs):
        d = dict(
            owner="claude",
            status="progress",
            evidence=[1],
            reason="指责",
            fact_ids=refs,
        )
        return program.verdicts(
            json.dumps(dict(decisions=[d])), missions, line, 0, facts
        )

    assert not judge([]) and not judge([99999])
    card = missions["gpt"]
    assert not table.task_reminder(card, 3) and table.task_reminder(card, 11)
    card["reminded"] = 11
    assert not table.task_reminder(card, 13) and table.task_reminder(card, 14)
    card["history"] = [dict(scene=14)]
    assert not table.task_reminder(card, 17) and table.task_reminder(card, 18)


def test_cast_retry(game, monkeypatch):
    from app import story_powers
    from app.engine import Engine
    from app.store import emit

    store, r = game
    with store.edit(r["id"]) as live:
        live.update(round=9, run_id="retry", busy=True, paused=False, table_plan=9)
        emit(live, "narration", "白羊站在院子里。", "DM", round=8)
        for c in live["characters"]:
            if c["companion_id"] != "claude":
                emit(live, "action", "等待", c["name"], character_id=c["id"], round=9)
            else:
                actor = c
    for text in (
        "我先不施展解除魔法",
        "我不施放解除魔法",
        "我建议同伴使用解除魔法",
        "刚才我尝试解除魔法失败了",
        "我询问是否可以施展解除魔法",
        "我停止施法，守住门。",
    ):
        assert table.undeclared_spell(actor, text) is None
    calls = []

    async def complete(self, rid, purpose, profile, messages, tools=None, **kw):
        calls.append(purpose)
        if len(calls) == 1:
            return dict(
                content=json.dumps(
                    dict(action="我走到羊旁边，便立刻开始施展解除魔法。")
                )
            )
        assert tools and "未执行" in messages[-1]["content"]
        args = json.dumps(
            dict(power_id="dispel-magic", slot=3, description="解除白羊变形")
        )
        return dict(
            tool_calls=[dict(function=dict(name="declare_story_spell", arguments=args))]
        )

    async def stop_after_staging(*args):
        return False

    monkeypatch.setattr(Engine, "complete", complete)
    monkeypatch.setattr(story_powers, "run", stop_after_staging)
    asyncio.run(Engine(store).run(r["id"], "retry"))
    final = store.get("rooms", r["id"])
    assert calls == ["pc_action", "pc_action"], final.get("error")
    assert final["story_power"]["power_id"] == "dispel-magic", final.get("error")
    assert [
        e["kind"]
        for e in final["events"]
        if e.get("character_id") == actor["id"] and e.get("round") == 9
    ] == ["story_power"]


def test_other_caster(game):
    _, r = game
    actor = next(c for c in r["characters"] if c["companion_id"] == "claude")
    for action in [
        "我掩护Gemini施展侦测魔法",
        "我就示意大家先蹲下，让Gemini在树后重新施展侦测魔法。",
        "我等 Gemini 施展侦测魔法结束后再跟上",
        "我守着Gemini小姐继续施展侦测魔法",
    ]:
        assert table.undeclared_spell(actor, action, ["Gemini"]) is None
    for action in ["我对Gemini施展侦测魔法", "我掩护Gemini，同时自己施展侦测魔法"]:
        assert table.undeclared_spell(actor, action, ["Gemini"]) == "侦测魔法"


def test_reminder_does_not_cancel_exchange(game):
    from app.store import emit

    store, r = game
    with store.edit(r["id"]) as live:
        live.update(round=18)
        emit(live, "narration", "前方有追兵。", "DM", round=17)
    calls = []

    async def complete(*args, **kwargs):
        calls.append(args[3])
        return dict(content="我去看路。" if len(calls) == 1 else "<PASS>")

    engine = SimpleNamespace(store=store, complete_once=complete)
    asyncio.run(table.exchange(engine, store.get("rooms", r["id"]), "plan"))
    saved = store.get("rooms", r["id"])
    assert saved["table_plan"] == 18 and saved["table_talk"][-1]["text"] == "我去看路。"
    assert any(
        c.get("reminded") == 18 for c in saved["theater_show"]["missions"].values()
    )
    with store.edit(r["id"]) as live:
        emit(live, "action", "我去看路。", "GPT", round=18)
    calls.clear()
    asyncio.run(table.exchange(engine, store.get("rooms", r["id"]), "react"))
    assert not calls


@pytest.mark.parametrize("key", ["none", "unknown-spell", "mending", "guidance"])
def test_invalid_power_then_ordinary_action(game, monkeypatch, key):
    from app.engine import Engine
    from app.store import emit

    store, r = game
    with store.edit(r["id"]) as live:
        live.update(round=43, run_id="retry", busy=True, paused=False, table_plan=43)
        emit(live, "narration", "你们回到了弯道。", "DM", round=42)
        for c in live["characters"]:
            if c["companion_id"] == "claude":
                actor = c
            else:
                emit(live, "action", "等待", c["name"], character_id=c["id"], round=43)
    calls = []

    async def complete(self, rid, purpose, profile, messages, tools=None, **kw):
        assert purpose == "pc_action"
        calls.append(bool(tools))
        if len(calls) == 1:
            args = json.dumps(
                dict(
                    power_id=key,
                    kind="feature" if key == "mending" else "spell",
                    description={
                        "mending": "（不施法，仅提交普通行动）我守着来路",
                        "guidance": "（占位：本次不施法）",
                        "unknown-spell": "向目标施法",
                    }.get(key, "（不发新法术，转为普通行动）"),
                )
            )
            return dict(
                tool_calls=[
                    dict(function=dict(name="declare_story_spell", arguments=args))
                ]
            )
        assert "未执行" in messages[-1]["content"]
        return dict(
            content=json.dumps(
                dict(action="我向队友汇报窗边看到的情况。", player_comment="我回来了。")
            )
        )

    async def stop_after_comment(self, room, run):
        if any(
            e["kind"] == "action" and e.get("character_id") == actor["id"]
            for e in room["events"]
        ):
            with store.edit(room["id"]) as live:
                live["busy"] = False

    monkeypatch.setattr(Engine, "complete", complete)
    monkeypatch.setattr(table, "answer_comment", stop_after_comment)
    asyncio.run(Engine(store).run(r["id"], "retry"))
    final = store.get("rooms", r["id"])
    assert calls == [True, key == "unknown-spell"]
    assert not final.get("story_power")
    assert [
        e["kind"]
        for e in final["events"]
        if e.get("character_id") == actor["id"] and e.get("round") == 43
    ] == ["action"]
    assert (
        next(c for c in final["characters"] if c["id"] == actor["id"])["dnd"]["slots"]
        == actor["dnd"]["slots"]
    )


def test_draft_pacing_hints(game):
    _, room = game
    room["events"] = [
        dict(
            kind="narration",
            text="看清了。",
            round=n,
            story_location={"location": "林缘"},
            audience="public",
        )
        for n in [1, 2, 3]
    ]
    assert "幕末地点相同" in table.pacing_cue(room)
    room["events"][0]["story_location"]["location"] = "树屋"
    assert not table.pacing_cue(room)
    for e in room["events"][1:]:
        e["text"] = "“你们商量好了吗？”"
    assert "以问题收尾" in table.pacing_cue(room)
    room["events"].append(
        dict(kind="rules", operation="check", result={"success": False}, audience="gm")
    )
    assert "公开检定失败" not in table.pacing_cue(room)
    room["events"][-1]["audience"] = "public"
    assert "公开检定失败" in table.pacing_cue(room)
    room["player_table"] = False
    assert table.pacing_cue(room) == ""
