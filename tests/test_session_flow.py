from fastapi.testclient import TestClient

from app.main import create_app
from party_fixture import with_test_teammates
from app import session_flow
from uuid import uuid4


def build_command(client, prefix, actor_id, op, **fields):
    return client.post(prefix + "/dnd/command", json=dict(
        request_id=uuid4().hex, command=dict(op=op, actor_id=actor_id, **fields),
    ))


def finish_build(client, prefix, actor_id):
    for _ in range(12):
        character = next(item for item in client.get(prefix).json()["characters"] if item["id"] == actor_id)
        state = character["rules_content"]
        if not state["requirements"]:
            result = build_command(client, prefix, actor_id, "finish_character_creation")
            assert result.is_success, result.text
            return
        req = state["requirements"][0]
        if req["kind"] == "class_training":
            choices = [key for group in req["groups"] for key in list(group["options"])[:group["count"]]]
            result = build_command(client, prefix, actor_id, "select_class_training", choice_id=req["id"], choices=choices)
        elif req["kind"] == "weapon_mastery":
            training = state["mastery_training"]
            choices = [row["id"] for row in training["options"] if row["id"] not in training["selected"]]
            result = build_command(client, prefix, actor_id, "select_weapon_masteries",
                                   masteries=training["selected"] + choices[:training["missing"]])
        elif req["id"] == "fighting-style":
            result = build_command(client, prefix, actor_id, "select_rule_choice",
                                   choice_id=req["id"], entry_id="feat:defense")
        else:
            raise AssertionError(req)
        assert result.is_success, result.text
    raise AssertionError("一级选项未完成")


def test_creation_can_replace_default_weapon_mastery_until_confirmed(tmp_path):
    app = create_app(tmp_path, battle_lab=False)
    with TestClient(app) as host:
        host.post("/api/auth/register", json=dict(username="host", password="test-password"))
        room = host.post("/api/rooms", json=dict(name="精通建卡测试", prepare_party=True)).json()
        prefix = f"/api/rooms/{room['id']}"
        actor_id = room["characters"][0]["id"]
        result = build_command(host, prefix, actor_id, "configure", class_id="fighter", background="soldier")
        assert result.is_success, result.text
        initial = host.get(prefix).json()["characters"][0]["rules_content"]["mastery_training"]
        assert initial["selected"] == ["longsword"]
        chosen = [row["id"] for row in initial["options"] if row["id"] != "longsword"][:initial["limit"]]
        incomplete = build_command(host, prefix, actor_id, "select_weapon_masteries", masteries=chosen[:-1])
        assert incomplete.status_code == 400
        result = build_command(host, prefix, actor_id, "select_weapon_masteries", masteries=chosen)
        assert result.is_success, result.text
        reduced = host.get(prefix).json()["characters"][0]
        assert reduced["rules_content"]["mastery_training"]["selected"] == chosen
        assert "longsword" in reduced["dnd"]["weapons"]
        restored = [*chosen[:-1], "longsword"]
        result = build_command(host, prefix, actor_id, "select_weapon_masteries", masteries=restored)
        assert result.is_success, result.text
        finish_build(host, prefix, actor_id)
        result = build_command(host, prefix, actor_id, "select_weapon_masteries", masteries=chosen)
        assert result.status_code == 400
        assert "长休" in result.json()["detail"]


