import copy
import pytest


def test_wizard_prepared_spell_limit_follows_2024_progression():
    from app import dnd2024 as dnd

    assert dnd.prepared_limit("wizard", 1) == 4
    assert dnd.prepared_limit("wizard", 5) == 9
    assert dnd.prepared_limit("wizard", 20) == 25
from fastapi.testclient import TestClient
from app import dnd2024 as d, dnd_catalog as cat, rules
from app.main import create_app
from party_fixture import with_test_teammates
from test_main_battle_flow import settlement_call


def pc(name="角色", role="战士"):
    c = dict(
        id=name,
        name=name,
        role=role,
        hp=40,
        max_hp=40,
        conditions=[],
        ac=10,
        mode="human",
        owner="player",
    )
    d.initialize(c, preserve_hp=True)
    return c


def room(*characters):
    return dict(
        ruleset=d.RULESET, characters=list(characters), events=[], initiative=[]
    )


def fixed(monkeypatch, *values):
    it = iter(values)
    monkeypatch.setattr(
        rules.dice, "roll_dice", lambda n, s: [next(it) for _ in range(n)]
    )


def test_complete_reference_and_spell_sources():
    assert len(cat.reference()["pages"]) == 364
    assert len(cat.spells()) >= 330
    for id in ["cure-wounds", "healing-word", "fireball", "magic-missile", "bless"]:
        sp = next(s for s in cat.spells() if s["id"] == id)
        assert "Casting Time:" in sp["text"] and 107 <= sp["page"] <= 175
    assert cat.search("疲乏")[0]["page"] in (181, 182)


@pytest.mark.parametrize("cls", cat.CLASSES)
def test_every_srd_class_gets_valid_base_sheet(cls):
    c = pc(role=cat.CLASSES[cls]["name"])
    s = c["dnd"]
    assert s["class_id"] == cls and set(s["abilities"]) == set(cat.ABILITIES)
    assert s["proficiency"] == 2 and s["hit_dice"] == 1
    assert s["species"] == "human" and s["speed"] == 30


def test_background_ability_boosts_replace_species_bonuses():
    c = pc()
    scores = dict(str=15, dex=14, con=13, int=12, wis=10, cha=8)
    s = d.make_sheet(c, "fighter", "dwarf", "soldier", scores, {"str": 2, "con": 1})
    assert s["abilities"]["str"] == 17 and s["abilities"]["con"] == 14
    with pytest.raises(ValueError):
        d.make_sheet(c, "fighter", "human", "soldier", scores, {"int": 2, "cha": 1})
    with pytest.raises(ValueError):
        d.make_sheet(c, "fighter", "human", "soldier", {a: 20 for a in cat.ABILITIES})


def test_natural_20_and_1_are_not_universal_check_success_failure(monkeypatch):
    c = pc()
    fixed(monkeypatch, 20, 1)
    assert not d.d20(c, "str", dc=99)["success"]
    assert d.d20(c, "str", dc=1)["success"]
    assert c["dnd"]["heroic_inspiration"] is False


def test_advantage_and_disadvantage_cancel_and_exhaustion_penalizes(monkeypatch):
    c = pc()
    c["dnd"]["exhaustion"] = 2
    d.refresh(c)
    fixed(monkeypatch, 12)
    result = d.d20(c, "str", advantage=True, disadvantage=True)
    assert len(result["rolls"]) == 1 and result["exhaustion_penalty"] == 4
    assert c["dnd"]["effective_speed"] == 20


@pytest.mark.parametrize("condition", ["stunned", "paralyzed", "unconscious"])
def test_incapacitating_conditions_auto_fail_str_dex_saves(condition):
    c = pc()
    r = room(c)
    d.add_condition(r, c, condition)
    assert d.d20(c, "dex", "save")["automatic"]


