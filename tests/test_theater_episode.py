from scripts.theater import episode, dub
from app import theater_table


def test_cast_direction_follows_scene_even_when_alias_matches_human():
    plan = {
        "voices": {"菲内瑟·闪辉": "sheep"},
        "voice_changes": {"菲内瑟·闪辉": [87, "shinebright"]},
    }
    beat = dict(speaker="菲内瑟·闪辉", kind="npc", text="说话了。", refs=["A"])
    rows = episode.lines(
        {
            "chapters": [
                dict(title="相见", beats=[dict(beat, scene=n) for n in (86, 87)])
            ]
        },
        plan,
    )
    assert [dub.voice_for(row) for row in rows] == ["sheep", "shinebright"]
    assert dub.voice_for({"actor": "菲内瑟·闪辉", "kind": "npc"}) == "shinebright"


def test_visual_inserts_are_timed_and_unvoiced(tmp_path, monkeypatch):
    (tmp_path / "speech").mkdir()
    insert = dict(
        kind="visual",
        text="感知检定：23 / DC 19 → 成功",
        scene=87,
        speaker="系统",
        refs=["E1"],
    )
    beat = dict(kind="commentary", text="轮到牧师了。", speaker="解说", refs=["E1"])
    script = {"chapters": [dict(title="骰点", beats=[insert, beat])]}

    def mock_record(script, work, plan):
        (row,) = episode.lines(script, plan)
        return [dict(row, start=0, end=25)]

    monkeypatch.setattr(episode, "record", mock_record)
    card, host = episode.assemble(script, tmp_path, {"locations": [[90, "forest"]]})
    assert card["samples"] == 0 and card["events"] == ["roll"]
    assert host["start"] == card["end"] and host["end"] == host["start"] + 25
    assert host["role"] == "host" and host["background"] == "forest"


def test_cue_only_uses_public_pending_failure_and_keeps_prior_outcomes():
    question = dict(kind="narration", text="“你们肯吗？”", audience="public")
    failed = dict(
        kind="rules", operation="check", result={"success": False}, audience="public"
    )
    room = dict(theater=True, player_table=True, events=[question, failed])
    cue = theater_table.pacing_cue(room)
    assert "上幕已把问题" in cue and "本轮有公开检定失败" in cue
    room["events"].append(dict(question, text="撤回了营地。"))
    cue = theater_table.pacing_cue(room)
    assert "避免重复惩罚" in cue and "本轮有公开检定失败" not in cue
    room["events"] = [dict(question, audience="gm"), dict(failed, audience="gm")]
    assert not theater_table.pacing_cue(room)


def test_late_check_feedback_only_once():
    event = dict(
        kind="rules", operation="check", audience="public", result={"success": False}
    )
    room = dict(theater=True, player_table=True, events=[event])
    cue = theater_table.pending_failure_cue(room, [])
    assert cue["content"] in theater_table.pacing_cue(room)
    assert not theater_table.pending_failure_cue(room, [cue])
    room["events"].append(dict(kind="narration", audience="public", text="已经撤退。"))
    assert not theater_table.pending_failure_cue(room, [])
