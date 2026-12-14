import asyncio
import json

from fastapi.testclient import TestClient

from app import models
from app import companion_chat
from app.companion_chat import NO_REPLY, choose_speakers
from app.engine import context, pc_messages
from app.main import create_app
from app.store import emit
from test_main_battle_flow import ready, wait_room


def test_chat_prompt_drops_companion_procedure_suffixes_without_editing_the_record():
    suffix = "这些回到战役界面我再正式提。"
    comment = "我觉得可以先沿溪走。"
    ai = dict(kind="companion", name="Claude", text=comment + suffix, at="now")
    other = dict(
        kind="companion", name="Claude",
        text="我会走到你身边施法，等回到战役界面再正式施放。", at="now",
    )
    human = dict(kind="human", name="玩家", text=suffix, at="now")
    room = dict(name="群聊测试", premise="", round=1, characters=[], events=[],
                companion_chat={"messages": [ai, other, human]})
    job = dict(discuss=False, trigger=ai, followup=True)

    for cache in (False, True):
        messages = companion_chat.messages_for(room, job, "claude", cache=cache)
        assert "避免沿用历史消息里的固定句尾" in messages[0]["content"]
        data = json.loads(messages[-1]["content"])
        assert [row["text"] for row in data["桌外讨论"]] == [
            comment, "我会走到你身边施法", suffix,
        ]
        assert data["本次触发"]["text"] == comment
    assert ai["text"] == comment + suffix and job["trigger"] is ai


def test_narrative_cache_stays_stable_as_hp_spells_and_chat_trigger_change(tmp_path):
    app = create_app(tmp_path, battle_lab=False)
    with TestClient(app) as host:
        rid = ready(app, host)
        room = app.state.store.get("rooms", rid)

    from app import dnd2024

    actor = room["characters"][1]
    actor["companion_id"] = "deepseek"
    actor["dnd"] = dnd2024.make_sheet(actor, "cleric")
    actor["dnd"]["prepared"] = ["cure-wounds"]
    room["events"] = []
    for i in range(24):
        emit(room, "narration", f"已公开的既有记录 {i}", "DM")
    emit(room, "narration", "主持私有内容", "DM", audience="gm")
    emit(room, "narration", "角色私有线索", "DM", audience=f"character:{actor['id']}")
    profile = {"model": "deepseek-v4-flash", "protocol": "openai"}
    job = {"discuss": False, "trigger": {"text": "第一条群聊消息"}}
    pc_before, tools_before = pc_messages(room, actor, profile, True)
    chat_before = companion_chat.messages_for(room, job, "deepseek", cache=True)

    actor["hp"] = 1
    actor["handoff"] = "更新后的托管目标"
    actor["dnd"]["slots"]["1"]["remaining"] = 0
    emit(room, "action", "本轮最新行动", "玩家")
    job.update(followup=True, trigger={"text": "另一位队友的接话"})
    pc_after, tools_after = pc_messages(room, actor, profile, True)
    chat_after = companion_chat.messages_for(room, job, "deepseek", cache=True)

    assert pc_before[:2] == pc_after[:2] and tools_before == tools_after and tools_after
    assert chat_before[:2] == chat_after[:2]
    for messages in (pc_after, chat_after):
        assert messages[1]["_cache_prefix"]
        assert "已公开的既有记录" in messages[1]["content"]
        assert "主持私有内容" not in str(messages)
        assert "本轮最新行动" in messages[-1]["content"]
    assert "角色私有线索" in pc_after[-1]["content"] and "角色私有线索" not in str(chat_after)
    assert "更新后的托管目标" in pc_after[-1]["content"]
    assert pc_after[-1]["content"].endswith("可用的剧情法术：\n[]")
    assert "另一位队友的接话" in chat_after[-1]["content"]