def test_critical_doubles_dice_not_flat_modifier(monkeypatch):
    a, b = pc("a"), pc("b")
    a["dnd"]["abilities"]["str"] = 16
    a["dnd"]["weapons"] = ["longsword"]
    r = room(a, b)
    fixed(monkeypatch, 20, 6, 4)
    result = d.attack(r, a, b, "longsword")
    assert result["critical"] and result["damage"]["applied"] == 13
    assert b["hp"] == 27


def test_damage_temp_resistance_vulnerability_and_massive_damage():
    c = pc()
    r = room(c)
    s = c["dnd"]
    s["temp_hp"] = 3
    s["resistances"] = ["fire"]
    s["vulnerabilities"] = ["fire"]
    result = d.damage(r, c, 9, "fire")
    assert result["applied"] == 8 and c["hp"] == 35 and s["temp_hp"] == 0
    s["immunities"] = ["fire"]
    assert d.damage(r, c, 100, "fire")["applied"] == 0
    assert d.damage(r, c, 75, "cold")["dead"]
    with pytest.raises(ValueError):
        d.heal(r, c, 20)


def test_concentration_save_dc_is_capped_at_30(monkeypatch):
    c = pc()
    c["hp"] = 200
    c["max_hp"] = 200
    c["dnd"]["concentration"] = {"spell": "bless"}
    r = room(c)
    calls = []

    def check(c, ability, kind, dc):
        calls.append(dc)
        return {"success": True}

    monkeypatch.setattr(d, "d20", check)
    d.damage(r, c, 120, "fire")
    assert calls == [30]


def test_losing_concentration_removes_linked_effects(monkeypatch):
    a, b = pc("a"), pc("b")
    r = room(a, b)
    a["dnd"]["concentration"] = {"spell": "bless"}
    b["dnd"]["effects"] = [{"type": "bless", "concentration_source": "a"}]
    fixed(monkeypatch, 1)
    d.damage(r, a, 1)
    assert a["dnd"]["concentration"] is None and b["dnd"]["effects"] == []


def test_death_natural_one_two_failures_natural_twenty_recovers(monkeypatch):
    c = pc()
    c["hp"] = 0
    r = room(c)
    d.add_condition(r, c, "unconscious")
    d.add_condition(r, c, "prone")
    fixed(monkeypatch, 1, 20)
    assert d.death_save(r, c)["death"]["failures"] == 2
    assert d.death_save(r, c)["hp"] == 1
    assert "unconscious" not in c["conditions"] and "prone" in c["conditions"]


def test_long_rest_recovers_all_hit_dice_and_2024_exhaustion():
    c = pc()
    r = room(c)
    s = c["dnd"]
    s["level"] = 5
    s["hit_dice"] = 0
    s["exhaustion"] = 2
    c["hp"] = 2
    d.rest(r, c, "long")
    assert c["hp"] == 40 and s["hit_dice"] == 5 and s["exhaustion"] == 1
    assert s["heroic_inspiration"]
    with pytest.raises(ValueError):
        d.rest(r, c, "long")
    r["elapsed_hours"] += 16
    d.rest(r, c, "long")


def test_short_rest_restores_pact_magic_not_wizard_slots(monkeypatch):
    a, b = pc("a", "邪术师"), pc("b", "法师")
    r = room(a, b)
    a["dnd"]["slots"]["1"]["remaining"] = 0
    b["dnd"]["slots"]["1"]["remaining"] = 0
    d.rest(r, a, "short")
    d.rest(r, b, "short")
    assert (
        a["dnd"]["slots"]["1"]["remaining"] == 1
        and b["dnd"]["slots"]["1"]["remaining"] == 0
    )


