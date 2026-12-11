"""Weapon use choices and battle inventory rules."""

from functools import partial

from .weapon_mastery import weapon_data
from .state import BattleItem, CastFrame
from .registry import Action

DRINK = "item.drink-healing"
SCROLL = "item.cast-scroll"
SCROLL_PAYMENT = "equipment.scroll"
DRAW = "item.draw-weapon"
STOW = "item.stow-weapon"
THROW = "item.throw-consumable"


def weapon_instances(sheet, definitions, bonded, owner_id):
    if not sheet.get("inventory_version"):
        return definitions, None
    slots = {
        slot: item_id for slot, item_id in sheet.get("equipment_slots", {}).items()
        if slot in {"main_hand", "off_hand"}
    }
    weapons = dict(definitions)
    instances = {}
    seen = set()
    for item in sorted(sheet.get("inventory", []), key=lambda row: row["id"] not in slots.values()):
        item_id, key = item["id"], item["definition_id"]
        if key not in definitions or item["quantity"] < 1:
            continue
        weapon_id = item_id if key in seen else key
        weapon = definitions[key]
        weapons[weapon_id] = weapon.model_copy(update={
            "id": weapon_id, "base_id": weapon.base_id or key, "instance_id": item_id,
            "attuned_to": owner_id if item.get("attuned") else None,
        })
        instances[item_id] = weapon_id
        seen.add(key)
    for item_id, key in bonded.items():
        if item_id not in instances:
            weapons[key] = definitions[key]
    return weapons, {slot: instances[item_id] for slot, item_id in slots.items() if item_id in instances}


def held_weapons(unit):
    if unit.hand_weapons is None:
        return {key for key, weapon in unit.weapons.items() if weapon.kind == "weapon"}
    return (set(unit.hand_weapons.values()) & unit.weapons.keys()) - set(unit.fighter_unavailable_weapons)


def can_take_weapon(unit, weapon):
    if unit.hand_weapons is None or weapon.id in held_weapons(unit):
        return True
    occupied = len(held_weapons(unit)) + int(unit.shield_worn)
    return occupied < 2


def take_weapon(unit, weapon):
    if not can_take_weapon(unit, weapon):
        raise ValueError("需要一只空手来拿取武器")
    if unit.hand_weapons is not None and weapon.id not in held_weapons(unit):
        slot = "main_hand" if "main_hand" not in unit.hand_weapons else "off_hand"
        unit.hand_weapons[slot] = weapon.id


def release_weapon(unit, weapon_id):
    if unit.hand_weapons is not None:
        unit.hand_weapons = {
            slot: key for slot, key in unit.hand_weapons.items() if key != weapon_id
        }


def check_interaction(ctx, unit):
    from .paladin import allowed_budget

    if f"weapon-interaction:{unit.id}" in ctx.state.used_this_turn:
        allowed_budget(ctx, unit, "actions")
        if not unit.actions:
            raise ValueError("本回合还需一个动作操作武器")


def spend_interaction(ctx, frame, unit):
    key = f"weapon-interaction:{unit.id}"
    if key in ctx.state.used_this_turn:
        ctx.spend(frame, unit, action="actions")
    else:
        ctx.state.used_this_turn.append(key)


def hand_options(unit, draw):
    if unit.hand_weapons is None:
        return {}
    held = held_weapons(unit)
    if draw and len(held) + int(unit.shield_worn) >= 2:
        return {}
    return {
        key: weapon for key, weapon in unit.weapons.items()
        if weapon.instance_id and key not in unit.fighter_unavailable_weapons
        and (key not in held if draw else key in held)
    }


def check_hand(ctx, unit, frame, *, draw):
    from .actions import check_turn
    from .feats import has_feat

    check_turn(ctx, unit)
    options = hand_options(unit, draw)
    if not options or frame and frame.item_id not in options:
        raise ValueError("没有符合条件的武器或可用手")
    if frame and frame.option:
        pair = [options.get(frame.item_id), options.get(frame.option)]
        if (
            not has_feat(unit, "dual-wielder") or frame.item_id == frame.option
            or any(weapon is None or weapon.hands == 2 for weapon in pair)
            or draw and (held_weapons(unit) or unit.shield_worn)
        ):
            raise ValueError("双持客需要两把不同的非双手武器及足够的手位")
    check_interaction(ctx, unit)