def test_dnd_companion_input_keeps_current_actions_and_known_clues_without_full_ledgers(tmp_path):
    app = create_app(tmp_path, battle_lab=False)
    with TestClient(app) as host:
        rid = ready(app, host)
        room = app.state.store.get("rooms", rid)
    actor = room["characters"][1]
    room["events"] = []
    emit(room, "world_fact", "较早但已确认的线索", "DM", round=1)
    emit(room, "world_fact", "另一个角色的私密线索", "DM",
         audience=f"character:{room['characters'][0]['id']}", round=1)
    for i in range(65):
        emit(room, "action", f"旧动作 {i:02}", "玩家", round=1)
    emit(room, "narration", "前一幕结束", "DM", round=1)
    emit(room, "action", "本幕的第一个行动", "玩家", round=2)
    emit(room, "narration", "剧情能力插叙", "DM", round=2, operation="story_power")
    for i in range(42):
        emit(room, "action", f"本幕动作 {i}", "玩家", round=2)
    emit(room, "rules", "本幕已完成的检定结果", round=2)
    room["reward_ledger"] = {"old": "旧奖励账本"}
    room["combat"] = {"active": False, "map": "旧战斗地图"}
    profile = {"model": "claude-sonnet-5-5", "protocol": "anthropic"}
    messages, _ = pc_messages(room, actor, profile, False)
    prompt = str(messages)
    for fact in ("较早但已确认的线索", "本幕的第一个行动", "本幕动作 41", "本幕已完成的检定结果"):
        assert fact in messages[-1]["content"]
    for omitted in ("旧动作 00", "另一个角色的私密线索", "旧奖励账本", "旧战斗地图", "规则角色卡"):
        assert omitted not in prompt


def test_chat_discussion_uses_personas_in_order_and_keeps_game_state_separate(
    tmp_path, monkeypatch
):
    app = create_app(tmp_path, battle_lab=False)
    calls = []

    async def model(profile, messages, tools=None, **kwargs):
        assert tools is None
        assert "雾外秘密" not in str(messages)
        assert "角色私讯暗号" not in str(messages)
        assert "私有托管指令" not in str(messages)
        shared = json.loads(messages[-1]["content"])
        assert "你们走到山路岔口" in shared["桌上公开进展"]["公开记录"][0]["text"]
        history = shared["桌外讨论"]
        calls.append((profile["model"], history))
        if profile["model"] == "deepseek-v4-flash":
            assert "白米饭" in messages[0]["content"]
            if shared["本次触发"]["kind"] == "companion":
                return {"content": NO_REPLY}
            assert history[-1]["kind"] == "topic"
            return {"content": "我觉得下雨天适合吃热饭。"}
        assert "腼腆" in messages[0]["content"]
        assert history[-1]["name"] == "DeepSeek"
        assert history[-1]["text"] == "我觉得下雨天适合吃热饭。"
        if len(calls) == 2:
            raise models.ModelError("暂时连接失败")
        return {"content": "我更想坐下来读一会儿。"}

    monkeypatch.setattr(models, "complete", model)
    store = app.state.store
    with TestClient(app) as client:
        rid = ready(app, client)
        api = f"/api/rooms/{rid}"
        chat = api + "/companion-chat"
        store.put("profiles", dict(id="ds", name="DeepSeek", model="deepseek-v4-flash"))
        store.put("profiles", dict(id="sonnet", name="Claude", model="claude-sonnet"))
        with store.edit(rid) as live:
            live["gm_notes"] = "雾外秘密"
            companion = live["characters"][1]
            companion.update(
                companion_id="deepseek", profile_id="ds", handoff="私有托管指令"
            )
            emit(
                live,
                "narration",
                "角色私讯暗号",
                "DM",
                audience=f"character:{companion['id']}",
            )
        initial = store.get("rooms", rid)
        assert (
            client.post(
                chat,
                json=dict(
                    op="join",
                    request_id="inviteClaude",
                    companion_id="claude",
                    profile_id="sonnet",
                ),
            ).status_code
            == 200
        )
        data = dict(
            op="discuss",
            request_id="discussRain",
            text="既然到了山路岔口，等一下先查脚印怎么样？",
        )
        assert client.post(chat, json=data).status_code == 200
        wait_room(app, rid, lambda r: r["companion_chat"]["job"]["status"] == "failed")
        retryable = client.get(chat).json()
        assert [row["kind"] for row in retryable["messages"]] == ["topic", "companion"]
        assert retryable["can_retry"]
        assert client.post(chat, json=data).status_code == 200
        assert (
            client.post(
                chat, json=dict(op="retry", request_id="retryClaude")
            ).status_code
            == 200
        )
        saved = wait_room(app, rid, lambda r: r["companion_chat"]["job"] is None)
        assert len(calls) == 4
        assert [
            row.get("companion_id") for row in client.get(chat).json()["messages"]
        ] == [None, "deepseek", "claude"]
        assert client.get(chat, params={"before": 2}).json()["messages"][0]["seq"] == 1
        assert (
            saved["events"] == initial["events"] and saved["round"] == initial["round"]
        )
        for reader in (None, saved["characters"][1]):
            tabletop = json.JSONDecoder().raw_decode(context(saved, reader))[0]
            assert tabletop["桌外讨论"][0]["text"] == data["text"]
            assert tabletop["桌外讨论"][-1]["name"] == "Claude"
        assert "companion_chat" not in client.get(api).json()
        assert "companion_chat" not in client.get(api + "/export").json()


