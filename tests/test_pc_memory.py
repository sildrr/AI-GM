from copy import deepcopy

import pytest

from app import battle_memory, engine, story_memory as memory
from app.combat_v2 import geometry, session
from app.store import emit, public_room
from test_theater import encounter, show


def test_shared_and_private_memory_after_window_rotation(show):
    store, room = show
    room["round"] = 17
    first, second = room["characters"][:2]
    aid = first["id"]
    source = emit(room, "narration", "曾见到一名打手。", round=1)["seq"]
    private = emit(room, "narration", "听到暗号。", audience=f"character:{aid}", round=1)["seq"]
    hidden = emit(room, "world_fact", "秘密", audience="gm")["seq"]
    for i in range(130):
        emit(room, "narration", f"走过街道{i}", round=16)
    emit(room, "narration", "还记得古兹吗？", round=17)
    profile = store.profiles[first["profile_id"]]
    before, _ = engine.pc_messages(room, first, profile, True)
    npc = memory.MemoryUpdate(key="guz", kind="npc", name="古兹", visibility="party",
                              status="confirmed", text="半兽人打手", source_seqs=[source])
    clue = memory.MemoryUpdate(key="whisper", kind="clue", visibility="characters", character_ids=[aid],
                               status="uncertain", text="藏在井下", source_seqs=[private])
    secret = memory.MemoryUpdate(key="truth", kind="clue", status="confirmed", text="幕后黑手", source_seqs=[hidden])
    updates = [npc, clue, secret]
    memory.validate(room, updates)
    memory.save(room, updates)
    after, _ = engine.pc_messages(room, first, profile, True)
    assert before[:-1] == after[:-1]
    assert "半兽人打手" in after[-1]["content"] and "藏在井下" in after[-1]["content"]
    assert "幕后黑手" not in str(after) and "听到暗号" not in str(after)
    assert "藏在井下" not in str(engine.compact_pc_context(room, second))
    for options in ({}, dict(actor_id=aid, private=False)):
        public = str(memory.recall(room, room["events"], **options))
        assert "半兽人打手" in public and "藏在井下" not in public and "幕后黑手" not in public
    assert not memory.recall(room, room["events"][:source-1], aid)
    for bad in (npc.model_copy(update=dict(source_seqs=[hidden])),
                clue.model_copy(update=dict(key="bad", character_ids=[aid, second["id"]])),
                secret.model_copy(update=dict(visibility="party", source_seqs=[source]))):
        with pytest.raises(memory.InvalidMemoryUpdate):
            memory.validate(room, [bad])
    saved = room.pop("story_memory")
    saved["truth"].pop("visibility")
    memory.restore(room, saved)
    assert room["story_memory"]["truth"]["visibility"] == "gm"
    assert "半兽人打手" in str(memory.recall(room, room["events"], aid, budget=40))


def test_battle_memory_survives_log_rotation_and_restore(show, monkeypatch):
    _, room = show
    room["round"] = 6
    a, b = [c["id"] for c in room["characters"][:2]]
    monkeypatch.setattr(geometry, "sees_creature", lambda state, actor, target: actor.id != b)
    session.start(room, encounter(room))
    state = session.load(room)
    guard = state.creatures["guard"]
    session.record(room, session.Outcome(state, [dict(kind="final_miss", target="guard", actor_id=a)]),
                   check_end=False)
    fresh = deepcopy(room)
    fresh.pop("combat_v2")
    session.restore(fresh, room)
    assert fresh["combat_v2"]["observations"] == room["combat_v2"]["observations"]
    room = fresh
    guard.hp = 0
    guard.dead = True
    session.record(room, session.Outcome(state, [dict(kind="damage", target="guard", actor_id=a, hp_lost=6)]
                                         + [dict(kind="roll")] * 251), check_end=False)
    session.finish(room, state, "victory")
    assert "battle_memories" not in public_room(room, room["host"])
    saved = room.pop("battle_memories")
    battle_memory.restore(room, saved)
    assert room["battle_memories"] == saved
    for i in range(120):
        emit(room, "narration", str(i))
    personal = str(memory.recall(room, room["events"], a))
    assert all(word in personal for word in ("守卫", "死亡", "我攻击未中", "我造成伤害", "击倒"))
    assert not memory.recall(room, room["events"], b)
    assert not memory.recall(room, room["events"])
    with pytest.raises(ValueError):
        battle_memory.restore(room, {"wrong_branch": saved[state.id]})


def test_legacy_battle_recovery_without_mutation(show):
    _, room = show
    room["round"] = 6
    a = room["characters"][0]["id"]
    session.start(room, encounter(room))
    state = session.load(room)
    state.creatures["guard"].hp = 0
    state.creatures["guard"].dead = True
    session.finish(room, state, "victory")
    room.pop("battle_memories")
    emit(room, "narration", "斗篷下另有一头熊。", battle_result=dict(enemies=["未露面的怪物"]))
    original = deepcopy(room)
    recalled = str(memory.recall(room, room["events"], a))
    assert "死亡" in recalled and "另有一头熊" in recalled and "未露面" not in recalled
    assert original == room
    session.start(room, encounter(room))
    assert state.id in room["battle_memories"]


def test_recent_topic_recalls_older_battle_and_revelation_under_budget(show):
    _, room = show
    actor = room["characters"][0]["id"]
    room["battle_memories"] = {}
    for i in range(20):
        end = emit(room, "battle_end", "队伍获胜", encounter_id=str(i))
        name = "古兹（半兽人）" if not i else f"守卫{i}"
        entry = dict(name=name, status="死亡", actions=[])
        room["battle_memories"][str(i)] = dict(seq=end["seq"], scene=i+1, location="酒馆",
                                               witnesses={actor: {"guard": entry}})
        emit(room, "narration", "另一个是棕熊" if not i else "敌人倒下。",
             battle_result=dict(encounter_id=str(i)))
    emit(room, "narration", "古兹是谁？")
    lines = memory.recall(room, room["events"], actor, budget=120)
    assert "古兹（半兽人）" in lines[0] and "另一个是棕熊" in lines[1]
    assert sum(len(line) + 4 for line in lines) <= 120
