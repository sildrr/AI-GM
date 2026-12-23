import json
import zlib

from test_theater import show


def test_public_battle_summary(show):
    store, _ = show
    units = {"a":dict(name="甲",hp=10), "b":dict(name="狼",hp=0), "c":dict(name="狼",hp=5)}
    with store.connect() as db:
        for i, events in enumerate([
            [dict(kind="action_used",action_id="core.attack",actor_id="a")],
            [dict(kind="damage",actor_id="a",target="b",amount=14,hp_lost=9)],
            [dict(kind="turn_started",round=2),dict(kind="final_miss",actor_id="c",target="a")],
        ], start=1):
            board = dict(state=dict(id="test",creatures=units,round=1),events=events)
            end = [dict(kind="battle_end",actor="系统",text="战斗结束",seq=99)] if i==3 else []
            payload = json.dumps(dict(battle=board,events=end)).encode()
            db.execute("INSERT INTO frames VALUES (?,?)",(i+100,zlib.compress(payload)))
    store.export()
    text = (store.path.parent/"transcript.md").read_text()
    assert text.count("战斗过程摘要")==1
    assert "攻击，对狼（1）造成 14 点伤害（倒下）" in text
    assert text.index("第 1 轮") < text.index("第 2 轮") < text.index("未命中甲") < text.index("战斗结束")
