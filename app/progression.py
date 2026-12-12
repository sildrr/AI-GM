"""Source-deduplicated party XP and server-owned level confirmation gates."""

import copy
from . import dnd2024 as dnd, dnd_catalog as cat
from .store import emit, uid, now


def pending(room):
    return [
        c
        for c in room.get("characters", [])
        if c.get("dnd", {}).get("level_confirmation")
        or c.get("dnd", {}).get("rule_review")
        or c.get("dnd", {}).get("rule_growth_pending")
    ]


def require_ready(room):
    if pending(room):
        raise ValueError("请先由各角色确认升级内容，再继续推进")


def apply_xp(room, c, amount):
    if dnd.active(room) or c["dnd"].get("npc"):
        raise ValueError("经验与升级只能在战斗结束后结算给队员")
    if type(amount) is not int or not 1 <= amount <= 1000000:
        raise ValueError("XP奖励必须为1—1000000的整数")
    s = c["dnd"]
    if s["xp"] + amount > 10000000:
        raise ValueError("累计经验超出上限")
    if (
        s.get("rule_form")
        and s["level"] < 20
        and s["xp"] + amount >= cat.XP[s["level"]]
    ):
        from .rule_entities import end_form

        end_form(room, c)
        emit(room, "system", c["name"] + " 在升级前恢复原形态，按原角色属性结算成长。")
    s["xp"] += amount
    changes = []
    while s["level"] < 20 and s["xp"] >= cat.XP[s["level"]]:
        old_pb = s["proficiency"]
        s["level"] += 1
        s["hit_dice"] += 1
        gain = max(1, s["hit_die"] // 2 + 1 + dnd.modifier(s["abilities"]["con"]))
        c["max_hp"] += gain
        # Level growth is not healing or revival. Preserve zero HP and death state.
        if c["hp"] > 0:
            c["hp"] += gain
        oldslots = s["slots"]
        s["slots"] = dnd.slots(s["class_id"], s["level"], s.get("subclass"))
        for k, v in s["slots"].items():
            v["remaining"] = max(
                0,
                v["max"]
                - (
                    oldslots.get(k, {}).get("max", 0)
                    - oldslots.get(k, {}).get("remaining", 0)
                ),
            )
        dnd.refresh(c)
        changes.append(
            dict(
                level=s["level"],
                hp_gain=gain,
                proficiency_before=old_pb,
                proficiency_after=s["proficiency"],
                slots_before=copy.deepcopy(oldslots),
                slots_after=copy.deepcopy(s["slots"]),
            )
        )
    if changes:
        previous = s.get("level_confirmation") or {}
        s["level_confirmation"] = dict(
            id=uid(),
            from_level=previous.get("from_level", changes[0]["level"] - 1),
            to_level=s["level"],
            changes=previous.get("changes", []) + changes,
            notice="基础成长已结算。完成下方适用的职业、法术与专长选择后确认升级。",
        )
        emit(
            room,
            "level_up",
            f"{c['name']} 自动升至 {s['level']} 级，请确认升级内容后继续。",
            character_id=c["id"],
            level=s["level"],
        )
    emit(
        room,
        "experience",
        f"{c['name']} 获得 {amount} XP · 累计 {s['xp']} XP",
        character_id=c["id"],
        amount=amount,
    )
    return dict(
        actor_id=c["id"],
        xp=s["xp"],
        level=s["level"],
        leveled=bool(changes),
        waiting_for_confirmation=bool(s.get("level_confirmation")),
    )


def grant_experience(room, args, *, from_quest_terms=False):
    from .commerce import promised_reward
    from . import encounter_xp

    if room.get("ruleset") != dnd.RULESET:
        raise ValueError("经验奖励需要D&D规则角色卡")
    key, ref = encounter_xp.identity(room, args.get("source"))
    ledger = room.get("experience_ledger", {})
    if key in ledger:
        return copy.deepcopy(ledger[key]) | dict(duplicate=True)
    if ref:
        for previous in ledger.values():
            if previous.get("challenge_id") == ref:
                return copy.deepcopy(previous) | dict(duplicate=True)
    if not from_quest_terms and "xp_each" in promised_reward(room, args["source"]):
        raise ValueError("任务经验已登记，由服务器按约定发放")
    party = [c for c in room["characters"] if not c.get("dnd", {}).get("npc")]
    if not party:
        raise ValueError("没有可获得经验的队员")
    amount = encounter_xp.terms(room, args, ref, len(party))
    if isinstance(amount, dict):
        return amount
    if type(amount) is not int or not 1 <= amount <= 1000000:
        raise ValueError("xp_each为每名队员各获得的XP，必须是1—1000000的整数")
    reason = args.get("reason")
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
        raise ValueError("经验奖励需要有效原因（最多1000字）")
    # Validate the entire award before changing any character, even for direct callers.
    if dnd.active(room) or any(
        not c.get("dnd") or c["dnd"]["xp"] + amount > 10000000 for c in party
    ):
        raise ValueError("经验奖励需要战斗已结束、有效角色卡且累计XP未超出上限")
    recipients = [apply_xp(room, c, amount) for c in party]
    result = dict(
        source=copy.deepcopy(args["source"]),
        xp_each=amount,
        reason=reason.strip(),
        recipients=recipients,
        at=now(),
        waiting_for_confirmation=bool(pending(room)),
    )
    if ref:
        result["challenge_id"] = ref
        result["resolution"] = "combat" if args["source"]["type"] == "battle" else args["resolution"]
    room.setdefault("experience_ledger", {})[key] = copy.deepcopy(result)
    return result


def confirm(room, c, confirmation_id):
    if dnd.active(room):
        raise ValueError("战斗中不能确认升级")
    from . import character_rules

    if character_rules.requirements(c):
        raise ValueError("请先完成待办的成长选择，再确认升级")
    if c["dnd"].get("rule_review") == confirmation_id and not c["dnd"].get(
        "level_confirmation"
    ):
        c["dnd"].pop("rule_review")
        emit(
            room,
            "level_confirmed",
            f"{c['name']} 已确认详细规则选择。",
            character_id=c["id"],
        )
        return dict(confirmed=True, waiting_for_confirmation=bool(pending(room)))
    item = c["dnd"].get("level_confirmation")
    if not item or item["id"] != confirmation_id:
        raise ValueError("升级内容已变化或已经确认，请刷新后重试")
    c["dnd"].pop("level_confirmation")
    c["dnd"].pop("rule_review", None)
    c["dnd"]["last_level_confirmation"] = dict(
        id=item["id"], level=item["to_level"], at=now()
    )
    emit(
        room,
        "level_confirmed",
        f"{c['name']} 已确认 {item['to_level']} 级基础成长。",
        character_id=c["id"],
    )
    return dict(
        confirmed=True,
        level=c["dnd"]["level"],
        waiting_for_confirmation=bool(pending(room)),
    )


def restore_state(fresh, source):
    from . import encounter_xp

    encounter_xp.restore(fresh, source)
    seen = set()
    ledger = source.get("experience_ledger", {})
    if not isinstance(ledger, dict) or len(ledger) > 10000:
        raise ValueError("经验奖励记录无效")
    for key, entry in ledger.items():
        src = entry["source"]
        assert (
            src["type"] in ("battle", "quest", "encounter", "milestone")
            and isinstance(src["id"], str)
            and 1 <= len(src["id"]) <= 100
        )
        if src["type"] in ("encounter", "milestone"):
            assert entry.get("challenge_id") == src["id"]
        if "challenge_id" in entry:
            ref = entry["challenge_id"]
            assert src["type"] != "quest" and ref not in seen
            seen.add(ref)
            if src["type"] == "battle":
                encounter_xp.challenge(fresh, ref)
            else:
                encounter_xp.identity(fresh, src)
        assert key == src["type"] + ":" + src["id"]
        assert type(entry["xp_each"]) is int and 1 <= entry["xp_each"] <= 1000000
        assert isinstance(entry["reason"], str) and len(entry["reason"]) <= 1000
        assert isinstance(entry["recipients"], list) and len(entry["recipients"]) <= 8
        for r in entry["recipients"]:
            assert (
                isinstance(r["actor_id"], str)
                and type(r["xp"]) is int
                and 0 <= r["xp"] <= 10000000
            )
            assert type(r["level"]) is int and 1 <= r["level"] <= 20
    for c in fresh["characters"]:
        s = c.get("dnd", {})
        item = s.get("level_confirmation")
        if item is None:
            continue
        assert (
            isinstance(item, dict)
            and isinstance(item["id"], str)
            and 1 <= len(item["id"]) <= 100
        )
        assert type(item["from_level"]) is int and type(item["to_level"]) is int
        assert 1 <= item["from_level"] < item["to_level"] == s["level"] <= 20
        assert isinstance(item["notice"], str) and len(item["notice"]) <= 1000
        assert (
            isinstance(item["changes"], list)
            and len(item["changes"]) == item["to_level"] - item["from_level"]
        )
        for lv, change in enumerate(item["changes"], item["from_level"] + 1):
            assert (
                change["level"] == lv
                and type(change["hp_gain"]) is int
                and 1 <= change["hp_gain"] <= 100
            )
            for field in ("proficiency_before", "proficiency_after"):
                assert type(change[field]) is int and 2 <= change[field] <= 6
            for field in ("slots_before", "slots_after"):
                assert isinstance(change[field], dict)
                for key, slot in change[field].items():
                    assert (
                        key in map(str, range(1, 10))
                        and type(slot["max"]) is int
                        and type(slot["remaining"]) is int
                    )
                    assert 0 <= slot["remaining"] <= slot["max"] <= 20
    fresh["experience_ledger"] = copy.deepcopy(ledger)
