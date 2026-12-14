"""Main-table integration across accounts, model requests and the v2 roster adapter."""

import json

import pytest
from fastapi.testclient import TestClient

from app import dnd2024 as dnd, models, rules, scene_settlement, session_flow
from app.character_loadout import spells
from app.combat_v2.engine import CombatEngine
from app.combat_v2.content import REGISTRY
from app.combat_v2.druid_traits import WILD_SHAPE
from app.combat_v2.party import creature_from_sheet, settle_party
from app.combat_v2.scope import (
    BATTLE_SPELLS,
)
from app.combat_v2.state import BattleState, HexCell, Position
from app.main import create_app
from app.party_resources import LAND_RECOVERY, MAGICAL_CUNNING
from app.story_powers import AI_CAST, DECISION, Decision, result_for
from test_accounts import register
from test_main_battle_flow import ready, settlement_call, wait_room


def table(client, rid, path, request_id, **data):
    return client.post(
        f"/api/rooms/{rid}/table/{path}", json=dict(request_id=request_id, **data)
    )


@pytest.fixture
def game(tmp_path):
    app = create_app(tmp_path, battle_lab=False)
    with TestClient(app) as host:
        rid = ready(app, host)
        yield app, host, rid


def view(client, rid):
    return client.get(f"/api/rooms/{rid}").json()


def sheet(c, cls, level=1, subclass=None):
    c["dnd"] = dnd.make_sheet(c, cls)
    c["dnd"].update(
        level=level, subclass=subclass, slots=dnd.slots(cls, level, subclass)
    )
    dnd.refresh(c)
    return c["dnd"]


def test_all_accounts_vote_once_and_recovery_advances_the_party_clock_once(game):
    app, host, rid = game
    with TestClient(app) as player, TestClient(app) as outsider:
        register(player, "second")
        register(outsider, "outsider")
        snapshot = view(host, rid)
        pc1, pc2, ai = [c["id"] for c in snapshot["characters"]]
        token = host.post(f"/api/rooms/{rid}/invites/{pc2}").json()["code"]
        assert player.post("/api/join", json=dict(code=token)).is_success
        with app.state.store.edit(rid) as live:
            s1 = sheet(live["characters"][0], "druid", 6, "circle-of-the-land")
            s1["resources"][WILD_SHAPE] = 0
            live["characters"][0]["hp"] = 1
            live["characters"][1]["hp"] = 1
            live["characters"][2]["hp"] = 1
        assert table(outsider, rid, "rest", "rest-x", kind="short").status_code == 403
        assert table(
            player, rid, "rest", "rest-1", kind="short", hit_dice={pc2: 1}
        ).is_success
        pending = view(host, rid)["table_rest"]["vote"]
        assert [p["accepted"] for p in pending["players"]] == [False, True]
        assert view(host, rid)["characters"][1]["hp"] == 1
        assert host.post(f"/api/rooms/{rid}/turn").status_code == 409
        assert (
            table(
                host,
                rid,
                "rest/vote",
                "bad-dice",
                rest_id=pending["id"],
                accept=True,
                hit_dice={ai: 1},
            ).status_code
            == 409
        )
        valid = dict(rest_id=pending["id"], accept=True, hit_dice={pc1: 1})
        assert table(host, rid, "rest/vote", "vote-1", **valid).is_success
        assert table(host, rid, "rest/vote", "vote-1", **valid).is_success
        live = app.state.store.get("rooms", rid)
        assert live["elapsed_hours"] == 1 and live["short_rest_count"] == 1
        assert live["characters"][0]["dnd"]["resources"][WILD_SHAPE] == 1
        assert live["characters"][0]["hp"] > 1 and live["characters"][1]["hp"] > 1
        assert live["characters"][2]["hp"] > 1
        assert live["characters"][2]["dnd"]["hit_dice"] == 0
        assert live["characters"][0]["dnd"]["hit_dice"] == 0
        assert view(host, rid)["table_rest"]["vote"] is None
    assert live["events"][-1]["operation"] == "party_rest"
    assert "消耗 1 枚生命骰，剩余 0 枚" in live["events"][-1]["text"]


@pytest.mark.parametrize(
    ("missing_hp", "available", "rolled", "spent"),
    [(0, 4, 3, 0), (4, 4, 3, 1), (16, 4, 3, 3), (16, 2, 3, 2), (8, 4, 10, 1)],
)
def test_ai_short_rest_budgets_hit_dice_by_missing_hp(
    game, monkeypatch, missing_hp, available, rolled, spent
):
    app, host, rid = game
    with app.state.store.edit(rid) as live:
        player, companion, full_hp_companion = live["characters"]
        player["hp"] = player["max_hp"] - 1
        full_hp_companion["hp"] = full_hp_companion["max_hp"]
        companion_sheet = sheet(companion, "fighter", 4)
        companion_sheet["abilities"]["con"] = 14
        companion_sheet["hit_dice"] = available
        dnd.refresh(companion)
        companion["max_hp"] = 30
        companion["hp"] = companion["max_hp"] - missing_hp
        starting_hp = [member["hp"] for member in live["characters"]]
    rolls = []

    def roll(notation):
        rolls.append(notation)
        return {"total": rolled}

    monkeypatch.setattr(rules, "roll", roll)
    assert table(host, rid, "rest", "auto-short", kind="short").is_success
    saved = app.state.store.get("rooms", rid)
    player, companion, full_hp_companion = saved["characters"]
    assert player["hp"] == starting_hp[0] and player["dnd"]["hit_dice"] == 1
    assert full_hp_companion["hp"] == starting_hp[2]
    assert companion["dnd"]["hit_dice"] == available - spent
    assert companion["hp"] == min(companion["max_hp"], starting_hp[1] + (rolled + 2) * spent)
    assert rolls == ["d10"] * spent