def test_2024_cure_wounds_uses_two_d8_and_one_slot_per_turn(monkeypatch):
    c, t = pc("a", "牧师"), pc("b")
    r = room(c, t)
    c["dnd"]["prepared"] = ["cure-wounds", "healing-word"]
    t["hp"] = 1
    # One-party-member initiative followed by enemy; force caster current.
    fixed(monkeypatch, 20, 1, 1, 2, 3)
    d.start_combat(r, [dict(name="敌人", hp=10, ac=12)])
    r["combat"]["order"] = ["a", "b", r["combat"]["enemies"][0]["id"]]
    r["combat"]["index"] = 0
    result = d.cast(r, c, "cure-wounds", ["b"], 1)
    assert result["effects"][0]["healed"] == 5 + d.modifier(
        c["dnd"]["abilities"]["wis"]
    )
    with pytest.raises(ValueError, match="一个法术位"):
        d.cast(r, c, "healing-word", ["b"], 1)


def test_combat_actions_and_extra_attack_budget(monkeypatch):
    a, b = pc("a"), pc("b")
    r = room(a, b)
    a["dnd"]["level"] = 5
    a["dnd"]["weapons"] = ["longsword"]
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, s: [10] * n)
    d.start_combat(r, [dict(name="敌人", hp=100, ac=10)])
    r["combat"]["order"] = ["a", "b", r["combat"]["enemies"][0]["id"]]
    r["combat"]["index"] = 0
    target = r["combat"]["enemies"][0]
    d.attack(r, a, target, "longsword")
    d.attack(r, a, target, "longsword")
    with pytest.raises(ValueError, match="用完"):
        d.attack(r, a, target, "longsword")
    with pytest.raises(ValueError, match="轮到"):
        d.attack(r, b, target, "longsword")
    assert d.next_turn(r)["current"] == "b"


def test_range_and_heavy_weapon_shield_constraints(monkeypatch):
    a, b = pc("a"), pc("b")
    r = room(a, b)
    a["dnd"]["weapons"] = ["longbow", "greatsword"]
    a["dnd"]["shield"] = True
    with pytest.raises(ValueError):
        d.attack(r, a, b, "longbow", 601)
    with pytest.raises(ValueError):
        d.attack(r, a, b, "greatsword")


def test_only_trained_mastery_applies(monkeypatch):
    a, b = pc("a"), pc("b")
    r = room(a, b)
    a["dnd"]["weapons"] = ["mace"]
    a["dnd"]["masteries"] = ["mace"]
    fixed(monkeypatch, 15, 4)
    d.attack(r, a, b, "mace", mastery=True)
    assert b["dnd"]["effects"][0]["type"] == "sap"