def hand_action(ctx, frame, *, draw):
    unit = ctx.state.creatures[frame.actor_id]
    spend_interaction(ctx, frame, unit)
    for item_id in filter(None, (frame.item_id, frame.option)):
        if draw:
            take_weapon(unit, unit.weapons[item_id])
        else:
            release_weapon(unit, item_id)
        ctx.emit("weapon_drawn" if draw else "weapon_stowed", frame, owner=unit.id, weapon=item_id)
    ctx.finish()


def inventory_projection(room, character):
    import re

    from app.inventory import definitions

    catalog = definitions(room)
    result = {}
    for item in character["dnd"].get("inventory", []):
        definition = catalog.get(item["definition_id"], {})
        if item["definition_id"] == "chef-treat":
            if item.get("expires_at", 0) > room.get("elapsed_hours", 0):
                from math import ceil

                result[item["id"]] = BattleItem(
                    name=definition["name"], quantity=item["quantity"], effect="chef-treat",
                    bonus=item.get("temp_hp_grant", 0),
                    expires_round=1 + ceil((item["expires_at"] - room.get("elapsed_hours", 0)) * 600),
                )
            continue
        if item["definition_id"] in {"arrow", "bolt"}:
            result[item["id"]] = BattleItem(
                name=definition["name"], quantity=item["quantity"], effect="ammunition",
                definition_id=item["definition_id"],
            )
        elif item["definition_id"] == "feat-poison":
            result[item["id"]] = BattleItem(
                name=definition["name"], quantity=item["quantity"], effect="feat-poison",
            )
        elif item["definition_id"] == "healers-kit":
            result[item["id"]] = BattleItem(
                name=definition["name"], quantity=item.get("charges", 10), effect="healers-kit",
            )
        elif definition.get("use_effect") == "heal":
            dice = re.fullmatch(r"(\d+)d(\d+)(?:\+(\d+))?", definition.get("heal_dice", ""))
            if dice:
                count, sides, bonus = (int(value or 0) for value in dice.groups())
                result[item["id"]] = BattleItem(
                    name=definition["name"], quantity=item["quantity"], effect="heal",
                    dice=count, sides=sides, bonus=bonus,
                )
        elif definition.get("use_effect") == "scroll" and definition.get("spell_id") == "magic-missile":
            result[item["id"]] = BattleItem(
                name=definition["name"], quantity=item["quantity"], effect="scroll",
                spell="spell.magic-missile",
            )
        elif definition.get("use_effect") == "throw-save":
            result[item["id"]] = BattleItem(
                name=definition["name"], quantity=item["quantity"], effect="throw-save",
                reach=definition["range_ft"], saving_throw=definition["saving_throw"],
                damage_type=definition["damage_type"], dice=definition["damage_dice"],
                sides=definition["damage_sides"],
            )
    return result


def owned_item(unit, item_id, effect):
    item = unit.items.get(item_id)
    if not item or item.effect != effect or not item.quantity:
        raise ValueError("没有可用的指定物品")
    return item


def consume(ctx, frame, unit, item, item_id=None):
    item.quantity -= 1
    ctx.emit("item_consumed", frame, owner=unit.id, item_id=item_id or frame.item_id, quantity=1)


def healing_target(ctx, frame):
    from .casting import targets
    from .geometry import separated

    unit = ctx.state.creatures[frame.actor_id]
    target = targets(ctx, frame, 5, requires_sight=False)[0]
    if target.dead or separated(ctx.state, unit.location, target.location):
        raise ValueError("治疗药水需要可触及的非死亡目标")
    return target


def check_battle_medic(ctx, unit, frame):
    from .actions import check_turn, nearby
    from .feats import has_feat
    from .geometry import separated
    from .paladin import allowed_budget

    check_turn(ctx, unit)
    allowed_budget(ctx, unit, "actions")
    if not has_feat(unit, "healer") or not unit.actions:
        raise ValueError("需要医疗师专长和可用操作动作")
    if frame:
        owned_item(unit, frame.item_id, "healers-kit")
        target = healing_target(ctx, frame)
        if not target.hit_dice:
            raise ValueError("受治疗者没有剩余生命骰")
    elif not (
        any(item.effect == "healers-kit" and item.quantity for item in unit.items.values())
        and any(
            not target.dead and not target.banished and target.hit_dice and nearby(ctx, unit, target)
            and not separated(ctx.state, unit.location, target.location)
            for target in ctx.state.creatures.values()
        )
    ):
        raise ValueError("没有可用医疗包或治疗目标")


