import asyncio

from app import scene_settlement, story_focus, theater
from app.engine import Engine
from app.store import emit
from test_theater import show


def settle(room, ids):
    return scene_settlement.apply(room, scene_settlement.Settlement(
        completed_quests=[], rewards=[], elapsed_seconds=0, focus_actor_ids=ids))


def test_two_solo_scenes_widen_before_final_narration(show):
    _, r = show
    a, b, *rest = r["characters"]
    solo = [a["id"]]
    r["round"] = 9
    story_focus.set_current(r, solo)
    assert settle(r, solo)["focus_actor_ids"] == solo
    emit(r, "scene_settlement", "", audience="gm", round=8, receipt=dict(focus_actor_ids=solo))
    r["round"] = 10
    story_focus.set_current(r, solo)
    assert a["name"] in story_focus.theater_handoff(r)
    assert settle(r, solo)["theater_focus_widened"]
    assert settle(r, solo)["focus_actor_ids"] == []
    assert settle(r, [b["id"]])["focus_actor_ids"] == [b["id"]]
    assert settle(r, solo+[b["id"]])["focus_actor_ids"] == solo+[b["id"]]
    assert "theater_focus_widened" not in settle(dict(r, theater=False), solo)
    for c in [b, *rest]:
        c["hp"] = 0
    assert settle(r, solo)["focus_actor_ids"] == solo


def test_direct_address_and_backup(show):
    store, r = show
    for profile in store.profiles.values():
        profile["demo"] = False
    a,b,c,d = r["characters"]
    with store.edit(r["id"]) as live:
        live.update(round=2, run_id="run", busy=True)
        emit(live, "narration", "羊嘀咕着，低得几乎听不见。", round=1)
        for actor, text in zip((a,b,c,d), [
            "我守着门。", f'“{a["name"]}，门框也要打包带走？”',
            "我抓紧绳子。", f'我从{b["name"]}打开的门挤出去。“{c["name"]}，快跑！”',
        ]):
            emit(live, "action", text, actor["name"], round=2, character_id=actor["id"])
    engine = Engine(store)
    calls = []
    async def respond(rid, purpose, profile, messages, **context):
        calls.append(context["character_id"])
        if len(calls) == 2:
            assert "门框也要打包" in messages[-1]["content"].split("要接的原话或动作")[-1]
            return dict(content=a["name"]+"：门框算你的行李。")
        return dict(content="<PASS>")
    engine.complete_once = respond
    asyncio.run(theater.exchange(engine, store.get("rooms",r["id"]), "run"))
    assert calls == [c["id"],a["id"],b["id"]]
    events = store.get("rooms",r["id"])["events"]
    assert [e["text"] for e in events if e["kind"]=="stage_reply"] == ["门框算你的行李。"]