def test_rest_decline_cap_and_long_rest_reset(game):
    app, host, rid = game
    with TestClient(app) as player:
        register(player, "second")
        other = view(host, rid)["characters"][1]["id"]
        code = host.post(f"/api/rooms/{rid}/invites/{other}").json()["code"]
        assert player.post("/api/join", json={"code": code}).is_success
        assert table(host, rid, "rest", "aborted", kind="short").is_success
        identifier = view(player, rid)["table_rest"]["vote"]["id"]
        assert table(
            player, rid, "rest/vote", "disagree", rest_id=identifier, accept=False
        ).is_success
        assert not app.state.store.get("rooms", rid).get("elapsed_hours")
        for i in range(2):
            assert table(host, rid, "rest", f"short-{i}", kind="short").is_success
            identifier = view(player, rid)["table_rest"]["vote"]["id"]
            assert table(
                player, rid, "rest/vote", f"yes-{i}", rest_id=identifier, accept=True
            ).is_success
        assert table(host, rid, "rest", "short-over", kind="short").status_code == 409
        assert table(host, rid, "rest", "long", kind="long").is_success
        identifier = view(player, rid)["table_rest"]["vote"]["id"]
        assert table(
            player, rid, "rest/vote", "long-yes", rest_id=identifier, accept=True
        ).is_success
        live = app.state.store.get("rooms", rid)
        assert live["elapsed_hours"] == 10 and live["short_rest_count"] == 0
        assert all(c["hp"] == c["max_hp"] for c in live["characters"])
        assert all(c["dnd"]["last_long_rest"] == 10 for c in live["characters"])
        assert table(host, rid, "rest", "long-early", kind="long").status_code == 409


@pytest.mark.parametrize(("kind", "hours"), [("long", 8), ("short", 1)])
def test_dm_rest_bypasses_cooldown_and_is_not_repeated_after_narration_error(game, monkeypatch, kind, hours):
    app, host, rid = game
    with app.state.store.edit(rid) as room:
        room.update(elapsed_hours=10, short_rest_count=2)
        for c in room["characters"]:
            c["dnd"]["last_long_rest"] = 9
            c["hp"] = c["max_hp"] - 1
        room["characters"][-1]["hp"] = 0
    assert table(host, rid, "rest", "manual-too-soon", kind=kind).status_code == 409
    calls = []
    narrations = []

    async def fake(profile, messages, tools=None, **_):
        names = [t["function"]["name"] for t in tools or []]
        if names == ["settle_scene"]:
            calls.append(1)
            return settlement_call(
                elapsed_seconds=hours * 3600 + 900,
                rest={"kind": kind, "reason": "队伍决定在安全处歇息"},
            )
        if names or "本次唯一指定角色" in messages[0]["content"]:
            return {"content": "在安全处完成休息。"}
        narrations.append(1)
        assert '"rest"' in messages[-1]["content"]
        if len(narrations) == 1:
            raise models.ModelError("叙述中断")
        return {"content": "你们醒来，收拾东西准备上路。"}

    monkeypatch.setattr(models, "complete", fake)
    turn = f"/api/rooms/{rid}/turn"
    assert host.post(turn).is_success
    interrupted = wait_room(app, rid, lambda room: not room["busy"] and bool(room["error"]))
    assert interrupted["elapsed_hours"] == 10.25 + hours
    assert interrupted["short_rest_count"] == (0 if kind == "long" else 3)
    receipt = next(e["receipt"] for e in interrupted["events"] if e["kind"] == "scene_settlement")
    assert receipt["rest"]["duration_seconds"] == hours * 3600
    assert receipt["rest"]["skipped"] == [interrupted["characters"][-1]["name"]]
    assert interrupted["characters"][-1]["hp"] == 0
    assert all(c["dnd"]["rest_preparation"] == interrupted["rest_epoch"] for c in interrupted["characters"][:-1])
    if kind == "long":
        assert all(c["dnd"]["last_long_rest"] == 18.25 for c in interrupted["characters"][:-1])
    assert host.post(turn).is_success
    done = wait_room(app, rid, lambda room: not room["busy"] and not room["error"])
    assert calls == [1] and len(narrations) == 2
    assert done["elapsed_hours"] == interrupted["elapsed_hours"]
    assert len([e for e in done["events"] if e.get("operation") == "party_rest"]) == 1


def test_spells_migrate_then_prepare_from_learned_within_window(game):
    app, host, rid = game
    with app.state.store.edit(rid) as live:
        c = live["characters"][0]
        s = sheet(c, "druid")
        s["prepared"] = ["message", "cure-wounds"]
        cid, control = c["id"], c["control_version"]
    assert (
        "known_spells" not in app.state.store.get("rooms", rid)["characters"][0]["dnd"]
    )
    approve = host.post(
        f"/api/rooms/{rid}/dnd/command",
        json=dict(
            request_id="learn-animal",
            command=dict(
                op="approve_spell",
                actor_id=cid,
                spell_id="goodberry",
                reason="从林地老师处学习并记录规则",
            ),
        ),
    )
    assert approve.is_success, approve.text
    assert table(host, rid, "rest", "prepare-after", kind="short").is_success
    row = view(host, rid)["characters"][0]["table"]["preparation"]
    assert {s["id"] for s in row["choices"]} == {"cure-wounds", "goodberry"}
    data = dict(actor_id=cid, rest_id=row["rest_id"])
    assert (
        table(
            host, rid, "prepare", "prepare-reject", **data, spells=["animal-friendship"]
        ).status_code
        == 409
    )
    assert table(
        host, rid, "prepare", "prepare-good", **data, spells=["goodberry"]
    ).is_success
    current = view(host, rid)["characters"][0]
    assert set(current["dnd"]["prepared"]) == {"message", "goodberry"}
    assert "cure-wounds" in current["dnd"]["known_spells"]
    assert current["table"]["preparation"] is None
    assert (
        table(
            host, rid, "prepare", "prepare-again", **data, spells=["cure-wounds"]
        ).status_code
        == 409
    )
    result = host.post(
        f"/api/rooms/{rid}/actions",
        json=dict(
            character_id=cid,
            version=control,
            request_id="post-rest-action",
            text="沿树林小径向前走。",
        ),
    )
    assert result.is_success
    assert (
        table(
            host, rid, "prepare", "prepare-late", **data, spells=["cure-wounds"]
        ).status_code
        == 409
    )