def test_existing_rules_version_not_silently_converted_on_read(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as c:
        c.post(
            "/api/auth/register", json={"username": "host", "password": "password-test"}
        )
        room = with_test_teammates(c, c.post("/api/rooms", json={"name": "旧团"}).json())
        rid = room["id"]
        with app.state.store.edit(rid) as old:
            old.pop("ruleset")
            old.pop("rules_version")
            for pc in old["characters"]:
                pc.pop("dnd")
        viewed = c.get("/api/rooms/" + rid).json()
        assert "ruleset" not in viewed
        old_hp = viewed["characters"][0]["hp"]
        old_id = viewed["characters"][0]["id"]
        assert c.post("/api/rooms/" + rid + "/dnd/upgrade").status_code == 200
        upgraded = c.get("/api/rooms/" + rid).json()
        assert (
            upgraded["ruleset"] == "dnd2024"
            and upgraded["characters"][0]["id"] == old_id
            and upgraded["characters"][0]["hp"] == old_hp
        )


def test_rule_commands_are_transactional_authorized_and_idempotent(
    tmp_path, monkeypatch
):
    app = create_app(tmp_path)
    with TestClient(app) as host, TestClient(app) as guest:
        host.post(
            "/api/auth/register", json={"username": "host", "password": "password-test"}
        )
        guest.post(
            "/api/auth/register",
            json={"username": "guest", "password": "password-test"},
        )
        room = with_test_teammates(host, host.post("/api/rooms", json={"name": "规则团"}).json())
        rid = room["id"]
        cid = room["characters"][0]["id"]
        ai = room["characters"][1]["id"]
        code = host.post(f"/api/rooms/{rid}/invites/{ai}").json()["code"]
        guest.post("/api/join", json={"code": code})

        def cmd(client, body, id="request-001"):
            return client.post(
                f"/api/rooms/{rid}/dnd/command",
                json={"request_id": id, "command": body},
            )

        assert (
            cmd(guest, {"op": "damage", "actor_id": cid, "amount": 5}).status_code
            == 403
        )
        assert (
            cmd(guest, {"op": "check", "actor_id": cid, "ability": "str"}).status_code
            == 403
        )
        fixed(monkeypatch, 12)
        requested = cmd(host, {"op": "request_check", "actor_id": cid, "ability": "str"}, "request-dm-001")
        check_id = requested.json()["check_id"]
        first = cmd(host, {"op": "resolve_check", "check_id": check_id})
        again = cmd(host, {"op": "resolve_check", "check_id": check_id})
        assert first.json() == again.json()
        assert (
            len(
                [
                    e
                    for e in host.get("/api/rooms/" + rid).json()["events"]
                    if e["kind"] == "rules"
                ]
            )
            == 1
        )
        before = app.state.store.get("rooms", rid)
        bad = cmd(
            host,
            {
                "op": "equipment",
                "actor_id": cid,
                "armor": "plate",
                "weapons": ["unknown"],
            },
            "request-bad",
        )
        assert bad.status_code == 400 and app.state.store.get("rooms", rid) == before
        assert host.get("/api/dnd/reference?q=Concentration").json()["results"]
        assert guest.get("/api/dnd/catalog").json()["page_count"] == 364


def test_short_rest_cannot_start_at_zero_hp():
    c = pc()
    c["hp"] = 0
    with pytest.raises(ValueError):
        d.rest(room(c), c, "short")


def test_vex_lasts_through_next_own_turn_instead_of_expiring_at_start(monkeypatch):
    a, b = pc("a"), pc("b")
    r = room(a, b)
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, s: [10] * n)
    d.start_combat(r, [dict(name="敌人", hp=100, ac=10)])
    r["combat"]["order"] = ["a", "b"]
    r["combat"]["index"] = 0
    a["dnd"]["effects"] = [
        dict(type="vex", target="b", expires_at_end="a", created_serial=1)
    ]
    d.next_turn(r)
    d.next_turn(r)
    assert a["dnd"]["effects"]
    d.next_turn(r)
    assert not a["dnd"]["effects"]


def test_sap_and_slow_have_distinct_damage_requirements(monkeypatch):
    a, b = pc("a"), pc("b")
    r = room(a, b)
    a["dnd"]["weapons"] = ["mace"]
    a["dnd"]["masteries"] = ["mace"]
    b["dnd"]["immunities"] = ["bludgeoning"]
    fixed(monkeypatch, 15, 4)
    d.attack(r, a, b, "mace", mastery=True)
    assert any(e["type"] == "sap" for e in b["dnd"]["effects"])