def battle_medic(ctx, frame):
    from .d20 import ask
    from .weapon_mastery import proficiency_bonus

    unit = ctx.state.creatures[frame.actor_id]
    target = healing_target(ctx, frame)
    if unit is not target and ctx.state.controller_for(unit) != ctx.state.controller_for(target):
        if not ask(ctx, frame, target, "feat.healer.consent", unit, "healing"):
            ctx.finish()
            return
    ctx.spend(frame, unit, action="actions")
    item = owned_item(unit, frame.item_id, "healers-kit")
    item.quantity -= 1
    target.hit_dice -= 1
    ctx.emit("kit_used", frame, owner=unit.id, item_id=frame.item_id, remaining=item.quantity)
    amount = ctx.roll(frame, target.hit_die, "battle_medic_healing")
    ctx.heal(frame, target, amount + proficiency_bonus(unit))
    ctx.finish()


def check_chef_treat(ctx, unit, frame):
    from .actions import check_turn
    from .paladin import allowed_budget

    check_turn(ctx, unit)
    allowed_budget(ctx, unit, "bonus_actions")
    available = {
        key for key, item in unit.items.items()
        if item.effect == "chef-treat" and item.quantity
        and (item.expires_round is None or ctx.state.round < item.expires_round)
    }
    if not unit.bonus_actions or not available:
        raise ValueError("需要可用零嘴和附赠动作")
    if frame:
        if frame.item_id not in available:
            raise ValueError("该零嘴已食用或过期")
        if frame.targets not in ([], [unit.id]) or frame.point:
            raise ValueError("零嘴只能自己食用")


