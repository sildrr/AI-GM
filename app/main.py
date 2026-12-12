from . import progression, scene_settlement, session_flow, story_focus
from contextlib import asynccontextmanager
import asyncio
import json
import os
from pathlib import Path
import re
import secrets
from typing import Literal
from fastapi import FastAPI, Request, Response, HTTPException, Depends
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ConfigDict
from .store import Store, emit, uid, now, public_room
from .engine import Engine
from .diagnostics import model_scope, record
from .models import complete, ModelError, profile_public
from .companions import catalog as companion_catalog, profile_companion
from .model_profiles import load_profiles, valid_base_url
from .model_failover import FailoverRetryError
from . import rules, knowledge, model_retry, world_clock
from .restore import restore_bundle
from .config_import import import_opencode
from .accounts import Accounts
from . import dnd2024 as dnd
from .dnd_api import router as dnd_router
from .knowledge_api import router as knowledge_router
from .table_api import router as table_router
from . import character_loadout
from . import coc7
from .combat_v2.party import active as active_v2

ROOT = Path(__file__).resolve().parent.parent


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RegisterInput(Input):
    username: str = Field(min_length=3, max_length=40, pattern=r"^[a-zA-Z0-9_.-]+$")
    password: str = Field(min_length=8, max_length=200)
    display_name: str = Field(default="", max_length=40)


class LoginInput(Input):
    username: str = Field(min_length=1, max_length=40)
    password: str = Field(min_length=1, max_length=200)


class ProfileInput(Input):
    id: str | None = None
    name: str = Field(min_length=1, max_length=80)
    base_url: str = Field(max_length=500)
    model: str = Field(min_length=1, max_length=120)
    api_key: str | None = Field(default=None, max_length=1000)
    tools: bool = True
    vision: bool | None = None
    protocol: Literal["openai", "anthropic", "responses", "gemini"] = "openai"
    stream: bool = True
    timeout_seconds: int = Field(default=300, ge=30, le=900)
    fallback_profile_id: str | None = Field(default=None, max_length=100)


class RoomInput(Input):
    ruleset: Literal["dnd2024", "coc7", "freeform"] = "dnd2024"
    coc_example: bool = False
    prepare_party: bool = False
    starting_level: int | None = Field(default=None, strict=True, ge=1, le=20)
    adventure_id: str | None = Field(default=None, max_length=100)
    name: str = Field(min_length=1, max_length=100)
    premise: str = Field(
        default="雨夜，你们在渡鸦旅店收到一封没有署名的委托信。", max_length=30000
    )
    gm_notes: str = Field(default="", max_length=30000)
    dm_profile: str = "demo"
    character_name: str = Field(default="艾林", min_length=1, max_length=50)
    persona: str = Field(default="好奇而谨慎的游侠，重视伙伴。", max_length=4000)


class ActionInput(Input):
    character_id: str
    text: str = Field(min_length=1, max_length=6000)
    version: int
    request_id: str = Field(min_length=8, max_length=100)
    scene_round: int | None = None
    interrupt: bool = False


class PortraitInput(Input):
    style: Literal["default", "male", "female"]


class StoryFocusInput(Input):
    scene_round: int = Field(ge=1)
    actor_ids: list[str] = Field(max_length=8)


class CocDecision(Input):
    id: str = Field(min_length=1, max_length=100)
    request_id: str = Field(min_length=8, max_length=100)
    control_version: int = Field(ge=0)
    choice: Literal["roll", "push", "accept"]
    approach: str = Field(default="", max_length=1000)


class ControlInput(Input):
    mode: str
    version: int
    handoff: str = Field(default="", max_length=10000)
    profile_id: str | None = None


class CharacterInput(Input):
    name: str = Field(min_length=1, max_length=50)
    role: str = Field(default="冒险者", max_length=100)
    persona: str = Field(default="", max_length=6000)
    profile_id: str = "demo"
    mode: str = "ai"
    companion_id: str | None = Field(default=None, max_length=80)
    max_hp: int = Field(default=12, ge=1, le=10000)
    ac: int = Field(default=12, ge=1, le=100)


