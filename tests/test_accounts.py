import copy
import sqlite3
from fastapi.testclient import TestClient
from app.main import create_app
from app.store import emit
from party_fixture import with_test_teammates


def register(client, name):
    r = client.post(
        "/api/auth/register",
        json={
            "username": name,
            "password": "strong-password",
            "display_name": name + "玩家",
        },
    )
    assert r.status_code == 200, r.text
    return r.json()["account"]


def test_login_restores_bound_campaign_character_and_read_cursor_across_browsers(
    tmp_path,
):
    app = create_app(tmp_path)
    with TestClient(app) as host, TestClient(app) as player:
        register(host, "host")
        account = register(player, "player")
        room = with_test_teammates(host, host.post("/api/rooms", json={"name": "固定战役"}).json())
        rid = room["id"]
        cid = room["characters"][1]["id"]
        code = host.post(f"/api/rooms/{rid}/invites/{cid}").json()["code"]
        assert player.post("/api/join", json={"code": code}).status_code == 200
        view = player.get(f"/api/rooms/{rid}").json()
        assert [c["id"] for c in view["characters"] if c["can_control"]] == [cid]
        player.post(f"/api/rooms/{rid}/read", json={"until": len(view["events"])})
        cookie = player.cookies.get("gm_session")
        assert player.post("/api/auth/logout").status_code == 200
        assert player.get(f"/api/rooms/{rid}").status_code == 401
        assert not player.get("/api/bootstrap").json()["authenticated"]
        with TestClient(app) as another_browser:
            assert (
                another_browser.post(
                    "/api/auth/login",
                    json={"username": "PLAYER", "password": "strong-password"},
                ).status_code
                == 200
            )
            assert another_browser.cookies.get("gm_session") != cookie
            boot = another_browser.get("/api/bootstrap").json()
            assert boot["account"]["id"] == account["id"]
            assert boot["rooms"][0]["character"]["id"] == cid
            restored = another_browser.get(f"/api/rooms/{rid}").json()
            assert restored["read_cursor"] == len(view["events"])
            assert [c["id"] for c in restored["characters"] if c["can_control"]] == [
                cid
            ]


