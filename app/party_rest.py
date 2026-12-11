"""Unanimous party rest, with one clock advance and a shared short-rest cap."""

from math import ceil

from . import character_loadout, dnd2024 as dnd, party_resources, progression, rules
from .store import emit, uid

SHORT_LIMIT = 2
HOURS = {"short": 1, "long": 8}
LABEL = {"short": "短休", "long": "长休"}


def roster(room):
    voters = {}
    for c in room["characters"]:
        owner = c.get("owner")
        if owner and owner in room["members"] and c.get("dnd"):
            voters.setdefault(owner, []).append(c)
    return voters


def blocked(room, *, narrative=False):
    from . import rule_decisions, scene_settlement
    from .combat_v2.party import active

    if room.get("ruleset") != dnd.RULESET or room.get("battle_lab"):
        return "仅 D&D 主界面可发起队伍休息"
    if active(room) or dnd.active(room):
        return "战斗中不能休息或使用剧情能力"
    if room.get("paused") or (room.get("busy") and not narrative):
        return "请等待当前任务结束并恢复游戏"
    if room.get("story_power") or scene_settlement.settled_scene(room) or (room.get("dm_checkpoint") and not narrative):
        return "请先完成当前 DM 裁定"
    if (
        room.get("pending_checks")
        or rule_decisions.pending(room)
        or progression.pending(room)
    ):
        return "请先完成待处理的检定、选择或升级确认"
    if room.get("pending_trade", {}).get("status") == "open":
        return "请先完成交易"
    combat = room.get("combat") or {}
    if (
        not narrative and combat.get("map")
        and combat.get("outcome")
        and combat.get("story_status") != "done"
    ):
        return "请先完成战后叙述"
    if room.get("character_creation_ids") or (
        room.get("party_setup") and not room.get("party_confirmed")
    ):
        return "请先完成队伍创建"
    return ""


def eligible(room, kind, *, narrative=False):
    if reason := blocked(room, narrative=narrative):
        raise ValueError(reason)
    if kind not in HOURS:
        raise ValueError("请选择短休或长休")
    if kind == "short" and not narrative and room.get("short_rest_count", 0) >= SHORT_LIMIT:
        raise ValueError("本次长休周期的短休次数已用完")
    living = [
        c
        for c in room["characters"]
        if c.get("dnd") and c["hp"] > 0 and not c["dnd"]["death"]["dead"]
    ]
    if not living:
        raise ValueError("至少一名角色需要有生命值才能休息")
    if kind == "long" and not narrative:
        elapsed = room.get("elapsed_hours", 0)
        if any(
            (last := c["dnd"].get("last_long_rest")) is not None and elapsed - last < 16
            for c in living
        ):
            raise ValueError("上次长休结束后至少经过 16 小时才能再次长休")
    return living


def confirm_dice(chars, kind, hit_dice):
    by_id = {c["id"]: c for c in chars}
    for key, amount in hit_dice.items():
        c = by_id.get(key)
        if (
            not c
            or kind != "short"
            or not c["hp"]
            or c["dnd"]["death"]["dead"]
            or type(amount) is not int
            or not 0 <= amount <= c["dnd"]["hit_dice"]
        ):
            raise ValueError("只能为自己有生命值的角色选择可用生命骰")


def automatic_hit_dice(character):
    missing_hp = character["max_hp"] - character["hp"]
    sheet = character["dnd"]
    hit_die = sheet["hit_die"]
    constitution = dnd.modifier(sheet["abilities"]["con"])
    average = sum(max(0, face + constitution) for face in range(1, hit_die + 1)) / hit_die
    return min(sheet["hit_dice"], ceil(missing_hp / average)) if missing_hp > 0 and average else 0


def confirm_feat_targets(chars, living, choices):
    from .feat_choices import rest_options

    sources = {c["id"]: c for c in chars}
    targets = {c["id"] for c in living}
    for source, benefits in (choices or {}).items():
        if source not in sources or source not in targets:
            raise ValueError("只能为自己参与休息的角色分配专长效果")
        options = rest_options(sources[source])
        for key, selected in benefits.items():
            if (
                key not in options or len(selected) > options[key]
                or len(set(selected)) != len(selected) or not set(selected) <= targets
                or key == "musician" and source in selected
            ):
                raise ValueError("专长的休息目标无效")