def test_short_rest_slot_recovery_uses_the_correct_pool_and_cap(game):
    app, host, rid = game
    with app.state.store.edit(rid) as live:
        actor = live["characters"][0]
        s = sheet(actor, "druid", 6, "circle-of-the-land")
        s["slots"]["1"]["remaining"] = s["slots"]["2"]["remaining"] = 0
    assert table(host, rid, "rest", "recovery-rest", kind="short").is_success
    current = view(host, rid)["characters"][0]
    recovery = current["table"]["recovery"]
    assert recovery["id"] == LAND_RECOVERY and recovery["limit"] == 3
    data = dict(actor_id=current["id"], rest_id=current["table"]["recovery_rest"])
    assert table(
        host, rid, "prepare", "prepare-before-slots", **data, spells=[]
    ).is_success
    assert view(host, rid)["characters"][0]["table"]["preparation"] is None
    assert (
        table(
            host, rid, "recover-slots", "recovery-over", **data, ranks=[2, 2]
        ).status_code
        == 409
    )
    assert table(
        host, rid, "recover-slots", "recovery-good", **data, ranks=[1, 2]
    ).is_success
    current = view(host, rid)["characters"][0]
    assert current["table"]["recovery"] is None
    assert current["dnd"]["slots"]["2"]["remaining"] == 1


def test_detailed_wizard_recovers_slots_after_short_rest_without_preparing(game):
    app, host, rid = game
    with app.state.store.edit(rid) as live:
        wizard = live["characters"][0]
        wizard_sheet = sheet(wizard, "wizard", 3)
        wizard_sheet["detailed_rules"] = True
        wizard_sheet["slots"]["1"]["remaining"] = 1
        wizard_sheet["slots"]["2"]["remaining"] = 0

    assert table(host, rid, "rest", "wizard-rest", kind="short").is_success
    wizard = view(host, rid)["characters"][0]
    assert wizard["table"]["preparation"] is None
    recovery = wizard["table"]["recovery"]
    assert recovery["id"] == "arcane_recovery" and recovery["limit"] == 2
    recovery_request = dict(actor_id=wizard["id"], rest_id=wizard["table"]["recovery_rest"])
    assert table(
        host, rid, "recover-slots", "wizard-over", **recovery_request, ranks=[1, 2]
    ).status_code == 409
    assert table(
        host, rid, "recover-slots", "wizard-good", **recovery_request, ranks=[2]
    ).is_success
    wizard = view(host, rid)["characters"][0]
    assert wizard["table"]["slots"]["2"]["remaining"] == 1
    assert wizard["dnd"]["resources"]["arcane_recovery"] == 0
    assert wizard["table"]["recovery"] is None

    assert table(host, rid, "rest", "wizard-second-short", kind="short").is_success
    assert view(host, rid)["characters"][0]["table"]["recovery"] is None
    assert table(host, rid, "rest", "wizard-long", kind="long").is_success
    with app.state.store.edit(rid) as live:
        live["characters"][0]["dnd"]["slots"]["1"]["remaining"] -= 1
    assert table(host, rid, "rest", "wizard-after-long", kind="short").is_success
    wizard = view(host, rid)["characters"][0]
    assert wizard["table"]["recovery"]["slots"] == {"1": 1}
    assert table(
        host, rid, "recover-slots", "wizard-expired-rest", **recovery_request, ranks=[1]
    ).status_code == 409


def setup_power(app, rid, cls="druid"):
    with app.state.store.edit(rid) as live:
        c = live["characters"][0]
        s = sheet(c, cls)
        s["prepared"] = ["message", "speak-with-animals", "cure-wounds"]
        return dict(
            actor_id=c["id"],
            version=c["control_version"],
            kind="spell",
            power_id="speak-with-animals",
            slot=1,
            option=None,
            description="问马是否见过披着蓝斗篷的人。",
        )


