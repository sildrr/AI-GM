from pathlib import Path
import json
import wave
from array import array

from scripts.theater import dub


def test_voices_and_spoken_lines():
    frames = [
        dict(
            scene=2,
            revision=1,
            party=[dict(id="p", companion_id="claude")],
            events=[
                dict(kind="narration", text="开场", round=1),
                dict(
                    kind="story_power",
                    character_id="p",
                    actor="米拉",
                    text="米拉 尝试使用侦测魔法：我看看“改制”的字样。",
                ),
                dict(
                    kind="narration",
                    text="脚步声。\n\n“谁在那里？”",
                    npc_lines=[dict(name="半兽人", line=2)],
                ),
            ],
        )
    ]
    rows = dub.cues_for(frames, 2, 2)
    assert [r["index"] for r in rows] == [1, 2, 3]
    assert [dub.voice_for(r) for r in rows] == ["claude", "dm", "guz"]
    assert rows[0]["line"] == "我看看“改制”的字样。"
    assert "难度15" in dub.speakable("D20 〔9〕 · 总计19 / DC 15 → 成功")
    assert dub.voice_for(dict(kind="dice", role="gemini")) == "dm"


def test_cache_and_timing(tmp_path, monkeypatch):
    calls = []

    def say(args, **kw):
        calls.append(kw["input"])
        with wave.open(args[-1], "wb") as w:
            w.setparams((1, 2, 24000, 0, "NONE", ""))
            w.writeframes(
                array("h", [0] * 3000 + [800, -800] * 14000 + [0] * 3000).tobytes()
            )

    monkeypatch.setattr(dub.subprocess, "run", say)
    config = json.loads((dub.HERE / "audio/voices.json").read_text())
    config.pop("index_tts", None)
    raw = [
        dict(line="小羊。", kind="action", role=r, scene=1, actor=r)
        for r in ["claude", "gpt"]
    ]
    first = dub.score(raw, tmp_path, config)
    second = dub.score(raw, tmp_path, config)
    assert len(calls) == 2 and all(r["hit"] for r in second)
    assert first[0]["file"] != first[1]["file"]
    assert first[1]["start"] == first[0]["end"]
    assert all(
        r["lead"] + r["samples"] <= (r["end"] - r["start"]) * dub.STEP for r in first
    )
    assert dub.subtitles(first) == dub.subtitles(second)
    assert dub.stamp(24 * 60 * 60 + 1) == "01:00:00,042"


def test_index_batch_cache(tmp_path, monkeypatch):
    monkeypatch.delenv("THEATER_TTS_SSH", raising=False)
    batches = []

    def worker(args, **kw):
        jobs = json.loads(kw["input"])
        batches.append(jobs)
        for _, _, _, path, _, *options in jobs:
            with wave.open(path, "wb") as w:
                w.setparams((1, 2, 24000, 0, "NONE", ""))
                w.writeframes(array("h", [900, -900] * 18000).tobytes())

    monkeypatch.setattr(dub.subprocess, "run", worker)
    monkeypatch.setattr(dub, "HERE", tmp_path / "scripts/theater")
    python = tmp_path / ".runtime/index-tts/env/bin/python"
    python.parent.mkdir(parents=True)
    python.touch()
    config = json.loads(
        (Path(__file__).parents[1] / "scripts/theater/audio/voices.json").read_text()
    )
    neural = config["index_tts"]
    neural.pop("sheep_effect", None)
    neural["reference_dir"] = str(tmp_path)
    raw = []
    for role in neural["roles"]:
        voice = neural["aliases"].get(role, role)
        (tmp_path / f"{voice}-ref.wav").write_text(voice)
        raw.append(dict(line="听！", kind="action", role=role, actor=role, scene=1))
    raw.append(raw[0])

    def render():
        return dub.score(raw, tmp_path / "speech", config)

    rows = render()
    assert len(batches) == 1 and len(batches[0]) == len(neural["roles"])
    assert len({r["file"] for r in rows}) == len(neural["roles"])
    assert all(r["engine"] == "index-tts-1.5" and r["samples"] == 36000 for r in rows)
    assert all(r["hit"] for r in render()) and len(batches) == 1
    assert next(j[4:] for j in batches[0] if j[0] == "gemini") == [917, 0.5]
    assert all(j[4:] == [812] for j in batches[0] if j[0] != "gemini")
    neural["profiles"]["gemini"]["temperature"] = 0.7
    assert [r["voice"] for r in render() if not r["hit"]] == ["gemini"]
    assert batches[-1][0][4:] == [917, 0.7]
    (tmp_path / "claude-ref.wav").write_text("new")
    assert [r["voice"] for r in render() if not r["hit"]] == ["claude"]
    assert len(batches[-1]) == 1


