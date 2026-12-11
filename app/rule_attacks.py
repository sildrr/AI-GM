"""Attack-action template adapter; attack rolls and reactions share the native primitive."""

from . import dnd2024 as dnd, tactical


def run_command(room, c, command):
    from . import rule_runtime as runtime

    values = command.get("parameters", {})
    if not isinstance(values, dict):
        raise ValueError("攻击参数必须为对象")
    params = dict(values)
    # Compatibility fields become typed selections; clients cannot select a reaction cost.
    if command.get("op") == "unarmed":
        params.setdefault(
            "attack_kind",
            {"damage": "unarmed", "grapple": "grapple", "shove": "shove"}.get(
                command.get("choice", "damage"), command.get("choice")
            ),
        )
    if "weapon" in command:
        params.setdefault("weapon", command["weapon"])
    if not dnd.active(room) or not tactical.enabled(room):
        for key in ("distance", "cover"):
            if key in command:
                params.setdefault(key, int(command[key]))
    for key in (
        "hand",
        "attack_mode",
        "unarmed_damage",
        "mastery_choice",
        "push_distance",
    ):
        if key in command:
            params.setdefault(key, command[key])
    for key in ("advantage", "disadvantage", "mastery", "versatile"):
        if key in command and (
            key in {"mastery", "versatile"}
            or not dnd.active(room)
            or not tactical.enabled(room)
        ):
            params.setdefault(key, "on" if command[key] else "off")
    return runtime.run_legacy(
        room, c, "action", "attack", dict(command, parameters=params)
    )


def resolve(ex, step=None):
    room, c, q = ex.room, ex.actor, ex.choices
    target = dnd.actor(room, q["target"][0])
    spell_attack = bool(step is not None and step.spell_attack)
    if spell_attack:
        from . import dnd_catalog as catalog, inventory

        selected = tactical.weapon(room, c, q.get("weapon"))
        if q.get("attack_kind", "weapon") != "weapon":
            raise ValueError("法术武器攻击必须使用武器")
        weapon = catalog.WEAPONS.get(selected["id"])
        if not weapon or weapon.get("martial") and not catalog.CLASSES[c["dnd"]["class_id"]]["martial"]:
            raise ValueError("克敌先击需要一把熟练的武器")
        from .item_catalog import DEFINITIONS

        if c["dnd"].get("inventory_version") == 1:
            slots = c["dnd"].get("equipment_slots", {})
            candidates = [inventory.definition(room, item["definition_id"]) for item in inventory.items(c)
                          if item["id"] in {slots.get("main_hand"), slots.get("off_hand")}
                          and inventory.definition(room, item["definition_id"]).get("weapon_id") == selected["id"]]
        else:
            candidates = [DEFINITIONS.get(selected["id"], {})]
        if not any((item.get("base_price_cp") or 0) >= 1 for item in candidates):
            raise ValueError("克敌先击的武器材料价值必须至少1CP")
    mode = q.get("attack_kind", "weapon")
    weapon_id = q.get("weapon") if mode in {"weapon", "light_extra"} else "unarmed"
    if dnd.active(room) and tactical.enabled(room):
        context = tactical.attack_context(
            room,
            c,
            target["id"],
            weapon_id,
            unarmed=mode not in {"weapon", "light_extra"},
            attack_mode=q.get("attack_mode", "auto"),
        )
        weapon_id = (
            tactical.weapon(room, c, weapon_id)["id"]
            if mode in {"weapon", "light_extra"}
            else "unarmed"
        )
    else:
        context = dict(
            distance=q.get("distance", 5),
            cover=q.get("cover", 0),
            advantage=q.get("advantage") == "on",
            disadvantage=q.get("disadvantage") == "on",
        )
        weapon_id = weapon_id or (selected["id"] if spell_attack else "longsword")
    if mode in {"grapple", "shove"}:
        result = dnd.resolve_unarmed(
            room,
            c,
            dict(target_id=target["id"], choice=mode, distance=context["distance"]),
        )
    else:
        from .rule_eval import integer

        extra_dice = integer(ex.ev(step.extra_damage_dice), 0, 10) if spell_attack and step.extra_damage_dice is not None else None
        result = dnd.attack(
            room,
            c,
            target,
            weapon_id,
            context["distance"],
            context.get("advantage", False),
            context.get("disadvantage", False),
            context["cover"],
            q.get("mastery") == "on",
            q.get("versatile") == "on",
            light_extra=mode == "light_extra",
            hand=q.get("hand"),
            attack_mode=q.get("attack_mode", "auto"),
            unarmed_damage=q.get("unarmed_damage", "auto"),
            mastery_choice=q.get("mastery_choice"),
            push_distance={"ft10": 10, "ft5": 5, "none": 0}[
                q.get("push_distance", "ft10")
            ],
            separate_attack=spell_attack,
            ability_override=(c["dnd"]["spellcasting"] if step.ability == "spellcasting" else step.ability) if spell_attack else None,
            damage_type_override=("radiant" if spell_attack and q.get("damage_type") == "radiant" else None),
            extra_damage_dice=extra_dice,
            extra_damage_sides=step.extra_damage_sides if spell_attack else None,
            extra_damage_type="radiant" if spell_attack else None,
            spell_attack=spell_attack,
        )
    b = (room.get("combat") or {}).get("budgets", {}).get(c["id"], {})
    return dict(
        result,
        attack_kind=mode,
        remaining_attacks=b.get("attacks", 0),
        action_remaining=b.get("action", 0),
        nonmagic_actions=b.get("nonmagic_actions", 0),
    )


def validate_ai_command(room, actor_id, command):
    """All public aliases must obey the same AI hostile-target policy."""
    if command.get("op") not in {"attack", "unarmed"} and not (
        command.get("op") == "action" and command.get("action") == "attack"
    ):
        return
    ids = command.get("targets") or [command.get("target_id")]
    if len(ids) != 1:
        raise ValueError("AI攻击必须选择一个目标")
    target = dnd.actor(room, ids[0])
    if tactical.team(room, actor_id) == tactical.team(room, target["id"]):
        raise ValueError(
            "AI普通攻击不能选择自己或同阵营单位，请从hostile_actor_ids选择敌人"
        )
