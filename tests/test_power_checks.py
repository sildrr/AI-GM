"""Run against a temporary campaign with a scripted DM."""
import json
import pytest
from app import models, rule_decisions, session_flow
import time
from fastapi.testclient import TestClient

from app import dnd2024 as dnd, inventory
from app.main import create_app, character
from app.store import emit


@pytest.fixture
def game(tmp_path):
    app = create_app(tmp_path, battle_lab=False)
    with TestClient(app) as host:
        host.post("/api/auth/register", json=dict(username="host", password="test-password"))
        rid = host.post("/api/rooms", json=dict(name="叙事检定测试")).json()["id"]
        app.state.store.put("profiles", dict(id="fake", model="test", tools=True))
        with app.state.store.edit(rid) as room:
            room.update(party_confirmed=True, character_creation_ids=[], dm_profile="fake", round=2)
            ai = character("米拉", "德鲁伊", None, "fake", "ai")
            dnd.initialize(ai)
            inventory.ensure_character(room, ai)
            room["characters"].append(ai)
            for c in room["characters"]:
                c["dnd"]["configured"] = True
            emit(room, "narration", "一匹马在河边饮水。", "DM", round=1)
        yield app, host, rid


def wait_room(app, rid, predicate):
    for _ in range(300):
        room = app.state.store.get("rooms", rid)
        if predicate(room):
            return room
        time.sleep(0.01)
    raise AssertionError(room.get("error") or "等待结果超时")


def sheet(c, cls, level=1, subclass=None):
    c["dnd"] = dnd.make_sheet(c, cls)
    c["dnd"].update(level=level, subclass=subclass, slots=dnd.slots(cls, level, subclass))
    dnd.refresh(c)
    return c["dnd"]


def setup_power(app, rid):
    with app.state.store.edit(rid) as room:
        c = room["characters"][0]
        sheet(c, "druid")["prepared"] = ["speak-with-animals"]
        return dict(actor_id=c["id"], version=c["control_version"], kind="spell",
                    power_id="speak-with-animals", slot=1, description="问马是否见过路人。")


def table(host, rid, path, request_id, **data):
    return host.post(f"/api/rooms/{rid}/table/{path}", json=dict(request_id=request_id, **data))


def roll(host, rid, check_id):
    return host.post(f"/api/rooms/{rid}/dnd/command", json={
        "request_id": "roll-" + check_id, "command": {"op": "resolve_check", "check_id": check_id}})


@pytest.mark.parametrize("multi", [False, True])
def test_power_confirm_and_resume(game, monkeypatch, multi):
    app, host, rid = game
    data = setup_power(app, rid)
    calls = []
    with app.state.store.edit(rid) as room:
        pc, ai, *_ = room["characters"]
        pc["dnd"]["heroic_inspiration"] = multi
        checks = [dict(kind="check", skill="animal-handling", dc=12)]
        if multi:
            checks += [dict(kind="save", ability="wis", dc=10, actor_id=ai["id"]), checks[0]]

    async def complete(profile, messages, tools=None):
        if tools:
            calls.append("rule")
            return dict(tool_calls=[dict(id="ruling", type="function", function=dict(
                name="adjudicate_story_power", arguments=json.dumps(dict(allowed=True, reason="可以", checks=checks))))])
        calls.append("text")
        outcome = json.loads(messages[-1]["content"].split("本次剧情效果：")[-1])["result"]
        assert len(outcome["checks"]) == len(checks)
        if calls.count("text") == 1:
            raise models.ModelError("模拟叙述中断")
        return dict(content="马压低头。")

    monkeypatch.setattr(models, "complete", complete)
    assert table(host, rid, "story-power", "first-use", **data).is_success
    room = wait_room(app, rid, lambda r: not r["busy"])
    assert room["story_power"]["status"] == "checking", room["error"]
    job_id = room["story_power"]["id"]
    assert not table(host, rid, "story-power/retry", "retry-early", job_id=job_id).is_success
    assert room["characters"][0]["dnd"]["slots"]["1"]["remaining"] == 1
    first = room["pending_checks"][0]["id"]
    result = roll(host, rid, first)
    assert result.is_success, result.text
    if multi:
        for i in range(2):
            room = wait_room(app, rid, lambda r: not r["busy"] and bool(rule_decisions.pending(r)))
            w, = rule_decisions.public(room, room["host"])
            res = host.post(f"/api/rooms/{rid}/rules/decision", json=dict(
                request_id=f"choice-no-{i}", window_id=w["id"], control_version=w["control_version"],
                expected_revision=room["revision"], choice="decline"))
            assert res.is_success, res.text
            if not i:
                room = wait_room(app, rid, lambda r: not r["busy"] and r.get("pending_checks")
                                 and r["pending_checks"][0]["actor_id"] == pc["id"])
                assert roll(host, rid, room["pending_checks"][0]["id"]).is_success
    room = wait_room(app, rid, lambda r: not r["busy"] and r["error"])
    assert room["story_power"]["status"] == "narration", room["error"]
    assert not session_flow.scene_check_results(room)
    assert table(host, rid, "story-power/retry", "retry-narrate", job_id=job_id).is_success
    room = wait_room(app, rid, lambda r: not r["busy"] and not r.get("story_power"))
    assert calls == ["rule", "text", "text"]
    assert room["characters"][0]["dnd"]["slots"]["1"]["remaining"] == 1
    assert len([e for e in room["events"] if e.get("operation") == "check"]) == len(checks)
    assert room["events"][-1]["text"] == "马压低头。"