@pytest.mark.parametrize("ai", [False, True])
def test_story_healing_uses_same_ruling_and_never_replays_after_narration_failure(game, monkeypatch, ai):
    app, host, rid = game
    with app.state.store.edit(rid) as live:
        target = live["characters"][1 if not ai else 0]
        caster = live["characters"][0 if not ai else 1]
        sheet(caster, "cleric")["prepared"] = ["cure-wounds"]
        target.update(hp=0, conditions=["unconscious", "prone"])
        target["dnd"]["death"]["stable"] = True
        intent = dict(power_id="cure-wounds", slot=1, target_ids=[target["id"]], description="我触碰倒地队友，为他疗伤。")
        command = dict(intent, actor_id=caster["id"], version=caster["control_version"], kind="spell")
        target_name = target["name"]
    calls = []

    def tool_response(name, arguments):
        return dict(tool_calls=[dict(id=name, type="function", function=dict(name=name, arguments=json.dumps(arguments)))])

    async def complete(profile, messages, tools=None):
        names = {tool["function"]["name"] for tool in tools or []}
        system = messages[0]["content"]
        if "本次唯一指定角色" in system:
            if command["actor_id"] in system:
                assert AI_CAST in names and target_name in messages[-1]["content"]
                calls.append("declare")
                return tool_response(AI_CAST, intent)
            return dict(content="我守在旁边。")
        if DECISION in names:
            calls.append("ruling")
            actual = json.loads(messages[-1]["content"].split("\n待裁定使用方式：", 1)[1])
            assert actual["targets"] == [{"id": intent["target_ids"][0], "name": target_name}]
            return tool_response(DECISION, dict(allowed=True, reason="队友在触及范围内。"))
        if "本次剧情效果：" in messages[-1]["content"]:
            calls.append("heal_narration")
            result = json.loads(messages[-1]["content"].split("\n本次剧情效果：", 1)[1])["result"]
            assert result["healing"][0]["target"] == target_name and result["healing"][0]["hp_after"] > 0
            if calls.count("heal_narration") == 1:
                raise models.ModelError("模拟治疗后的叙述失败")
            return dict(content="他的呼吸平稳下来，睁开了眼。")
        if "settle_scene" in names:
            return settlement_call()
        return dict(content="队伍重新站稳，准备继续前进。")

    rolls = []

    def roll(notation):
        rolls.append(notation)
        return dict(notation=notation, rolls=[[2, 3]], total=5)

    monkeypatch.setattr(models, "complete", complete)
    monkeypatch.setattr(rules, "roll", roll)
    if ai:
        assert host.post(f"/api/rooms/{rid}/turn").is_success
    else:
        card = view(host, rid)["characters"][0]["table"]["spells"]
        cure = next(row for row in card if row["id"] == "cure-wounds")
        assert cure["story_allowed"] and cure["target_limit"] == 1
        assert table(host, rid, "story-power", "heal-attempt", **command).is_success
    failed = wait_room(app, rid, lambda live: not live["busy"] and live["story_power"]["status"] == "narration")
    assert table(host, rid, "story-power/retry", "heal-retry", job_id=failed["story_power"]["id"]).is_success
    final = wait_room(app, rid, lambda live: not live["busy"] and "story_power" not in live)
    target = next(c for c in final["characters"] if c["name"] == target_name)
    caster = next(c for c in final["characters"] if c["id"] == command["actor_id"])
    assert target["hp"] == 5 and "unconscious" not in target["conditions"]
    assert not target["dnd"]["death"]["stable"]
    assert caster["dnd"]["slots"]["1"]["remaining"] == 1
    assert len(rolls) == 1 and rolls[0].startswith("2d8")
    assert calls == (["declare"] if ai else []) + ["ruling", "heal_narration", "heal_narration"]
    assert final["round"] == (3 if ai else 2)


@pytest.mark.parametrize("ai", [False, True])
@pytest.mark.parametrize("feat_granted", [False, True])
def test_story_guidance_applies_only_to_chosen_skill_and_expires(game, monkeypatch, ai, feat_granted):
    app, host, rid = game
    with app.state.store.edit(rid) as live:
        caster = live["characters"][1 if ai else 0]
        target = live["characters"][0 if ai else 1]
        casting_sheet = sheet(caster, "cleric")
        if feat_granted:
            casting_sheet["prepared"] = []
            casting_sheet["known_spells"] = []
            casting_sheet["rule_selections"] = {"background-magic-initiate": dict(
                entry_id="feat:magic-initiate", level=1,
                feat_choices=["cleric", "wis", "guidance", "light", "sanctuary"],
            )}
        else:
            casting_sheet["prepared"] = ["guidance"]
        casting_sheet["slots"]["1"]["remaining"] = 0
        target_sheet = sheet(target, "rogue")
        target_sheet["abilities"]["dex"] = 16
        target_sheet["skills"] = ["stealth"]
        target_sheet["expertise"] = ["stealth"]
        target_id, caster_id = target["id"], caster["id"]
        intent = dict(power_id="guidance", target_ids=[target_id], option="stealth",
                      description="触碰自愿的队友，让他悄声前行。")
        command = dict(intent, actor_id=caster_id, version=caster["control_version"], kind="spell")
    rolls = []

    async def complete(profile, messages, tools=None):
        names = {tool["function"]["name"] for tool in tools or []}
        if AI_CAST in names and caster_id in messages[0]["content"]:
            return dict(tool_calls=[dict(id="cast", function=dict(name=AI_CAST, arguments=json.dumps(intent)))])
        if DECISION in names:
            info = json.loads(messages[-1]["content"].split("\n待裁定使用方式：", 1)[1])
            assert info["targets"][0]["id"] == target_id and info["chosen_skill"] == "隐匿"
            assert "神导术是免费戏法" in messages[0]["content"]
            return dict(tool_calls=[dict(id="ruling", function=dict(
                name=DECISION, arguments=json.dumps(dict(allowed=True, reason="目标自愿且在触及范围内")),
            ))])
        if "settle_scene" in names:
            return settlement_call()
        return dict(content="祝祷的暖意落在肩上。")

    def roll(notation):
        rolls.append(notation)
        face = 3 if notation == "1d4" else 1
        return dict(notation=notation, rolls=[[face]], total=face)

    monkeypatch.setattr(models, "complete", complete)
    monkeypatch.setattr(rules, "roll", roll)
    if ai:
        assert host.post(f"/api/rooms/{rid}/turn").is_success
    else:
        options = view(host, rid)["characters"][0]["table"]["spells"]
        guidance = next(x for x in options if x["id"] == "guidance")
        assert guidance["target_limit"] == 1 and {"id": "stealth", "name": "隐匿"} in guidance["skill_options"]
        assert not table(host, rid, "story-power", "invalid-guidance", **(command | {"option": None})).is_success
        assert table(host, rid, "story-power", "guidance", **command).is_success
    wait_room(app, rid, lambda live: not live["busy"] and "story_power" not in live)
    assert rolls == []
    with app.state.store.edit(rid) as live:
        caster = dnd.actor(live, caster_id)
        assert not live["error"] and caster["dnd"]["slots"]["1"]["remaining"] == 0

        def check(skill):
            pending = session_flow.request_check(live, dict(actor_id=target_id, skill=skill, dc=10))
            return session_flow.resolve_check(live, pending["check_id"])

        assert check("sleight-of-hand")["total"] == 4 and rolls == ["d20"]
        result = check("stealth")
        assert result["natural"] == 1 and result["total"] == 11 and result["success"]
        assert check("stealth")["total"] == 11
        assert rolls.count("1d4") == 2
        scene_settlement.apply(live, scene_settlement.Settlement(
            completed_quests=[], rewards=[], elapsed_seconds=120,
        ))
        assert check("stealth")["total"] == 8 and rolls.count("1d4") == 2


