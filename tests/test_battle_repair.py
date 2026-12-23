import asyncio
import pytest
from app import battle_memory, models
from app.engine import Engine
from app.combat_v2 import automation as auto, session
from test_combat_v2_cleric import cleric, GUARDIANS, CombatEngine, use
from test_theater import show, encounter


def test_path_plan():
    assert "path" not in auto.PLAN_SCHEMA["$defs"]["Intent"]["properties"]
    intent = dict(action_id="core.move", path=[dict(x=2, y=3), dict(x=3, y=3)])
    actions = session.engine().registry.actions
    got = auto.parse_plan(dict(op="plan", actions=[intent]), actions)[0]
    assert got["point"] == intent["path"][-1] and not got.get("path")
    with pytest.raises(ValueError, match="冲突"):
        auto.parse_plan(
            dict(op="plan", actions=[dict(intent, point=dict(x=1, y=1))]), actions
        )


def test_guard_default_and_explicit():
    state, actor, enemy, ally = cleric(5, "life", GUARDIANS)
    engine = CombatEngine(lambda _: 4)
    for params, target in [
        ({}, ally.id),
        ({"targets": [enemy.id]}, enemy.id),
        ({"protected": [ally.id]}, ally.id),
    ]:
        result = use(engine, state, GUARDIANS, slot=3, **params)
        assert result.state.zones[-1].protected == [target]


def test_memory_witness():
    state, actor, enemy, ally = cleric(5, "life", GUARDIANS)
    room = dict(
        characters=[dict(id=i) for i in (actor.id, ally.id)],
        combat_v2={"state": state.model_dump()},
    )
    ally.hp = 0
    battle_memory.party_events(
        room,
        state,
        [
            dict(
                kind="damage",
                actor_id=actor.id,
                target=ally.id,
                hp_lost=7,
                attack_id=":guardian:",
            )
        ],
    )
    assert "灵体卫士" in room["combat_v2"]["incidents"][ally.id][0]
    battle_memory.party_events(
        room, state, [dict(kind="stabilized", actor_id=actor.id, target=ally.id)]
    )
    assert "稳定" in room["combat_v2"]["incidents"][actor.id][-1]


def test_retry_tokens(monkeypatch):
    limits = []

    async def request(*args, **kwargs):
        limits.append(kwargs["output_limit"])
        if len(limits) == 1:
            raise models.OutputTruncated("max_tokens")
        return "ok"

    monkeypatch.setattr(models, "complete", request)
    result = asyncio.run(
        Engine.complete_at_endpoint(
            None,
            "r",
            "battle_v2",
            {"protocol": "anthropic", "id": "c", "model": "claude"},
            [],
            [],
        )
    )
    assert result == "ok" and limits == [4096, 8192]


def test_fallback_acts(show):
    from scripts.theater.runner import fallback

    store, r = show
    session.start(r, encounter(r))
    state = session.load(r)
    session.hand_to_host(r, state)
    fallback(r)
    assert "end_turn" not in r["events"][-1]["text"]


def test_sculpt_by_level(show):
    from app.combat_v2.interface import action_rows

    store, room = show
    session.start(room, encounter(room))
    state = session.load(room)
    wizard = state.creatures[room["characters"][2]["id"]]
    state.turn_index = state.order.index(wizard.id)
    for level in [5, 6]:
        wizard.classes["wizard"] = level
        for model in [True, False]:
            rows = action_rows(
                room, state, wizard, session.engine().context(state), include_text=model
            )
            assert next(x["sculpt"] for x in rows if x["id"] == "spell.fireball") == (
                level >= 6
            )


def test_ruling_note(show):
    from scripts.theater.transcript import write
    from app.store import emit

    store, r = show
    emit(
        r,
        "rules",
        "法术",
        operation="story_power_ruling",
        result=dict(allowed=False, reason="距离过远"),
    )
    emit(
        r,
        "rules",
        "法术",
        audience="gm",
        operation="story_power_ruling",
        result=dict(allowed=False, reason="隐藏情报"),
    )
    write(store, r, "paused")
    text = store.path.with_name("transcript.md").read_text()
    assert "距离过远" in text and "隐藏情报" not in text


def test_reaction_binding_and_targets():
    from types import SimpleNamespace
    window = SimpleNamespace(id="w", target_ids=[])
    def fields():
        return auto.reaction_tool(window)["function"]["parameters"]["properties"]
    assert "target_id" not in fields() and "window_id" not in fields()
    args = dict(op="answer", accept=True, target_id="a")
    assert auto.reaction_args(window, args) == dict(op="answer", accept=True, window_id="w")
    with pytest.raises(ValueError):
        auto.reaction_args(window, dict(args, window_id="stale"))
    window.target_ids = ["a", "b"]
    assert fields()["target_id"]["enum"] == ["a", "b"]
    assert auto.reaction_args(window, args)["target_id"] == "a"
    assert "target_id" not in auto.reaction_args(window, dict(args, accept=False))


