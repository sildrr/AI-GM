import asyncio
import json

from app import model_retry, models, tactical
from app.combat_v2 import party, session
from scripts.narrative_playtest import PlaytestStore, play, start_room


def test_automatic_narrative_playtest_runs_four_ai_and_skips_combat(tmp_path, monkeypatch):
    profiles = {
        "dm": dict(id="dm", model="gpt-6.2-sol"),
        "pc": dict(id="pc", model="deepseek-v4-flash"),
    }
    room = start_room(None, "lost-mine-of-phandelver", "dm", "pc")
    store = PlaytestStore(tmp_path / "game.sqlite3", profiles)
    store.put("rooms", room)
    decisions = []
    final_attempts = []
    monkeypatch.setattr(model_retry, "INTERVAL_SECONDS", .02)

    def call(name, args):
        return dict(tool_calls=[dict(id=name, type="function", function=dict(
            name=name, arguments=json.dumps(args),
        ))])

    async def complete(profile, messages, tools=None, **options):
        live = store.get("rooms", room["id"])
        tools = {tool["function"]["name"] for tool in tools or []}
        if profile["id"] == "pc":
            decisions.append(profile["model"])
            return dict(content="我随队往道路前方探查。")
        if "settle_scene" in tools:
            return call("settle_scene", dict(completed_quests=[], rewards=[], elapsed_seconds=0))
        if "create_battle" in tools and live["round"] == 2:
            command = tactical.example(live)
            command.pop("op")
            return call("create_battle", command)
        if not tools and live["round"] == 3:
            final_attempts.append(1)
            if len(final_attempts) <= 2:
                raise models.RetryableModelError("上游暂时不可用")
        return dict(content="队伍收拢后继续沿路前进。")

    monkeypatch.setattr(models, "complete", complete)
    def battle_objective_reached(live):
        if (live.get("combat") or {}).get("outcome") == "victory":
            return "胜利目标已达成"
        return None

    summary = asyncio.run(play(store, room, tmp_path, 8, 0, stop_when=battle_objective_reached))
    assert decisions == ["deepseek-v4-flash"] * 4
    assert summary["status"] == "completed" and summary["story_turns"] == 2
    assert summary["stop_reason"] == "胜利目标已达成"
    assert summary["battles_skipped"] == 1
    assert len(final_attempts) == 3
    trace = (tmp_path / "logs/model-requests.jsonl").read_text()
    assert sum(json.loads(row)["event"] == "retry_wait" for row in trace.splitlines()) == 2
    saved = store.get("rooms", room["id"])
    assert not party.active(saved)
    assert saved["combat"]["story_status"] == "done" and saved["combat"]["outcome"] == "victory"
    assert len([event for event in saved["events"] if event["kind"] == "scene_settlement"]) == 2
    assert [actor["hp"] for actor in saved["characters"]] == [actor["hp"] for actor in room["characters"]]
    assert all(session.load(saved).creatures[enemy].dead for enemy in saved["combat_v2"]["enemies"])
    assert store.all("profiles") == []
    assert "战斗已跳过" in (tmp_path / "transcript.md").read_text()
