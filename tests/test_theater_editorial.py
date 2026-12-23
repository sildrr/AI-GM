import json
import pytest
from scripts.theater.editorial import compile_script, inputs, export


def sample(tmp_path):
    src = tmp_path / "source"
    src.mkdir()
    (tmp_path / "analysis").mkdir()
    (tmp_path / "analysis/highlights.json").write_text('{"clips":[]}')
    (src / "cast.json").write_text('{"casts":[{"models":{}}],"players":{}}')
    rows = [
        dict(id="T1.0", kind="table", actor="甲", text="听它的。", scene=1),
        dict(
            id="E2",
            kind="action",
            actor="甲",
            text="我停下。",
            roleplay="你说。",
            scene=1,
        ),
        dict(
            id="E3",
            kind="narration",
            actor="DM",
            text="羊抬起头。\n\n等等！",
            npc_lines=[dict(line=2, name="羊")],
            scene=1,
        ),
        dict(id="B6", kind="battle_frame", fallback=True, text="服务器代操作", scene=1),
    ]
    (src / "events.jsonl").write_text("\n".join(map(json.dumps, rows)))
    return inputs(tmp_path)[0]


def test_script_uses_original_voices(tmp_path):
    units = sample(tmp_path)
    beats = [
        "T1.0",
        "E2",
        "E2.rp",
        "E3.0",
        "E3.2",
        dict(say="有意思。", refs=["T1.0", "E3.2"]),
    ]
    script = compile_script(
        units, dict(title="测试", chapters=[dict(title="试播", beats=beats)])
    )
    rows = script["chapters"][0]["beats"]
    assert [r["kind"] for r in rows] == [
        "player",
        "action",
        "roleplay",
        "dm",
        "npc",
        "commentary",
    ]
    assert rows[4]["speaker"] == "羊" and rows[4]["text"] == "等等！"
    assert rows[-1]["sources"] == ["T1.0", "E3"]
    file = export(tmp_path, script)
    assert (
        "听它的。" in file.read_text()
        and "听它的。" not in (file.parent / "commentary.md").read_text()
    )


@pytest.mark.parametrize(
    "beats",
    [
        ["E2", "E2"],
        ["B6"],
        [dict(say="没有证据", refs=["E100"])],
        [dict(say="没有证据", refs=[])],
    ],
)
def test_unverified_script_rejected(tmp_path, beats):
    with pytest.raises(ValueError):
        compile_script(
            sample(tmp_path),
            dict(title="测试", chapters=[dict(title="第一幕", beats=beats)]),
        )
