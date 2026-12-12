"""Permission boundary for reference lookup, character sheets and game commands."""

import copy
import hashlib
import json
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ConfigDict
from . import dnd2024 as dnd, dnd_catalog as cat
from .store import emit, uid
from . import session_flow, tactical, progression, character_rules, feat_choices, rules_content


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: str = Field(min_length=8, max_length=100)
    command: dict


class DecisionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: str = Field(min_length=8, max_length=100)
    window_id: str = Field(max_length=300)
    expected_revision: int = Field(ge=0)
    control_version: int = Field(ge=0)
    choice: str = Field(max_length=80)
    selections: list[dict] = Field(default_factory=list, max_length=32)


# Combat advancement, resource grants and world changes are DM decisions.
HOST_ONLY = {
    "set_wind",
    "register_psionic_object",
    "request_check",
    "cancel_check",
    "confirm_party",
    "start_combat",
    "next_turn",
    "end_combat",
    "damage",
    "heal",
    "condition",
    "rest",
    "wait",
    "xp",
    "exhaustion",
    "inspiration",
    "equipment",
    "prepare",
    "approve_spell",
    "inventory",
    "attune",
    "apply_ruling",
    "task_observe",
}
PLAYER_OPS = {
    "resolve_check",
    "check",
    "attack",
    "cast",
    "death_save",
    "configure",
    "finish_character_creation",
    "level_up",
    "confirm_level_up",
    "enable_detailed_rules",
    "select_rule_choice",
    "select_feat_choices",
    "select_class_training",
    "craft_feat_poison",
    "cook_feat_treats",
    "replace_fighting_style",
    "select_weapon_masteries",
    "select_battle_master_training",
    "select_eldritch_knight_training",
    "select_executor_choice",
    "feature",
    "rule",
    "confirm_rule_growth",
    "task_release",
    "task_cancel",
    "task_maintain",
    "command_entity",
    "dismiss_entity",
    "dismiss_form",
    "inspiration_reroll",
    "action",
    "unarmed",
    "roll_abilities",
    "move",
    "end_turn",
    "reaction",
    "stabilize",
    "door",
    "use_item",
}


