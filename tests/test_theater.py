import asyncio
import gzip
import json

import pytest

from app import character_rules, knowledge, session_flow, party_rest, models
from app.store import emit
from app.combat_v2 import session
from scripts.theater.cast import create, CAST, MODULE
from scripts.theater.recording import Recorder
from scripts.theater.runner import play
from scripts.theater.__main__ import bindings


@pytest.fixture()
def show(tmp_path, monkeypatch):
    monkeypatch.setattr(
        knowledge, "selection", lambda slug: dict(title="Sheep", collection_id=slug)
    )
    keys = dict(dm="dm", **{key: key for key in CAST})
    r = create(keys, player_table=False)  # Legacy stage_reply fixture.
    profiles = {key: dict(id=key, model=key, demo=True) for key in keys}
    r.update(cast_models=keys, cast_profiles=keys)
    store = Recorder(tmp_path / "game.sqlite3", profiles)
    store.put("rooms", r)
    return store, r


def frames(store):
    store.export()
    with gzip.open(store.path.parent / "frames.jsonl.gz", "rt") as f:
        return [json.loads(line) for line in f]


from app.combat_v2 import session


def encounter(r):
    return dict(
        map=dict(
            width=8,
            height=5,
            regions=[
                dict(id="ground", name="山道", runs=[[y, 0, 8] for y in range(5)])
            ],
            obstacles=[],
        ),
        enemies=[
            dict(
                ref="guard",
                name="守卫",
                hp=6,
                ac=5,
                dex=1,
                range=[5, 5],
                speed=30,
                attack_bonus=2,
                damage="1d6+1",
            )
        ],
        placements=[
            dict(actor=c["id"], x=0, y=i) for i, c in enumerate(r["characters"])
        ]
        + [dict(actor="guard", x=1, y=0)],
        opening="守卫冲出树丛。",
    )


def test_cast_and_public_recording(show):
    store, r = show
    assert r["adventure"]["collection_id"] == MODULE
    for key, c in zip(CAST, r["characters"]):
        assert c["profile_id"] == c["companion_id"] == key
        assert c["dnd"]["subclass"] == CAST[key][1]
        assert c["dnd"]["level"] == 5 and not character_rules.requirements(c)
        assert c["hp"] == c["max_hp"]
    assert "fireball" in r["characters"][2]["dnd"]["prepared"]
    with store.edit(r["id"]) as live:
        emit(live, "narration", "演员登场", npc_lines=[dict(name="羊")])
        emit(live, "rule", "never_publish", audience="gm")
        live["gm_notes"] = "never_publish"
        live["dm_checkpoint"] = {"messages": ["never_publish"]}
    with pytest.raises(ValueError):
        with store.edit(r["id"]) as live:
            emit(live, "narration", "never_publish")
            raise ValueError()
    data = frames(store)
    assert len(data) == 2 and "never_publish" not in str(data)
    assert data[-1]["events"][0]["npc_lines"]
    assert not store.all("profiles")


def test_live_kernel_and_resume(show):
    store, r = show
    rid = r["id"]
    with store.edit(rid) as live:
        session.start(live, encounter(live))
    # First stop at the step limit after the real kernel, before aftermath.
    asyncio.run(play(store, 1, max_steps=1))
    store = Recorder(store.path, store.profiles)
    result = asyncio.run(play(store, 1, max_steps=12))
    data = frames(store)
    battles = [row["battle"] for row in data if "battle" in row]
    assert battles[0]["active"] and not battles[-1]["active"], result
    assert any(e["kind"] == "roll" for b in battles for e in b["events"])
    assert any(b.get("command") for b in battles)
    assert len({b["revision"] for b in battles}) == len(battles)
    assert sum(e["kind"] == "battle_end" for f in data for e in f["events"]) == 1
    live = store.get("rooms", rid)
    assert live["combat"]["story_status"] == "done", result
    assert battles[-1]["result"]["outcome"] == live["combat"]["outcome"]
    assert all(
        u["hp"] == live["combat_v2"]["state"]["creatures"][key]["hp"]
        for key, u in battles[-1]["state"]["creatures"].items()
    )