class ClockInput(Input):
    day: int = Field(ge=1, le=world_clock.MAX_DAY)
    time: str = Field(pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")


class SettingsInput(Input):
    adventure_id: str | None = Field(default=None, max_length=100)
    dm_profile: str
    gm_notes: str = Field(default="", max_length=30000)
    world_clock: ClockInput | None = None


class DiceInput(Input):
    character_id: str
    notation: str = Field(max_length=40)
    request_id: str = Field(min_length=8, max_length=100)


class JoinInput(Input):
    code: str = Field(min_length=16, max_length=200)


class ReadInput(Input):
    until: int = Field(ge=0)


class BranchInput(Input):
    request_id: str = Field(min_length=8, max_length=100)


class RestoreInput(Input):
    name: str = Field(min_length=1, max_length=100)
    bundle: dict
    dm_profile: str = "demo"


class ImportInput(Input):
    name: str = Field(min_length=1, max_length=100)
    markdown: str = Field(min_length=1, max_length=100000)
    dm_profile: str = "demo"


def character(name, role, owner, profile, mode, persona="", hp=12, ac=13):
    return dict(
        id=uid(),
        name=name,
        role=role,
        owner=owner,
        profile_id=profile,
        mode=mode,
        persona=persona,
        handoff="",
        control_version=0,
        hp=hp,
        max_hp=hp,
        ac=ac,
        conditions=[],
        dex_mod=2,
    )


def create_app(data_dir=None, battle_lab=None):
    lab = os.environ.get("GM_BATTLE_LAB") == "1" if battle_lab is None else battle_lab
    cookie_name = os.environ.get("GM_WEB_SESSION_COOKIE") or ("gm_battle_session" if lab else "gm_session")
    store = Store(
        Path(data_dir or os.environ.get("GM_WEB_DATA", ROOT / ".runtime"))
        / "game.sqlite3"
    )
    engine = Engine(store)
    connection_tests = {}
    connection_test_tasks = {}
    accounts = Accounts(store)
    if not store.get("profiles", "demo"):
        store.put(
            "profiles",
            dict(
                id="demo",
                name="离线演示",
                demo=True,
                model="demo",
                base_url="",
                tools=False,
            ),
        )

    @asynccontextmanager
    async def lifespan(app):
        from .rule_library import library

        library()  # Compile trusted rule documents before serving any campaign.
        load_profiles(store.path.parent / "model-profiles.toml", store, ProfileInput)
        store.recover()
        from . import companion_chat, inventory

        companion_chat.recover(store)

        for saved in store.all("rooms"):
            if inventory.ensure_room(saved):
                inventory.validate(saved)
                store.put("rooms", saved)
        for room in store.all("rooms"):
            from .rule_decisions import pending as rule_pending

            if ((room.get("combat") or {}).get("map") or rule_pending(room)
                    or any(check.get("automatic") for check in room.get("pending_checks", []))):
                engine.battles.kick(room["id"])
        for saved in store.all("rooms"):
            if ready_for_auto_turn(saved):
                advance_story_if_ready(saved["id"])
        yield
        await engine.close()

    app = FastAPI(title="余烬桌 · AI GM", version="0.2.0", lifespan=lifespan)
    app.state.store, app.state.engine, app.state.accounts = store, engine, accounts

    @app.middleware("http")
    async def same_origin(request, call_next):
        if request.url.path.startswith("/api"):
            origin = request.headers.get("origin")
            if origin:
                expected = f"{request.url.scheme}://{request.headers.get('host', '')}"
                allowed = {
                    expected,
                    "http://127.0.0.1:5173",
                    "http://localhost:5173",
                    *(
                        ["http://127.0.0.1:5174", "http://localhost:5174"]
                        if lab
                        else []
                    ),
                }
                if origin not in allowed:
                    return Response("Origin not allowed", status_code=403)
            if os.environ.get("GM_WEB_LAN") != "1" and request.url.hostname not in (
                "127.0.0.1",
                "localhost",
                "testserver",
            ):
                return Response("Host not allowed", status_code=403)
        match = re.match(r"^/api/rooms/([^/]+)(/.*)?$", request.url.path)
        if match and match.group(2) != "/companion-chat" and request.method in {"POST", "PATCH", "PUT", "DELETE"}:
            saved = store.get("rooms", match.group(1))
            suffix = match.group(2) or ""
            from .rule_decisions import pending as rule_pending

            if (
                saved
                and rule_pending(saved)
                and not (
                    suffix
                    in {"/rules/decision", "/dnd/command", "/pause", "/read", "/recap"}
                    or suffix.startswith("/control/")
                )
            ):
                from fastapi.responses import JSONResponse

                return JSONResponse(
                    {"detail": "请先完成待决规则选择，再执行其他游戏操作"},
                    status_code=409,
                )
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        if request.url.path.startswith("/api"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def actor(request: Request):
        member = accounts.session(request.cookies.get(cookie_name))
        if not member:
            raise HTTPException(401, "请先登录账号。")
        return member

    def room_for(room_id, member, host=False):
        room = store.get("rooms", room_id)
        if not room:
            raise HTTPException(404, "找不到战役。")
        if member not in room["members"] or (host and room["host"] != member):
            raise HTTPException(403, "没有此战役的操作权限。")
        return room

    from . import scene_art
    app.include_router(scene_art.router(store, actor, room_for))
    app.include_router(engine.portraits.router(actor, room_for))

    def ensure_profile(key):
        if key == scene_art.PROFILE_ID:
            raise HTTPException(400, "该模型用于场景出图，请选择对话模型。")
        if not store.get("profiles", key):
            raise HTTPException(400, "请先配置或选择模型。")

    def own(c, room, member):
        if c["owner"] != member:
            raise HTTPException(403, "你不能控制其他玩家的角色。")

    def find_char(room, cid):
        c = next((c for c in room["characters"] if c["id"] == cid), None)
        if not c:
            raise HTTPException(404, "找不到角色。")
        return c

    def owner(member):
        if not store.local_owner(member):
            raise HTTPException(403, "只有服务器管理员可以管理共享模型配置。")

    def schedule(room):
        from .rule_decisions import pending as rule_pending

        if room.get("ruleset") == coc7.RULESET:
            try:
                coc7.ensure_schedule(room)
            except ValueError as exc:
                raise HTTPException(409, str(exc)) from exc
        if room.get("rest_vote") or room.get("story_power"):
            raise HTTPException(409, "请先完成休息投票或剧情能力裁定")
        if rule_pending(room):
            raise HTTPException(409, "请先完成待决规则选择")
        if progression.pending(room):
            raise HTTPException(409, "请先由各角色确认升级内容")
        if room.get("character_creation_ids"):
            raise HTTPException(409, "请先完成新增队友的角色创建")
        if room.get("party_setup") and not room.get("party_confirmed"):
            raise HTTPException(409, "请先完成角色创建并确认队伍")
        if room.get("pending_trade", {}).get("status") == "open":
            raise HTTPException(409, "请先成交或关闭交易，再推进剧情")
        if room.get("pending_checks"):
            raise HTTPException(409, "请先完成DM请求的检定")
        if dnd.active(room) or active_v2(room):
            raise HTTPException(
                409, "战斗中请使用规则战斗面板，按先攻结算；结束战斗后再推进自由剧情。"
            )
        if room["paused"]:
            raise HTTPException(409, "战役已暂停，请先恢复。")
        if room["busy"]:
            raise HTTPException(409, "正在处理本轮行动，请稍候。")
        if not (
            room.get("dm_checkpoint") or scene_settlement.settled_scene(room)
            or session_flow.scene_check_results(room) or engine.needs_aftermath(room)
        ):
            if waiting := story_focus.pending_humans(room):
                raise HTTPException(409, "等待 " + "、".join(waiting) + " 行动。")
        character_loadout.close_preparation(room)
        room["busy"], room["error"] = True, ""
        room["run_id"] = uid()
        room["activity"] = "正在召集队伍"
        return room["run_id"]

    def ready_for_auto_turn(room):
        if (
            lab or room["busy"] or room["paused"] or room.get("error")
            or room.get("dm_checkpoint") or room.get("coc_checkpoint") or room.get("coc_result")
            or room.get("coc_pending") or engine.needs_aftermath(room)
            or session_flow.scene_check_results(room) or scene_settlement.settled_scene(room)
            or not any(e["kind"] == "narration" for e in room["events"])
        ):
            return False
        expected, waiting = story_focus.response_state(room)
        return not waiting and (bool(expected) or story_focus.ai_only_focus(room))

    def reserve_auto_turn(room):
        if ready_for_auto_turn(room):
            try:
                return schedule(room)
            except HTTPException as exc:
                if exc.status_code != 409:
                    raise
        return None

    def advance_story_if_ready(rid):
        with store.edit(rid) as room:
            run = reserve_auto_turn(room)
        if run:
            engine.launch(rid, run)

    if not lab:
        engine.advance_story_if_ready = advance_story_if_ready

    def new_room(data, member):
        ensure_profile(data.dm_profile)
        if lab and data.ruleset != dnd.RULESET:
            raise HTTPException(400, "战斗实验室仅支持 D&D")
        if data.coc_example and data.ruleset != coc7.RULESET:
            raise HTTPException(400, "此示例需要 CoC 规则")
        if data.coc_example and data.adventure_id:
            raise HTTPException(400, "请选择原创示例或资料库模组中的一项")
        try:
            adventure = knowledge.selection(data.adventure_id, data.ruleset)
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        room = dict(
            id=uid(),
            name=data.name.strip(),
            premise=coc7.DEMO_PREMISE if data.coc_example else data.premise,
            gm_notes=coc7.DEMO_NOTES if data.coc_example else data.gm_notes,
            dm_profile=data.dm_profile,
            host=member,
            members=[member],
            invites={},
            events=[],
            requests={},
            read={},
            recaps={},
            round=1,
            revision=0,
            busy=False,
            paused=False,
            error="",
            activity="",
            run_id=None,
            created_at=now(),
            initiative=[],
        )
        room["characters"] = [
            character(
                data.character_name,
                "游侠 · Lv.1",
                member,
                data.dm_profile,
                "human",
                data.persona,
            ),
        ]
        if lab:
            room["characters"].extend(
                [
                    character(
                        "米拉",
                        "法师 · Lv.1",
                        None,
                        data.dm_profile,
                        "ai",
                        "冷静、敏锐，喜欢研究古老文字。",
                        hp=8,
                        ac=12,
                    ),
                    character(
                        "索恩",
                        "战士 · Lv.1",
                        None,
                        data.dm_profile,
                        "ai",
                        "直率可靠，保护同伴，尽量先听完再行动。",
                        hp=14,
                        ac=16,
                    ),
                ]
            )
            room["battle_lab"] = True
        room["ruleset"] = data.ruleset
        if data.starting_level is not None and (lab or data.ruleset != dnd.RULESET):
            raise HTTPException(400, "仅 D&D 主战役支持设置起始等级")
        if data.ruleset == dnd.RULESET and not lab:
            recommended = knowledge.START_LEVELS.get(data.adventure_id, [1])
            room["starting_level"] = data.starting_level or recommended[0]
        if data.ruleset == dnd.RULESET and (data.prepare_party or room.get("starting_level", 1) > 1):
            room["party_setup"] = True
            room["party_confirmed"] = False
        if adventure:
            room["adventure"] = adventure
        if data.ruleset == dnd.RULESET:
            room["rules_version"] = "5.2.1"
            for c in room["characters"]:
                dnd.initialize(c, starting_level=room.get("starting_level", 1))
        elif data.ruleset == coc7.RULESET:
            room["rules_version"] = "7"
            room["coc_example"] = data.coc_example
            for c in room["characters"]:
                coc7.initialize(c)
        else:
            room["characters"][0]["role"] = "角色"
        emit(
            room,
            "system",
            (
                "战役已建立。请先完成角色创建并确认队伍，再生成开场。"
                if room.get("party_setup")
                else "战役已建立。点击「生成开场」让 DM 开场，或先在设置中选择真实模型。"
            ),
        )
        from . import inventory

        inventory.ensure_room(room)
        store.put("rooms", room)
        return public_room(room, member)

    def set_session(response, token):
        response.set_cookie(
            cookie_name, token, httponly=True, samesite="strict", max_age=30 * 86400
        )

    @app.get("/api/bootstrap")
    async def bootstrap(request: Request, response: Response):
        token = request.cookies.get(cookie_name)
        member = accounts.session(token)
        if not member:
            # Keep only a pre-upgrade session's identity for explicit account migration.
            legacy = None
            if token:
                candidate, resolved = store.member(token)
                if resolved == token and not accounts.info(candidate):
                    legacy = candidate
            return {
                "authenticated": False,
                "legacy_available": bool(legacy),
                "account": None,
                "member_id": "",
                "is_owner": False,
                "rooms": [],
                "profiles": [],
            }
        is_owner = store.local_owner(member)
        rooms = []
        for r in store.all("rooms"):
            if member not in r["members"]:
                continue
            mine = next(
                (
                    dict(id=c["id"], name=c["name"], mode=c["mode"])
                    for c in r["characters"]
                    if c["owner"] == member
                ),
                None,
            )
            rooms.append(
                dict(
                    id=r["id"],
                    name=r["name"],
                    round=r["round"],
                    ruleset=r.get("ruleset"),
                    character=mine,
                    is_host=r["host"] == member,
                )
            )
        return {
            "authenticated": True,
            "account": accounts.info(member),
            "legacy_available": False,
            "member_id": member,
            "is_owner": is_owner,
            "rooms": rooms,
            "profiles": [
                (
                    profile_public(p)
                    if is_owner
                    else {k: p[k] for k in ("id", "name", "model")}
                    | {"demo": bool(p.get("demo"))}
                ) | {"companion_id": profile_companion(p)}
                for p in store.all("profiles")
                if p["id"] != scene_art.PROFILE_ID
            ],
        }

    @app.post("/api/auth/register")
    async def register(data: RegisterInput, request: Request, response: Response):
        accounts.throttle(request.client.host if request.client else "local")
        token = request.cookies.get(cookie_name)
        legacy = None
        if token and not accounts.session(token):
            candidate, resolved = store.member(token)
            if candidate and resolved == token and not accounts.info(candidate):
                legacy = candidate
        member = accounts.register(
            data.username, data.password, data.display_name, legacy
        )
        set_session(response, accounts.issue(member, token))
        return {"account": accounts.info(member)}

    @app.post("/api/auth/login")
    async def login(data: LoginInput, request: Request, response: Response):
        accounts.throttle(request.client.host if request.client else "local")
        member = accounts.login(data.username, data.password)
        set_session(response, accounts.issue(member, request.cookies.get(cookie_name)))
        return {"account": accounts.info(member)}

    @app.post("/api/auth/logout")
    async def logout(request: Request, response: Response):
        accounts.logout(request.cookies.get(cookie_name))
        response.delete_cookie(cookie_name)
        return {"ok": True}

    @app.post("/api/profiles")
    async def save_profile(data: ProfileInput, member=Depends(actor)):
        owner(member)
        if not valid_base_url(data.base_url):
            raise HTTPException(
                400, "接口地址须为 http(s) URL，例如 https://example.com/v1。"
            )
        if data.id == "demo":
            raise HTTPException(400, "演示模型不可覆盖。")
        existing = store.get("profiles", data.id) if data.id else None
        p = data.model_dump()
        if existing and existing.get("companion_id"):
            p["companion_id"] = existing["companion_id"]
        if existing and "fallback_profile_id" not in data.model_fields_set:
            p["fallback_profile_id"] = existing.get("fallback_profile_id")
        p["id"] = data.id or uid()
        if fallback_id := p["fallback_profile_id"]:
            backup = store.get("profiles", fallback_id)
            if (not backup or fallback_id == p["id"] or backup.get("fallback_profile_id")
                    or (backup["model"], backup.get("protocol", "openai")) != (p["model"], p["protocol"])):
                raise HTTPException(400, "备用配置必须使用相同模型与协议，并且不能继续指向另一条备用配置。")
        p["api_key"] = (
            data.api_key
            if data.api_key is not None
            else (existing or {}).get("api_key", "")
        )
        p["base_url"] = data.base_url.rstrip("/")
        store.put("profiles", p)
        return profile_public(p)

    @app.post("/api/import-opencode")
    async def migrate_models(member=Depends(actor)):
        owner(member)
        return {"profiles": [profile_public(p) for p in import_opencode(store)]}

    @app.post("/api/profiles/{pid}/test")
    async def test_profile(pid: str, member=Depends(actor)):
        owner(member)
        ensure_profile(pid)
        p = store.get("profiles", pid)
        if p.get("demo"):
            return {"ok": True, "text": "离线演示可用；未连接任何外部模型。"}
        if pid in connection_test_tasks:
            return connection_tests[pid]

        async def check():
            async def request():
                with model_scope(store.path.parent, purpose="connection_test"):
                    return await engine.model_failover.call(
                        store.get("profiles", pid),
                        [{"role": "user", "content": "Reply with exactly OK."}],
                        complete,
                        on_route=route_changed,
                    )

            def waiting(error, retry_at):
                both_routes_failed = isinstance(error, FailoverRetryError)
                connection_tests[pid] = dict(status="waiting", error=str(error), retry_at=retry_at,
                                             both_routes_failed=both_routes_failed)
                with model_scope(store.path.parent, purpose="connection_test"):
                    record(event="retry_wait", profile_id=pid, retry_at=retry_at,
                           both_routes_failed=both_routes_failed)

            def route_changed(route):
                connection_tests[pid] = dict(status="testing", route=route)

            def retry():
                connection_tests[pid] = dict(status="testing")

            try:
                result = await model_retry.run(request, waiting, retry)
                connection_tests[pid] = dict(status="success", ok=True, text=(result.get("content") or "")[:100],
                                             route=result.get("_endpoint_route"))
            except ModelError as exc:
                connection_tests[pid] = dict(status="failed", error=str(exc))

        connection_tests[pid] = dict(status="testing")
        task = asyncio.create_task(check())
        connection_test_tasks[pid] = task
        engine.tasks.add(task)

        def finished(done):
            engine.tasks.discard(done)
            if connection_test_tasks.get(pid) is done:
                connection_test_tasks.pop(pid, None)

        task.add_done_callback(finished)
        return connection_tests[pid]

    @app.get("/api/profiles/tests")
    async def profile_tests(member=Depends(actor)):
        owner(member)
        return {"tests": connection_tests}

    @app.delete("/api/profiles/{pid}/test")
    async def cancel_test(pid: str, member=Depends(actor)):
        owner(member)
        if task := connection_test_tasks.pop(pid, None):
            task.cancel()
        connection_tests.pop(pid, None)
        return {"ok": True}

    @app.post("/api/rooms")
    async def create_room(data: RoomInput, member=Depends(actor)):
        return new_room(data, member)

    @app.post("/api/import")
    async def import_room(data: ImportInput, member=Depends(actor)):
        # Original template puts hidden notes last. Exclude that section AND all following text.
        match = re.search(
            r"^#{1,6}\s+.*(?:GM Notes|DM Notes|hidden from players|隐藏|秘密).*$",
            data.markdown,
            re.I | re.M,
        )
        public = data.markdown[: match.start()] if match else data.markdown
        secret = data.markdown[match.start() :] if match else ""
        if len(public) > 30000 or len(secret) > 30000:
            raise HTTPException(
                400,
                "公开或私密章节超过首版30000字限制，请拆分后导入；没有截断或保存原文。",
            )
        return new_room(
            RoomInput(
                name=data.name,
                premise=public,
                gm_notes=secret,
                dm_profile=data.dm_profile,
            ),
            member,
        )

    @app.post("/api/restore")
    async def restore(data: RestoreInput, member=Depends(actor)):
        ensure_profile(data.dm_profile)
        room = restore_bundle(data.bundle, data.name, member, data.dm_profile)
        if lab:
            room["battle_lab"] = True
        else:
            room.pop("battle_lab", None)
        store.put("rooms", room)
        engine.battles.kick(room["id"])
        return public_room(room, member)

    @app.get("/api/rooms/{rid}")
    async def get_room(rid: str, member=Depends(actor)):
        view = public_room(room_for(rid, member), member)
        for c in view["characters"]:
            account = accounts.info(c["owner"]) if c["owner"] else None
            c["owner_name"] = (
                account["display_name"]
                if account
                else ("尚未绑定" if c["owner"] is None else "待迁移玩家")
            )
        return view

    @app.delete("/api/rooms/{rid}")
    async def delete_room(rid: str, member=Depends(actor)):
        def validate(room):
            if room["host"] != member:
                raise HTTPException(403, "只有房主可以删除战役。")
            if room["busy"]:
                raise HTTPException(409, "请等本轮生成结束后再删除战役。")

        try:
            store.delete_room(rid, validate)
        except KeyError:
            raise HTTPException(404, "找不到战役。") from None
        return {"ok": True}

    @app.post("/api/rooms/{rid}/settings")
    async def settings(rid: str, data: SettingsInput, member=Depends(actor)):
        saved = room_for(rid, member, host=True)
        ensure_profile(data.dm_profile)
        adventure = None
        if "adventure_id" in data.model_fields_set:
            try:
                adventure = knowledge.selection(data.adventure_id, saved.get("ruleset"))
            except ValueError as error:
                raise HTTPException(400, str(error)) from error
        with store.edit(rid) as room:
            if room["busy"]:
                raise HTTPException(409, "请等本轮结束后修改 DM 配置。")
            changed = "adventure_id" in data.model_fields_set and adventure != room.get("adventure")
            if changed and room.get("ruleset") == coc7.RULESET and (room.get("coc_pending") or room.get("coc_checkpoint") or room.get("coc_result")):
                raise HTTPException(409, "请先完成当前 KP 裁定，再更换模组。")
            if data.world_clock:
                if any(room.get(k) for k in ("dm_checkpoint", "coc_pending", "coc_checkpoint", "coc_result")):
                    raise HTTPException(409, "请先完成当前主持裁定，再校准世界时间。")
                try:
                    world_clock.calibrate(room, data.world_clock.day, data.world_clock.time)
                except ValueError as error:
                    raise HTTPException(400, str(error)) from error
            room["dm_profile"], room["gm_notes"] = data.dm_profile, data.gm_notes
            if "adventure_id" in data.model_fields_set:
                if adventure:
                    room["adventure"] = adventure
                    if room.pop("coc_example", False) and room["gm_notes"] == coc7.DEMO_NOTES:
                        room["gm_notes"] = ""
                else:
                    room.pop("adventure", None)
                room.pop("tool_results", None)
            room.pop("dm_checkpoint", None)
        return {"ok": True}

    @app.post("/api/rooms/{rid}/characters")
    async def add_character(rid: str, data: CharacterInput, member=Depends(actor)):
        room_for(rid, member, host=True)
        ensure_profile(data.profile_id)
        if data.mode not in ("human", "ai"):
            raise HTTPException(400, "控制模式无效。")
        if data.companion_id and data.mode != "ai":
            raise HTTPException(400, "请为 AI 托管角色选择扮演者。")
        if data.companion_id and data.companion_id not in companion_catalog()["personas"]:
            raise HTTPException(400, "无效的 AI 扮演者。")
        performer = data.companion_id
        if data.mode == "ai" and not performer:
            performer = profile_companion(store.get("profiles", data.profile_id) or {})
        with store.edit(rid) as room:
            if room["busy"] or len(room["characters"]) >= 8:
                raise HTTPException(409, "生成期间不能添加角色；首版最多支持8名角色。")
            if dnd.active(room):
                raise HTTPException(409, "请先结束战斗，再添加队友并完成建卡。")
            if data.mode == "human" and any(
                c["owner"] == member for c in room["characters"]
            ):
                raise HTTPException(
                    409, "你在本战役已有固定角色。请添加 AI 队友后邀请其他账号绑定。"
                )
            c = character(
                data.name,
                data.role,
                member if data.mode == "human" else None,
                data.profile_id,
                data.mode,
                data.persona,
                data.max_hp,
                data.ac,
            )
            if performer:
                c["companion_id"] = performer
            if room.get("ruleset") == dnd.RULESET:
                dnd.initialize(c, starting_level=room.get("starting_level", 1))
                room.setdefault("character_creation_ids", []).append(c["id"])
            elif room.get("ruleset") == coc7.RULESET:
                coc7.initialize(c)
            room["characters"].append(c)
            from . import inventory

            inventory.ensure_character(room, c)
            if room.get("party_setup") and not any(
                event["kind"] == "narration" for event in room["events"]
            ):
                room["party_confirmed"] = False
            emit(room, "system", data.name + " 加入了队伍。")
        return {"ok": True, "character_id": c["id"]}

    @app.post("/api/rooms/{rid}/control/{cid}")
    async def control(rid: str, cid: str, data: ControlInput, member=Depends(actor)):
        room_for(rid, member)
        if data.mode not in ("human", "ai"):
            raise HTTPException(400, "控制模式无效。")
        if data.profile_id:
            ensure_profile(data.profile_id)
        with store.edit(rid) as room:
            c = find_char(room, cid)
            if c["owner"] is None and room["host"] == member:
                if data.mode == "human":
                    if any(other["owner"] == member for other in room["characters"]):
                        raise HTTPException(
                            409, "每个账号在同一战役只能绑定一个角色。请邀请其他玩家。"
                        )
                    c["owner"] = member
            else:
                own(c, room, member)
            if data.version != c["control_version"]:
                raise HTTPException(409, "控制权已经变化，请刷新后重试。")
            c["control_version"] += 1
            c["mode"] = data.mode
            for check in room.get("pending_checks", []):
                if check["actor_id"] == cid and ("scene_round" in check or "power_id" in check):
                    check["automatic"] = data.mode == "ai"
            c["handoff"] = data.handoff if data.mode == "ai" else ""
            if data.profile_id:
                c["profile_id"] = data.profile_id
            if data.mode == "ai":
                # Explicit handoff confirms the leaving player's current read position.
                if c["owner"] == member:
                    room["read"][member] = len(room["events"])
                emit(
                    room,
                    "handoff",
                    data.handoff or "按角色性格与队伍目标行动。",
                    c["name"],
                    audience=member,
                )
            from .rule_entities import expire as expire_rule_entities

            expire_rule_entities(room)
            emit(
                room,
                "control",
                c["name"]
                + (
                    " 已交由 AI 托管。"
                    if data.mode == "ai"
                    else " 已由真人接管；已接受行动仍会完成裁定。"
                ),
                c["name"],
            )
            run = reserve_auto_turn(room)
        engine.battles.interrupt_for(rid, cid)
        engine.battles.kick(rid)
        if run:
            engine.launch(rid, run)
        return {"ok": True}

    @app.post("/api/rooms/{rid}/invites/{cid}")
    async def invite(rid: str, cid: str, member=Depends(actor)):
        room_for(rid, member, host=True)
        code = secrets.token_urlsafe(24)
        with store.edit(rid) as room:
            c = find_char(room, cid)
            if c["owner"] not in (None, member):
                raise HTTPException(409, "该角色已绑定其他账号，不能通过新邀请覆盖。")
            room["invites"] = {k: v for k, v in room["invites"].items() if v != cid}
            room["invites"][code] = cid
        return {"code": code}

    @app.post("/api/join")
    async def join(data: JoinInput, member=Depends(actor)):
        target = next(
            (r for r in store.all("rooms") if data.code in r.get("invites", {})), None
        )
        if not target:
            raise HTTPException(404, "邀请码无效或已使用。")
        with store.edit(target["id"]) as room:
            cid = room["invites"].get(data.code)
            if not cid:
                raise HTTPException(409, "邀请码已使用。")
            c = find_char(room, cid)
            if any(
                other["owner"] == member and other["id"] != cid
                for other in room["characters"]
            ):
                raise HTTPException(409, "你在本战役已绑定角色，不能再领取另一个角色。")
            if c["owner"] not in (None, room["host"], member):
                raise HTTPException(409, "该角色已绑定其他玩家。")
            room["invites"].pop(data.code)
            c["owner"], c["mode"], c["handoff"] = member, "human", ""
            c["control_version"] += 1
            if member not in room["members"]:
                room["members"].append(member)
            emit(room, "control", c["name"] + " 的玩家已加入。", c["name"])
        engine.battles.interrupt_for(target["id"], c["id"])
        engine.battles.kick(target["id"])
        return {"room_id": target["id"]}

    @app.put("/api/rooms/{rid}/characters/{cid}/portrait")
    async def set_portrait(rid: str, cid: str, data: PortraitInput, member=Depends(actor)):
        room_for(rid, member)
        with store.edit(rid) as room:
            c = find_char(room, cid)
            own(c, room, member)
            if data.style == "default":
                c.pop("portrait_style", None)
            else:
                c["portrait_style"] = data.style
        return {"ok": True}

    @app.post("/api/rooms/{rid}/actions")
    async def action(rid: str, data: ActionInput, member=Depends(actor)):
        room_for(rid, member)
        if not data.text.strip():
            raise HTTPException(400, "请输入行动内容。")
        with store.edit(rid) as room:
            request_key = member + ":" + data.request_id
            if request_key in room["requests"]:
                return {"ok": True, "duplicate": True}
            c = find_char(room, data.character_id)
            own(c, room, member)
            if c["mode"] != "human" or c["control_version"] != data.version:
                raise HTTPException(409, "请先取得该角色的真人控制权。")
            if data.scene_round is not None and data.scene_round != room["round"]:
                raise HTTPException(409, "行动窗口已变化，请查看最新场景后再提交。")
            focused = story_focus.current(room)
            off_focus = bool(focused and c["id"] not in focused)
            if off_focus and not data.interrupt:
                raise HTTPException(409, "DM 正在等待其他角色回应。需要介入时请选择主动插话。")
            if room.get("ruleset") == coc7.RULESET:
                try:
                    if room.get("coc_checkpoint") or room.get("coc_result"):
                        raise ValueError("请先继续尚未完成的 KP 裁定")
                    coc7.validate_action(room, c)
                except ValueError as exc:
                    raise HTTPException(409, str(exc)) from exc
            if progression.pending(room):
                raise HTTPException(409, "请先由各角色确认升级内容")
            if room.get("rest_vote") or room.get("story_power"):
                raise HTTPException(409, "请先完成休息投票或剧情能力裁定")
            if dnd.active(room) or active_v2(room):
                raise HTTPException(409, "战斗中请在地图行动，结束后再推进剧情")
            if room.get("pending_trade", {}).get("status") == "open":
                raise HTTPException(409, "请先成交或关闭交易，再提交新剧情行动")
            if engine.needs_aftermath(room):
                raise HTTPException(409, "请先完成或重试DM战后叙述，再提交新行动")
            if room["busy"] or room["paused"]:
                raise HTTPException(409, "请等待本轮结束或恢复游戏后提交。")
            if room.get("pending_checks"):
                raise HTTPException(409, "请先完成DM请求的检定")
            if not any(e["kind"] == "narration" for e in room["events"]):
                raise HTTPException(409, "请先让 DM 生成开场场景，再提交角色行动。")
            if (
                room.get("dm_checkpoint")
                or scene_settlement.settled_scene(room)
                or session_flow.scene_check_results(room)
            ):
                raise HTTPException(
                    409, "请先继续或重试尚未完成的 DM 裁定，再提交新行动。"
                )
            character_loadout.close_preparation(room, c)
            room["requests"][request_key] = True
            emit(
                room,
                "action",
                data.text.strip(),
                c["name"],
                controller="human",
                character_id=c["id"],
                round=room["round"],
                control_version=c["control_version"],
                **({"interrupt": True} if off_focus else {}),
            )
            run = reserve_auto_turn(room)
        if run:
            engine.launch(rid, run)
        return {"ok": True, "advanced": bool(run)}

    @app.put("/api/rooms/{rid}/story-focus")
    async def update_story_focus(rid: str, data: StoryFocusInput, member=Depends(actor)):
        room_for(rid, member, host=True)
        with store.edit(rid) as room:
            if not story_focus.supported(room):
                raise HTTPException(404, "此战役不支持叙事行动焦点。")
            if (
                data.scene_round != room["round"] or room["busy"] or room["paused"]
                or dnd.active(room) or active_v2(room) or engine.needs_aftermath(room)
                or room.get("dm_checkpoint") or room.get("pending_checks") or room.get("story_power")
                or room.get("pending_trade", {}).get("status") == "open"
                or session_flow.scene_check_results(room) or scene_settlement.settled_scene(room)
                or not any(e["kind"] == "narration" for e in room["events"])
            ):
                raise HTTPException(409, "请在下一次叙事行动开始前调整焦点。")
            try:
                story_focus.validate(room, data.actor_ids)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            story_focus.set_current(room, data.actor_ids)
            run = reserve_auto_turn(room)
        if run:
            engine.launch(rid, run)
        return {"ok": True}

    @app.post("/api/rooms/{rid}/turn")
    async def turn(rid: str, member=Depends(actor)):
        room_for(rid, member, host=True)
        with store.edit(rid) as room:
            run = schedule(room)
        engine.launch(rid, run)
        return {"ok": True}

    def coc_room(room):
        if room.get("ruleset") != coc7.RULESET:
            raise HTTPException(404, "此战役没有 CoC 规则")
        if room["busy"] or room["paused"]:
            raise HTTPException(409, "请等待当前任务结束或恢复游戏")

    @app.put("/api/rooms/{rid}/coc/investigators/{cid}")
    async def coc_build(rid: str, cid: str, data: coc7.Build, member=Depends(actor)):
        room_for(rid, member)
        with store.edit(rid) as room:
            coc_room(room)
            c = find_char(room, cid)
            if c["owner"] != member and not (room["host"] == member and c["owner"] is None):
                raise HTTPException(403, "只能建卡自己的调查员或未绑定的队友")
            if c["coc"]["configured"]:
                raise HTTPException(409, "该调查员已确认建卡")
            try:
                coc7.build(c, data)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            emit(room, "system", f"{c['name']} 的调查员卡已确认。")
        return {"ok": True}

    @app.post("/api/rooms/{rid}/coc/decision")
    async def coc_decision(rid: str, data: CocDecision, member=Depends(actor)):
        room_for(rid, member)
        run = None
        with store.edit(rid) as room:
            key = member + ":coc:" + data.request_id
            request = data.model_dump()
            if key in room["requests"]:
                if room["requests"][key] != request:
                    raise HTTPException(409, "请求编号已使用")
                return {"ok": True}
            coc_room(room)
            pending = room.get("coc_pending")
            if not pending or pending["id"] != data.id:
                raise HTTPException(409, "检定已结束或已变化")
            c = coc7.actor(room, pending["actor_id"])
            if c["owner"] != member and not (room["host"] == member and c["owner"] is None):
                raise HTTPException(403, "只能替自己的调查员选择")
            if c["control_version"] != data.control_version:
                raise HTTPException(409, "调查员控制权已变化")
            try:
                offline = (store.get("profiles", room["dm_profile"]) or {}).get("demo", False)
                result = coc7.resolve_pending(room, pending, data.choice, data.approach, approved=offline)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            room["requests"][key] = request
            if result is not None or pending["stage"] == "review":
                if result is not None:
                    room["coc_result"] = {"value": result, "call_id": pending.get("call_id")}
                run = uid()
                room.update(run_id=run, busy=True, activity="KP 正在继续裁定", error="")
        if run:
            engine.launch(rid, run)
        return {"ok": True}

    @app.post("/api/rooms/{rid}/coc/keeper")
    async def coc_keeper(rid: str, data: dict, member=Depends(actor)):
        room_for(rid, member, host=True)
        with store.edit(rid) as room:
            coc_room(room)
            try:
                command = coc7.KeeperCommand.validate_python(data)
                if command.op not in {"clue", "madness", "growth"}:
                    raise ValueError("此入口支持私发线索、指定疯狂表现和结算成长")
                return coc7.execute(room, command)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc

    @app.post("/api/rooms/{rid}/pause")
    async def pause(rid: str, member=Depends(actor)):
        room_for(rid, member, host=True)
        with store.edit(rid) as room:
            room["paused"] = not room["paused"]
            if room["paused"]:
                room["run_id"], room["busy"], room["activity"] = None, False, ""
            emit(
                room,
                "system",
                (
                    "游戏已暂停。未提交的模型结果不会生效。"
                    if room["paused"]
                    else "游戏已恢复。"
                ),
            )
        if room["paused"]:
            engine.interrupt_model_retries(rid)
            engine.battles.interrupt(rid)
        else:
            advance_story_if_ready(rid)
        engine.battles.kick(rid)
        return {"ok": True}

    @app.post("/api/rooms/{rid}/dice")
    async def dice(rid: str, data: DiceInput, member=Depends(actor)):
        room_for(rid, member)
        with store.edit(rid) as room:
            c = find_char(room, data.character_id)
            own(c, room, member)
            key = member + ":" + data.request_id
            if key in room["requests"]:
                return room["requests"][key]
            if c["mode"] != "human" or room["busy"] or room["paused"]:
                raise HTTPException(409, "请在真人控制且 DM 未生成时掷骰。")
            try:
                result = rules.roll(data.notation)
            except (ValueError, TypeError):
                raise HTTPException(
                    400, "骰子表达式无效，例如 d20+3、2d6、4d6kh3。"
                ) from None
            room["requests"][key] = result
            emit(
                room,
                "dice",
                f"{data.notation} → {result['total']}（{result['rolls']}）",
                c["name"],
                result=result,
                character_id=c["id"],
            )
        return result

    @app.post("/api/rooms/{rid}/initiative")
    async def init_combat(rid: str, member=Depends(actor)):
        room_for(rid, member, host=True)
        with store.edit(rid) as room:
            if room["busy"] or room["paused"]:
                raise HTTPException(409, "请在本轮结束后操作。")
            if room.get("ruleset") == coc7.RULESET:
                raise HTTPException(409, "CoC 的冲突由 KP 在剧情中发起")
            if room.get("ruleset") == dnd.RULESET:
                raise HTTPException(409, "请使用战斗面板添加敌人并开始正式先攻。")
            room["initiative"] = rules.initiative(room["characters"])
            emit(
                room,
                "initiative",
                "先攻："
                + " → ".join(
                    f"{c['name']} ({c['initiative']})" for c in room["initiative"]
                ),
            )
        return {"ok": True}

    @app.post("/api/rooms/{rid}/recap")
    async def recap(rid: str, member=Depends(actor)):
        room = room_for(rid, member)
        result = await engine.recap(room, member)
        with store.edit(rid) as live:
            live["recaps"][member] = {k: v for k, v in result.items() if k != "events"}
        return result

    @app.post("/api/rooms/{rid}/read")
    async def read(rid: str, data: ReadInput, member=Depends(actor)):
        room_for(rid, member)
        with store.edit(rid) as room:
            if data.until > len(room["events"]):
                raise HTTPException(400, "阅读位置超出事件范围。")
            room["read"][member] = max(room["read"].get(member, 0), data.until)
        return {"ok": True}

    @app.get("/api/rooms/{rid}/checkpoints")
    async def checkpoints(rid: str, member=Depends(actor)):
        room = room_for(rid, member, host=True)
        # The room may have advanced between reads. List only events from this view.
        return {
            "checkpoints": [
                dict(event_seq=seq, scene_round=round_number, text=room["events"][seq - 1]["text"][:200])
                for seq, round_number in store.checkpoints(rid)
                if seq <= len(room["events"])
            ]
        }

    @app.post("/api/rooms/{rid}/checkpoints/{event_seq}/branch")
    async def branch_at_checkpoint(rid: str, event_seq: int, data: BranchInput, member=Depends(actor)):
        room_for(rid, member, host=True)
        try:
            branch_id = store.branch_from_checkpoint(rid, member, event_seq, data.request_id)
        except KeyError:
            raise HTTPException(404, "找不到此战役的存档点。") from None
        except PermissionError:
            raise HTTPException(403, "只有主持者可以创建战役分支。") from None
        except ValueError as error:
            raise HTTPException(409, str(error)) from None
        return {"room_id": branch_id}

    @app.get("/api/rooms/{rid}/export")
    async def export(rid: str, member=Depends(actor)):
        room = room_for(rid, member, host=True)
        data = {
            k: v
            for k, v in room.items()
            if k
            not in (
                "members",
                "host",
                "invites",
                "requests",
                "read",
                "recaps",
                "dm_checkpoint",
                "tool_results",
                "story_power",
                "rest_vote",
                "companion_chat",
                "coc_checkpoint",
                "coc_result",
                "model_retries",
            )
        }
        data["format"] = "ai-gm-web-0.1"
        return Response(
            json.dumps(data, ensure_ascii=False, indent=2),
            media_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="campaign.json"'},
        )

    @app.get("/api/rooms/{rid}/stream")
    async def stream(rid: str, request: Request, member=Depends(actor)):
        room_for(rid, member)

        async def events():
            revision = -1
            while not await request.is_disconnected():
                if accounts.session(request.cookies.get(cookie_name)) != member:
                    return
                room = store.get("rooms", rid)
                if not room:
                    yield "event: deleted\ndata: {}\n\n"
                    return
                if member not in room["members"]:
                    return
                if room["revision"] != revision:
                    revision = room["revision"]
                    yield f'id: {revision}\ndata: {json.dumps({"revision": revision})}\n\n'
                else:
                    yield ": keepalive\n\n"
                await asyncio.sleep(1)

        return StreamingResponse(
            events(),
            media_type="text/event-stream",
            headers={"X-Accel-Buffering": "no"},
        )

    @app.get("/api/health")
    async def health():
        return {"ok": True, "version": "0.2.0", "battle_lab": bool(lab)}

    app.include_router(table_router(store, actor, room_for, engine))
    from .companion_chat import router as companion_chat_router

    app.include_router(companion_chat_router(store, actor, room_for, engine, accounts))
    app.include_router(dnd_router(store, actor, room_for, engine))
    app.include_router(knowledge_router(store, actor, room_for))
    from .inventory_api import router as inventory_router

    app.include_router(inventory_router(store, actor, room_for, engine))

    from .battle_api import router as battle_router

    app.include_router(battle_router(store, actor, room_for, engine, laboratory=lab))
    if not lab:
        from .combat_v2.api import router as combat_v2_router

        app.include_router(combat_v2_router(store, actor, room_for, engine))
    dist = ROOT / ("web/battle-dist" if lab else "web/dist")
    if dist.exists():
        portraits = ROOT / "assets/ai-girls/portraits"
        if portraits.is_dir():
            app.mount("/story-portraits", StaticFiles(directory=portraits), name="story-portraits")
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/")
        async def index():
            return FileResponse(dist / ("battle.html" if lab else "index.html"))

    return app


app = create_app()
