from pathlib import Path
from app.story_npcs import dialogue, ROLES


def test_npc_lines_keep_a_single_clean_journal_entry():
    text, meta = dialogue('天黑了。\n\n[[npc:guard|卫兵]]“站住！”\n[[npc:merchant|安娜]]“自己人。”')
    assert text == '天黑了。\n\n“站住！”\n“自己人。”'
    assert meta["npc_lines"] == [
        dict(line=2, portrait="guard", name="卫兵"),
        dict(line=3, portrait="merchant", name="安娜"),
    ]
    assert set(ROLES) == {p.stem for p in (Path(__file__).parents[1] / "web/src/assets/story/npcs").glob("*.webp")}


def test_invalid_portraits_do_not_block_narration():
    assert dialogue('[[npc:../bad|客人]]你好') == ('你好', {})
    assert dialogue('[[npc:guard|]]你好') == ('你好', {})
    assert dialogue('风吹过。') == ('风吹过。', {})
