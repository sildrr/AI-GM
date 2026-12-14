import copy
import json
import pytest
from fastapi.testclient import TestClient
from app import (
    rules_content as rc,
    character_rules as cr,
    dnd2024 as dnd,
    progression,
    inventory as inv,
    item_catalog,
    tactical,
    rules,
)
from app.main import create_app
from app.playtest_scenarios import build_items_playtest, export_items_playtest
from app.restore import restore_bundle
from test_main_battle_flow import ready


def fill_masteries(room, c):
    training = cr.mastery_training(c)
    if training and training["missing"]:
        selected = (
            training["selected"]
            + [
                o["id"]
                for o in training["options"]
                if o["id"] not in training["selected"]
            ][: training["missing"]]
        )
        cr.select_masteries(room, c, dict(masteries=selected))


def test_all_content_has_traceable_sources_and_bounded_categories():
    counts = rc.data()["report"]["counts"]
    assert (
        counts["subclass"] == 48 and counts["feat"] == 75 and counts["feature"] >= 300
    )
    assert (
        counts["spell"] >= 400 and counts["magic_item"] >= 350 and counts["gear"] >= 100
    )
    for e in rc.entries().values():
        assert e["text"].strip() and len(e["source"]["sha256"]) == 64
        assert e["source"].get("pages") or e["source"].get("locator")
    assert "Character Origins" not in rc.get("subclass:evoker")["text"]
    assert len({e["class_id"] for e in rc.find("subclass")}) == 12
    assert rc.get("feat:alert")["category"] == "origin"
    assert rc.summary(rc.get("feat:ability-score-improvement"))["ability_points"] == 2


def test_spell_choices_and_rule_lookup_share_chinese_names():
    from app.character_training import spell_options
    from app.eldritch_spellcasting import options as knight_options

    for spell in dnd.cat.spells():
        name = spell["name_zh"]
        assert any("\u3400" <= character <= "\u9fff" for character in name), spell["id"]
        assert rc.entries()[spell["rules_id"]]["name"] == name
    assert spell_options({"druid"}, {0})["resistance"] == "0环 · 抵抗术"
    assert spell_options({"wizard"}, {2})["acid-arrow"] == "2环 · 马友夫强酸箭"
    assert next(spell["name"] for spell in knight_options(3) if spell["id"] == "light") == "光亮术"
    assert rc.get("spell:alarm")["english_name"] == "Alarm"


def choose(room, c, choice, identifier, **kw):
    return cr.select(room, c, dict(choice_id=choice, entry_id=identifier, **kw))


def test_current_character_upgrade_choices_gate_and_apply_once_without_reset():
    r = build_items_playtest("host", "fake")
    c = r["characters"][2]
    assets = copy.deepcopy(c["dnd"]["inventory"])
    xp = c["dnd"]["xp"]
    cr.enable(r, c)
    assert (
        progression.pending(r)
        and c["dnd"]["xp"] == xp
        and c["dnd"]["inventory"] == assets
    )
    with pytest.raises(ValueError, match="选择"):
        progression.confirm(r, c, c["dnd"]["rule_review"])
    with pytest.raises(ValueError, match="其它职业"):
        choose(r, c, "subclass", "subclass:evoker")
    choose(r, c, "subclass", "subclass:champion")
    base_ac = c["ac"]
    choose(r, c, "fighting-style", "feat:defense")
    assert c["ac"] == base_ac + 1
    fill_masteries(r, c)
    progression.confirm(r, c, c["dnd"]["rule_review"])
    assert not progression.pending(r)
    progression.apply_xp(r, c, 1800)
    assert [q["id"] for q in cr.requirements(c)] == ["feat-4", "weapon-masteries"]
    before = copy.deepcopy(c)
    with pytest.raises(ValueError):
        choose(
            r, c, "feat-4", "feat:ability-score-improvement", ability_boosts=dict(str=3)
        )
    assert c == before
    score = c["dnd"]["abilities"]["str"]
    choose(r, c, "feat-4", "feat:ability-score-improvement", ability_boosts=dict(str=2))
    assert c["dnd"]["abilities"]["str"] == score + 2
    with pytest.raises(ValueError):
        choose(
            r, c, "feat-4", "feat:ability-score-improvement", ability_boosts=dict(str=2)
        )
    fill_masteries(r, c)
    progression.confirm(r, c, c["dnd"]["level_confirmation"]["id"])
    assert not progression.pending(r) and c["dnd"]["inventory"] == assets
    restored = restore_bundle(export_items_playtest(r), "恢复选择", "owner", "fake")
    assert restored["characters"][2]["dnd"]["subclass"] == "champion"
    assert (
        restored["characters"][2]["dnd"]["rule_selections"]
        == c["dnd"]["rule_selections"]
    )