def test_stage_performance():
    from app.companions import catalog, stage_cue
    from app.engine import pc_prompt

    for key in ("claude", "gemini", "gpt", "deepseek"):
        actor = dict(id="1", name="演员", role="法师", companion_id=key)
        stage = pc_prompt(actor, theater=True)
        assert catalog()["personas"][key]["prompt"] in stage
        assert "试戏示例" in stage and "40–100" not in stage
        assert "试戏示例" not in pc_prompt(actor) and "40–100" in pc_prompt(actor)
        assert "直接配音" in stage_cue(actor)
    actor.pop("companion_id")
    assert pc_prompt(actor, theater=True) == pc_prompt(actor)


def test_remote_resume(tmp_path, monkeypatch):
    from scripts.theater import remote_voice
    import pytest
    import io
    import base64
    from unittest.mock import MagicMock

    wav = io.BytesIO()
    with wave.open(wav, "wb") as w:
        w.setparams((1, 2, 24000, 0, "NONE", ""))
        w.writeframes(array("h", [990, -990] * 500).tobytes())
    ref = tmp_path / "prompt.wav"
    ref.write_bytes(wav.getvalue())
    proc = MagicMock()
    proc.__enter__.return_value = proc
    proc.stdout = io.BytesIO(base64.b64encode(wav.getvalue()) + b"\n")
    monkeypatch.setattr(remote_voice.subprocess, "Popen", lambda *args, **kwargs: proc)
    jobs = [
        ["dm", str(ref), "测试", str(tmp_path / name), 812]
        for name in ["a.wav", "b.wav"]
    ]
    with pytest.raises(RuntimeError, match="第 2 句"):
        remote_voice.run("test", jobs)
    assert (tmp_path / "a.wav").read_bytes() == ref.read_bytes()
    assert not (tmp_path / "b.wav").exists()
    refs, lines = json.loads(proc.stdin.write.call_args.args[0])
    assert len(refs) == 1 and len(lines) == 2


def test_npc_voice_pack():
    def role(actor, portrait=None):
        return dub.voice_for(dict(kind="npc", actor=actor, portrait=portrait))

    assert role("羊毛商人", "npc-merchant") == "npc"
    assert role("夏布莱特") == role("闪辉") == "shinebright"
    assert role("白羊") == role("羊形态的夏布莱特") == "sheep"
    assert role("Guz") == role("格兹") == "guz"
    assert role("Ahmed Noke", "npc-scholar") == "noke"
    assert role("店主", "npc-innkeeper") == role("卫兵", "npc-guard") == "town"
    assert role("学者", "npc-scholar") == "scholar"
    assert role("女侍者", "npc-server") == "npc"