def eat_chef_treat(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    item = owned_item(unit, frame.item_id, "chef-treat")
    ctx.spend(frame, unit, action="bonus_actions")
    consume(ctx, frame, unit, item)
    ctx.grant_temp_hp(frame, unit, item.bonus)
    ctx.finish()


def improvised_objects(ctx, unit):
    from .actions import nearby
    from .geometry import separated

    return {
        item.id: item for item in ctx.state.objects.values()
        if item.kind == "object" and not item.anchored and not item.structure
        and not item.magical_force and item.size <= 1 and item.condition != "destroyed"
        and item.hp != 0
        and (
            item.carried_by == unit.id or item.carried_by is None
            and nearby(ctx, unit, item)
            and not separated(ctx.state, unit.location, item.location)
        )
    }


def improvised_weapon(unit):
    from .monk import modifier
    from .state import Weapon
    from .weapon_mastery import proficiency_bonus
    from .feats import has_feat

    strength = modifier(unit, "str")
    return Weapon(
        id="improvised", damage_dice=1, damage_sides=4, damage_type="bludgeoning",
        attack_bonus=strength + (proficiency_bonus(unit) if has_feat(unit, "tavern-brawler") else 0),
        damage_bonus=strength, attack_ability="str",
    )


def check_improvised(ctx, unit, frame):
    from .actions import check_turn, legal_attack_target, check_flexible_action_budget

    check_turn(ctx, unit)
    check_flexible_action_budget(unit, frame)
    if unit.hand_weapons is not None and len(held_weapons(unit)) + int(unit.shield_worn) >= 2:
        raise ValueError("需要空手持握临时武器")
    objects = improvised_objects(ctx, unit)
    if not objects:
        raise ValueError("附近没有可用作临时武器的物体")
    weapon = improvised_weapon(unit)
    if frame:
        if frame.item_id not in objects or len(frame.targets) != 1:
            raise ValueError("请选择临时武器和一名目标")
        target = ctx.state.creatures.get(frame.targets[0])
        if not target or not legal_attack_target(ctx.state, unit, target, weapon):
            raise ValueError("目标不在临时武器的触及范围")
    elif not any(legal_attack_target(ctx.state, unit, target, weapon) for target in ctx.state.creatures.values()):
        raise ValueError("没有可攻击的目标")
    return weapon


def improvised_attack(ctx, frame):
    from .actions import ATTACK, spend_flexible_action
    from .state import AttackFrame, PendingAction

    unit = ctx.state.creatures[frame.actor_id]
    weapon = improvised_weapon(unit)
    spend_flexible_action(ctx, unit, frame)
    ctx.state.pending = PendingAction(
        action_id=ATTACK,
        frame=AttackFrame(
            id=f"{frame.id}:improvised", actor_id=unit.id, target_id=frame.targets[0],
            weapon_id=weapon.id, spell_weapon=weapon, free_strike=True,
        ),
        parent=ctx.state.pending.parent,
    )


def check_drink(ctx, unit, frame):
    from .actions import check_turn
    from .paladin import allowed_budget

    check_turn(ctx, unit)
    allowed_budget(ctx, unit, "bonus_actions")
    if not unit.bonus_actions or not any(item.effect == "heal" and item.quantity for item in unit.items.values()):
        raise ValueError("需要治疗药水和附赠动作")
    if frame:
        owned_item(unit, frame.item_id, "heal")
        healing_target(ctx, frame)


def drink(ctx, frame):
    unit = ctx.state.creatures[frame.actor_id]
    item = owned_item(unit, frame.item_id, "heal")
    target = healing_target(ctx, frame)
    ctx.spend(frame, unit, action="bonus_actions")
    consume(ctx, frame, unit, item)
    amount = item.bonus + sum(ctx.roll(frame, item.sides, "potion_healing") for _ in range(item.dice))
    ctx.heal(frame, target, amount)
    ctx.finish()


def scroll_spell(ctx, unit, frame):
    from app.character_loadout import spells

    item = owned_item(unit, frame.item_id, "scroll")
    row = spells()[item.spell.removeprefix("spell.")]
    if not set(unit.classes).intersection(row["classes"]):
        raise ValueError("卷轴法术须在角色职业法术表")
    return ctx.registry.actions[item.spell].handler.__self__


def check_scroll(ctx, unit, frame):
    from .actions import check_turn

    check_turn(ctx, unit)
    if frame is None:
        for item_id, item in unit.items.items():
            if item.effect != "scroll" or not item.quantity:
                continue
            candidate = CastFrame(id="preview", actor_id=unit.id, item_id=item_id)
            try:
                scroll_spell(ctx, unit, candidate)
                if unit.actions > unit.fighter_surge_actions:
                    return
            except ValueError:
                continue
        raise ValueError("没有合法卷轴或可用动作")
    if frame.payment or frame.quickened or frame.metamagic or frame.overchannel or frame.replace_attack:
        raise ValueError("卷轴使用固定施法方式")
    spell = scroll_spell(ctx, unit, frame)
    frame.payment, frame.slot = SCROLL_PAYMENT, spell.rank
    spell.check(ctx, unit, frame, from_scroll=True)


def cast_scroll(ctx, frame):
    spell = ctx.registry.actions[frame.spell_id].handler.__self__
    spell.cast(ctx, frame)


def throw_target(ctx, unit, frame, item):
    from .geometry import at_distance, object_position, sees_creature, visible, separated

    if len(frame.targets) != 1:
        raise ValueError("请选择一个投掷目标")
    key = frame.targets[0]
    target = ctx.state.creatures.get(key)
    if target:
        location, height = target.location, target.altitude
        eligible = not target.dead and not target.banished and sees_creature(ctx.state, unit, target)
    else:
        target = ctx.state.objects.get(key)
        if not target:
            raise ValueError("未知投掷目标")
        location, height = object_position(ctx.state, target)
        eligible = target.hp not in (None, 0) and visible(ctx.state, unit, location, height, exclude_object=target.id)
    if (
        not eligible or at_distance(ctx.state, unit.location, location, unit.altitude, height) > item.reach
        or separated(ctx.state, unit.location, location, exclude_object=None if key in ctx.state.creatures else key)
    ):
        raise ValueError("投掷目标超出距离或不可见")
    return target


ATTACK_POOLS = (
    "fighter_attacks", "barbarian_attacks", "bard_attacks", "monk_attacks",
    "ranger_attacks", "paladin_attacks", "summon_attacks",
)


def check_throw(ctx, unit, frame):
    from .actions import check_turn
    from .paladin import allowed_budget
    from .spells.level_03.conditions import slow_attack_limited

    check_turn(ctx, unit)
    if slow_attack_limited(unit, ctx.state.used_this_turn):
        raise ValueError("缓慢术限制攻击动作只发动一次攻击")
    if not any(getattr(unit, pool) for pool in ATTACK_POOLS):
        allowed_budget(ctx, unit, "actions")
        if not unit.actions:
            raise ValueError("需要一次可用攻击")
    if not any(item.effect == "throw-save" and item.quantity for item in unit.items.values()):
        raise ValueError("没有可用的投掷消耗品")
    if unit.hand_weapons is not None and len(held_weapons(unit)) + int(unit.shield_worn) >= 2:
        raise ValueError("投掷消耗品需要一只空手")
    if frame:
        item = owned_item(unit, frame.item_id, "throw-save")
        throw_target(ctx, unit, frame, item)


def throw(ctx, frame):
    from .effects import save
    from .fighter import use_attack
    from .spells.level_03.conditions import record_slow_attack
    from .state import Creature
    from .weapon_mastery import proficiency_bonus

    unit = ctx.state.creatures[frame.actor_id]
    item = owned_item(unit, frame.item_id, "throw-save")
    target = throw_target(ctx, unit, frame, item)
    if unit.classes.get("fighter"):
        use_attack(ctx, frame, unit)
    elif pool := next((key for key in ATTACK_POOLS if getattr(unit, key)), None):
        setattr(unit, pool, getattr(unit, pool) - 1)
    else:
        ctx.spend(frame, unit, action="actions")
        for cls in ("barbarian", "monk", "ranger", "paladin", "bard"):
            if unit.classes.get(cls, 0) >= 5 and (cls != "bard" or unit.bard_college == "valor" and unit.classes[cls] >= 6):
                setattr(unit, f"{cls}_attacks", 1)
                break
    record_slow_attack(ctx, unit)
    consume(ctx, frame, unit, item)
    dc = 8 + (unit.ability_scores.get("dex", 10) - 10) // 2 + proficiency_bonus(unit)
    if not isinstance(target, Creature) or not save(ctx, frame, target, item.saving_throw, dc):
        damage = sum(ctx.roll(frame, item.sides, "item_damage") for _ in range(item.dice))
        if isinstance(target, Creature):
            ctx.damage(frame, target, damage, damage_type=item.damage_type)
        else:
            ctx.damage_object(frame, target, damage, item.damage_type)
    ctx.finish()


ACTIONS = (
    Action(DRINK, "item:healing-potion", check_drink, drink, CastFrame),
    Action("feat.healer.battle-medic", "feat:healer", check_battle_medic, battle_medic, CastFrame),
    Action("item.chef-treat", "feat:chef", check_chef_treat, eat_chef_treat, CastFrame),
    Action("item.improvised-attack", "action:attack", check_improvised, improvised_attack, CastFrame),
    Action(SCROLL, "item:spell-scroll", check_scroll, cast_scroll, CastFrame),
    Action(DRAW, "item:weapon", partial(check_hand, draw=True), partial(hand_action, draw=True), CastFrame),
    Action(STOW, "item:weapon", partial(check_hand, draw=False), partial(hand_action, draw=False), CastFrame),
    Action(THROW, "item:throw", check_throw, throw, CastFrame),
)


def weapon_uses(weapon):
    properties = weapon_data(weapon).get("properties", ())
    if weapon.mode == "ranged":
        return ("thrown",) if weapon.thrown else ("ranged",)
    return ("melee", "thrown") if "thrown" in properties else ("melee",)


def weapon_grips(weapon):
    definition = weapon_data(weapon)
    if definition.get("versatile"):
        return (False, True)
    return (weapon.hands == 2 or "two-handed" in definition.get("properties", ()),)


def weapon_use(unit, weapon, mode=None, two_handed=None):
    uses = weapon_uses(weapon)
    use = uses[0] if mode is None else mode
    grips = weapon_grips(weapon)
    grip = grips[0] if two_handed is None else two_handed
    if use not in uses or grip not in grips or (
        grip and (unit.shield_worn or unit.hand_weapons is not None and bool(held_weapons(unit) - {weapon.id}))
    ):
        raise ValueError("当前武器不支持所选攻击方式或持握")
    if grip and use == "thrown":
        raise ValueError("投掷使用单手伤害")
    if unit.hand_weapons is not None and weapon.instance_id and weapon.id not in held_weapons(unit):
        if use != "thrown" or "thrown-weapon-fighting" not in unit.fighting_styles or len(held_weapons(unit)) + int(unit.shield_worn) >= 2:
            raise ValueError("武器尚未持握，且当前无法拔出并投掷")
    update = {"hands": 2 if grip else 1}
    definition = weapon_data(weapon)
    if weapon.kind == "unarmed" and "unarmed-fighting" in unit.fighting_styles:
        bonus = (unit.ability_scores.get("str", 10) - 10) // 2
        update.update(damage_dice=1, damage_sides=6 if held_weapons(unit) or unit.shield_worn else 8, damage_bonus=bonus)
    elif weapon.kind == "unarmed" and (not weapon.damage_dice or weapon.damage_sides <= 4):
        from .feats import has_feat

        if has_feat(unit, "tavern-brawler"):
            strength = (unit.ability_scores.get("str", 10) - 10) // 2
            if not weapon.damage_dice or strength > weapon.damage_bonus:
                update.update(damage_dice=1, damage_sides=4, damage_bonus=strength)
    if grip and (versatile := definition.get("versatile")):
        count, sides = map(int, versatile.split("d"))
        update.update(damage_dice=count, damage_sides=sides)
    if use == "thrown" and weapon.mode == "melee":
        normal, maximum = definition.get("range", (weapon.reach, weapon.reach))
        update.update(mode="ranged", normal_reach=normal, reach=maximum, thrown=True)
    return weapon.model_copy(update=update)


def ammunition(unit, weapon):
    from .feats import crossbow_expert

    if unit.hand_weapons is None or not weapon.instance_id or weapon.mode != "ranged":
        return None
    definition = weapon_data(weapon)
    if "ammunition" not in definition.get("properties", ()):
        return None
    key = definition.get("id", "")
    ammunition_id = "bolt" if "crossbow" in key else "arrow" if "bow" in key else None
    if ammunition_id is None:
        return None
    if weapon.hands == 1 and len(held_weapons(unit)) + int(unit.shield_worn) >= 2 and not crossbow_expert(unit, weapon):
        raise ValueError("为单手武器装填弹药需要一只空手")
    for item_id, item in unit.items.items():
        if item.definition_id == ammunition_id and item.quantity:
            return item_id
    raise ValueError("当前武器缺少弹药")


def pay_for_weapon_use(ctx, frame, unit, weapon, actions_before, light_payment):
    from .feats import crossbow_expert

    if unit.hand_weapons is None or not weapon.instance_id or frame.generated_ammunition:
        return
    separate_budget = frame.reaction or frame.use_haste or (
        frame.extra_attack in {"light", "war_priest"} and light_payment != "nick"
    )
    key = f"attack-action-loading:{unit.id}"
    used = ctx.state.used_this_turn
    if not separate_budget and unit.actions < actions_before and key in used:
        used.remove(key)
    if (
        weapon.mode == "ranged" and "loading" in weapon_data(weapon).get("properties", ())
        and not crossbow_expert(unit, weapon)
    ):
        if not separate_budget:
            if key in used:
                raise ValueError("同一攻击动作只能发射一次带装填词条的武器")
            used.append(key)
    if item_id := ammunition(unit, weapon):
        item = unit.items[item_id]
        if item.effect == "ammunition" and item_id in unit.poisoned_ammunition:
            frame.poisoned_projectile_until = unit.poisoned_ammunition.pop(item_id)
        consume(ctx, frame, unit, item, item_id=item_id)


def attack_variants(unit, weapon):
    for use in weapon_uses(weapon):
        for grip in weapon_grips(weapon):
            try:
                variant = weapon_use(unit, weapon, use, grip)
                ammunition(unit, variant)
            except ValueError:
                continue
            yield use, grip, variant