def test_character_binding_is_exclusive_and_host_cannot_impersonate_player(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as host, TestClient(app) as player, TestClient(app) as third:
        register(host, "host")
        register(player, "player")
        register(third, "third")
        room = with_test_teammates(host, host.post("/api/rooms", json={"name": "绑定测试"}).json())
        rid = room["id"]
        pc = room["characters"][1]
        other = room["characters"][2]
        code = host.post(f"/api/rooms/{rid}/invites/{pc['id']}").json()["code"]
        player.post("/api/join", json={"code": code})
        current = host.get(f"/api/rooms/{rid}").json()["characters"][1]
        assert not current["can_control"] and not current["can_manage_ai"]
        assert current["owner_name"] == "player玩家"
        assert (
            host.post(
                f"/api/rooms/{rid}/control/{pc['id']}",
                json={"mode": "human", "version": current["control_version"]},
            ).status_code
            == 403
        )
        assert host.post(f"/api/rooms/{rid}/invites/{pc['id']}").status_code == 409
        second_code = host.post(f"/api/rooms/{rid}/invites/{other['id']}").json()[
            "code"
        ]
        assert player.post("/api/join", json={"code": second_code}).status_code == 409
        # The failed claim must not consume another player's invitation.
        assert third.post("/api/join", json={"code": second_code}).status_code == 200
        assert (
            host.post(
                f"/api/rooms/{rid}/control/{other['id']}",
                json={"mode": "human", "version": 0},
            ).status_code
            == 403
        )


def test_unauthenticated_api_hides_all_campaigns_and_models(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as host, TestClient(app) as anonymous:
        register(host, "host")
        room = host.post("/api/rooms", json={"name": "私有战役"}).json()
        boot = anonymous.get("/api/bootstrap").json()
        assert (
            boot["rooms"] == [] and boot["profiles"] == [] and not boot["authenticated"]
        )
        assert anonymous.get("/api/rooms/" + room["id"]).status_code == 401
        assert (
            anonymous.post("/api/rooms", json={"name": "绕过登录"}).status_code == 401
        )
        cookie = host.cookies.get("gm_session")
        host.post("/api/auth/logout")
        anonymous.cookies.set("gm_session", cookie)
        assert anonymous.get("/api/rooms/" + room["id"]).status_code == 401


def test_credentials_hashed_and_bad_logins_do_not_create_session(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as c:
        register(c, "host")
        assert (
            c.post(
                "/api/auth/register",
                json={"username": "HOST", "password": "another-secret"},
            ).status_code
            == 409
        )
        with app.state.store.connect() as db:
            hashed = db.execute("SELECT password_hash FROM accounts").fetchone()[0]
            assert "strong-password" not in hashed and len(hashed.split(":")[0]) == 32
            assert "strong-password" not in c.get("/api/bootstrap").text
        c.post("/api/auth/logout")
        assert (
            c.post(
                "/api/auth/login",
                json={"username": "host", "password": "wrong-password"},
            ).status_code
            == 401
        )
        assert not c.get("/api/bootstrap").json()["authenticated"]
        assert (
            c.post(
                "/api/auth/login",
                json={"username": "missing", "password": "wrong-password"},
            ).json()["detail"]
            == "用户名或密码错误。"
        )


def test_legacy_browser_registration_adopts_its_own_identity_only(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as setup:
        initial = register(setup, "setup")
        source = setup.post("/api/rooms", json={"name": "旧战役"}).json()
        old_member, old_cookie = app.state.store.member()
        old = app.state.store.get("rooms", source["id"])
        old["host"] = old_member
        old["members"] = [old_member]
        old["read"] = {old_member: 1}
        for c in old["characters"]:
            c["owner"] = old_member
        app.state.store.put("rooms", old)
        with app.state.store.connect() as db:
            db.execute("UPDATE metadata SET value=? WHERE key='owner'", (old_member,))
        with TestClient(app) as legacy, TestClient(app) as stranger:
            legacy.cookies.set("gm_session", old_cookie)
            before = legacy.get("/api/bootstrap").json()
            assert before["legacy_available"] and before["rooms"] == []
            register(stranger, "stranger")
            assert stranger.get("/api/bootstrap").json()["is_owner"] is False
            assert stranger.get("/api/rooms/" + old["id"]).status_code == 403
            migrated = register(legacy, "migrated")
            assert migrated["id"] == old_member
            boot = legacy.get("/api/bootstrap").json()
            assert (
                boot["is_owner"]
                and boot["rooms"][0]["character"]["name"]
                == old["characters"][0]["name"]
            )
            actual = app.state.store.get("rooms", old["id"])
            assert actual["events"] == old["events"] and actual["read"][old_member] == 1
            assert (
                len([c for c in actual["characters"] if c["owner"] == old_member]) == 1
            )
            assert all(c["owner"] is None for c in actual["characters"][1:])


def test_persistent_accounts_survive_service_restart(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as c:
        account = register(c, "host")
        room = c.post("/api/rooms", json={"name": "重启恢复"}).json()
    with TestClient(create_app(tmp_path)) as c:
        assert (
            c.post(
                "/api/auth/login",
                json={"username": "host", "password": "strong-password"},
            ).status_code
            == 200
        )
        boot = c.get("/api/bootstrap").json()
        assert boot["account"]["id"] == account["id"]
        assert boot["rooms"][0]["id"] == room["id"]


def test_account_can_bind_different_roles_in_different_campaigns(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as host, TestClient(app) as player:
        register(host, "host")
        register(player, "player")
        expected = []
        for name in ["第一战役", "第二战役"]:
            room = with_test_teammates(host, host.post("/api/rooms", json={"name": name}).json())
            pc = room["characters"][1]
            code = host.post(f"/api/rooms/{room['id']}/invites/{pc['id']}").json()[
                "code"
            ]
            assert player.post("/api/join", json={"code": code}).status_code == 200
            expected.append(pc["id"])
        assert [
            r["character"]["id"] for r in player.get("/api/bootstrap").json()["rooms"]
        ] == expected


def test_managing_unassigned_ai_does_not_mark_personal_history_read(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as host:
        register(host, "host")
        room = with_test_teammates(host, host.post("/api/rooms", json={"name": "队友设置"}).json())
        rid = room["id"]
        ai = room["characters"][1]
        result = host.post(
            f"/api/rooms/{rid}/control/{ai['id']}",
            json={"mode": "ai", "version": 0, "handoff": "保护队友。"},
        )
        assert result.status_code == 200
        assert host.get(f"/api/rooms/{rid}").json()["read_cursor"] == 0


def test_every_account_can_create_campaign_and_is_host_only_in_its_own(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as admin, TestClient(app) as player:
        register(admin, "admin")
        register(player, "player")
        admin_room = admin.post("/api/rooms", json={"name": "管理员的战役"}).json()
        created = player.post("/api/rooms", json={"name": "玩家自建战役"})
        assert created.status_code == 200, created.text
        room = with_test_teammates(player, created.json())
        rid = room["id"]
        boot = player.get("/api/bootstrap").json()
        assert not boot["is_owner"] and boot["rooms"][0]["is_host"]
        assert room["host"] == boot["account"]["id"] and room["is_host"]
        assert [c for c in room["characters"] if c["can_control"]][0]["owner"] == boot[
            "member_id"
        ]
        assert (
            player.post(
                f"/api/rooms/{rid}/settings",
                json={"dm_profile": "demo", "gm_notes": "仅主持可见"},
            ).status_code
            == 200
        )
        assert (
            player.post(
                f"/api/rooms/{rid}/invites/{room['characters'][1]['id']}"
            ).status_code
            == 200
        )
        assert player.post(f"/api/rooms/{rid}/pause").status_code == 200
        assert player.get("/api/rooms/" + admin_room["id"]).status_code == 403
        assert (
            admin.get("/api/rooms/" + rid).status_code == 403
        )  # Global administrator isn't automatically a campaign member.
        assert (
            player.post(
                "/api/profiles",
                json={
                    "name": "不允许修改共享密钥",
                    "base_url": "https://example.com/v1",
                    "model": "x",
                },
            ).status_code
            == 403
        )
        assert player.post("/api/import-opencode").status_code == 403
        assert boot["profiles"][0]["demo"] is True


def test_regular_accounts_can_import_and_restore_as_the_campaign_host(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as admin, TestClient(app) as player:
        register(admin, "admin")
        register(player, "player")
        imported = player.post(
            "/api/import",
            json={
                "name": "自己的导入团",
                "markdown": "# State\n公开的旅店\n## GM Notes\n隐藏线索",
            },
        )
        assert imported.status_code == 200 and imported.json()["is_host"]
        assert "隐藏线索" in imported.json()["gm_notes"]
        rid = imported.json()["id"]
        bundle = player.get(f"/api/rooms/{rid}/export").json()
        restored = player.post(
            "/api/restore", json={"name": "自己的恢复团", "bundle": bundle}
        )
        assert restored.status_code == 200 and restored.json()["is_host"]
        assert all(r["is_host"] for r in player.get("/api/bootstrap").json()["rooms"])
        assert admin.get("/api/rooms/" + restored.json()["id"]).status_code == 403


def test_host_role_varies_by_campaign_and_does_not_follow_server_admin_status(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as a, TestClient(app) as b:
        register(a, "admin")
        register(b, "player")
        own = b.post("/api/rooms", json={"name": "B主持"}).json()
        other = with_test_teammates(a, a.post("/api/rooms", json={"name": "A主持"}).json())
        cid = other["characters"][1]["id"]
        code = a.post(f"/api/rooms/{other['id']}/invites/{cid}").json()["code"]
        b.post("/api/join", json={"code": code})
        roles = {r["id"]: r["is_host"] for r in b.get("/api/bootstrap").json()["rooms"]}
        assert roles == {own["id"]: True, other["id"]: False}
        assert b.post(f"/api/rooms/{other['id']}/pause").status_code == 403
        assert b.get("/api/rooms/" + other["id"]).json()["is_host"] is False