def test_ai_combat_turn_uses_role_model_and_respects_controller_version(
    tmp_path, monkeypatch
):
    import asyncio, time
    from app import models

    app = create_app(tmp_path)
    with TestClient(app) as host:
        host.post(
            "/api/auth/register", json={"username": "host", "password": "password-test"}
        )
        room = with_test_teammates(host, host.post("/api/rooms", json={"name": "AI战斗"}).json())
        rid = room["id"]
        aid = room["characters"][1]["id"]
        p = host.post(
            "/api/profiles",
            json={
                "name": "队友模型",
                "model": "role-model",
                "base_url": "https://example.com/v1",
            },
        ).json()
        host.post(
            f"/api/rooms/{rid}/control/{aid}",
            json={"mode": "ai", "version": 0, "profile_id": p["id"]},
        )
        with app.state.store.edit(rid) as r:
            d.start_combat(r, [dict(name="敌人", hp=50, ac=10)])
            r["combat"]["order"] = [aid]
            r["combat"]["index"] = 0
        calls = []

        async def fake(profile, messages, tools=None):
            calls.append(profile["model"])
            await asyncio.sleep(0.03)
            return (
                {
                    "content": "我守住入口。",
                    "tool_calls": [
                        {
                            "id": "actor-dodge",
                            "type": "function",
                            "function": {
                                "name": "dnd_resolve",
                                "arguments": '{"command":"{\\"op\\":\\"action\\",\\"actor_id\\":\\"'
                                + aid
                                + '\\",\\"action\\":\\"dodge\\"}"}',
                            },
                        }
                    ],
                }
                if len(calls) == 1
                else {"content": "回合结束。"}
            )

        monkeypatch.setattr(models, "complete", fake)
        assert host.post(f"/api/rooms/{rid}/dnd/ai-turn").status_code == 200
        for _ in range(100):
            result = host.get(f"/api/rooms/{rid}").json()
            if not result["busy"]:
                break
            time.sleep(0.02)
        assert not result["error"]
        assert calls == ["role-model", "role-model"]
        assert any(e.get("operation") == "action" for e in result["events"])