def test_feat_prerequisite_attribute_caps_and_con_hp_never_revive():
    r = build_items_playtest("host", "fake")
    c = r["characters"][0]
    cr.enable(r, c)
    choose(r, c, "subclass", "subclass:evoker")
    from app.rule_passives import select as select_passive

    select_passive(
        r,
        c,
        dict(
            definition_id="feature.scholar",
            selections=[dict(id="skill", value=dict(kind="option", value="arcana"))],
        ),
    )
    from app import feat_choices

    entry, key = feat_choices.background_choice(c["dnd"])
    if entry == "feat:magic-initiate":
        cls = feat_choices.background_magic(c["dnd"])
        groups = feat_choices.spell_groups(c["dnd"], entry)[cls]
        values = [cls, "int"] + [
            spell for group in groups for spell in list(group["options"])[:group["count"]]
        ]
        feat_choices.reselect(r, c, dict(choice_id=key, feat_choices=values))
    fill_masteries(r, c)
    progression.confirm(r, c, c["dnd"]["rule_review"])
    progression.apply_xp(r, c, 1800)
    c["dnd"]["abilities"]["cha"] = 8
    with pytest.raises(ValueError, match="属性"):
        choose(r, c, "feat-4", "feat:actor", ability_boosts=dict(cha=1))
    c["dnd"]["abilities"]["int"] = 20
    with pytest.raises(ValueError, match="上限"):
        choose(
            r, c, "feat-4", "feat:ability-score-improvement", ability_boosts=dict(int=2)
        )
    c["hp"] = 0
    c["dnd"]["abilities"]["con"] = 13
    before = c["max_hp"]
    choose(
        r,
        c,
        "feat-4",
        "feat:ability-score-improvement",
        ability_boosts=dict(con=1, wis=1),
    )
    assert c["hp"] == 0 and c["max_hp"] == before + c["dnd"]["level"]


def test_magic_equipment_requires_attunement_and_adds_correct_ac_and_damage(
    monkeypatch,
):
    r = build_items_playtest("host", "fake")
    c = r["characters"][2]
    base_ac = c["ac"]
    ring = inv.find(c, inv.add(r, inv.items(c), "magic-ring-of-protection", 1)[0])
    with pytest.raises(ValueError, match="同调"):
        inv.equip(r, c, ring["id"], "accessory_1")
    ring["attuned"] = True
    inv.equip(r, c, ring["id"], "accessory_1")
    assert c["ac"] == base_ac + 1 and c["dnd"]["equipment_bonuses"]["saves"] == 1
    inv.command(r, dict(op="unequip_item", actor_id=c["id"], slot="accessory_1"))
    assert c["ac"] == base_ac
    sword = inv.find(c, inv.add(r, inv.items(c), "magic-weapon-1-longsword", 1)[0])
    inv.equip(r, c, sword["id"], "main_hand")
    dnd.execute(r, tactical.example(r))
    target = r["combat"]["enemies"][0]
    # Compare two server attacks using deterministic dice, independently resetting the budget.
    c["dnd"]["weapons"].append("longsword")
    monkeypatch.setattr(
        rules.dice, "roll_dice", lambda n, s: [10 if s == 20 else 2] * n
    )
    for key in ["longsword", "magic-weapon-1-longsword"]:
        r["combat"]["budgets"][c["id"]] = dnd.budget(c)
        r["combat"]["index"] = r["combat"]["order"].index(c["id"])
        result = dnd.attack(r, c, target, key)
        if key == "longsword":
            baseline = result
        else:
            assert result["attack"]["bonus"] == baseline["attack"]["bonus"] + 1
            assert result["damage"]["applied"] == baseline["damage"]["applied"] + 1
    assert item_catalog.DEFINITIONS["magic-armor-1-plate"]["base_price_cp"] == 550000