def test_story_spell_performs_checked_slot_spend_then_failed_narration_retries_only_text(
    game, monkeypatch
):
    app, host, rid = game
    request = setup_power(app, rid)
    phases = []

    async def complete(profile, messages, tools=None):
        phases.append("ruling" if tools else "narration")
        if tools:
            assert tools[0]["function"]["name"] == DECISION
            assert "$defs" in tools[0]["function"]["parameters"]
            decision = dict(
                allowed=True,
                reason="目标在旁边，可与马交谈",
                checks=[
                    dict(kind="check", skill="animal-handling", ability="wis", dc=12)
                ],
            )
            return dict(
                tool_calls=[
                    dict(
                        id="ruling",
                        type="function",
                        function=dict(name=DECISION, arguments=json.dumps(decision)),
                    )
                ]
            )
        assert "正文和结尾都不要复述这些结算信息" in messages[0]["content"]
        scene, effect = messages[-1]["content"].split("\n本次剧情效果：", 1)
        assert '"规则角色卡"' not in scene and "(dice)" not in scene
        assert '"slots"' not in scene and '"resources"' not in scene
        result = json.loads(effect)["result"]
        assert result["checks"] == [
            dict(actor_id=request["actor_id"], notation="驯兽检定", success=True)
        ]
        assert "slot" not in result
        if phases.count("narration") == 1:
            raise models.ModelError("测试：叙事超时")
        return dict(content="马压低头，告诉你蓝斗篷走进了林子。")

    dice = []
    real_roll = rules.roll

    def roll(notation):
        if notation == "d20":
            dice.append(notation)
            return dict(notation=notation, rolls=[16], total=16)
        return real_roll(notation)

    monkeypatch.setattr(models, "complete", complete)
    monkeypatch.setattr(rules, "roll", roll)
    assert table(host, rid, "story-power", "spell-first", **request).is_success
    pending = wait_room(app, rid, lambda live: not live["busy"] and live.get("pending_checks"))
    assert pending["story_power"]["status"] == "checking" and not dice
    assert host.post(f"/api/rooms/{rid}/dnd/command", json={
        "request_id": "confirm-story-spell",
        "command": {"op": "resolve_check", "check_id": pending["pending_checks"][0]["id"]},
    }).is_success
    failed = wait_room(
        app,
        rid,
        lambda live: not live["busy"] and live["story_power"]["status"] == "narration",
    )
    assert failed["characters"][0]["dnd"]["slots"]["1"]["remaining"] == 1
    assert table(host, rid, "story-power", "spell-first", **request).is_success
    assert table(
        host,
        rid,
        "story-power/retry",
        "spell-retry",
        job_id=failed["story_power"]["id"],
    ).is_success
    final = wait_room(
        app, rid, lambda live: not live["busy"] and "story_power" not in live
    )
    assert final["characters"][0]["dnd"]["slots"]["1"]["remaining"] == 1
    assert final["round"] == 2
    assert phases == ["ruling", "narration", "narration"] and dice == ["d20"]
    assert final["events"][-1]["text"].startswith("马压低头")


def test_story_message_does_not_require_copper_wire(game, monkeypatch):
    app, host, rid = game
    with app.state.store.edit(rid) as live:
        caster = live["characters"][0]
        s = sheet(caster, "wizard")
        s.update(known_spells=["message"], inventory=[], equipment_slots={})
        request = dict(actor_id=caster["id"], version=caster["control_version"], kind="spell",
                       power_id="message", description="用传讯术问石台上的同伴从哪里接应。")

    async def complete(profile, messages, tools=None):
        prompt = messages[0]["content"]
        assert "不得以缺少材料为由拒绝或中断施法" in prompt
        if tools:
            assert "铜线" in messages[-1]["content"]
            assert "距离、目标、时间、言语和姿势等其他条件仍按规则裁定" in prompt
            return dict(tool_calls=[dict(id="ruling", function=dict(
                name=DECISION, arguments=json.dumps(dict(allowed=True, reason="目标在射程内，可传话。")),
            ))])
        return dict(content="石台上传来低语：靠左攀上来。")

    monkeypatch.setattr(models, "complete", complete)
    assert table(host, rid, "story-power", "message-no-wire", **request).is_success
    final = wait_room(app, rid, lambda live: not live["busy"] and "story_power" not in live)
    assert final["events"][-1]["text"] == "石台上传来低语：靠左攀上来。"
    assert final["characters"][0]["dnd"]["inventory"] == []


def test_story_light_uses_the_named_object_without_a_slot_or_target_picker(game, monkeypatch):
    app, host, rid = game
    with app.state.store.edit(rid) as live:
        caster = live["characters"][0]
        s = sheet(caster, "wizard")
        s["known_spells"] = ["light"]
        s["slots"]["1"]["remaining"] = 0
        request = dict(actor_id=caster["id"], version=caster["control_version"], kind="spell",
                       power_id="light", description="触碰井沿内侧的小石子，让它发光，往井下照。")

    async def complete(profile, messages, tools=None):
        if tools:
            assert "光亮术的受术物件由施法者在用法中描述" in messages[0]["content"]
            info = json.loads(messages[-1]["content"].split("\n待裁定使用方式：", 1)[1])
            assert info["slot"] == 0 and "井沿内侧的小石子" in info["intent"]
            return dict(tool_calls=[dict(id="ruling", function=dict(
                name=DECISION, arguments=json.dumps(dict(allowed=True, reason="小石子在触及范围内。")),
            ))])
        return dict(content="小石子亮了，光照出井壁上几处潮湿的凸起。")

    monkeypatch.setattr(models, "complete", complete)
    spell = next(row for row in view(host, rid)["characters"][0]["table"]["spells"] if row["id"] == "light")
    assert spell["scope"] == "battle" and spell["story_allowed"] and "target_limit" not in spell
    assert table(host, rid, "story-power", "light-stone", **request).is_success
    final = wait_room(app, rid, lambda live: not live["busy"] and "story_power" not in live)
    assert final["events"][-1]["text"].startswith("小石子亮了")
    assert final["characters"][0]["dnd"]["slots"]["1"]["remaining"] == 0