def test_profiles():
    rows = {k: dict(id=k, model=k + "-model", companion_id=k) for k in CAST}
    rows["image"] = dict(model="gpt-image", companion_id="gpt")
    assert bindings(rows, {}) == dict(dm="gpt", **{k: k for k in CAST})
    with pytest.raises(ValueError):
        bindings(rows, dict(claude="image"))


def test_trade_and_distribution(show, monkeypatch):
    from app import commerce, inventory
    from app.engine import Engine
    from scripts.theater import decisions

    store, r = show
    engine = Engine(store)
    rid = r["id"]
    with store.edit(rid) as live:
        actor, target = live["characters"][:2]
        inventory.add(live, inventory.items(actor), "coin-gp", 100)
        inventory.sync(live, actor)
        trade = dict(
            actor_id=actor["id"],
            merchant_ref="shop",
            initial_stock=[dict(definition_id="potion-of-healing", quantity=2)],
        )
        live["theater"] = False
        with pytest.raises(ValueError):
            commerce.open_trade(live, trade)
        live["theater"] = True
        commerce.open_trade(live, trade)

    async def choose(engine, room, c, prompt, options):
        if "buy" in options:
            return dict(buy=[dict(item_id=prompt["shop"][0]["id"], quantity=1)])
        return dict(
            give=[
                dict(
                    item_id=prompt["available"][0]["id"],
                    quantity=1,
                    target_id=target["id"],
                )
            ]
        )

    monkeypatch.setattr(decisions, "choose", choose)

    def process():
        return asyncio.run(decisions.economics(engine, store.get("rooms", rid)))

    assert process()
    with store.edit(rid) as live:
        assert live["pending_trade"]["status"] == "completed"
        assert live["merchants"]["shop"]["items"][0]["quantity"] == 1
        commerce._deliver_reward(
            live,
            live["characters"][0],
            commerce._reward_items(
                live, [dict(definition_id="potion-of-healing", quantity=1)]
            ),
            {},
            "测试",
        )
    assert process() and not process()
    assert any(
        e.get("operation") == "transfer_item" for e in store.get("rooms", rid)["events"]
    )


def test_check_rest_growth_and_snapshot(show):
    from app import progression
    from app.engine import Engine
    from scripts.theater.runner import step

    store, r = show
    engine = Engine(store)
    rid = r["id"]

    def once():
        asyncio.run(step(engine, store.get("rooms", rid)))

    with store.edit(rid) as live:
        session_flow.request_check(
            live, dict(actor_id=live["characters"][3]["id"], skill="stealth", dc=12)
        )
    once()
    with store.edit(rid) as live:
        assert not live["pending_checks"]
        c = live["characters"][0]
        c["hp"] -= 15
        party_rest.narrative_rest(live, "short", "旅店", 3600, {})
        assert c["dnd"]["hit_dice"] < 5
        progression.apply_xp(live, c, 7500)
    once()
    live = store.get("rooms", rid)
    assert live["characters"][0]["dnd"]["level"] == 6 and not progression.pending(live)
    events = [e for frame in frames(store) for e in frame["events"]]
    assert len([e for e in events if e.get("operation") == "check"]) == 1
    assert sum(e.get("operation") == "party_rest" for e in events) == 1