def test_gemini_retry_http400(monkeypatch):
    streams = []
    async def request(profile, *args):
        streams.append(profile.get("stream", True))
        if len(streams) == 1:
            raise models.ModelError("400", http_status=400)
        return "ok"
    monkeypatch.setattr(models, "complete", request)
    profile = dict(protocol="gemini", id="g")
    result = asyncio.run(Engine.complete_at_endpoint(None, "r", "battle_v2", profile, [], []))
    assert result == "ok" and streams == [True, False] and "stream" not in profile


def test_gemini_fireball_plan():
    actions = session.engine().registry.actions
    center = {"x": 9, "y": 3}
    raw = dict(action_id="spell.fireball", area_points=[center], slot=3)

    def prepare(**changes):
        return auto.parse_plan(dict(op="plan", actions=[raw | changes]), actions)[0]

    step = prepare()
    assert step["point"] == center and not step.get("area_points")
    assert prepare(point=center) == step
    assert prepare(action_id="spell.grease", slot=1)["point"] == center
    assert prepare(action_id="spell.cloud-of-daggers", slot=2)["point"] == center
    for invalid in (dict(point={"x": 8, "y": 3}), dict(area_points=[center, center]),
                    dict(targets=["guz"]), dict(area_points=[]), dict(point=[9, 3])):
        with pytest.raises(ValueError, match='示例.*point|单落点用.*point'):
            prepare(**invalid)
    assert raw["area_points"] == [center]


@pytest.mark.parametrize("name,rank", [("meteor-swarm", 9), ("fire-storm", 7), ("earthquake", 8)])
def test_distinct_area_points(name, rank):
    raw = dict(action_id="spell." + name, area_points=[{"x": 3, "y": 4}], slot=rank)
    if name == "earthquake":
        raw["point"] = {"x": 1, "y": 1}
    assert auto.parse_plan(dict(op="plan", actions=[raw]), session.engine().registry.actions) == [raw]


def test_limit_reaction_options():
    from types import SimpleNamespace as Obj
    from app.combat_v2.druid_traits import LUNAR_FORM

    actor = Obj(id="a", form=True, classes={"druid": 14}, druid_circle="moon", buff=[])
    window = Obj(id="w", owner_id="a", rule_id="feat.savage-attacker", target_ids=[])
    state = Obj(deferred_test=None, creatures={"a": actor}, used_this_turn=[],
                pending=Obj(frame=Obj(weapon_id="bite")))

    def fields():
        return set(auto.reaction_tool(window, state)["function"]["parameters"]["properties"])

    base = {"op", "accept"}
    extra = dict(op="answer", accept=True, lunar_bonus=False, radiant=True)
    assert fields() == base
    assert auto.reaction_args(window, extra, state) == dict(op="answer", accept=True, window_id="w")
    window.rule_id = auto.OPPORTUNITY
    assert fields() == base | {"radiant", "lunar_bonus"}
    assert auto.reaction_args(window, extra, state) == dict(extra, window_id="w")
    assert auto.reaction_args(window, dict(extra, accept=False), state) == dict(op="answer", accept=False, window_id="w")
    state.used_this_turn.append(f"{LUNAR_FORM}:a")
    assert fields() == base | {"radiant"}
    actor.form = False
    assert fields() == base
    window.target_ids = ["sword", "bite"]
    assert fields() == base | {"target_id"}
    with pytest.raises(ValueError, match='target_id.*示例.*sword'):
        auto.reaction_args(window, extra, state)


def test_fireball_retry_feedback(show):
    import json
    store, room = show
    with store.edit(room["id"]) as room:
        session.start(room, encounter(room))
    state = session.load(room)
    token = session.reserve_controller(state, room)
    calls = []
    point = {"x": 6, "y": 3}

    async def complete(rid, purpose, profile, messages, tools):
        calls.append(messages)
        cast = dict(action_id="spell.fireball", slot=3, point=point)
        if len(calls) == 1:
            cast["targets"] = ["guard"]
        else:
            hint = messages[-1]["content"]
            assert "删除 targets" in hint and '"point": {"x": 6, "y": 3}' in hint
            assert "spell.fireball" in hint
        args = json.dumps(dict(op="plan", actions=[cast]))
        return dict(tool_calls=[dict(function=dict(name="battle_act", arguments=args))])

    accepted = []
    def apply(live, args, request_id):
        accepted.extend(auto.parse_plan(args, session.engine().registry.actions))

    assert asyncio.run(auto.request_model_action(
        store, complete, room["id"], state, token, auto.profile_for(room, token),
        {"id": "test"}, apply, [],
    ))
    assert len(calls) == 2 and accepted == [dict(action_id="spell.fireball", slot=3, point=point)]