def test_declined_spell_never_spends_slots_and_battle_spells_never_reach_dm(
    game, monkeypatch
):
    app, host, rid = game
    request = setup_power(app, rid)
    app.state.store.put("profiles", dict(id="fake", model="test", tools=False))

    async def complete(profile, messages, tools=None):
        assert tools is None
        if "JSON Schema" in messages[0]["content"]:
            return dict(
                content=json.dumps(dict(allowed=False, reason="附近没有马", checks=[]))
            )
        return dict(content="附近没有马。")

    monkeypatch.setattr(models, "complete", complete)
    assert (
        table(
            host,
            rid,
            "story-power",
            "blocked-cast",
            **(request | {"power_id": "cure-wounds"}),
        ).status_code
        == 409
    )
    assert table(host, rid, "story-power", "denied-cast", **request).is_success
    final = wait_room(
        app, rid, lambda live: not live["busy"] and "story_power" not in live
    )
    assert final["characters"][0]["dnd"]["slots"]["1"]["remaining"] == 2
    assert final["events"][-1]["text"] == "附近没有马。"


def test_cantrip_and_ritual_adjudication_cost_no_slots(game):
    app, host, rid = game
    request = setup_power(app, rid)
    room = app.state.store.get("rooms", rid)
    c = room["characters"][0]
    c["dnd"]["slots"]["1"]["remaining"] = 0
    for key, ritual in [("message", False), ("speak-with-animals", True)]:
        job = request | dict(member=c["owner"], power_id=key, slot=0, ritual=ritual)
        result = result_for(room, job, Decision(allowed=True, reason="规则与目标符合"))
        assert result["allowed"] and "slot" not in result
    assert c["dnd"]["slots"]["1"]["remaining"] == 0


def test_v2_adapter_round_trip_cast_and_resources_with_live_main_display(game):
    app, host, rid = game
    with app.state.store.edit(rid) as room:
        c = room["characters"][0]
        s = sheet(c, "druid", 3, "circle-of-the-moon")
        s["prepared"] = ["message", "thorn-whip", "cure-wounds"]
        s["resources"][WILD_SHAPE] = 1
        pos = Position(x=0, y=0)
        unit = creature_from_sheet(c, pos)
        assert unit.druid_circle == "moon" and unit.resources[WILD_SHAPE] == 1
        assert (
            "spell.thorn-whip" in unit.feature and "spell.message" not in unit.feature
        )
        state = BattleState(
            id="new-kernel",
            order=[unit.id],
            creatures={unit.id: unit},
            cells=[HexCell(location=pos)],
        )
        from app.combat_v2.engine import Act

        moved = (
            CombatEngine(lambda _: 3)
            .act(
                state,
                c["owner"],
                Act(action_id=WILD_SHAPE, actor_id=c["id"], revision=state.revision),
            )
            .state
        )
        room["combat_v2"] = dict(active=True, state=moved.model_dump(mode="json"))
    published = view(host, rid)
    assert published["phase"] == "battle"
    assert published["table_rest"]["can_propose"] is False
    assert (
        next(
            row
            for row in published["characters"][0]["table"]["resources"]
            if row["id"] == WILD_SHAPE
        )["remaining"]
        == 0
    )
    assert table(host, rid, "rest", "combat-block", kind="short").status_code == 409
    with app.state.store.edit(rid) as room:
        settle_party(room, moved)
        room["combat_v2"]["active"] = False
        assert room["characters"][0]["dnd"]["resources"][WILD_SHAPE] == 0


def test_combat_scope_contains_all_registered_combat_spells():
    assert BATTLE_SPELLS <= spells().keys()
    assert {
        key[6:]
        for key in REGISTRY.actions
        if key.startswith("spell.") and key[6:] in spells()
    } <= BATTLE_SPELLS
    assert {"message", "sending", "speak-with-animals", "guidance"}.isdisjoint(
        BATTLE_SPELLS
    )


def test_narrative_class_feature_restores_pact_slots_with_its_own_charge(game):
    app, _, rid = game
    request = setup_power(app, rid, cls="warlock")
    room = app.state.store.get("rooms", rid)
    c = room["characters"][0]
    s = sheet(c, "warlock", 5)
    s["slots"]["3"]["remaining"] = 0
    job = request | dict(
        member=c["owner"],
        kind="feature",
        power_id=MAGICAL_CUNNING,
        slot=0,
        ritual=False,
    )
    declined = result_for(
        room, job, Decision(allowed=False, reason="当前没有仪式所需时间")
    )
    assert not declined["allowed"] and s["slots"]["3"]["remaining"] == 0
    allowed = result_for(room, job, Decision(allowed=True, reason="仪式成功"))
    assert allowed["restored_slots"] == {"3": 1}
    assert s["resources"][MAGICAL_CUNNING] == 0 and s["slots"]["3"]["remaining"] == 1
    with pytest.raises(ValueError, match="职业资源不足"):
        result_for(room, job, Decision(allowed=True, reason="仪式成功"))