def test_catalog_auth_permissions_and_api_choice_confirmation(tmp_path):
    app = create_app(tmp_path, battle_lab=False)
    with TestClient(app) as host, TestClient(app) as guest:
        assert guest.get("/api/dnd/content").status_code == 401
        rid = ready(app, host)
        backgrounds = host.get("/api/dnd/catalog").json()["backgrounds"]
        assert backgrounds["acolyte"]["feat_name"] == "魔法学徒（牧师）"
        assert all(background["feat_name"] for background in backgrounds.values())
        assert backgrounds["acolyte"]["feat"] == "Magic Initiate (Cleric)"
        prefix = "/api/rooms/" + rid
        data = host.get(
            "/api/dnd/content", params=dict(kind="magic_item", q="防护")
        ).json()
        assert data["total"] > 0 and len(data["items"]) <= 50
        assert all("text" not in v for v in data["items"])
        assert host.get("/api/dnd/content/subclass:champion").json()["source"]["pages"]
        assert host.get("/api/dnd/content/not-a-rule").status_code == 404
        r = host.get(prefix).json()
        c = r["characters"][2]

        def post(op, **args):
            return host.post(
                prefix + "/dnd/command",
                json=dict(
                    request_id=op + "-request-001",
                    command=dict(op=op, actor_id=c["id"], **args),
                ),
            )

        assert post("enable_detailed_rules").status_code == 200
        assert host.post(prefix + "/turn").status_code == 409
        assert (
            post(
                "select_rule_choice",
                choice_id="fighting-style",
                entry_id="feat:defense",
            ).status_code
            == 200
        )
        live = host.get(prefix).json()
        token = live["characters"][2]["dnd"]["rule_review"]
        training = live["characters"][2]["rules_content"]["mastery_training"]
        selected = (
            training["selected"]
            + [
                o["id"]
                for o in training["options"]
                if o["id"] not in training["selected"]
            ][: training["missing"]]
        )
        assert post("select_weapon_masteries", masteries=selected).status_code == 200
        assert post("confirm_level_up", confirmation_id=token).status_code == 200
        assert not host.get(prefix).json()["pending_level_ups"]


def test_magic_templates_and_unverified_spell_lists_are_not_faked():
    r = build_items_playtest("host", "fake")
    templates = [
        d for d in item_catalog.DEFINITIONS.values() if d.get("abstract_variant")
    ]
    assert templates
    with pytest.raises(ValueError, match="变体"):
        inv.add(r, inv.items(r["characters"][0]), templates[0]["id"], 1)
    spells = dnd.cat.spells()
    assert next(s for s in spells if s["id"] == "fireball")["classes_verified"]
    assert any(not s.get("classes_verified") for s in spells)
    assert all(not s["classes"] for s in spells if not s.get("classes_verified"))


def test_champion_natural19_hits_high_ac_and_magic_mastery_tracks_base(monkeypatch):
    r = build_items_playtest("host", "fake")
    c = r["characters"][2]
    cr.enable(r, c)
    choose(r, c, "subclass", "subclass:champion")
    choose(r, c, "fighting-style", "feat:archery")
    fill_masteries(r, c)
    progression.confirm(r, c, c["dnd"]["rule_review"])
    weapon = inv.find(c, inv.add(r, inv.items(c), "magic-weapon-1-longsword", 1)[0])
    inv.equip(r, c, weapon["id"], "main_hand")
    assert "magic-weapon-1-longsword" in c["dnd"]["masteries"]
    dnd.execute(r, tactical.example(r))
    target = r["combat"]["enemies"][0]
    target["ac"] = 50
    r["combat"]["positions"][c["id"]] = {"x": 1, "y": 1}
    r["combat"]["positions"][target["id"]] = {"x": 2, "y": 1}
    r["combat"]["index"] = r["combat"]["order"].index(c["id"])
    monkeypatch.setattr(
        rules.dice, "roll_dice", lambda n, s: [19 if s == 20 else 1] * n
    )
    result = dnd.execute(
        r,
        dict(
            op="attack",
            actor_id=c["id"],
            target_id=target["id"],
            weapon="magic-weapon-1-longsword",
            turn_id=tactical.turn_id(r),
        ),
    )
    from test_fighter_subclasses import settle

    assert result["waiting_for_rule_decision"]
    result = settle(r)
    assert result["hit"] and result["critical"]