def test_preparation_and_requested_checks_are_authorized_and_idempotent(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as host, TestClient(app) as player:
        for client, username in [(host, "host"), (player, "player")]:
            client.post("/api/auth/register", json=dict(username=username, password="test-password"))
        room = with_test_teammates(
            host, host.post("/api/rooms", json=dict(name="建卡测试", prepare_party=True)).json()
        )
        rid = room["id"]
        prefix = f"/api/rooms/{rid}"

        def command(client, operation, identifier):
            return client.post(prefix + "/dnd/command", json=dict(request_id=identifier, command=operation))

        assert host.post(prefix + "/turn").status_code == 409
        assert command(host, dict(op="confirm_party"), "confirm-0001").status_code == 400
        for index, character in enumerate(room["characters"]):
            response = command(host, dict(op="configure", actor_id=character["id"], background="soldier"), f"configure-{index}")
            assert response.status_code == 200, response.text
            finish_build(host, prefix, character["id"])
        assert command(host, dict(op="confirm_party"), "confirm-0002").status_code == 200
        assert host.get(prefix).json()["party_confirmed"]
        target = room["characters"][1]["id"]
        code = host.post(prefix + "/invites/" + target).json()["code"]
        player.post("/api/join", json=dict(code=code))
        assert command(player, dict(op="request_check", actor_id=target, dc=1), "request-forged").status_code == 403
        assert command(player, dict(op="check", actor_id=target, dc=1), "check-forged").status_code == 403
        requested = command(host, dict(op="request_check", actor_id=target, skill="perception", dc=40), "request-check-1")
        assert requested.status_code == 200
        identifier = requested.json()["check_id"]
        assert "command" not in player.get(prefix).json()["pending_checks"][0]
        assert host.post(prefix + "/turn").status_code == 409
        forged = command(player, dict(op="resolve_check", check_id=identifier, actor_id=room["characters"][0]["id"], dc=0), "resolve-check-1")
        assert forged.status_code == 200
        assert forged.json()["dc"] == 40
        assert command(player, dict(op="resolve_check", check_id=identifier), "resolve-check-1").json() == forged.json()
        assert not host.get(prefix).json()["pending_checks"]
        assert command(player, dict(op="resolve_check", check_id=identifier), "resolve-check-2").status_code == 400
        live = app.state.store.get("rooms", rid)
        result = session_flow.model_command(live, dict(op="check", actor_id=target, ability="dex", dc=12))
        assert result["waiting_for_player"]
        assert live["pending_checks"][0]["actor_id"] == target
        app.state.store.put("rooms", live)
        bundle = host.get(prefix + "/export").json()
        restored = host.post("/api/restore", json=dict(name="恢复准备状态", bundle=bundle))
        assert restored.status_code == 200, restored.text
        assert restored.json()["party_confirmed"]
        assert restored.json()["pending_checks"]


def test_added_teammate_requires_creation_and_survives_restore(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as host:
        host.post("/api/auth/register", json=dict(username="host", password="test-password"))
        room = host.post("/api/rooms", json=dict(name="新增队友测试")).json()
        prefix = f"/api/rooms/{room['id']}"
        response = host.post(prefix + "/characters", json=dict(name="新队友"))
        assert response.status_code == 200
        identifier = response.json()["character_id"]
        snapshot = host.get(prefix).json()
        assert identifier in snapshot["character_creation_ids"]
        assert not next(character for character in snapshot["characters"] if character["id"] == identifier)["dnd"]["configured"]
        assert host.post(prefix + "/turn").status_code == 409
        bundle = host.get(prefix + "/export").json()
        restored = host.post("/api/restore", json=dict(name="恢复待建卡队友", bundle=bundle)).json()
        assert identifier in restored["character_creation_ids"]
        configured = build_command(host, prefix, identifier, "configure", class_id="wizard", background="soldier")
        assert configured.status_code == 200, configured.text
        snapshot = host.get(prefix).json()
        assert identifier in snapshot["character_creation_ids"]
        added = next(character for character in snapshot["characters"] if character["id"] == identifier)
        assert added["dnd"]["configured"] and added["dnd"]["class_id"] == "wizard"
        bundle = host.get(prefix + "/export").json()
        restored = host.post("/api/restore", json=dict(name="恢复一级选项", bundle=bundle))
        assert restored.is_success, restored.text
        assert identifier in restored.json()["character_creation_ids"]
        finish_build(host, prefix, identifier)
        assert not host.get(prefix).json()["character_creation_ids"]
        added = next(character for character in host.get(prefix).json()["characters"] if character["id"] == identifier)
        spells = added["rules_content"]["spell_record"]
        assert len(spells["cantrips"]) == 3 and len(spells["learned"]) == 6
        assert len(spells["prepared"]) == 4 and set(spells["prepared"]) < set(spells["learned"])


def test_druid_selects_primal_order_learns_cantrips_and_prepares_from_class_list(tmp_path):
    from app import character_loadout
    from app.combat_v2.party import creature_from_sheet
    from app.combat_v2.state import Position

    app = create_app(tmp_path)
    with TestClient(app) as host:
        host.post("/api/auth/register", json=dict(username="host", password="test-password"))
        room = host.post("/api/rooms", json=dict(name="德鲁伊建卡", prepare_party=True)).json()
        prefix = f"/api/rooms/{room['id']}"
        actor_id = room["characters"][0]["id"]

        def run(op, **fields):
            return build_command(host, prefix, actor_id, op, **fields)

        def select(choice_id, *choices):
            return run("select_class_training", choice_id=choice_id, choices=list(choices))

        assert run("configure", class_id="druid", background="soldier").is_success
        assert run("finish_character_creation").status_code == 400
        assert select("class_cantrips:1", "guidance", "produce-flame").status_code == 400
        assert select("druid_order", "magician").is_success
        assert select("class_cantrips:1", "guidance", "produce-flame").status_code == 400
        assert select("class_cantrips:1", "guidance", "produce-flame", "starry-wisp").is_success
        assert select("class_prepared:1", "shield", "cure-wounds", "goodberry", "entangle").status_code == 400
        assert select("class_prepared:1", "healing-word", "cure-wounds", "goodberry", "entangle").is_success
        assert run("finish_character_creation").is_success
        character = app.state.store.get("rooms", room["id"])["characters"][0]
        sheet = character["dnd"]
        assert set(sheet["known_spells"]) == {"guidance", "produce-flame", "starry-wisp"}
        assert set(sheet["prepared"]) == {"healing-word", "cure-wounds", "goodberry", "entangle"}
        unit = creature_from_sheet(character, Position(x=0, y=0))
        assert {"spell.produce-flame", "spell.entangle"} <= set(unit.feature)
        assert "spell.fog-cloud" not in unit.feature
        assert not character_loadout.can_prepare_after_rest(sheet, "short")
        assert character_loadout.can_prepare_after_rest(sheet, "long")
        sheet.update(rest_preparation="druid-rest", rest_preparation_kind="long")
        room["events"] = []
        character_loadout.prepare(room, character, "druid-rest", ["fog-cloud", "cure-wounds", "goodberry", "entangle"])
        assert "fog-cloud" in sheet["prepared"] and "fog-cloud" not in sheet["known_spells"]
        assert "produce-flame" in character_loadout.ready_spells(sheet)