def test_2024_engine_rejects_absolute_hp_overwrite(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as c:
        c.post(
            "/api/auth/register", json={"username": "host", "password": "password-test"}
        )
        r = with_test_teammates(c, c.post("/api/rooms", json={"name": "数值权威"}).json())
        with app.state.store.edit(r["id"]) as live:
            live["busy"] = True
            live["run_id"] = "running"
        with pytest.raises(ValueError, match="不能直接覆盖HP"):
            app.state.engine.apply_tool(
                r["id"],
                "running",
                "update_character",
                {
                    "character_id": r["characters"][0]["id"],
                    "hp": 0,
                    "conditions": [],
                    "reason": "bypass",
                },
            )


def test_export_restore_preserves_2024_combat_and_resources(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as c:
        c.post(
            "/api/auth/register", json={"username": "host", "password": "password-test"}
        )
        r = with_test_teammates(c, c.post("/api/rooms", json={"name": "战斗存档"}).json())
        rid = r["id"]
        result = c.post(
            f"/api/rooms/{rid}/dnd/command",
            json={
                "request_id": "combat-start",
                "command": {
                    "op": "start_combat",
                    "enemies": [{"name": "守卫", "hp": 11, "ac": 16}],
                },
            },
        )
        assert result.status_code == 200
        source = c.get(f"/api/rooms/{rid}/export").json()
        restored = c.post("/api/restore", json={"name": "恢复战斗", "bundle": source})
        assert restored.status_code == 200, restored.text
        restored = restored.json()
        assert restored["ruleset"] == "dnd2024" and restored["combat"]["active"]
        assert restored["combat"]["order"] == source["combat"]["order"]
        assert (
            restored["characters"][0]["dnd"]["slots"]
            == source["characters"][0]["dnd"]["slots"]
        )
        source["characters"][0]["dnd"]["level"] = 5000
        assert (
            c.post(
                "/api/restore", json={"name": "损坏存档", "bundle": source}
            ).status_code
            == 400
        )


def test_point_buy_and_server_saved_rolled_ability_scores(monkeypatch):
    c = pc()
    r = room(c)
    costs = dict(str=15, dex=14, con=13, int=12, wis=10, cha=8)
    s = d.make_sheet(c, "fighter", "human", "soldier", costs, method="point-buy")
    assert s["abilities"]["str"] == 17
    with pytest.raises(ValueError):
        d.make_sheet(
            c,
            "fighter",
            "human",
            "soldier",
            {a: 15 for a in cat.ABILITIES},
            method="point-buy",
        )
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, s: [4] * n)
    assert (
        d.execute(r, {"op": "roll_abilities", "actor_id": c["id"]})["values"]
        == [12] * 6
    )
    monkeypatch.setattr(rules.dice, "roll_dice", lambda n, s: [5] * n)
    assert d.execute(r, {"op": "roll_abilities", "actor_id": c["id"]})["values"] == [15] * 6
    assert c["dnd"]["rolled_scores"] == [15] * 6
    with pytest.raises(ValueError):
        d.execute(r, {"op": "configure", "actor_id": c["id"], "score_method": "rolled", "scores": {a: 12 for a in cat.ABILITIES}})
    d.execute(r, {"op": "configure", "actor_id": c["id"], "score_method": "rolled", "scores": {a: 15 for a in cat.ABILITIES}})
    with pytest.raises(ValueError):
        d.execute(r, {"op": "roll_abilities", "actor_id": c["id"]})
    assert d.make_sheet(
        c,
        "fighter",
        "human",
        "soldier",
        {a: 12 for a in cat.ABILITIES},
        method="rolled",
        rolled=[12] * 6,
    )
    with pytest.raises(ValueError):
        d.make_sheet(
            c,
            "fighter",
            "human",
            "soldier",
            {a: 18 for a in cat.ABILITIES},
            method="rolled",
            rolled=[12] * 6,
        )


@pytest.mark.parametrize("background", cat.BACKGROUNDS)
def test_player_handbook_backgrounds_create_valid_sheets(background):
    assert len(cat.BACKGROUNDS) == 16
    sheet = d.make_sheet(pc(), "fighter", "human", background)
    assert set(cat.BACKGROUNDS[background]["skills"]) <= set(sheet["skills"])


def test_source_backed_rulings_support_non_automated_features():
    c = pc()
    r = room(c)
    con = c["dnd"]["abilities"]["con"]
    hp = c["max_hp"]
    result = d.execute(
        r,
        {
            "op": "apply_ruling",
            "actor_id": c["id"],
            "source_page": 87,
            "reason": "按专长文本确认属性提升与额外熟练。",
            "feature": "属性提升",
            "abilities": {"con": con + 2},
            "skills": ["arcana"],
            "expertise": ["arcana"],
        },
    )
    assert c["max_hp"] == hp + 1 and c["dnd"]["rulings"][0]["page"] == 87
    assert result["note"] and "arcana" in c["dnd"]["expertise"]
    with pytest.raises(ValueError):
        d.execute(
            r,
            {
                "op": "apply_ruling",
                "actor_id": c["id"],
                "source_page": 0,
                "reason": "missing source",
            },
        )


def test_high_level_second_wind_and_rage_rest_caps_follow_class_tables():
    fighter = pc("fighter")
    fighter["dnd"]["level"] = 10
    fighter["dnd"]["resources"]["second_wind"] = 0
    r = room(fighter)
    d.rest(r, fighter, "long")
    assert fighter["dnd"]["resources"]["second_wind"] == 4
    barbarian = pc("barbarian", "野蛮人")
    barbarian["dnd"]["level"] = 12
    barbarian["dnd"]["resources"]["rage"] = 0
    r = room(barbarian)
    d.rest(r, barbarian, "short")
    assert barbarian["dnd"]["resources"]["rage"] == 1
    d.rest(r, barbarian, "long")
    assert barbarian["dnd"]["resources"]["rage"] == 5


def test_rule_tool_uses_typed_object_schema():
    from app import models

    command = models.DND_TOOLS[1]["function"]["parameters"]["properties"]["command"]
    assert command["type"] == "object"
    assert (
        "actor_id" in command["properties"]
        and "check" in command["properties"]["op"]["enum"]
    )


def test_tool_budget_finishes_with_narration_instead_of_stranding_room(
    tmp_path, monkeypatch
):
    import time
    from app import models

    app = create_app(tmp_path)
    with TestClient(app) as c:
        c.post(
            "/api/auth/register", json={"username": "host", "password": "password-test"}
        )
        p = c.post(
            "/api/profiles",
            json={
                "name": "预算测试",
                "model": "test",
                "base_url": "https://example.com/v1",
            },
        ).json()
        r = c.post(
            "/api/rooms", json={"name": "工具预算", "dm_profile": p["id"]}
        ).json()
        count = 0

        async def fake(profile, messages, tools=None):
            nonlocal count
            count += 1
            if any(tool["function"]["name"] == "settle_scene" for tool in tools or []):
                return settlement_call()
            if tools:
                return {
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "budget-" + str(count),
                            "type": "function",
                            "function": {
                                "name": "roll_dice",
                                "arguments": '{"notation":"d20"}',
                            },
                        }
                    ],
                }
            return {"content": "已完成公开检定，队伍可以继续决定行动。"}

        monkeypatch.setattr(models, "complete", fake)
        c.post("/api/rooms/" + r["id"] + "/turn")
        for _ in range(100):
            out = c.get("/api/rooms/" + r["id"]).json()
            if not out["busy"]:
                break
            time.sleep(0.02)
        assert count == 7 and not out["error"]
        assert out["events"][-1]["kind"] == "narration"