def test_sheep_effect_cache(tmp_path, monkeypatch):
    import shutil

    monkeypatch.delenv("THEATER_TTS_SSH", raising=False)
    config = json.loads((dub.HERE / "audio/voices.json").read_text())
    monkeypatch.setattr(dub, "HERE", tmp_path / "scripts/theater")
    dub.HERE.mkdir(parents=True)
    (dub.HERE / "sheep_voice.py").write_text("v1")
    python = tmp_path / ".runtime/index-tts/env/bin/python"
    python.parent.mkdir(parents=True)
    python.touch()
    neural = config["index_tts"]
    neural["reference_dir"] = str(tmp_path)
    (tmp_path / "shinebright-ref.wav").write_bytes(b"voice")
    effect = neural["sheep_effect"]
    effect["sample"] = "sample.wav"
    (tmp_path / "sample.wav").write_bytes(b"bleat")
    calls = []

    def mock(args, **kw):
        payload = json.loads(kw["input"])
        calls.append(args[-1].name)
        if args[-1].name == "sheep_voice.py":
            [(src, dst)] = payload[1]
            shutil.copyfile(src, dst)
        else:
            [(_, _, _, dst, _)] = payload
            with wave.open(dst, "wb") as w:
                w.setparams((1, 2, 24000, 0, "NONE", ""))
                w.writeframes(array("h", [900, -900] * 12000).tobytes())

    monkeypatch.setattr(dub.subprocess, "run", mock)
    rows = [
        dict(actor=name, kind="npc", line="别喂草。", scene=1)
        for name in ("白羊", "闪辉")
    ]

    def render():
        return dub.score(rows, tmp_path / "cache", config)

    sheep, elf = render()
    assert sheep["file"] != elf["file"]
    assert all(r["hit"] for r in render())
    effect["depth"] += 0.1
    sheep2, elf2 = render()
    assert sheep2["file"] != sheep["file"] and elf2["file"] == elf["file"]
    assert calls == ["index_voice.py", "sheep_voice.py", "sheep_voice.py"]


def test_stage_handoff_and_arrival():
    frames = [dict(scene=14, revision=1, party=[], events=[
        dict(kind="narration", text="林间土径。"+"他们继续沿着路向前走。"*12+
             "木屋架在粗大的树干之间。露出身后的林间土径。\n“你们打算什么时候回到旅店？”\n"
             "你们要先问一问，还是等一等？", npc_lines=[dict(line=1, name="古兹")]),
        dict(kind="narration", text="他把人送到林边。回到旅店，灯亮着。你们打算让谁送信？是先商量，还是直接出发？"),
        dict(kind="action", text="“你们打算怎么做？”", actor="塔琳"),
        dict(kind="narration", text="雨落了。你们打算"+"再走一步，"*15+"还是留下？"),
    ])]
    rows = dub.cues_for(frames, 14, 14)
    assert [r["background"] for r in rows[-7:]] == [
        "treehouse", "treehouse", "treehouse", "forest", "inn", "inn", "inn"]
    assert [r["actor"] for r in rows if "？" in r["line"]] == ["古兹", "塔琳"]
    assert rows[-1]["line"] == "雨落了。"
    assert rows[-1]["index"] > len(rows)


def test_stage_already_narrated_and_partner():
    from app.engine import published_power_cue
    from app.companions import stage_cue

    event = dict(seq=95, round=14, kind="narration", operation="story_power", text="白羊画了箭头。")
    room = dict(round=14, events=[event, dict(event, seq=96, text="秘密", audience="gm")])
    cue = published_power_cue(room)
    assert "#95" in cue and "秘密" not in cue
    assert not published_power_cue(dict(room, round=15))
    actor = dict(id="a", companion_id="gpt")
    history = [dict(round=13, kind="action", character_id="a", text="我拉紧绳子。"),
               dict(round=14, kind="action", character_id="b", text="别折了箭头。")]
    assert "别折了箭头" in stage_cue(actor, history, 14)
    assert "别折了箭头" not in stage_cue(actor, history, 15)


def test_contextual_pronunciation():
    config = json.loads((dub.HERE / "audio/voices.json").read_text())
    pronounce = dub.pronunciation_filter(config["index_tts"])
    assert pronounce("行行行，卷轴自行展开，行不行？") == "行行行，卷轴自行展开，行不行？"
    assert pronounce("往哪行瞟？一行题字，那行字。") == "往哪hang2瞟？一hang2题字，那hang2字。"
    longest = dub.pronunciation_filter({"pronunciations": {"那行": "甲", "那行字": "乙"}})
    assert longest("那行字") == "乙"


def test_deepseek_spoken_name_keeps_display_text():
    cue = dict(line="我是DeepSeek。DeepSeek小姐，等等！", actor="DeepSeek", start=0, end=24)
    spoken = dub.speakable(cue["line"])
    assert spoken == "我是Deep Seek。Deep Seek小姐，等等！"
    assert dub.spoken_names(spoken) == spoken
    assert dub.spoken_names("迪普西克，deepseek，DeepSeeker") == "Deep Seek，Deep Seek，DeepSeeker"
    assert "DeepSeek：我是DeepSeek。" in dub.subtitles([cue])