def test_companion_chat_is_shared_with_room_members_and_guests_are_host_managed(
    tmp_path,
):
    app = create_app(tmp_path, battle_lab=False)
    with TestClient(app) as host, TestClient(app) as other:
        rid = ready(app, host)
        api = f"/api/rooms/{rid}"
        chat = api + "/companion-chat"
        assert other.get(chat).status_code == 401
        other.post(
            "/api/auth/register",
            json=dict(username="teammate", password="teammate-test"),
        )
        assert other.get(chat).status_code == 403
        teammate = app.state.store.get("rooms", rid)["characters"][1]
        code = host.post(api + "/invites/" + teammate["id"]).json()["code"]
        assert other.post("/api/join", json=dict(code=code)).status_code == 200
        assert (
            other.post(
                chat,
                json=dict(
                    op="join",
                    request_id="inviteClaude",
                    companion_id="claude",
                    profile_id="demo",
                ),
            ).status_code
            == 403
        )
        assert (
            other.post(
                chat,
                json=dict(op="message", request_id="teammate-msg", text="我到了。"),
            ).status_code
            == 200
        )
        assert host.get(chat).json()["messages"][0]["text"] == "我到了。"


def test_group_chat_routes_mentions_followups_and_open_messages():
    roster = ["deepseek", "claude", "kimi"]
    history = [
        dict(seq=1, companion_id="kimi"),
        dict(seq=2, companion_id="deepseek"),
    ]
    assert choose_speakers(roster, history, "Claude，你怎么看？", discuss=False) == [
        "claude",
        "kimi",
        "deepseek",
    ]
    assert choose_speakers(
        roster, history, "说一下吧，＠Kimi 你怎么看？", discuss=False
    ) == ["kimi", "claude", "deepseek"]
    assert choose_speakers(roster, history, "那你为什么想去仓库？", discuss=False) == [
        "deepseek",
        "claude",
        "kimi",
    ]
    assert choose_speakers(roster, history, "大家有什么想法？", discuss=False) == [
        "claude",
        "kimi",
        "deepseek",
    ]
    assert choose_speakers(
        roster, history, "@DeepSeek 和 @Kimi 聊聊这个线索", discuss=True
    ) == ["deepseek", "kimi", "claude"]
    assert choose_speakers(roster, history, "一起商量一下", discuss=True) == [
        "claude",
        "kimi",
        "deepseek",
    ]
    assert choose_speakers([], history, "大家好", discuss=False) == []


