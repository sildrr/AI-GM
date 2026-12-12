from pathlib import Path

import pytest

from app import coc7, story_npcs
from app.coc_occupations import occupation_presets


def test_investigator_portraits_follow_template_even_after_rename():
    character = {}
    coc7.initialize(character)
    data = dict(occupation="地方报记者", attributes=character["coc"]["attributes"], skills={}, luck=50)
    with pytest.raises(ValueError, match="立绘职业"):
        coc7.build(character, coc7.Build(**data, portrait_occupation="fighter"))
    coc7.build(character, coc7.Build(**data, portrait_occupation="journalist", portrait_style="female"))
    assert character["role"] == "地方报记者"
    assert character["portrait_occupation"] == "journalist"
    assert character["portrait_style"] == "female"


def test_portraits_cover_all_investigator_templates_and_keeper_roles():
    art = Path(__file__).parents[1] / "web/src/assets/story/coc"
    assert {p.stem for p in (art / "players").glob("*.webp")} == {
        f"{row['id']}-{style}" for row in occupation_presets() for style in ("male", "female")
    }
    assert {p.stem for p in (art / "npcs").glob("*.webp")} == set(story_npcs.COC_ROLES)


def test_keeper_public_dialogue_only_accepts_coc_portraits():
    room = dict(events=[], round=1)
    coc7.commit(room, "钟声响起。\n[[npc:librarian|管理员]]“闭馆了。”\n[[npc:guard|卫兵]]“等等！”")
    event, = room["events"]
    assert event["text"] == "钟声响起。\n“闭馆了。”\n“等等！”"
    assert event["npc_lines"] == [dict(line=1, portrait="librarian", name="管理员")]


def test_coc_companion_occupation_coverage():
    art = Path(__file__).parents[1] / "web/src/assets/story/coc/companions"
    assert {p.stem for p in art.glob("*.webp")} == {
        f"{family}-{row['id']}" for row in occupation_presets()
        for family in ("claude", "deepseek", "gemini", "gpt")
    }


@pytest.mark.parametrize("mode", ["ai", "human"])
def test_coc_companion_push_identity_and_privacy(monkeypatch, mode):
    c = dict(id="pc", name="林", mode=mode, companion_id="gemini", coc={})
    pending = dict(actor_id="pc", stage="push", command={"private": True})
    room = dict(events=[], characters=[c], round=2, coc_pending=pending)
    monkeypatch.setattr(coc7, "outcome", lambda *args, **kwargs: {})
    coc7.resolve_pending(room, pending, "push", "查找旧档案", approved=True)
    event, = room["events"]
    assert event["audience"] == "character:pc"
    assert event.get("companion_id") == ("gemini" if mode == "ai" else None)