def test_host_spell_acquisition_preserves_source_and_guests_cannot_approve(tmp_path):
    app = create_app(tmp_path, battle_lab=False)
    with TestClient(app) as host, TestClient(app) as guest:
        rid = ready(app, host)
        r = host.get("/api/rooms/" + rid).json()
        c = r["characters"][1]
        extra = next(
            s
            for s in dnd.cat.spells()
            if not s.get("classes_verified") and s["level"] <= 1
        )
        prefix = "/api/rooms/" + rid
        payload = dict(
            request_id="approve-spell-source",
            command=dict(
                op="approve_spell",
                actor_id=c["id"],
                spell_id=extra["id"],
                reason="已按本地原文核验法术列表、获得来源与当前准备数量",
            ),
        )
        response = host.post(prefix + "/dnd/command", json=payload)
        assert response.status_code == 200, response.text
        assert host.post(prefix + "/dnd/command", json=payload).status_code == 200
        saved = app.state.store.get("rooms", rid)["characters"][1]
        assert saved["dnd"]["known_spells"].count(extra["id"]) == 1
        assert saved["dnd"]["spell_acquisitions"][-1]["source"] == extra["rules_source"]
        guest.post(
            "/api/auth/register", json=dict(username="guest", password="test-password")
        )
        code = host.post(prefix + "/invites/" + c["id"]).json()["code"]
        guest.post("/api/join", json=dict(code=code))
        assert (
            guest.post(
                prefix + "/dnd/command",
                json=payload | dict(request_id="guest-cannot-approve"),
            ).status_code
            == 403
        )


@pytest.mark.parametrize(
    "spell,cls,level,slot",
    [
        ("poison-spray", "wizard", 3, 0),
        ("inflict-wounds", "cleric", 3, 1),
        ("vicious-mockery", "bard", 5, 0),
    ],
)
def test_new_combat_spells_use_authoritative_range_dice_and_resources(
    monkeypatch, spell, cls, level, slot
):
    r = build_items_playtest("host", "fake")
    c = r["characters"][0]
    c["dnd"] = dnd.make_sheet(c, class_id=cls)
    c["dnd"].update(level=level, slots=dnd.slots(cls, level), prepared=[spell])
    dnd.refresh(c)
    dnd.execute(r, tactical.example(r))
    b = r["combat"]
    b["index"] = b["order"].index(c["id"])
    target = b["enemies"][0]
    b["positions"][target["id"]] = dict(x=2, y=1)
    monkeypatch.setattr(
        rules.dice,
        "roll_dice",
        lambda n, s: [
            10 if s == 20 and spell == "poison-spray" else 1 if s == 20 else 2
        ]
        * n,
    )
    before = target["hp"]
    result = dnd.execute(
        r,
        dict(
            op="cast",
            actor_id=c["id"],
            turn_id=tactical.turn_id(r),
            spell=spell,
            slot_level=slot,
            target_id=target["id"],
        ),
    )
    assert target["hp"] < before and not result.get("ruling_required")
    assert b["budgets"][c["id"]]["action"] == 0
    if slot:
        assert (
            c["dnd"]["slots"][str(slot)]["remaining"]
            == dnd.slots(cls, level)[str(slot)]["max"] - 1
        )
    if spell == "vicious-mockery":
        assert any(e["type"] == "vicious-mockery" for e in target["dnd"]["effects"])
        b["index"] = b["order"].index(target["id"])
        b["budgets"][target["id"]] = dnd.budget(target)
        attack = dnd.attack(r, target, c, "npc")
        assert attack["attack"]["disadvantage"]
        assert not any(e["type"] == "vicious-mockery" for e in target["dnd"]["effects"])


def test_heal_spell_restores_hp_and_removes_only_specified_conditions(monkeypatch):
    r = build_items_playtest("host", "fake")
    c = r["characters"][1]
    target = r["characters"][2]
    c["dnd"].update(level=11, slots=dnd.slots("cleric", 11), prepared=["heal"])
    dnd.refresh(c)
    target["hp"] = 1
    target["conditions"] = ["blinded", "deafened", "poisoned", "prone"]
    dnd.execute(r, tactical.example(r))
    b = r["combat"]
    b["index"] = b["order"].index(c["id"])
    b["positions"][target["id"]] = dict(x=2, y=2)
    dnd.execute(
        r,
        dict(
            op="cast",
            actor_id=c["id"],
            turn_id=tactical.turn_id(r),
            spell="heal",
            slot_level=6,
            target_id=target["id"],
        ),
    )
    assert target["hp"] == target["max_hp"] and target["conditions"] == ["prone"]
    assert c["dnd"]["slots"]["6"]["remaining"] == 0