def test_every_participant_sees_new_message_but_may_skip(tmp_path, monkeypatch):
    app = create_app(tmp_path, battle_lab=False)
    calls = []

    async def model(profile, messages, tools=None, **kwargs):
        data = json.loads(messages[-1]["content"])
        assert NO_REPLY in messages[0]["content"]
        assert "对这次分到的角色满意吗" in data["本次触发"]["text"]
        calls.append(profile["id"])
        return {"content": "我挺喜欢这个角色。" if profile["id"] == "ds" else NO_REPLY}

    monkeypatch.setattr(models, "complete", model)
    store = app.state.store
    with TestClient(app) as host:
        rid = ready(app, host)
        path = f"/api/rooms/{rid}/companion-chat"
        store.put("profiles", dict(id="ds", name="DeepSeek", model="deepseek-v4-flash"))
        store.put("profiles", dict(id="cl", name="Claude", model="claude-sonnet"))
        store.put("profiles", dict(id="other", name="Kimi", model="kimi-test"))
        with store.edit(rid) as room:
            for character, (persona, profile) in zip(
                room["characters"],
                [
                    ("deepseek", "ds"),
                    ("claude", "cl"),
                    ("kimi", "other"),
                ],
            ):
                character.update(companion_id=persona, profile_id=profile)
        response = host.post(
            path,
            json=dict(
                op="message",
                request_id="normal-broadcast",
                text="@DeepSeek，对这次分到的角色满意吗？",
            ),
        )
        assert response.is_success, response.text
        wait_room(app, rid, lambda r: r["companion_chat"]["job"] is None)
        assert calls[0] == "ds" and sorted(calls) == ["cl", "ds", "other"]
        assert [m["text"] for m in host.get(path).json()["messages"]] == [
            "@DeepSeek，对这次分到的角色满意吗？",
            "我挺喜欢这个角色。",
        ]


def test_scene_and_battle_milestones_wake_one_companion_each_and_allow_silence(
    tmp_path, monkeypatch
):
    app = create_app(tmp_path, battle_lab=False)
    store, engine = app.state.store, app.state.engine
    attempts = []
    monkeypatch.setattr(companion_chat, "choice", lambda values: values[-1])
    monkeypatch.setattr(engine, "launch", lambda *_: None)

    async def model(profile, messages, tools=None, **kwargs):
        trigger = json.loads(messages[-1]["content"])["本次触发"]
        attempts.append((profile["id"], trigger["kind"]))
        return {
            "content": "这仗赢得挺险。" if trigger["kind"] == "battle_end" else NO_REPLY
        }

    monkeypatch.setattr(models, "complete", model)
    with TestClient(app) as host:
        rid = ready(app, host)
        store.put("profiles", dict(id="ds", name="DeepSeek", model="deepseek-v4-flash"))
        store.put("profiles", dict(id="cl", name="Claude", model="claude-sonnet"))
        with store.edit(rid) as room:
            room.update(busy=True, run_id="scene-run")
            room["characters"][1].update(companion_id="deepseek", profile_id="ds")
            room["characters"][2].update(companion_id="claude", profile_id="cl")

        async def commit():
            await engine.commit_dm(rid, "scene-run", "队伍继续问船工关于码头的事。")
            assert not attempts
            with store.edit(rid) as room:
                room.update(busy=True, run_id="scene-run")
            assert engine.apply_tool(rid, "scene-run", "mark_scene_end", {}) == {"ok": True}
            await engine.commit_dm(rid, "scene-run", "船工终于开口了。")
            await asyncio.gather(*engine.tasks)

        asyncio.run(commit())
        assert len(attempts) == 1 and attempts[0][1] == "scene_end"
        assert not host.get(f"/api/rooms/{rid}/companion-chat").json()["messages"]

        with store.edit(rid) as room:
            room["combat"] = dict(
                active=False,
                map={"width": 6},
                encounter_id="final-test",
                outcome="victory",
                story_status="pending",
            )
            emit(room, "battle_end", "守卫终于退走了。", encounter_id="final-test")

        async def wake_twice():
            engine.resume_after_battle(rid)
            await asyncio.gather(*engine.tasks)
            with store.edit(rid) as room:
                room.update(busy=False)
                room["combat"]["story_status"] = "pending"
            engine.resume_after_battle(rid)
            await asyncio.gather(*engine.tasks)

        asyncio.run(wake_twice())
        assert [kind for _, kind in attempts] == [
            "scene_end",
            "battle_end",
            "companion",
        ]
        assert attempts[0][0] == attempts[1][0] != attempts[2][0]
        messages = host.get(f"/api/rooms/{rid}/companion-chat").json()["messages"]
        assert len(messages) == 1 and messages[0]["text"] == "这仗赢得挺险。"