def test_resume_partial_scene_without_repeat(show, monkeypatch):
    from app.engine import Engine

    store, r = show
    monkeypatch.setattr(knowledge, "gm_context", lambda room: None)
    for p in store.profiles.values():
        p["demo"] = False
    calls = []

    async def reply(self, rid, purpose, profile, messages, tools=None, **kwargs):
        if purpose == "pc_action":
            calls.append(profile["id"])
            if len(calls) == 3:
                raise models.ModelError("暂不可用")
            return dict(content="我检查卷轴。")
        if any(t["function"]["name"] == "settle_scene" for t in tools or []):
            return dict(
                tool_calls=[
                    dict(
                        id="one",
                        type="function",
                        function=dict(
                            name="settle_scene",
                            arguments=json.dumps(
                                dict(completed_quests=[], rewards=[], elapsed_seconds=0)
                            ),
                        ),
                    )
                ]
            )
        return dict(content="一只羊跑来了。")

    monkeypatch.setattr(Engine, "complete", reply)
    info = asyncio.run(play(store, 2))
    assert info["status"] == "blocked" and calls == [
        "deepseek",
        "claude",
        "gemini",
    ], info
    with store.edit(r["id"]) as live:
        live.update(error="", paused=False)
    info = asyncio.run(play(store, 1))
    assert info["status"] == "paused", info
    assert calls == ["deepseek", "claude", "gemini", "gemini", "gpt"]
    actions = [
        event
        for frame in frames(store)
        for event in frame["events"]
        if event["kind"] == "action"
    ]
    assert [e["companion_id"] for e in actions] == list(CAST)


def test_director_command_rejects_stale_and_records_actor(show):
    from scripts.theater.decisions import intervene

    store, r = show
    with store.edit(r["id"]) as live:
        session.start(live, encounter(live))
    with store.edit(r["id"]) as live:
        state = session.load(live)
        decision = dict(
            revision=live["revision"],
            command=dict(encounter_id=state.id, revision=state.revision, op="end_turn"),
        )
        with pytest.raises(ValueError):
            intervene(live, decision | dict(revision=-1))
        intervene(live, decision)
    frame = frames(store)[-1]
    assert frame["battle"]["actor"] == state.current.id
    assert frame["battle"]["command"]["op"] == "end_turn"
    assert frame["events"][-1]["operation"] == "director_choice"


def test_rejected_ai_command_uses_legal_kernel_action(show):
    from scripts.theater.runner import fallback

    store, r = show
    with store.edit(r["id"]) as live:
        session.start(live, encounter(live))
    with store.edit(r["id"]) as live:
        state = session.load(live)
        session.hand_to_host(live, state)
        fallback(live)
    frame = frames(store)[-1]
    assert frame["battle"]["revision"] > state.revision
    assert frame["events"][-1]["operation"] == "fallback"


def test_four_model_turns_reach_real_battle_and_aftermath(show, monkeypatch):
    from app.engine import Engine
    from app.combat_v2 import automation

    store, r = show
    monkeypatch.setattr(knowledge, "gm_context", lambda room: None)
    for p in store.profiles.values():
        p["demo"] = False
    roles = []

    def call(name, params):
        return dict(
            tool_calls=[
                dict(
                    id=name,
                    type="function",
                    function=dict(name=name, arguments=json.dumps(params)),
                )
            ]
        )

    async def complete(self, rid, purpose, profile, messages, tools=None, **kwargs):
        live = store.get("rooms", rid)
        if purpose == "pc_action":
            roles.append(profile["id"])
            return dict(content="我走向羊群。")
        if purpose == "battle_v2":
            state = session.load(live)
            # Same fallback planner as a demo actor, submitted through the model protocol.
            cmd = automation.fallback(
                state,
                automation.view(live, state, session.reserve_controller(state)),
                live["combat_v2"]["events"],
            )
            if cmd.op == "act":
                return call(
                    "battle_act",
                    dict(
                        op="plan",
                        actions=[cmd.intent.model_dump(mode="json", exclude_none=True)],
                    ),
                )
            return call(
                "battle_act",
                cmd.model_dump(
                    mode="json", exclude_none=True, exclude={"revision", "encounter_id"}
                ),
            )
        names = {t["function"]["name"] for t in tools or []}
        if "settle_scene" in names:
            return call(
                "settle_scene", dict(completed_quests=[], rewards=[], elapsed_seconds=0)
            )
        if "create_battle" in names and live["round"] == 2 and not live.get("combat"):
            return call("create_battle", encounter(live))
        return dict(content="旅店门外传来了声音。")

    monkeypatch.setattr(Engine, "complete", complete)
    result = asyncio.run(play(store, 2, max_steps=30))
    assert roles == list(CAST), result
    assert result["status"] == "paused", result
    assert store.get("rooms", r["id"])["combat"]["story_status"] == "done"
    data = frames(store)
    assert any("battle" in frame and frame["battle"].get("command") for frame in data)
    assert (
        sum(e["kind"] == "battle_end" for frame in data for e in frame["events"]) == 1
    )