def router(store, actor, room_for, engine):
    r = APIRouter()

    @r.post("/api/rooms/{rid}/rules/decision")
    async def decide(rid: str, data: DecisionInput, member=Depends(actor)):
        room_for(rid, member)
        from . import rule_decisions

        try:
            with store.edit(rid) as room:
                key = member + ":decision:" + data.request_id
                fingerprint = hashlib.sha256(
                    data.model_dump_json().encode()
                ).hexdigest()
                cached = (
                    room.get("rule_runtime", {}).get("decision_requests", {}).get(key)
                )
                if cached:
                    if cached["fingerprint"] != fingerprint:
                        raise ValueError("请求编号已用于其他选择")
                    return cached["result"]
                if room["busy"] or room["paused"]:
                    raise HTTPException(409, "请先等待当前任务结束或恢复游戏")
                waiting = rule_decisions.pending(room)
                result = rule_decisions.answer(room, member, data.model_dump())
                if waiting and waiting["command"]["op"] == "resolve_story_check":
                    room["error"] = ""
                room.setdefault("rule_runtime", {}).setdefault("decision_requests", {})[
                    key
                ] = dict(fingerprint=fingerprint, result=result)
                continuation = engine.reserve_check_continuation(room)
            if continuation:
                engine.launch(rid, continuation)
            else:
                engine.battles.kick(rid)
            return result
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from None
        except (ValueError, TypeError, KeyError) as exc:
            raise HTTPException(400, str(exc)[:300]) from None

    @r.get("/api/dnd/executor")
    async def executor(member=Depends(actor)):
        from .rule_library import library, CORE_STEPS, MECHANICS

        from .rule_capabilities import capabilities

        lib = library()
        return dict(
            capabilities=capabilities(),
            schema_version="0.2.0",
            digest=lib.digest,
            steps=sorted(CORE_STEPS | {"grant_restricted_budget"}),
            mechanisms=sorted(MECHANICS),
            definitions=list(lib.status.values()),
        )

    @r.get("/api/dnd/executor/{identifier}")
    async def executor_entry(identifier: str, member=Depends(actor)):
        from .rule_library import library

        lib = library()
        if identifier not in lib.definitions:
            raise HTTPException(404, "规则模板不存在")
        return dict(
            status=lib.status[identifier],
            authoring=lib.documents[identifier],
            definition=lib.definitions[identifier].model_dump(mode="json"),
            resources=[v.model_dump(mode="json") for v in lib.pack.resources],
        )

    @r.get("/api/dnd/catalog")
    async def catalog(member=Depends(actor)):
        backgrounds = {}
        for key, background in cat.BACKGROUNDS.items():
            feat_id = character_rules.background_feat({"background": key})
            name = rules_content.entries().get(feat_id, {}).get("name")
            if name and feat_id == "feat:magic-initiate":
                spell_class = feat_choices.background_magic({"background": key})
                if spell_class in cat.CLASSES:
                    name = f"{name}（{cat.CLASSES[spell_class]['name']}）"
            backgrounds[key] = {**background, "feat_name": name}
        return dict(
            ruleset="2024",
            srd="5.2.1",
            sections=cat.reference()["sections"],
            classes=cat.CLASSES,
            species=cat.SPECIES,
            backgrounds=backgrounds,
            abilities=cat.ABILITIES,
            skills={k: {"ability": v[0], "name": v[1]} for k, v in cat.SKILLS.items()},
            weapons=cat.WEAPONS,
            armor=cat.ARMOR,
            conditions=cat.CONDITION_NAMES,
            spells=[
                {k: v for k, v in s.items() if k not in {"text", "text_zh"}}
                for s in cat.spells()
            ],
            attribution=cat.ATTRIBUTION,
            page_count=len(cat.reference()["pages"]),
        )

    @r.get("/api/dnd/content")
    async def content(
        kind: str = "",
        q: str = Query(default="", max_length=200),
        class_id: str = "",
        offset: int = Query(default=0, ge=0),
        member=Depends(actor),
    ):
        found = rules_content.find(kind, q, class_id)
        return dict(
            items=[rules_content.summary(e) for e in found[offset : offset + 50]],
            total=len(found),
            report=rules_content.data()["report"],
        )

    @r.get("/api/dnd/content/{identifier}")
    async def content_entry(identifier: str, member=Depends(actor)):
        try:
            return rules_content.get(identifier)
        except ValueError as exc:
            raise HTTPException(404, str(exc))

    @r.get("/api/dnd/reference")
    async def reference(
        q: str = Query(default="", max_length=200),
        section: str = "",
        member=Depends(actor),
    ):
        return {"results": cat.search(q, section, 24), "source": "SRD 5.2.1"}

    @r.get("/api/dnd/reference/{page}")
    async def page(page: int, member=Depends(actor)):
        if not 1 <= page <= len(cat.reference()["pages"]):
            raise HTTPException(404, "规则页不存在")
        return cat.reference()["pages"][page - 1]

    @r.get("/api/dnd/source")
    async def source(member=Depends(actor)):
        return FileResponse(
            cat.ROOT / "SRD_CC_v5.2.1.pdf", media_type="application/pdf"
        )

    @r.get("/api/dnd/spells/{spell_id}")
    async def spell(spell_id: str, member=Depends(actor)):
        result = next((s for s in cat.spells() if s["id"] == spell_id), None)
        if not result:
            raise HTTPException(404, "未找到法术")
        return result

    @r.post("/api/rooms/{rid}/dnd/ai-turn")
    async def ai_turn(rid: str, member=Depends(actor)):
        room_for(rid, member, host=True)
        with store.edit(rid) as room:
            if tactical.enabled(room):
                raise HTTPException(
                    409, "地图战斗由服务器自动调度，请使用实验室继续入口"
                )
            if room["busy"] or room["paused"] or not dnd.active(room):
                raise HTTPException(409, "请确认战斗进行中且没有其他任务")
            c = dnd.actor(room, room["combat"]["order"][room["combat"]["index"]])
            if c.get("mode") != "ai":
                raise HTTPException(409, "当前是玩家角色回合，请等待所属玩家行动")
            room["busy"] = True
            room["error"] = ""
            room["run_id"] = uid()
            room["activity"] = c["name"] + " 正在决定战斗行动"
            run = room["run_id"]
        engine.launch_combat(rid, run)
        return {"ok": True}

    @r.post("/api/rooms/{rid}/dnd/upgrade")
    async def upgrade(rid: str, member=Depends(actor)):
        room_for(rid, member, host=True)
        with store.edit(rid) as room:
            if room.get("ruleset") in {"coc7", "freeform"}:
                raise HTTPException(409, "只能升级旧版 D&D 战役")
            if room["busy"] or dnd.active(room):
                raise HTTPException(409, "请先结束生成和战斗，再升级规则")
            if room.get("ruleset") == dnd.RULESET:
                return {"ok": True, "already_enabled": True}
            # Preserve old HP, identities, narrative and existing conditions.
            for c in room["characters"]:
                dnd.initialize(c, preserve_hp=True)
            room["ruleset"] = dnd.RULESET
            room["rules_version"] = "5.2.1"
            room.pop("dm_checkpoint", None)
            emit(
                room,
                "system",
                "已启用 D&D 2024 / SRD 5.2.1。保留现有HP与故事记录；请在角色规则卡核对职业、属性和装备。",
            )
        return {"ok": True}

    @r.post("/api/rooms/{rid}/dnd/command")
    async def command(rid: str, data: Command, member=Depends(actor)):
        if room_for(rid, member).get("ruleset") in {"coc7", "freeform"}:
            raise HTTPException(404, "此战役未启用 D&D 规则")
        continuation = None
        try:
            with store.edit(rid) as room:
                key = member + ":dnd:" + data.request_id
                fingerprint = hashlib.sha256(
                    json.dumps(
                        data.command, sort_keys=True, separators=(",", ":")
                    ).encode()
                ).hexdigest()
                fingerprints = room.get("rule_runtime", {}).get("api_fingerprints", {})
                if key in fingerprints and fingerprints[key] != fingerprint:
                    raise ValueError("同一请求编号不能提交不同的规则指令")
                if key in room["requests"]:
                    return room["requests"][key]
                from .rule_decisions import require_clear

                require_clear(room)
                if room["busy"] or room["paused"]:
                    raise HTTPException(409, "请等待DM处理结束并恢复游戏后操作")
                cmd = copy.deepcopy(data.command)
                for internal in list(cmd):
                    if internal.startswith("_"):
                        cmd.pop(internal)
                cmd["_request_cache_key"] = key
                op = cmd.get("op")
                from .combat_v2.party import active as combat_v2_active

                if combat_v2_active(room):
                    raise HTTPException(409, "新版战斗中请使用新版战斗结算")
                power = room.get("story_power")
                if room.get("rest_vote") or (power and not (
                    op == "resolve_check" and power["status"] == "checking"
                    and (session_flow.find_check(room, cmd.get("check_id")) or {}).get("power_id") == power["id"]
                )):
                    raise HTTPException(409, "请先完成休息投票或剧情能力裁定")
                if not room.get("battle_lab") and (
                    op == "rest" or (op == "prepare" and (not room.get("party_setup") or room.get("party_confirmed")))
                ):
                    raise HTTPException(409, "请从主界面发起队伍休息并在休息后准备法术")
                if op == "cast" and not room.get("battle_lab") and not dnd.active(room):
                    raise HTTPException(409, "剧情法术请在主界面选择并提交用法")
                if op == "rule":
                    if not isinstance(cmd.get("intent"), dict):
                        raise ValueError("缺少规则意图")
                    cmd["intent"]["request_id"] = data.request_id
                    if cmd["intent"].get("actor_id") != cmd.get("actor_id"):
                        raise ValueError("意图角色与操作角色不一致")
                if progression.pending(room) and op not in {
                    "finish_character_creation",
                    "confirm_level_up",
                    "confirm_rule_growth",
                    "xp",
                    "select_rule_choice",
                    "select_feat_choices",
                    "select_class_training",
                    "replace_fighting_style",
                    "select_weapon_masteries",
                    "select_battle_master_training",
                    "select_eldritch_knight_training",
                    "select_executor_choice",
                    "enable_detailed_rules",
                } and not (
                    op in {"configure", "roll_abilities"}
                    and cmd.get("actor_id") in room.get("character_creation_ids", [])
                ):
                    raise HTTPException(409, "请先由各角色确认升级内容")
                if (
                    room.get("party_setup")
                    and not room.get("party_confirmed")
                    and op
                    not in {
                        "configure",
                        "finish_character_creation",
                        "roll_abilities",
                        "equipment",
                        "prepare",
                        "confirm_party",
                        "confirm_level_up",
                        "confirm_rule_growth",
                        "select_rule_choice",
                        "select_feat_choices",
                        "select_class_training",
                        "replace_fighting_style",
                        "select_weapon_masteries",
                        "select_battle_master_training",
                        "select_eldritch_knight_training",
                        "select_executor_choice",
                        "enable_detailed_rules",
                    }
                ):
                    raise HTTPException(409, "请先完成角色创建并确认队伍")
                host = room["host"] == member
                preparing_equipment = (
                    op == "equipment"
                    and room.get("party_setup")
                    and not room.get("party_confirmed")
                )
                if op in HOST_ONLY and not preparing_equipment:
                    if not host:
                        raise HTTPException(403, "此操作需要主持者裁定")
                elif op in PLAYER_OPS or preparing_equipment:
                    if op == "resolve_check":
                        pending = next(
                            (
                                item
                                for item in room.get("pending_checks", [])
                                if item["id"] == cmd.get("check_id")
                            ),
                            None,
                        )
                        if not pending:
                            raise ValueError("检定已完成或不存在")
                        cmd["actor_id"] = pending["actor_id"]
                    c = dnd.actor(room, cmd.get("actor_id"))
                    if c.get("owner") != member and not (
                        host and (c.get("owner") is None or c.get("dnd", {}).get("npc"))
                    ):
                        raise HTTPException(403, "只能操作你绑定的角色")
                    if (
                        op
                        not in {
                            "finish_character_creation",
                            "confirm_level_up",
                            "confirm_rule_growth",
                            "select_rule_choice",
                            "select_feat_choices",
                            "select_class_training",
                            "replace_fighting_style",
                            "select_weapon_masteries",
                            "select_battle_master_training",
                            "select_eldritch_knight_training",
                            "select_executor_choice",
                            "enable_detailed_rules",
                        }
                        and c.get("mode") == "ai"
                        and not (host and c.get("owner") is None)
                    ):
                        raise HTTPException(409, "请先取得角色的真人控制权")
                    if op == "check" and cmd.get("kind", "check") not in (
                        "check",
                        "save",
                    ):
                        raise ValueError("检定类型无效")
                else:
                    raise ValueError("未知规则操作")
                if op == "prepare" and not room.get("battle_lab"):
                    from .character_loadout import learned

                    sheet = dnd.actor(room, cmd.get("actor_id"))["dnd"]
                    if sheet.get("detailed_rules"):
                        raise ValueError("请在角色创建、成长或队伍休息中准备法术")
                    initial_known = learned(sheet)
                else:
                    initial_known = None
                if op == "register_psionic_object":
                    from .psionic_powers import register_object

                    result = register_object(room, cmd)
                elif op == "approve_spell":
                    from .eldritch_spellcasting import eligible

                    c = dnd.actor(room, cmd.get("actor_id"))
                    if eligible(c):
                        raise ValueError("请在职业成长面板按升级额度选择奥法骑士法术")
                    spell = next(
                        (sp for sp in cat.spells() if sp["id"] == cmd.get("spell_id")),
                        None,
                    )
                    reason = cmd.get("reason", "")
                    if (
                        dnd.active(room)
                        or not spell
                        or not isinstance(reason, str)
                        or not 5 <= len(reason) <= 1000
                    ):
                        raise ValueError(
                            "请在非战斗阶段选择法术，并填写至少5字的获得来源及职业列表核验理由"
                        )
                    if (
                        spell["level"] > max(map(int, c["dnd"]["slots"]), default=0)
                        or not c["dnd"]["spellcasting"]
                    ):
                        raise ValueError("尚未获得该环阶的施法能力")
                    if (
                        spell.get("classes_verified")
                        and c["dnd"]["class_id"] not in spell["classes"]
                    ):
                        raise ValueError("此法术不在该职业已核验列表")
                    from . import character_loadout
                    if room.get("battle_lab"):
                        if spell["id"] in c["dnd"]["prepared"] or len(c["dnd"]["prepared"]) >= 50:
                            raise ValueError("已准备该法术或准备列表已满")
                        c["dnd"]["prepared"].append(spell["id"])
                    else:
                        if spell["id"] in character_loadout.learned(c["dnd"]):
                            raise ValueError("该角色已学会此法术")
                        character_loadout.learn(c, [spell["id"]], dm_verified=True)
                    c["dnd"].setdefault("spell_acquisitions", []).append(
                        dict(
                            spell_id=spell["id"],
                            reason=reason,
                            source=spell.get("rules_source"),
                            approved_by=member,
                        )
                    )
                    emit(
                        room,
                        "rules",
                        f"{c['name']} 已学习{spell.get('name_zh') or spell['name']}；主持者已核验来源和职业列表。",
                        spell_id=spell["id"],
                    )
                    result = dict(
                        prepared=c["dnd"]["prepared"],
                        effects_status=(
                            "automatic"
                            if spell["id"] in tactical.SUPPORTED_SPELLS
                            else "dm_ruling"
                        ),
                    )
                elif op == "enable_detailed_rules":
                    result = character_rules.enable(room, c)
                elif op == "select_executor_choice":
                    from .rule_passives import select as select_passive

                    result = select_passive(room, c, cmd)
                elif op == "select_battle_master_training":
                    from .battle_maneuvers import select_training

                    result = select_training(room, c, cmd)
                elif op == "select_eldritch_knight_training":
                    from .eldritch_spellcasting import select_training

                    result = select_training(room, c, cmd)
                elif op == "select_weapon_masteries":
                    result = character_rules.select_masteries(room, c, cmd)
                elif op == "replace_fighting_style":
                    result = character_rules.replace_style(room, c, cmd)
                elif op == "select_rule_choice":
                    result = character_rules.select(room, c, cmd)
                elif op == "select_class_training":
                    from .character_training import select as select_training

                    result = select_training(room, c, cmd)
                elif op == "finish_character_creation":
                    result = character_rules.finish_creation(room, c)
                elif op == "select_feat_choices":
                    from .feat_choices import reselect

                    result = reselect(room, c, cmd)
                elif op == "craft_feat_poison":
                    from .feat_choices import craft_poison

                    result = craft_poison(room, c)
                elif op == "cook_feat_treats":
                    from .feat_choices import cook

                    result = cook(room, c)
                elif op == "request_check":
                    result = session_flow.request_check(room, cmd)
                elif op == "resolve_check":
                    result = session_flow.resolve_check(room, cmd.get("check_id"))
                elif op == "cancel_check":
                    result = session_flow.cancel_check(room, cmd.get("check_id"))
                elif op == "confirm_party":
                    if not room.get("party_setup") or any(
                        not character.get("dnd", {}).get("configured")
                        or character["dnd"].get("creation_training")
                        for character in room["characters"]
                    ):
                        raise ValueError("请先完成所有队伍角色的创建")
                    room["party_confirmed"] = True
                    emit(room, "system", "队伍已确认，可以生成冒险开场。")
                    result = dict(confirmed=True)
                elif op == "check":
                    raise HTTPException(403, "检定由DM发起，请响应待完成检定")
                else:
                    result = dnd.execute(room, cmd)
                if initial_known is not None:
                    sheet = dnd.actor(room, cmd.get("actor_id"))["dnd"]
                    sheet["known_spells"] = sorted(initial_known | set(sheet["prepared"]))

                room["requests"][key] = result
                if op in {"resolve_check", "cancel_check"}:
                    continuation = engine.reserve_check_continuation(room)
                if op == "rule":
                    room.setdefault("rule_runtime", {}).setdefault(
                        "api_fingerprints", {}
                    )[key] = fingerprint
            if continuation:
                engine.launch(rid, continuation)
            else:
                engine.battles.kick(rid)
            return result
        except (ValueError, TypeError, KeyError, IndexError) as exc:
            raise HTTPException(400, str(exc)[:300] or "规则参数无效") from None

    return r