@pytest.mark.parametrize("automatic", [True, False])
def test_unissued_check_recovery(game, monkeypatch, automatic):
    app, host, rid = game
    text = "**艾林，请在界面进行一次感知（察觉）检定，计入同伴的神导术。**"
    with app.state.store.edit(rid) as room:
        actor = room["characters"][0]["id"]
        if automatic:
            room.update(busy=True, run_id="finish")
        else:
            seq = emit(room, "narration", text, "DM", round=room["round"]-1)["seq"]

    async def complete(*args, **kwargs):
        return dict(tool_calls=[dict(function=dict(name="request_story_checks", arguments=json.dumps({
            "checks":[dict(kind="check", actor_id=actor, skill="perception", dc=13)]})))])

    monkeypatch.setattr(app.state.engine, "complete", complete)
    if automatic:
        host.portal.call(app.state.engine.commit_dm, rid, "finish", text)
    else:
        assert host.get(f"/api/rooms/{rid}").json()["unissued_check"] == seq
        assert table(host, rid, "review-check", "review-now", seq=seq).is_success
    room = wait_room(app, rid, lambda r:not r["busy"])
    check, = room["pending_checks"]
    assert check["actor_id"] == actor and check["command"]["skill"] == "perception"
    assert not table(host, rid, "review-check", "review-again", seq=room["events"][-2]["seq"]).is_success
    assert not session_flow.scene_check_results(room)


def test_dispel_magic_is_a_confirmed_check(game):
    from app import story_powers as powers
    app, host, rid = game
    room = app.state.store.get("rooms", rid)
    caster = room["characters"][0]
    s = sheet(caster, "wizard", 20, "abjurer")
    s["prepared"] = ["dispel-magic"]
    room["story_power"] = job = dict(id="dispel", name="解除魔法", actor_id=caster["id"], member=caster["owner"],
        version=caster["control_version"], kind="spell", power_id="dispel-magic", option=None, ritual=False, slot=3)
    job["result"] = powers.result_for(room, job, powers.Decision(allowed=True, reason="解除法术",
        dispel_targets=[dict(name="法术", rank=6),dict(name="法术二",rank=1)]))
    powers.next_check(room, job)
    assert job["status"] == "checking"
    session_flow.resolve_check(room, room["pending_checks"][0]["id"])
    assert job["status"] == "narration"
    assert job["result"]["checks"][0]["dc"] == 16
    assert job["result"]["checks"][0]["bonus"] >= 6
    assert "法术二" in job["result"]["dispelled"]


def test_ai_spell_resumes_without_duplicate_declaration(game, monkeypatch):
    app, host, rid = game
    with app.state.store.edit(rid) as room:
        caster = room["characters"][1]
        caster["companion_id"] = "claude"
        sheet(caster,"druid")["prepared"] = ["speak-with-animals"]
    calls = []

    async def complete(profile, messages, tools=None):
        names = {tool["function"]["name"] for tool in tools or []}

        def tool(name, **kwargs):
            calls.append(name)
            return dict(role="assistant", tool_calls=[dict(id=name, type="function", function=dict(
                name=name, arguments=json.dumps(kwargs)))])
        if "declare_story_spell" in names and caster["id"] in messages[0]["content"]:
            return tool("declare_story_spell", power_id="speak-with-animals", slot=1, description="我询问马匹。")
        if "adjudicate_story_power" in names:
            return tool("adjudicate_story_power", allowed=True, reason="可以",
                        checks=[dict(kind="check", skill="animal-handling", dc=10)])
        if "本次剧情效果：" in messages[-1]["content"]:
            return dict(content="马低下头。")
        if "settle_scene" in names:
            return tool("settle_scene", completed_quests=[], rewards=[], elapsed_seconds=0)
        return dict(content="环顾四周。")

    monkeypatch.setattr(models, "complete", complete)
    assert host.post(f"/api/rooms/{rid}/turn").is_success
    room = wait_room(app, rid, lambda r: r["round"] == 3 or r["error"])
    assert not room["error"]
    assert calls == ["declare_story_spell","adjudicate_story_power","settle_scene"]
    cast, = [e for e in room["events"] if e["kind"]=="story_power"]
    assert cast["description"] == "我询问马匹。" and cast["companion_id"] == "claude"
    assert room["characters"][1]["dnd"]["slots"]["1"]["remaining"] == 1
    assert len([e for e in room["events"] if e.get("operation")=="check"])==1