def finish_if_ready(room, proposal, voters, living):
    if not voters.keys() <= proposal["votes"].keys():
        return
    kind = proposal["kind"]
    spending = {}
    feat_targets = {}
    for owner, chars in voters.items():
        dice = proposal["votes"][owner]
        confirm_dice(chars, kind, dice)
        spending.update(dice)
        choices = proposal.get("feat_targets", {}).get(owner, {})
        confirm_feat_targets(chars, living, choices)
        feat_targets.update(choices)
    return apply_rest(room, kind, proposal["id"], living, spending, feat_targets)


def narrative_rest(room, kind, reason, elapsed_seconds, hit_dice):
    living = eligible(room, kind, narrative=True)
    if room.get("rest_vote"):
        raise ValueError("现有队伍休息提案需先完成或取消")
    for event in reversed(room["events"]):
        if event.get("round") == room["round"] and event.get("operation") == "party_rest":
            raise ValueError("本幕已有正式休息结算")
        if event["kind"] == "narration" and event.get("round", 0) < room["round"]:
            break
    rest_seconds = HOURS[kind] * 3600
    if elapsed_seconds < rest_seconds:
        raise ValueError(f"{LABEL[kind]}的本幕耗时至少为 {rest_seconds} 秒，elapsed_seconds 须包含休息时长")
    confirm_dice(living, kind, hit_dice)
    room["elapsed_hours"] = room.get("elapsed_hours", 0) + (elapsed_seconds - rest_seconds) / 3600
    return apply_rest(room, kind, uid(), living, dict(hit_dice), {}, narrative=True) | {"reason": reason}


def apply_rest(room, kind, rest_id, living, spending, feat_targets, *, narrative=False):
    character_loadout.close_preparation(room)
    from .character_rules import feat_ids
    from .feat_choices import chef_supplies, cook, grant_rest_benefits
    from . import inventory

    chefs = [
        (character, food) for character in living
        if "feat:chef" in feat_ids(character["dnd"]) and (food := chef_supplies(character))
    ]
    meals = set()
    automatic = set()
    if kind == "short":
        for character in living:
            if (narrative and character["id"] not in spending) or (
                not narrative and character["mode"] == "ai" and not character.get("owner")
            ):
                automatic.add(character["id"])
                spending[character["id"]] = automatic_hit_dice(character)
        for chef, food in chefs:
            selected = feat_targets.get(chef["id"], {}).get("chef")
            guests = [
                guest for guest in living if spending.get(guest["id"]) and guest["id"] not in meals
                and (selected is None or guest["id"] in selected)
            ][:4 + dnd.pb(chef["dnd"]["level"])]
            if guests:
                inventory.remove(chef, food["id"], 1)
                inventory.touch(chef)
                meals.update(guest["id"] for guest in guests)
    names, participants = [], []
    for c in living:
        hp_before = c["hp"]
        dice_before = c["dnd"]["hit_dice"]
        result = dnd.rest(
            room,
            c,
            kind,
            spending.get(c["id"], 0),
            advance_clock=False,
            stop_at_full_hp=c["id"] in automatic,
            ignore_cooldown=narrative,
        )
        spent = dice_before - result["hit_dice"] if kind == "short" else 0
        if c["id"] in meals:
            c["hp"] = min(c["max_hp"], c["hp"] + rules.roll("1d8")["total"])
            result["hp"] = c["hp"]
        party_resources.recover(room, c, kind)
        c["dnd"]["rest_preparation"] = rest_id
        c["dnd"]["rest_preparation_kind"] = kind
        hp = (
            f"{hp_before} → {result['hp']}"
            if hp_before != result["hp"]
            else f"{hp_before}（未变化）"
        )
        if spent:
            dice = f"消耗 {spent} 枚生命骰，剩余 {result['hit_dice']} 枚"
        elif kind == "short":
            dice = f"未消耗生命骰，剩余 {result['hit_dice']} 枚"
        else:
            dice = f"生命骰 {dice_before} → {result['hit_dice']}"
        names.append(f"{c['name']} HP {hp}，{dice}")
        participants.append(dict(id=c["id"], name=c["name"], hp_before=hp_before,
                                 hp=result["hp"], hit_dice=result["hit_dice"], spent=spent))
    for character in living:
        party_resources.grant_celestial_resilience(room, character)
        grant_rest_benefits(
            character, living, feat_ids(character["dnd"]), feat_targets.get(character["id"], {}),
        )
    if kind == "long":
        for chef, _ in chefs:
            cook(room, chef, during_rest=True)
    room["elapsed_hours"] = room.get("elapsed_hours", 0) + HOURS[kind]
    from . import rule_runtime, story_rulings

    story_rulings.expire(room)
    rule_runtime.expire(room)
    room["short_rest_count"] = (
        room.get("short_rest_count", 0) + 1 if kind == "short" else 0
    )
    room["rest_epoch"] = rest_id
    room.pop("rest_vote", None)
    accepted = {c["id"] for c in living}
    skipped = [c["name"] for c in room["characters"] if c["id"] not in accepted]
    note = "。未恢复：" + "、".join(skipped) if skipped else ""
    emit(
        room,
        "rules",
        ("DM 确认" if narrative else "") + f"队伍完成{LABEL[kind]}（{HOURS[kind]} 小时）。" + "；".join(names) + note,
        operation="party_rest",
        round=room["round"],
    )
    return dict(kind=kind, duration_seconds=HOURS[kind] * 3600, participants=participants, skipped=skipped)


