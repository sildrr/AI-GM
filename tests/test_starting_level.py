import pytest
from fastapi.testclient import TestClient

from app import character_rules, dnd2024 as dnd, dnd_catalog, progression
from app.main import create_app
from app.restore import restore_bundle


@pytest.fixture
def table(tmp_path):
    app = create_app(data_dir=tmp_path, battle_lab=False)
    with TestClient(app) as client:
        response = client.post(
            "/api/auth/register",
            json=dict(
                username="start-level",
                password="test-password-2024",
                display_name="房主",
            ),
        )
        assert response.status_code == 200
        yield client, app.state.store


def create(client, module, **extra):
    response = client.post(
        "/api/rooms",
        json=dict(
            name="高等级开局",
            adventure_id=module,
            ruleset="dnd2024",
            prepare_party=True,
            **extra,
        ),
    )
    assert response.status_code == 200, response.text[:300]
    return response.json()


def command(client, room, actor, op, **fields):
    response = client.post(
        f"/api/rooms/{room}/dnd/command",
        json=dict(
            request_id=f"{op}-{actor}", command=dict(op=op, actor_id=actor, **fields)
        ),
    )
    assert response.status_code == 200, response.text[:300]


def test_welton_recommended_party_and_confirm(table):
    client, store = table
    modules = client.get("/api/library/adventures").json()["adventures"]
    assert next(m for m in modules if m["id"] == "wolves-of-welton")[
        "starting_levels"
    ] == [2, 3]
    room = create(client, "wolves-of-welton")
    rid = room["id"]
    pc = room["characters"][0]["id"]
    assert room["starting_level"] == room["characters"][0]["dnd"]["level"] == 2
    ai = client.post(
        f"/api/rooms/{rid}/characters", json={"name": "队友", "role": "武僧"}
    ).json()["character_id"]
    command(client, rid, pc, "roll_abilities")
    command(client, rid, pc, "configure", class_id="monk")
    command(client, rid, ai, "configure")
    live = store.get("rooms", rid)
    for c in live["characters"]:
        s = c["dnd"]
        assert s["level"] == s["hit_dice"] == s["resources"]["focus"] == 2
        assert s["xp"] == 300 and c["hp"] == c["max_hp"]
        assert c["hp"] == 8 + 5 + 2 * dnd.modifier(s["abilities"]["con"])
        assert not character_rules.requirements(c)
        command(client, rid, c["id"], "finish_character_creation")
    command(client, rid, pc, "confirm_party")
    live = store.get("rooms", rid)
    assert live["party_confirmed"] and not progression.pending(live)
    assert not any(e["kind"] in {"level_up", "experience"} for e in live["events"])


def test_wizard_growth_and_restore(table):
    client, store = table
    room = create(client, "wild-sheep-chase", starting_level=5)
    pc = room["characters"][0]["id"]
    command(client, room["id"], pc, "configure", class_id="wizard")
    live = store.get("rooms", room["id"])
    c = live["characters"][0]
    s = c["dnd"]
    assert (
        s["xp"] == 6500
        and s["proficiency"] == 3
        and s["slots"] == dnd.slots("wizard", 5)
    )
    pending = {r["id"] for r in character_rules.requirements(c)}
    assert {"subclass", "feat-4", "class_spellbook:1"} <= pending
    restored = restore_bundle(
        live | {"format": "ai-gm-web-0.1"}, "还原", "host", "demo"
    )
    assert (
        restored["starting_level"] == 5
        and restored["characters"][0]["dnd"]["creation_training"]
    )


def test_level_overrides_and_defaults(table):
    client, _ = table
    for module, override, expected in [
        ("wolves-of-welton", 3, 3),
        ("wild-sheep-chase", None, 4),
        ("wolves-of-welton", 1, 1),
        ("lost-mine-of-phandelver", None, 1),
        (None, None, 1),
        (None, 20, 20),
    ]:
        room = create(client, module, starting_level=override)
        s = room["characters"][0]["dnd"]
        assert s["level"] == expected and s["xp"] == dnd_catalog.XP[expected - 1]
    for level in [0, 21, True, 1.5]:
        assert (
            client.post(
                "/api/rooms", json=dict(name="越界", starting_level=level)
            ).status_code
            == 422
        )
    assert (
        client.post(
            "/api/rooms", json=dict(name="调查", ruleset="coc7", starting_level=3)
        ).status_code
        == 400
    )


def test_welton_upper_level_unlocks_subclass_for_every_class(table):
    client, store = table
    base = create(client, "wolves-of-welton", starting_level=3)
    for cls in dnd_catalog.CLASSES:
        room = store.get("rooms", base["id"])
        c = room["characters"][0]
        dnd.execute(room, dict(op="configure", actor_id=c["id"], class_id=cls))
        sheet = c["dnd"]
        assert (
            sheet["xp"] == 900
            and sheet["hit_dice"] == 3
            and sheet["slots"] == dnd.slots(cls, 3)
        )
        assert any(req["id"] == "subclass" for req in character_rules.requirements(c))
        character_rules.validate(c)
        with pytest.raises(ValueError):
            character_rules.finish_creation(room, c)
        with pytest.raises(ValueError):
            dnd.execute(room, dict(op="configure", actor_id=c["id"], class_id=cls))
