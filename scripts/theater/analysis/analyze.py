"""Deterministic facts and separately attributed editorial inferences."""

from collections import Counter, defaultdict


def analyze(cast, rows, battles, suggestions):
    index = {r["id"]: r for r in rows}
    order = {key: i for i, key in enumerate(index)}
    if len(index) != len(rows):
        raise ValueError("重复的素材编号")
    stats = {
        k: dict(
            name=v["name"],
            phases=Counter(),
            counters=Counter(),
            spells=Counter(),
            slots=Counter(),
            adopted=[],
        )
        for k, v in cast["players"].items()
    }
    story, clips, dropped = {}, [], []
    attempts = defaultdict(list)
    last_location = None
    failures = defaultdict(list)
    recent_power = {}

    def add(kind, title, why, refs, score, origin="server"):
        refs = sorted(set(refs), key=order.get)
        clips.append(
            dict(
                type=kind,
                title=title,
                why=why,
                refs=refs,
                importance=score,
                start=index[refs[0]]["scene"],
                end=index[refs[-1]]["scene"],
                origin=origin,
            )
        )

    for r in rows:
        key, scene, kind = r["id"], r["scene"], r["kind"]
        chapter = story.setdefault(
            scene, dict(scene=scene, refs=[], locations=[], narration=[])
        )
        chapter["refs"].append(key)
        if kind == "program" and r["phase"] == "任务裁定":
            add(
                "mission",
                r["actor"] + " · 秘密任务",
                r["text"],
                [*r["refs"], key],
                4,
                "judge",
            )
        if kind == "narration":
            chapter["narration"].append(key)
            chapter["excerpt"] = r["text"][:140]
        place = (r.get("story_location") or {}).get("location")
        if place and place not in chapter["locations"]:
            chapter["locations"].append(place)
            if last_location and place != last_location:
                add("location", "场景变化", f"{last_location} → {place}", [key], 2)
            last_location = place
        who = r.get("character_id")
        if who in stats:
            if kind == "table":
                stats[who]["phases"][r["phase"]] += 1
            if kind in ("action", "story_power", "stage_reply"):
                stats[who]["counters"][kind] += 1
        if kind == "battle_end":
            add("outcome", "战斗结束", r["text"], [key], 3)
        if (
            kind in ("reward", "quest_complete")
            or r.get("operation") == "complete_quest"
        ):
            add("quest", "任务或奖励", r["text"], [key], 3)
        if kind == "story_power":
            power = r["text"].partition("尝试使用")[2].partition("：")[0]
            if power:
                attempts[who, power].append(key)
                recent_power[who, scene] = power
        if r.get("operation") == "check":
            result = r["result"]
            if who in stats:
                stats[who]["counters"]["checks"] += 1
                stats[who]["counters"]["success"] += int(bool(result.get("success")))
            if who in stats and "success" in result:
                power = recent_power.get((who, scene), "")
                run = failures[who, power]
                if result["success"]:
                    if len(run) >= 2:
                        add(
                            "comeback",
                            f"{stats[who]['name']} 连续失败后通过{power}检定",
                            " → ".join(index[k]["text"] for k in [*run, key]),
                            run + [key],
                            5,
                        )
                    run.clear()
                else:
                    run.append(key)
                    if len(run) == 2:
                        add(
                            "streak",
                            f"{stats[who]['name']} 连续两次失败",
                            power,
                            run,
                            3,
                        )
            if result.get("natural") in (1, 20):
                add("natural", f"自然 {result['natural']}", r["text"], [key], 4)
            elif isinstance(result.get("dc"), int) and isinstance(
                result.get("total"), int
            ):
                if result["total"] - result["dc"] in (-1, 0):
                    add(
                        "margin",
                        "只差一线" if result["total"] < result["dc"] else "刚好通过",
                        r["text"],
                        [key],
                        3,
                    )
                if (
                    result.get("success")
                    and result["dc"] - (result["total"] - (result.get("natural") or 0))
                    >= 18
                ):
                    add("upset", "高门槛检定通过", r["text"], [key], 3)
    for (who, power), refs in attempts.items():
        if len(refs) >= 3 and who in stats:
            add(
                "repeat",
                f"{stats[who]['name']} {len(refs)} 次尝试{power}",
                "同一角色反复使用同一能力。",
                refs,
                4,
            )

    previous, attacks, downs = {}, defaultdict(list), defaultdict(list)
    automated = set()
    for b in battles:
        key, units = b["id"], b["units"]
        before = previous.get(b["encounter"], {})
        hp = {k: v["hp"] for k, v in before.items()}
        previous[b["encounter"]] = units
        if b["fallback"]:
            automated.update(
                e.get("attack_id")
                for e in b["events"]
                if e.get("kind") == "action_used" and e.get("attack_id")
            )
        for e in b["events"]:
            kind, actor, target = e["kind"], e.get("actor_id"), e.get("target")
            if b["fallback"] or e.get("attack_id") in automated:
                continue
            name = units.get(actor, {}).get("name", "未知")
            victim = units.get(target, {}).get("name", "目标")
            group = (b["encounter"], actor, e.get("attack_id") or key)
            if kind in ("action_used", "final_hit", "final_miss", "damage", "decision"):
                attacks[group].append(key)
            if kind == "save" and e.get("total") == e.get("dc") and e.get("success"):
                add(
                    "margin",
                    f"{victim} 压线通过豁免",
                    f"豁免 {e['total']} / DC {e['dc']}，通过豁免仍可能受到伤害。",
                    [key],
                    3,
                )
            if kind == "damage":
                loss = e.get("hp_lost", 0)
                start = hp.get(target)
                if start is not None:
                    hp[target] = max(0, start - loss)
                if target in stats:
                    stats[target]["counters"]["taken"] += loss
                if actor in stats:
                    counts = stats[actor]["counters"]
                    friendly = units.get(target, {}).get("side") == units[actor]["side"]
                    counts["friendly" if friendly else "damage"] += loss
                    if not friendly and start and hp[target] == 0:
                        counts["downs"] += 1
                        downs[group].append(victim)
                        if ":riposte:" in group[2]:
                            add(
                                "counter",
                                f"{name} 反击击倒{victim}",
                                f"实际扣除 {loss} HP。",
                                attacks[group],
                                4,
                            )
                if target in stats and loss and hp.get(target) == 1:
                    add(
                        "survive",
                        f"{victim} 仅剩 1 HP",
                        f"承受{name}的攻击。",
                        [key],
                        4,
                    )
            if kind in ("heal", "healing"):
                amount = e.get("amount", 0)
                if target in hp:
                    hp[target] += amount
                if actor in stats:
                    stats[actor]["counters"]["healing"] += amount
            if (
                kind == "action_used"
                and actor in stats
                and e["action_id"].startswith("spell.")
            ):
                stats[actor]["spells"][e["action_id"]] += 1
            if (
                kind == "spent"
                and e.get("owner") in stats
                and e["resource"].startswith("slot:")
            ):
                stats[e["owner"]]["slots"][e["resource"][5:]] += e["amount"]
            if kind in ("final_hit", "final_miss") and e.get("natural") in (1, 20):
                if actor in stats:
                    stats[actor]["counters"][f"natural_{e['natural']}"] += 1
                add(
                    "natural",
                    f"{name} 攻击掷出自然 {e['natural']}",
                    f"目标为{victim}。",
                    [key],
                    4,
                )
                clips[-1]["attack"] = group

    for clip in clips:
        if group := clip.pop("attack", None):
            clip["refs"] = list(dict.fromkeys(attacks[group]))
    for group, targets in downs.items():
        if len(targets) > 1:
            add(
                "multi",
                f"{stats[group[1]]['name']} 一次击倒 {len(targets)} 个敌人",
                "、".join(targets),
                attacks[group],
                5,
            )

    for item in suggestions:
        if not isinstance(item, dict):
            dropped.append("非对象候选")
            continue
        refs = item.get("refs", [])
        if (
            item.get("type") not in ("callback", "interaction", "contrast", "turn")
            or not isinstance(refs, list)
            or not all(isinstance(k, str) and k in index for k in refs)
            or not 2 <= len(set(refs)) <= 6
            or not all(isinstance(item.get(k), str) for k in ("title", "why"))
            or type(item.get("importance")) is not int
            or not 1 <= item["importance"] <= 5
            or any(
                index[k].get("fallback") or index[k].get("operation") == "fallback"
                for k in refs
            )
            or item["type"] == "callback"
            and len({index[k]["scene"] for k in refs}) < 2
        ):
            dropped.append(item.get("title"))
            continue
        add(
            item["type"], item["title"], item["why"], refs, item["importance"], "editor"
        )
        if not isinstance(item.get("adoptions"), list):
            continue
        for pair in item["adoptions"]:
            if (
                not isinstance(pair, list)
                or len(pair) != 2
                or not all(k in refs for k in pair)
            ):
                continue
            a, b = map(index.get, pair)
            actor = a.get("character_id")
            if (
                a["kind"] == "table"
                and actor in stats
                and b["kind"] in ("action", "story_power")
                and b.get("character_id") in stats
                and actor != b["character_id"]
                and order[a["id"]] < order[b["id"]]
                and pair not in stats[actor]["adopted"]
            ):
                stats[actor]["adopted"].append(pair)
    battle_index = {b["id"]: b for b in battles}
    for c in clips:
        involved, shots = [], []
        for ref in c["refs"]:
            row = index[ref]
            if row.get("character_id") in stats:
                involved.append(row["character_id"])
            if ref in battle_index:
                shots.append("battle_replay")
                for e in battle_index[ref]["events"]:
                    involved.extend(
                        e[k]
                        for k in ("actor_id", "owner", "target")
                        if e.get(k) in stats
                    )
            elif row["kind"] == "table":
                shots.append("player_table")
            elif row.get("operation") == "check":
                shots.append("dice")
            else:
                shots.append("story")
        c["participants"] = list(dict.fromkeys(involved))
        c["suggested_shots"] = list(dict.fromkeys(shots))
        c["end"] = index[c["refs"][-1]]["scene"]
    clips.sort(key=lambda c: (order[c["refs"][0]], -c["importance"]))
    return list(story.values()), stats, clips, dropped