def test_human_takeover_cancels_uncommitted_ai_combat_action(tmp_path, monkeypatch):
    import asyncio, threading, time, json
    from app import models

    app = create_app(tmp_path)
    started = threading.Event()
    release = threading.Event()
    with TestClient(app) as host, TestClient(app) as guest:
        host.post(
            "/api/auth/register", json={"username": "host", "password": "password-test"}
        )
        guest.post(
            "/api/auth/register",
            json={"username": "guest", "password": "password-test"},
        )
        r = with_test_teammates(host, host.post("/api/rooms", json={"name": "战斗接管"}).json())
        rid = r["id"]
        cid = r["characters"][1]["id"]
        code = host.post(f"/api/rooms/{rid}/invites/{cid}").json()["code"]
        guest.post("/api/join", json={"code": code})
        pc = guest.get("/api/rooms/" + rid).json()["characters"][1]
        p = host.post(
            "/api/profiles",
            json={"name": "AI", "model": "test", "base_url": "https://example.com/v1"},
        ).json()
        guest.post(
            f"/api/rooms/{rid}/control/{cid}",
            json={
                "mode": "ai",
                "version": pc["control_version"],
                "profile_id": p["id"],
            },
        )
        with app.state.store.edit(rid) as live:
            d.start_combat(live, [dict(name="敌人", hp=30, ac=12)])
            live["combat"]["order"] = [cid]
            live["combat"]["index"] = 0
            live["gm_notes"] = "不能让AI队友看到的秘密"

        async def fake(profile, messages, tools=None):
            assert "不能让AI队友看到的秘密" not in json.dumps(
                messages, ensure_ascii=False
            )
            started.set()
            while not release.is_set():
                await asyncio.sleep(0.005)
            return {
                "content": None,
                "tool_calls": [
                    {
                        "id": "stale-action",
                        "type": "function",
                        "function": {
                            "name": "dnd_resolve",
                            "arguments": json.dumps(
                                {
                                    "command": {
                                        "op": "action",
                                        "actor_id": cid,
                                        "action": "dodge",
                                    }
                                }
                            ),
                        },
                    }
                ],
            }

        monkeypatch.setattr(models, "complete", fake)
        host.post(f"/api/rooms/{rid}/dnd/ai-turn")
        assert started.wait(1)
        response = guest.post(
            f"/api/rooms/{rid}/control/{cid}",
            json={"mode": "human", "version": pc["control_version"] + 1},
        )
        release.set()
        assert response.status_code == 200
        for _ in range(100):
            out = host.get("/api/rooms/" + rid).json()
            if not out["busy"]:
                break
            time.sleep(0.01)
        assert not out["busy"] and not any(
            e.get("operation") == "action" for e in out["events"]
        )