def test_gemini_retries_missing_power_id_once_before_commit(show, monkeypatch):
    from app.engine import Engine
    from app import story_powers
    store, r = show
    monkeypatch.setattr(knowledge, "gm_context", lambda room: None)
    for profile in store.profiles.values():
        profile["demo"] = False
    store.profiles["gemini"]["protocol"] = "gemini"
    calls = []

    async def reply(self, rid, purpose, profile, messages, tools=None, **kwargs):
        if purpose == "pc_action":
            calls.append(profile["id"])
            if profile["id"] == "gemini":
                params = tools[0]["function"]["parameters"]
                assert "mage-hand" in params["properties"]["power_id"]["enum"]
                if calls.count("gemini") == 1:
                    return dict(tool_calls=[dict(function=dict(
                        name=story_powers.AI_CAST, arguments='{"description":"接卷轴"}'
                    ))])
                assert "power_id" in messages[-1]["content"]
            return dict(content="我在原地观察。")
        if any(t["function"]["name"]=="settle_scene" for t in tools or []):
            return dict(tool_calls=[dict(id="one",type="function",function=dict(name="settle_scene",
                arguments=json.dumps(dict(completed_quests=[],rewards=[],elapsed_seconds=0))))])
        return dict(content="白羊跑来。")

    monkeypatch.setattr(Engine, "complete", reply)
    info = asyncio.run(play(store, 2))
    assert info["status"] == "paused", info
    assert calls == ["deepseek","claude","gemini","gemini","gpt"]
    assert sum(e["kind"] == "action" for e in store.get("rooms",r["id"])["events"]) == 4
    assert "enum" not in story_powers.ai_tool()["function"]["parameters"]["properties"]["power_id"]


def test_theater_party_does_not_counter_story_guidance(show):
    from app import story_powers

    _, room = show
    cleric, wizard = room["characters"][1:3]
    assert "counterspell" in wizard["dnd"]["prepared"]
    slots = json.dumps(wizard["dnd"]["slots"])
    job = room["story_power"] = dict(
        kind="spell", power_id="guidance", slot=0, ritual=False,
        payment=None, option="acrobatics", target_ids=[cleric["id"]],
        actor_id=cleric["id"], version=cleric.get("control_version", 0),
        ai_turn=True, member="theater", status="ruling", name="神导术",
        description="为自己翻窗施放神导术。", id="guidance-test",
    )
    result = story_powers.result_for(
        room, job, story_powers.Decision(allowed=True, reason="自愿且触及")
    )
    assert result["check_effect"]["option"] == "杂技"
    assert json.dumps(wizard["dnd"]["slots"]) == slots


def test_stage_battle_snapshot(show):
    from scripts.theater.recording import battle_frame
    from scripts.theater.showcase import frames as stage_frames

    _, room = show
    config=encounter(room)
    config["map"]=stage_frames()[0]["battle"]["state"]["terrain"]
    session.start(room,config)
    state=battle_frame(room)["state"]
    assert len(state["lighting"])==9
    assert state["terrain"]["stair_edges"]
    assert "controller" not in next(iter(state["creatures"].values()))