def test_export_keeps_known_spells_and_rest_cycle_without_account_votes(game):
    app, host, rid = game
    with app.state.store.edit(rid) as live:
        s = sheet(live["characters"][0], "druid")
        s["prepared"], s["known_spells"] = ["message", "cure-wounds"], [
            "message",
            "cure-wounds",
            "goodberry",
        ]
    assert table(host, rid, "rest", "export-rest", kind="short").is_success
    exported = host.get(f"/api/rooms/{rid}/export").json()
    assert "rest_vote" not in exported and "story_power" not in exported
    from app.restore import restore_bundle

    imported = restore_bundle(exported, "导入", "new-member", "demo")
    assert imported["short_rest_count"] == 1
    s = imported["characters"][0]["dnd"]
    assert s["known_spells"] == ["message", "cure-wounds", "goodberry"]
    assert s["rest_preparation"] == imported["rest_epoch"]


def test_story_power_belongs_to_the_live_actor_controller(game):
    app, host, rid = game
    request = setup_power(app, rid)
    with app.state.store.edit(rid) as room:
        actor = room["characters"][0]
        actor["mode"] = "ai"
        actor["control_version"] += 1
    assert table(host, rid, "story-power", "stale-power", **request).status_code == 409
    assert "story_power" not in app.state.store.get("rooms", rid)


def test_warlock_choices_and_pact_resources_round_trip_via_the_party_adapter(game):
    from app import party_resources
    from app.character_loadout import validate
    from app.combat_v2.warlock import AGONIZING, ARCANUM, BLADE
    from app.combat_v2.warlock_patrons import FEY_STEP
    from app.combat_v2.state import Position

    app, _, rid = game
    with app.state.store.edit(rid) as room:
        character = room["characters"][0]
        profile = sheet(character, "warlock", 15, "archfey-patron")
        profile["warlock_invocations"] = {BLADE: [], AGONIZING: ["eldritch-blast"]}
        profile["warlock_arcanum"] = ["power-word-stun"]
        profile["hit_dice"] = 7
        validate(profile)
        unit = creature_from_sheet(character, Position(x=0, y=0))
        assert unit.warlock_patron == "archfey"
        assert unit.invocations[AGONIZING] == ["spell.eldritch-blast"]
        assert "spell.misty-step" in unit.feature
        pool = ARCANUM + "spell.power-word-stun"
        assert unit.resources[pool] == 1
        unit.hit_dice -= 2
        unit.spell_slots["5"] -= 1
        unit.resources[FEY_STEP] -= 1
        unit.resources[pool] = 0
        state = BattleState(
            id="warlock-adapter",
            creatures={unit.id: unit},
            order=[unit.id],
            cells=[HexCell(location=unit.location)],
        )
        settle_party(room, state)
        assert profile["hit_dice"] == 5
        assert profile["slots"]["5"]["remaining"] == profile["slots"]["5"]["max"] - 1
        assert party_resources.left(character, pool) == 0
        party_resources.recover(room, character, "short")
        assert party_resources.left(character, pool) == 0
        party_resources.recover(room, character, "long")
        assert party_resources.left(character, pool) == 1


def test_cleric_v2_adapter_uses_canonical_type_and_restores_domain_pools(game):
    from app import party_resources
    from app.combat_v2.cleric import CHANNEL, CORONA, FLARE, INTERVENTION, POTENT

    app, _, rid = game
    with app.state.store.edit(rid) as room:
        cleric, follower, *_ = room["characters"]
        profile = sheet(cleric, "cleric", 20, "light-domain")
        profile["cleric_blessing"] = "potent-spellcasting"
        profile["cleric_wish_lockout"] = 2
        follower["dnd"].update(npc=True)
        follower["dnd"].pop("creature_type", None)
        assert (
            creature_from_sheet(follower, Position(x=1, y=1)).creature_type == "unknown"
        )
        follower["dnd"]["creature_type"] = "undead"
        assert (
            creature_from_sheet(follower, Position(x=1, y=1)).creature_type == "undead"
        )
        unit = creature_from_sheet(cleric, Position(x=0, y=0))
        assert unit.cleric_domain == "light" and unit.cleric_blessing == POTENT
        assert unit.resources[CHANNEL] == 4 and unit.resources[INTERVENTION] == 0
        assert "spell.daylight" in unit.feature and CORONA in unit.resources
        party_resources.set_count(cleric, CHANNEL, 0)
        party_resources.set_count(cleric, FLARE, 0)
        party_resources.recover(room, cleric, "short")
        assert party_resources.left(cleric, CHANNEL) == 1
        assert party_resources.left(cleric, FLARE) > 0
        assert profile["cleric_wish_lockout"] == 2
        party_resources.recover(room, cleric, "long")
        assert party_resources.left(cleric, CHANNEL) == 4
        assert party_resources.left(cleric, INTERVENTION) == 0
        party_resources.recover(room, cleric, "long")
        assert party_resources.left(cleric, INTERVENTION) == 1


