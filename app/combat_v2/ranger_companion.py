"""A Beast Master's companion has its own budgets within the Ranger's turn."""

from . import ranger
from .actions import (
    ATTACK_HELP,
    EVASION,
    actor_for,
    check_turn,
    help_targets,
    legal_attack_target,
    movement_budget,
    nearby,
)
from .d20 import ask
from .effects import buff, clear_matching, disabled, drop_concentration, trigger_zones
from .geometry import at_distance, open_cell
from .registry import Action
from .state import ActionFrame, CastFrame, Creature, Weapon
from .weapon_mastery import proficiency_bonus

DEPLOY = "ranger.beast_master.primal_companion"
COMMAND = "ranger.beast_master.command"
TRAINING = "ranger.beast_master.exceptional_training"
REVIVE = "ranger.beast_master.restore"
SHARE = "ranger.beast_master.share_spells"
GRAPPLE = "monk.unarmed.grapple"
TACTICS = {"dash", "disengage", "dodge", "help"}
SHARED_SPELLS = {
    "spell.cure-wounds",
    "spell.healing-word",
    "spell.fly",
    "spell.haste",
    "spell.invisibility",
    "spell.greater-invisibility",
    "spell.death-ward",
    "spell.lesser-restoration",
    "spell.protection-from-poison",
    "spell.mage-armor",
}


def companion(state, owner):
    return state.creatures.get(f"{owner.id}:primal-beast")


def spaces(ctx, owner, limit=5, *, around=None):
    center = around or owner.location
    return [
        cell.location
        for cell in ctx.state.cells
        if at_distance(
            ctx.state, center, cell.location, 0 if around else owner.altitude
        )
        <= limit
        and open_cell(ctx.state, cell.location)
    ]


def companion_skills(abilities, pb):
    from app.dnd_catalog import SKILLS

    return {
        key: (abilities[ability] - 10) // 2 + pb for key, (ability, _) in SKILLS.items()
    }


def companion_damage(owner):
    if owner.ranger_companion_form == "sky":
        return "slashing"
    if owner.ranger_companion_damage == "bludgeoning":
        return "bludgeoning"
    if (
        owner.ranger_companion_form == "land"
        and owner.ranger_companion_damage == "slashing"
    ):
        return "slashing"
    return "piercing"