def propose(room, member, kind, hit_dice, feat_targets=None):
    if room.get("rest_vote"):
        raise ValueError("已有一项休息提案")
    voters = roster(room)
    if member not in voters:
        raise PermissionError("只有绑定队伍角色的玩家能发起休息")
    living = eligible(room, kind)
    confirm_dice(voters[member], kind, hit_dice)
    confirm_feat_targets(voters[member], living, feat_targets)
    proposal = dict(id=uid(), proposer=member, kind=kind, votes={member: hit_dice},
                    feat_targets={member: feat_targets or {}})
    room["rest_vote"] = proposal
    emit(
        room,
        "system",
        f"{voters[member][0]['name']} 提议{LABEL[kind]}，等待所有玩家确认。",
    )
    finish_if_ready(room, proposal, voters, living)


def vote(room, member, identifier, accept, hit_dice, feat_targets=None):
    proposal = room.get("rest_vote")
    if not proposal or proposal["id"] != identifier:
        raise ValueError("休息提案已经结束或已更新")
    voters = roster(room)
    if member not in voters and not (not accept and member == room["host"]):
        raise PermissionError("只有绑定队伍角色的玩家能确认")
    if not accept:
        room.pop("rest_vote")
        emit(room, "system", f"已取消{LABEL[proposal['kind']]}提案。")
        return
    living = eligible(room, proposal["kind"])
    if member in proposal["votes"]:
        return
    confirm_dice(voters[member], proposal["kind"], hit_dice)
    confirm_feat_targets(voters[member], living, feat_targets)
    proposal["votes"][member] = hit_dice
    proposal.setdefault("feat_targets", {})[member] = feat_targets or {}
    finish_if_ready(room, proposal, voters, living)


def public(room, member):
    from .feat_choices import rest_options
    if room.get("ruleset") != dnd.RULESET or room.get("battle_lab"):
        return None
    voters = roster(room)
    proposal = room.get("rest_vote")
    reason = blocked(room)
    short_left = max(0, SHORT_LIMIT - room.get("short_rest_count", 0))
    long_reason = reason
    if not long_reason:
        try:
            eligible(room, "long")
        except ValueError as exc:
            long_reason = str(exc)
    return dict(
        short_left=short_left,
        short_limit=SHORT_LIMIT,
        can_propose=member in voters and not reason and not proposal,
        reason=reason,
        long_reason=long_reason,
        can_vote=member in voters,
        feat_targets=[
            dict(id=c["id"], name=c["name"], choices=rest_options(c))
            for c in voters.get(member, []) if c["hp"] > 0 and rest_options(c)
        ],
        eligible_targets=[
            dict(id=c["id"], name=c["name"]) for c in room["characters"] if c["hp"] > 0
        ],
        dice=[
            dict(
                id=c["id"],
                name=c["name"],
                maximum=c["dnd"]["hit_dice"],
                suggested=int(c["hp"] < c["max_hp"]),
            )
            for c in voters.get(member, [])
            if c["hp"] > 0 and c["dnd"]["hit_dice"] > 0
        ],
        vote=(
            dict(
                id=proposal["id"],
                kind=proposal["kind"],
                ready=member in proposal["votes"],
                can_cancel=member in voters or member == room["host"],
                players=[
                    dict(
                        name=" / ".join(c["name"] for c in chars),
                        accepted=owner in proposal["votes"],
                    )
                    for owner, chars in voters.items()
                ],
            )
            if proposal
            else None
        ),
    )