def test_story_invocations_offer_no_slot_casts_and_mage_armor_stays_battle(
    game, monkeypatch
):
    from app.combat_v2.warlock import ARMOR, ASCENDANT, LEAP, MYRIAD

    app, host, rid = game
    with app.state.store.edit(rid) as room:
        character = room["characters"][0]
        data = sheet(character, "warlock", 5, "archfey-patron")
        data["warlock_invocations"] = {
            key: [] for key in (ARMOR, ASCENDANT, LEAP, MYRIAD)
        }
        data["slots"]["3"]["remaining"] = 0
        actor = character["id"]
        version = character["control_version"]

    captured = []

    async def complete(profile, messages, tools=None):
        if tools:
            captured.append(
                json.loads(messages[-1]["content"].rsplit("待裁定使用方式：", 1)[1])
            )
            args = json.dumps(dict(allowed=True, reason="目标符合条件", checks=[]))
            return dict(
                tool_calls=[
                    dict(
                        id="move-to-story",
                        type="function",
                        function=dict(name=DECISION, arguments=args),
                    )
                ]
            )
        return dict(content="你借助魔力越过木栅栏，落到另一侧。")

    monkeypatch.setattr(models, "complete", complete)
    record = view(host, rid)["characters"][0]["table"]
    assert {row["id"] for row in record["features"] if row["scope"] == "story"} >= {
        ASCENDANT,
        LEAP,
        MYRIAD,
    }
    assert any(
        row["id"] == "mage-armor" and row["scope"] == "battle"
        for row in record["spells"]
    )
    response = table(
        host,
        rid,
        "story-power",
        "invoke-leap-story",
        kind="feature",
        power_id=LEAP,
        description="跨过木栅栏",
        actor_id=actor,
        version=version,
        slot=0,
        option=None,
    )
    assert response.is_success, response.text
    staged = wait_room(
        app, rid, lambda room: not room["busy"] and "story_power" not in room
    )
    assert "跳跃术" in captured[0]["spell"] and captured[0]["slot"] == 0
    assert staged["characters"][0]["dnd"]["slots"]["3"]["remaining"] == 0
    assert "越过木栅栏" in staged["events"][-1]["text"]
    assert {
        "spell.jump",
        "spell.levitate",
        "spell.alter-self",
    }.isdisjoint(REGISTRY.actions)
    assert {"spell.mage-armor", "spell.dispel-magic"} <= REGISTRY.actions.keys()


def test_story_dispel_spell_breaker_and_signature_use(game, monkeypatch):
    from app import scene_illusions as illusions
    from app.story_powers import SIGNATURE_DISPEL, spell_options

    app, _, rid = game
    room = app.state.store.get("rooms", rid)
    caster, ally, *_ = room["characters"]
    rulesheet = sheet(caster, "wizard", 20, "abjurer")
    rulesheet["wizard_signature_spells"] = ["dispel-magic"]
    prepared = next(row for row in spell_options(caster) if row["id"] == "dispel-magic")
    assert prepared["scope"] == "battle" and prepared["story_allowed"] and prepared["ready"]
    capacity = rulesheet["slots"]["3"]["remaining"]
    job = dict(
        actor_id=caster["id"],
        member=caster["owner"],
        version=caster["control_version"],
        kind="spell",
        power_id="dispel-magic",
        option=None,
        ritual=False,
        slot=3,
    )

    illusions.record_image(
        room,
        dict(id="image", actor_id=ally["id"], power_id="silent-image", slot=5),
        illusions.Image(name="木桥幻象", kind="bridge"),
    )
    decision = Decision.model_validate(
        dict(
            allowed=True,
            reason="符文上有一道仍生效的法术",
            dispel_targets=[dict(name="木桥幻象", rank=1, illusion_ref="image")],
        )
    )
    rolls = iter([1, 15])
    monkeypatch.setattr(
        rules, "roll", lambda notation: dict(total=(out := next(rolls)), rolls=[out])
    )
    failed = result_for(room, job, decision)
    assert failed["unbroken"] == ["木桥幻象"] and failed["checks"][0]["dc"] == 15
    assert rulesheet["slots"]["3"]["remaining"] == capacity
    assert illusions.active_images(room)
    success = result_for(room, job, decision)
    assert success["checks"][0]["bonus"] >= 6 and success["dispelled"] == ["木桥幻象"]
    assert rulesheet["slots"]["3"]["remaining"] == capacity - 1
    assert not illusions.active_images(room)

    signature = dict(job, kind="feature", power_id=SIGNATURE_DISPEL, slot=0)
    automatic = Decision.model_validate(
        dict(
            allowed=True,
            reason="有一道一环法术",
            dispel_targets=[dict(name="门上的法术", rank=1)],
        )
    )
    result = result_for(room, signature, automatic)
    assert result["dispelled"] == ["门上的法术"]
    assert rulesheet["slots"]["3"]["remaining"] == capacity - 1
    assert rulesheet["resources"][SIGNATURE_DISPEL] == 0
    with pytest.raises(ValueError):
        result_for(room, signature, automatic)


def test_paladin_oath_spells_and_own_channel_recovery_and_narrative_steed(game):
    from app import party_resources
    from app.combat_v2.paladin import CHANNEL, FREE_SMITE, FREE_STEED, LAY_HANDS
    from app.story_powers import feature_options

    app, _, rid = game
    with app.state.store.edit(rid) as room:
        character = room["characters"][0]
        profile = sheet(character, "paladin", 11, "oath-of-devotion")
        profile["paladin_blessed_cantrips"] = ["guidance", "sacred-flame"]
        unit = creature_from_sheet(character, Position(x=0, y=0))
        assert unit.paladin_oath == "devotion"
        assert {"spell.sacred-flame", "spell.divine-smite", "spell.aid"} <= set(
            unit.feature
        )
        assert "spell.find-steed" not in unit.feature
        assert "spell.dispel-magic" in unit.feature
        assert any(
            r["id"] == FREE_STEED and r["scope"] == "story"
            for r in feature_options(character)
        )
        assert unit.resources[CHANNEL] == 3 and unit.resources[LAY_HANDS] == 55
        for key in (CHANNEL, FREE_SMITE, FREE_STEED, LAY_HANDS):
            party_resources.set_count(character, key, 0)
        party_resources.recover(room, character, "short")
        assert party_resources.left(character, CHANNEL) == 1
        assert all(
            party_resources.left(character, key) == 0
            for key in (FREE_SMITE, FREE_STEED, LAY_HANDS)
        )
        party_resources.recover(room, character, "long")
        assert party_resources.left(character, CHANNEL) == 3
        assert party_resources.left(character, FREE_SMITE) == 1
        assert party_resources.left(character, FREE_STEED) == 1
        assert party_resources.left(character, LAY_HANDS) == 55