def create(ctx, frame, owner, point):
    form = owner.ranger_companion_form
    scores, walk, climb, swim, fly, size, sides, base = {
        "land": ((14, 14, 15, 8, 14, 11), 40, 40, 0, 0, 2, 8, 2),
        "sea": ((14, 14, 15, 8, 14, 11), 5, 0, 60, 0, 2, 6, 2),
        "sky": ((6, 16, 13, 8, 14, 11), 10, 0, 0, 60, 1, 4, 3),
    }[form]
    abilities = dict(zip(("str", "dex", "con", "int", "wis", "cha"), scores))
    pb = proficiency_bonus(owner)
    maximum = (
        (4 + 4 * ranger.level(owner))
        if form == "sky"
        else (5 + 5 * ranger.level(owner))
    )
    hp = (
        maximum
        if owner.ranger_companion_hp is None
        else min(maximum, owner.ranger_companion_hp)
    )
    weapon = Weapon(
        id="beast-strike",
        attack_bonus=owner.spell_attack,
        damage_sides=sides,
        damage_bonus=base + ranger.wisdom(owner),
        damage_type=companion_damage(owner),
    )
    unit = Creature(
        id=f"{owner.id}:primal-beast",
        name={"land": "大地野兽", "sea": "海洋野兽", "sky": "天空野兽"}[form],
        controller=owner.controller,
        side=owner.side,
        location=point,
        summoner=owner.id,
        ranger_beast=form,
        hp=hp,
        max_hp=maximum,
        dead=not hp,
        creature_type="beast",
        familiar=True,
        actions=0,
        bonus_actions=0,
        reactions=1 if hp else 0,
        ac=13 + ranger.wisdom(owner),
        speed=walk,
        movement=max(walk, swim, fly),
        climb_speed=climb,
        swim_speed=swim,
        natural_flight=fly,
        flyby=form == "sky",
        size=size,
        ability_scores=abilities,
        darkvision=90 if form == "sea" else 60,
        saves={key: (score - 10) // 2 + pb for key, score in abilities.items()},
        skills=companion_skills(abilities, pb),
        spell_dc=owner.spell_dc,
        weapons={weapon.id: weapon},
        hit_dice=ranger.level(owner),
        hit_die=6 if form == "sky" else 8,
    )
    current = ctx.state.current.id
    ctx.state.creatures[unit.id] = unit
    ctx.state.order.insert(ctx.state.order.index(owner.id) + 1, unit.id)
    ctx.state.turn_index = ctx.state.order.index(current)
    ctx.emit(
        "primal_companion_placed",
        frame,
        owner=owner.id,
        target=unit.id,
        form=form,
        hp=hp,
    )
    trigger_zones(ctx, frame, unit)
    return unit


def setup(ctx):
    for key in list(ctx.state.order):
        owner = ctx.state.creatures[key]
        if (
            not ranger.subclass(owner, "beast-master")
            or owner.dead
            or companion(ctx.state, owner)
        ):
            continue
        if choices := spaces(ctx, owner):
            create(
                ctx,
                ActionFrame(
                    id=f"{ctx.state.id}:companion:{owner.id}", actor_id=owner.id
                ),
                owner,
                choices[0],
            )


def check_deploy(ctx, owner, frame):
    check_turn(ctx, owner)
    if (
        not ranger.subclass(owner, "beast-master")
        or companion(ctx.state, owner)
        or owner.ranger_companion_hp == 0
    ):
        raise ValueError("原初伴侣已经在场或暂不可用")
    choices = spaces(ctx, owner)
    if not choices or frame and frame.point not in choices:
        raise ValueError("请选择游侠 5 尺内的空格")


def deploy(ctx, frame):
    owner = actor_for(ctx, frame)
    create(ctx, frame, owner, frame.point)
    ctx.finish()


def active_beast(ctx, owner):
    unit = companion(ctx.state, owner)
    if not unit or disabled(unit):
        raise ValueError("原初伴侣无法行动")
    return unit


def tactics_target(ctx, unit, frame):
    if frame.option == "help":
        options = {target.id for target in help_targets(ctx, unit, None)}
        if len(frame.targets) != 1 or frame.targets[0] not in options:
            raise ValueError("请选择野兽能协助攻击的目标")
    elif frame.targets:
        raise ValueError("该命令无需选择目标")


def check_command(ctx, owner, frame):
    check_turn(ctx, owner)
    unit = active_beast(ctx, owner)
    if ranger.used(ctx, COMMAND, unit) or not (
        owner.bonus_actions or owner.actions or owner.ranger_attacks
    ):
        raise ValueError("本回合无法再次命令野兽")
    if frame is None:
        return
    payment = frame.payment or "bonus_actions"
    if payment not in {"bonus_actions", "attack"}:
        raise ValueError("请选择使用附赠动作或替代一次攻击")
    if (
        payment == "bonus_actions"
        and not owner.bonus_actions
        or payment == "attack"
        and (
            frame.option not in {"strike", "force"}
            or not (owner.actions or owner.ranger_attacks)
        )
    ):
        raise ValueError("该命令没有可用的动作资源")
    if frame.option in {"strike", "force"}:
        if frame.option == "force" and ranger.level(owner) < 7:
            raise ValueError("需要特殊训练才能造成力场伤害")
        limit = 2 if ranger.level(owner) >= 11 else 1
        if not 1 <= len(frame.targets) <= limit or any(
            key not in ctx.state.creatures
            or not legal_attack_target(
                ctx.state, unit, ctx.state.creatures[key], unit.weapons["beast-strike"]
            )
            for key in frame.targets
        ):
            raise ValueError("请选择可触及的野兽打击目标")
    elif frame.option in TACTICS:
        tactics_target(ctx, unit, frame)
    elif frame.option != "act" or frame.targets:
        raise ValueError("请选择野兽动作")


def tactical_action(ctx, frame, unit):
    action = frame.option
    trigger = frame.model_copy(update={"actor_id": unit.id})
    if action == "dash":
        unit.dashes += 1
        unit.movement = movement_budget(unit)
        ctx.emit("dash", trigger, actor=unit.id)
    elif action == "disengage":
        ranger.use_once(ctx, "disengage", unit)
        ctx.emit("disengage", trigger, actor=unit.id)
    elif action == "dodge":
        ctx.refresh_self_buff(trigger, unit, EVASION)
    else:
        target = ctx.state.creatures[frame.targets[0]]
        buff(ctx, trigger, target, ATTACK_HELP, seconds=6)
        ctx.emit("help", trigger, source=unit.id, target=target.id)


def command(ctx, frame):
    owner = actor_for(ctx, frame)
    unit = active_beast(ctx, owner)
    ranger.use_once(ctx, COMMAND, unit)
    if frame.payment == "attack":
        if owner.ranger_attacks:
            owner.ranger_attacks -= 1
        else:
            ctx.spend(frame, owner, action="actions")
            owner.ranger_attacks = int(ranger.level(owner) >= 5)
    else:
        ctx.spend(frame, owner, action="bonus_actions")
        if ranger.level(owner) >= 7:
            unit.bonus_actions = 1
    if frame.option in {"strike", "force"}:
        for key in frame.targets:
            ranger.queue_attack(
                ctx,
                frame,
                unit,
                key,
                "beast-strike",
                element="force" if frame.option == "force" else None,
            )
    elif frame.option in TACTICS:
        tactical_action(ctx, frame, unit)
    else:
        unit.actions = 1
    ctx.finish()


def check_training(ctx, owner, frame):
    check_turn(ctx, owner)
    unit = active_beast(ctx, owner)
    if not unit.bonus_actions or ranger.level(owner) < 7:
        raise ValueError("先用附赠动作命令原初伴侣")
    if frame:
        if frame.option not in TACTICS:
            raise ValueError("请选择特殊训练动作")
        tactics_target(ctx, unit, frame)


def training(ctx, frame):
    unit = companion(ctx.state, actor_for(ctx, frame))
    ctx.spend(frame, unit, action="bonus_actions")
    tactical_action(ctx, frame, unit)
    ctx.finish()


def check_restore(ctx, owner, frame):
    check_turn(ctx, owner)
    unit = companion(ctx.state, owner)
    if (
        not unit
        or not unit.dead
        or not owner.actions
        or unit.ranger_restore_round is not None
        or unit.died_round is not None
        and ctx.state.round - unit.died_round > 600
        or not nearby(ctx, owner, unit)
        or not any(owner.spell_slots.values())
        or ranger.used(ctx, "spellslot", owner)
    ):
        raise ValueError("必须触及阵亡的野兽并消耗一个可用的法术位")
    if frame and (frame.slot < 1 or not owner.spell_slots.get(str(frame.slot))):
        raise ValueError("请选择可用的一环或更高法术位")


def restore(ctx, frame):
    unit = companion(ctx.state, actor_for(ctx, frame))
    from .casting import spend_spell_slot

    spend_spell_slot(
        ctx, frame, actor_for(ctx, frame), frame.slot, REVIVE, budget="actions"
    )
    unit.ranger_restore_round = ctx.state.round + 10
    ctx.emit(
        "primal_companion_restoring",
        frame,
        target=unit.id,
        round=unit.ranger_restore_round,
    )
    ctx.finish()


def start_turn(ctx, frame, owner):
    from .effects import start_creature_turn

    unit = companion(ctx.state, owner)
    if not unit:
        return
    if (
        unit.ranger_restore_round is not None
        and unit.ranger_restore_round <= ctx.state.round
        and not owner.dead
    ):
        positions = spaces(ctx, owner, around=unit.location)
        if positions:
            unit.location = (
                unit.location
                if open_cell(ctx.state, unit.location, unit)
                else positions[0]
            )
            unit.hp = unit.max_hp
            unit.dead = False
            unit.died_round = unit.ranger_restore_round = None
            ctx.emit("primal_companion_restored", frame, target=unit.id)
    if not unit.hp:
        return
    unit.actions = int(disabled(owner))
    unit.bonus_actions = 0
    unit.reactions = 1
    clear_matching(
        ctx,
        frame,
        unit,
        lambda effect: effect.definition_id == EVASION and effect.source_id == unit.id,
    )
    start_creature_turn(ctx, unit)


def end_turn(ctx, owner):
    from .effects import end_creature_turn

    unit = companion(ctx.state, owner)
    if not unit or not unit.hp:
        return
    if (
        not disabled(unit)
        and not ranger.used(ctx, COMMAND, unit)
        and not (disabled(owner) and not unit.actions)
    ):
        frame = ActionFrame(
            id=f"{ctx.state.id}:beast-dodge:{ctx.state.revision}", actor_id=unit.id
        )
        ctx.refresh_self_buff(frame, unit, EVASION)
    end_creature_turn(ctx, unit)


def dismiss(ctx, frame, owner):
    unit = companion(ctx.state, owner)
    if unit and owner.dead and (unit.hp or unit.ranger_restore_round is not None):
        unit.hp = unit.temp_hp = 0
        unit.dead = True
        unit.ranger_restore_round = None
        drop_concentration(ctx, frame, unit)
        ctx.emit("primal_companion_dismissed", frame, target=unit.id)


def strike_element(actor, frame, original):
    return (
        "force" if actor.ranger_beast and frame.damage_choice == "force" else original
    )


def record_step(ctx, unit, previous, point):
    if unit.ranger_beast != "land":
        return
    from .geometry import distance

    if unit.ranger_trail and unit.ranger_trail[-1] != previous:
        unit.ranger_trail.clear()
    if not unit.ranger_trail:
        unit.ranger_trail.append(previous)
    if distance(ctx.state, previous, point) == 5:
        unit.ranger_trail = [*unit.ranger_trail[-4:], point]
    else:
        unit.ranger_trail.clear()


def charge(ctx, frame, actor, target):
    from .state import DamageDie
    from .geometry import distance

    if actor.ranger_beast != "land" or len(actor.ranger_trail) < 5:
        return
    trail = actor.ranger_trail[-5:]
    state = ctx.state
    if distance(state, trail[0], trail[-1]) == 20 and all(
        distance(state, a, target.location) == distance(state, b, target.location) + 5
        for a, b in zip(trail, trail[1:])
    ):
        frame.ranger_beast_charge = True
        element = strike_element(
            actor, frame, actor.weapons[frame.weapon_id].damage_type
        )
        frame.typed_damage.append(DamageDie(damage_type=element, sides=6))
        actor.ranger_trail.clear()


def after_hit(ctx, frame, actor, target):
    if not actor.ranger_beast or not target.hp:
        return
    if frame.ranger_beast_charge and target.size <= 3:
        target.prone = True
        ctx.emit("prone", frame, target=target.id)
    elif (
        actor.ranger_beast == "sea"
        and target.size <= actor.size + 1
        and not any(
            effect.definition_id == GRAPPLE and effect.source_id == actor.id
            for unit in ctx.state.creatures.values()
            for effect in unit.buff
        )
    ):
        buff(ctx, frame, target, GRAPPLE, dc=actor.spell_dc)


def share_spell(ctx, frame, caster, spell, effect):
    if (
        not ranger.subclass(caster, "beast-master", 15)
        or spell not in SHARED_SPELLS
        or frame.targets != [caster.id]
        or not ctx.journal
    ):
        return
    unit = companion(ctx.state, caster)
    if not unit or not unit.hp or not nearby(ctx, caster, unit, 30):
        return
    if not ask(ctx, frame, caster, SHARE, unit, "share"):
        return
    effect(
        ctx,
        frame.model_copy(
            update={"targets": [unit.id], "ranger_shared_target": unit.id}
        ),
    )


BEAST_ACTIONS = (
    Action(
        DEPLOY,
        "feature:beast-master-3-primal-companion",
        check_deploy,
        deploy,
        CastFrame,
    ),
    Action(
        COMMAND,
        "feature:beast-master-3-primal-companion",
        check_command,
        command,
        CastFrame,
    ),
    Action(
        TRAINING,
        "feature:beast-master-7-exceptional-training",
        check_training,
        training,
        CastFrame,
    ),
    Action(
        REVIVE,
        "feature:beast-master-3-primal-companion",
        check_restore,
        restore,
        CastFrame,
    ),
)
