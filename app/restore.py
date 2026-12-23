"""Import only game data from a versioned export; never restore credentials or sessions."""

import copy
from fastapi import HTTPException
from .store import uid, now, emit
from . import dnd2024 as dnd
from . import knowledge
from . import session_flow, story_focus, story_memory
from . import world_clock


def restore_bundle(bundle, name, member, profile):
    if bundle.get("format") != "ai-gm-web-0.1":
        raise HTTPException(400, "不支持的存档格式。请选择本应用导出的 JSON。")
    try:
        room = copy.deepcopy(bundle)
        chars = room["characters"]
        if not isinstance(chars, list) or not 1 <= len(chars) <= 8:
            raise ValueError()
        for c in chars:
            assert isinstance(c["id"], str) and isinstance(c["name"], str)
            assert isinstance(c["role"], str) and isinstance(c["persona"], str)
            assert (
                type(c["hp"]) is int
                and type(c["max_hp"]) is int
                and 0 <= c["hp"] <= c["max_hp"] <= 10000
            )
            assert type(c["ac"]) is int and 1 <= c["ac"] <= 100
            assert isinstance(c["conditions"], list) and all(
                isinstance(x, str) for x in c["conditions"]
            )
            assert c["mode"] in ("human", "ai") and isinstance(
                c.get("handoff", ""), str
            )
            c.update(owner=member, profile_id=profile, control_version=0, dex_mod=2)
            c.pop("can_control", None)
            if c.get("dnd"):
                dnd.validate_sheet(c)
        personal = next((c for c in chars if c["mode"] == "human"), chars[0])
        for c in chars:
            if c["id"] != personal["id"]:
                c["owner"], c["mode"] = None, "ai"
        assert len({c["id"] for c in chars}) == len(chars)
        assert isinstance(room["premise"], str) and isinstance(
            room.get("gm_notes", ""), str
        )
        assert type(room["round"]) is int and room["round"] >= 1
        events = room["events"]
        assert isinstance(events, list) and len(events) <= 50000
        for i, e in enumerate(events):
            assert all(
                isinstance(e[k], str)
                for k in ("text", "kind", "actor", "at", "audience")
            )
            assert e["seq"] == i + 1
            if e["audience"] not in ("public", "gm") and not e["audience"].startswith(
                "character:"
            ):
                e["audience"] = member
        # Build a clean envelope rather than trusting exported scheduler or permission fields.
        fresh = {k: room[k] for k in ("premise", "characters", "events", "round")}
        fresh.update(
            id=uid(),
            name=name,
            gm_notes=room.get("gm_notes", ""),
            dm_profile=profile,
            host=member,
            members=[member],
            invites={},
            requests={},
            read={},
            recaps={},
            revision=0,
            busy=False,
            paused=False,
            error="",
            activity="",
            run_id=None,
            created_at=now(),
            initiative=[],
        )
        if room.get("adventure"):
            selection = room["adventure"]
            item = knowledge.collection(selection["collection_id"])
            if (
                not item
                or not knowledge.adventure_matches(item, room.get("ruleset"))
                or not knowledge.document(selection["opening_document"], [item["id"]])
            ):
                raise ValueError("模组资料不可用")
            fresh["adventure"] = dict(
                collection_id=item["id"],
                title=item["title"],
                edition=item["edition"],
                opening_document=selection["opening_document"],
            )
        if room.get("ruleset") == dnd.RULESET:
            fresh["ruleset"] = dnd.RULESET
            fresh["rules_version"] = "5.2.1"
            level = room.get("starting_level", 1)
            if type(level) is not int or not 1 <= level <= 20:
                raise ValueError("战役起始等级无效")
            fresh["starting_level"] = level
            from . import battle_memory
            story_memory.restore(fresh, room.get("story_memory", {}))
            battle_memory.restore(fresh, room.get("battle_memories", {}))
            if focus := room.get("story_focus"):
                if not isinstance(focus, dict) or focus.get("round") != fresh["round"]:
                    raise ValueError("叙事行动焦点无效")
                identifiers = focus.get("actor_ids")
                if not isinstance(identifiers, list) or len(identifiers) > 8 or not all(isinstance(key, str) for key in identifiers):
                    raise ValueError("叙事行动焦点无效")
                if len(set(identifiers)) != len(identifiers) or set(identifiers) - {c["id"] for c in chars}:
                    raise ValueError("叙事行动焦点无效")
                eligible = story_focus.active_ids(fresh)
                story_focus.set_current(fresh, [key for key in identifiers if key in eligible])
            fresh["elapsed_hours"] = max(0, float(room.get("elapsed_hours", 0)))
            from . import character_loadout, party_rest

            count = room.get("short_rest_count", 0)
            epoch = room.get("rest_epoch")
            if type(count) is not int or not 0 <= count <= party_rest.SHORT_LIMIT or (
                epoch is not None and (not isinstance(epoch, str) or not 1 <= len(epoch) <= 100)
            ):
                raise ValueError("休息记录无效")
            fresh["short_rest_count"] = count
            if epoch:
                fresh["rest_epoch"] = epoch
            for c in fresh["characters"]:
                sheet = c["dnd"]
                character_loadout.validate(sheet)
                if (not epoch or sheet.get("rest_preparation") != epoch or sheet.get("rest_preparation_kind") not in party_rest.HOURS):
                    sheet.pop("rest_preparation", None)
                    sheet.pop("rest_preparation_kind", None)
                    sheet.pop("rest_preparation_confirmed", None)
            for c in fresh["characters"]:
                dnd.validate_sheet(c)
                if c["dnd"].get("creation_training") and c["dnd"]["level"] != level:
                    raise ValueError("建卡等级与战役起始等级不一致")
            creation_ids = room.get("character_creation_ids", [])
            assert isinstance(creation_ids, list) and len(creation_ids) <= 8
            assert all(
                identifier
                in {
                    character["id"]
                    for character in fresh["characters"]
                    if not character["dnd"]["configured"] or character["dnd"].get("creation_training")
                }
                for identifier in creation_ids
            )
            fresh["character_creation_ids"] = list(dict.fromkeys([
                *creation_ids,
                *(character["id"] for character in fresh["characters"]
                  if character["dnd"].get("creation_training")),
            ]))
            if room.get("party_setup"):
                assert type(room.get("party_confirmed")) is bool
                fresh["party_setup"] = True
                fresh["party_confirmed"] = room["party_confirmed"]
                if fresh["party_confirmed"]:
                    assert all(
                        character["dnd"]["configured"]
                        for character in fresh["characters"]
                    )
            pending = room.get("pending_checks", [])
            assert isinstance(pending, list) and len(pending) <= 12
            validation_room = copy.deepcopy(fresh)
            for check in pending:
                assert isinstance(check["id"], str) and 1 <= len(check["id"]) <= 100
                assert check["actor_id"] == check["command"]["actor_id"]
                scene_round = check.get("scene_round")
                if scene_round is not None:
                    assert type(scene_round) is int and scene_round == fresh["round"]
                session_flow.request_check(validation_room, check["command"], scene_round=scene_round)
                validation_room["pending_checks"][-1]["id"] = check["id"]
            if pending:
                fresh["pending_checks"] = validation_room["pending_checks"]
            from .rule_entities import restore_state as restore_rule_state

            restore_rule_state(fresh, room, member, profile)
            combat = room.get("combat")
            if combat and combat.get("kernel"):
                from .combat_v2.session import restore as restore_combat_v2

                restore_combat_v2(fresh, room)
            elif combat:
                assert (
                    isinstance(combat, dict)
                    and isinstance(combat.get("enemies"), list)
                    and len(combat["enemies"]) <= 12
                )
                for enemy in combat["enemies"]:
                    assert isinstance(enemy["id"], str) and isinstance(
                        enemy["name"], str
                    )
                    assert (
                        type(enemy["hp"]) is int
                        and type(enemy["max_hp"]) is int
                        and 0 <= enemy["hp"] <= enemy["max_hp"] <= 10000
                    )
                    assert type(enemy["ac"]) is int and 1 <= enemy["ac"] <= 30
                    dnd.validate_sheet(enemy)
                    assert enemy["dnd"].get("npc") is True
                    enemy["owner"] = None
                    enemy["mode"] = "ai"
                ids = {
                    c["id"]
                    for c in fresh["characters"]
                    + combat["enemies"]
                    + fresh.get("rule_runtime", {}).get("entities", [])
                }
                assert len(ids) == len(fresh["characters"]) + len(
                    combat["enemies"]
                ) + len(fresh.get("rule_runtime", {}).get("entities", []))
                assert (
                    isinstance(combat["order"], list)
                    and len(combat["order"]) == len(set(combat["order"]))
                    and set(combat["order"]) == ids
                )
                assert type(combat["index"]) is int and 0 <= combat["index"] < len(
                    combat["order"]
                )
                assert (
                    type(combat["round"]) is int
                    and combat["round"] >= 1
                    and type(combat["serial"]) is int
                    and combat["serial"] >= 1
                )
                assert (
                    isinstance(combat["budgets"], dict)
                    and set(combat["budgets"]) == ids
                )
                assert all(
                    type(b.get(k)) is int and 0 <= b[k] <= 10000
                    for b in combat["budgets"].values()
                    for k in ("action", "bonus", "reaction", "attacks", "movement")
                )
                assert all(
                    type(b.get("nonmagic_actions", 0)) is int
                    and 0 <= b.get("nonmagic_actions", 0) <= 1
                    for b in combat["budgets"].values()
                )
                if combat.get("map"):
                    from . import battlefield as grid

                    combat["map"] = grid.validate(combat["map"])
                    assert (
                        isinstance(combat.get("encounter_id"), str)
                        and len(combat["encounter_id"]) <= 100
                    )
                    assert set(combat.get("positions", {})) == ids
                    occupied = set()
                    living_ids = {
                        c["id"]
                        for c in fresh["characters"]
                        + combat["enemies"]
                        + fresh.get("rule_runtime", {}).get("entities", [])
                        if c["hp"] > 0
                    }
                    for key, position in combat["positions"].items():
                        position = grid.point(position, combat["map"])
                        if key in living_ids:
                            assert grid.standable(combat["map"], position, occupying=True)
                            assert (position["x"], position["y"]) not in occupied
                            occupied.add((position["x"], position["y"]))
                        combat["positions"][key] = position
                    pending = combat.get("reaction")
                    if pending:
                        assert (
                            pending["reactor"] in ids
                            and pending["mover"] in ids
                            and pending["reactor"] != pending["mover"]
                        )
                        assert pending["mover"] == combat["order"][combat["index"]]
                        assert (
                            pending["turn_id"]
                            == f"{combat['encounter_id']}:{combat['serial']}"
                        )
                        assert (
                            isinstance(pending["id"], str) and len(pending["id"]) <= 100
                        )
                        assert (
                            isinstance(pending["offered"], list)
                            and set(pending["offered"]) <= ids
                        )
                        pending["destination"] = grid.point(
                            pending["destination"], combat["map"]
                        )
                    from . import battle_objectives

                    combat["end_conditions"] = battle_objectives.validate(
                        combat.get("end_conditions", []), ids
                    )
                    if combat.get("end_reason") is not None:
                        reason = combat["end_reason"]
                        assert (
                            isinstance(reason, dict)
                            and reason.get("type") == "condition"
                        )
                        rule = battle_objectives.validate([reason["condition"]], ids)[0]
                        assert rule in combat["end_conditions"]
                        assert (
                            combat.get("outcome") == rule["outcome"]
                            and combat.get("active") is False
                        )
                        assert (
                            type(reason["round"]) is int
                            and 1 <= reason["round"] <= combat["round"]
                        )
                        assert (
                            type(reason["completed_rounds"]) is int
                            and reason["completed_rounds"] == reason["round"] - 1
                        )
                        combat["end_reason"] = dict(
                            type="condition",
                            condition=rule,
                            round=reason["round"],
                            completed_rounds=reason["completed_rounds"],
                        )
                    combat["story_status"] = (
                        combat.get("story_status")
                        if combat.get("story_status") in {"pending", "running", "done"}
                        else "pending"
                    )
                fresh["combat"] = combat
                fresh["initiative"] = [
                    x for x in room.get("initiative", []) if x.get("id") in ids
                ]
        if fresh.get("ruleset") == dnd.RULESET:
            from . import commerce, progression, character_rules

            from .story_rulings import restore as restore_story

            restore_story(fresh, room)
            from .scene_illusions import restore as restore_illusions

            restore_illusions(fresh, room)
            commerce.restore_state(fresh, room)
            from .rule_auxiliary import restore_state as restore_auxiliary

            restore_auxiliary(fresh, room)
            from .rule_world import restore_state as restore_world

            restore_world(fresh, room)
            from .rule_state_validation import restore as validate_rule_state

            from .psionic_powers import restore_objects

            restore_objects(fresh, room)
            validate_rule_state(fresh)
            progression.restore_state(fresh, room)
            for character in fresh["characters"]:
                character_rules.validate(character)
        elif room.get("ruleset") == "coc7":
            from . import coc7

            coc7.restore(fresh, room)
        elif room.get("ruleset") == "freeform":
            fresh["ruleset"] = "freeform"
        emit(
            fresh,
            "system",
            "已从导出存档恢复。模型配置已映射到本次选择，保留一位个人角色，其余作为待邀请的 AI 同行者。",
        )
        if world_clock.supported(fresh) and "world_clock_offset" in room:
            offset = room["world_clock_offset"]
            if type(offset) is not int or not 0 <= world_clock.elapsed_seconds(fresh) + offset < world_clock.MAX_DAY * world_clock.DAY_SECONDS:
                raise ValueError("世界时钟校准值无效")
            fresh["world_clock_offset"] = offset
        return fresh
    except (AssertionError, KeyError, TypeError, ValueError):
        raise HTTPException(400, "存档结构不完整或字段无效，无法恢复。") from None
