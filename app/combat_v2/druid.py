"""Druid combat actions and their stable feature IDs."""

from app.battlefield import neighbors

from .actions import check_turn, forced_move, reveal
from .area_spells import area_creatures, make_area
from .druid_traits import (
    GUIDED,
    MOON_ADVANTAGE,
    NATURAL_RECOVERY,
    SANCTUARY,
    SEA_AURA,
    STAR_MAP,
    STARRY,
    WILD_SHAPE,
    circle,
    constellation,
    level,
    stellar_effect,
    wisdom,
    primal_strike,
    lunar_damage,
    PRIMAL_STRIKE,
    LUNAR_FORM,
)
from .effects import (
    BLINDED,
    buff,
    clear_matching,
    disabled,
    effect_expiry,
    has,
    movement_budget,
    save,
    settle_flight,
    trigger_zones,
)
from .geometry import at_distance, cell_at, open_cell, visible
from .spell_attacks import spell_strike
from .registry import Action, AttackDamageRule, Buff, Decision, TestReaction
from .casting import is_visible, summon_point
from .spells.level_03.effects import offer_counter
from .spells.level_01.familiar import summon_familiar
from .state import AttackFrame, CastFrame, Effect, PendingAction, Position, Weapon, Zone

COMPANION = "druid.wild_companion"
RESURGENCE = "druid.wild_resurgence"
RESURGENCE_SLOT = "druid.wild_resurgence.spell_slot"
ARCHDRUID_SLOT = "druid.archdruid.spell_slot"
LAND_AID = "druid.land.land_aid"
SANCTUARY_MOVE = "druid.land.nature_sanctuary.move"
MOON_STEP = "druid.moon.moonlight_step"
MOON_RESTORE = "druid.moon.moonlight_step.restore"
SEA_WRATH = "druid.sea.wrath"
SEA_STRIKE = "druid.sea.wrath.strike"
SEA_END = "druid.sea.wrath.dismiss"
OMEN = "druid.stars.cosmic_omen"
STAR_FORM = "druid.stars.form"
STAR_ARCHER = "druid.stars.archer"
STAR_END = "druid.stars.form.dismiss"
STAR_SWITCH = "druid.stars.switch"
STAR_SWITCH_ACTION = "druid.stars.switch.apply"
CONSTELLATIONS = ("archer", "chalice", "dragon")


def require(ctx, actor, *, minimum=0, subclass=None, budget=None, resource=None):
    check_turn(ctx, actor)
    if (
        level(actor) < minimum
        or (subclass and not circle(actor, subclass))
        or (budget and not getattr(actor, budget))
        or (resource and not actor.resources.get(resource))
    ):
        raise ValueError("Druid feature unavailable")


def restore(ctx, frame, actor, resource, amount=1):
    if resource.startswith("slot:"):
        slots = actor.spell_slots
        slot = resource.split(":")[1]
        slots[slot] = slots.get(slot, 0) + amount
    else:
        actor.resources[resource] = actor.resources.get(resource, 0) + amount
    ctx.emit("restored", frame, owner=actor.id, resource=resource, amount=amount)


def evergreen(ctx, frame, unit):
    if level(unit) >= 20 and not unit.resources.get(WILD_SHAPE):
        restore(ctx, frame, unit, WILD_SHAPE)


def has_slot(actor, minimum=1, frame=None):
    return any(
        actor.spell_slots.get(str(rank), 0)
        for rank in (range(minimum, 10) if frame is None else [frame.slot])
        if minimum <= rank <= 9
    )


def check_companion(ctx, actor, frame):
    from .druid_traits import can_cast
    from .spells.level_02.areas import blocks_verbal

    require(ctx, actor, minimum=2, budget="actions")
    if not can_cast(actor, "spell.find-familiar") or blocks_verbal(ctx.state, actor):
        raise ValueError("Cannot cast Wild Companion in this form")
    slot_allowed = f"spellslot:{actor.id}" not in ctx.state.used_this_turn
    shape = actor.resources.get(WILD_SHAPE, 0)
    if frame is None:
        if shape or (slot_allowed and has_slot(actor)):
            return
    else:
        summon_point(ctx, frame)
        if (frame.slot == 0 and shape) or (
            slot_allowed and has_slot(actor, frame=frame)
        ):
            return
    raise ValueError("Wild Companion requires Wild Shape or a spell slot")


def companion(ctx, frame):
    actor = ctx.state.creatures[frame.actor_id]
    if frame.stage == "build":
        if frame.slot:
            ctx.spend(frame, actor, action="actions", slot=str(frame.slot))
            ctx.state.used_this_turn.append(f"spellslot:{actor.id}")
        else:
            ctx.spend(frame, actor, action="actions", resource=WILD_SHAPE)
        reveal(ctx, frame, actor, "verbal_spell")
        frame.stage = "counter"
    if frame.stage == "counter":
        if offer_counter(ctx, frame):
            return
        summon_familiar(ctx, frame, creature_type="fey", until_long_rest=True)
    ctx.finish()


def check_resurgence(ctx, actor, frame):
    require(ctx, actor, minimum=5)
    key = f"{RESURGENCE}:{actor.id}"
    if (
        actor.resources.get(WILD_SHAPE)
        or key in ctx.state.used_this_turn
        or not has_slot(actor, frame=frame)
    ):
        raise ValueError(
            "Wild Resurgence requires an empty Wild Shape pool and a spell slot"
        )


def resurgence(ctx, frame):
    actor = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, actor, slot=str(frame.slot))
    restore(ctx, frame, actor, WILD_SHAPE)
    ctx.state.used_this_turn.append(f"{RESURGENCE}:{actor.id}")
    ctx.finish()


def check_shape_to_slot(ctx, actor, frame, *, archdruid=False):
    resource = ARCHDRUID_SLOT if archdruid else RESURGENCE_SLOT
    require(ctx, actor, minimum=20 if archdruid else 5, resource=WILD_SHAPE)
    if not actor.resources.get(resource, 1):
        raise ValueError("Rest before converting another spell slot")
    if frame and (
        (
            archdruid
            and (
                frame.slot not in (2, 4, 6, 8)
                or frame.slot // 2 > actor.resources[WILD_SHAPE]
            )
        )
        or (not archdruid and frame.slot not in (0, 1))
    ):
        raise ValueError("Invalid slot to restore")


def shape_to_slot(ctx, frame, *, archdruid=False):
    actor = ctx.state.creatures[frame.actor_id]
    resource, rank = (ARCHDRUID_SLOT, frame.slot) if archdruid else (RESURGENCE_SLOT, 1)
    actor.resources.setdefault(resource, 1)
    ctx.spend(frame, actor, resource=resource)
    ctx.spend(
        frame, actor, resource=WILD_SHAPE, resource_amount=rank // 2 if archdruid else 1
    )
    restore(ctx, frame, actor, f"slot:{rank}")
    ctx.finish()


# Circle of the Land


def area_for(ctx, frame, shape, size, feet):
    return make_area(ctx, frame.model_copy(update={"targets": []}), shape, size, feet)


def aid_targets(ctx, frame):
    area = area_for(ctx, frame, "sphere", 10, 60)
    selected = set(frame.targets)
    eligible = {unit.id: unit for unit in area_creatures(ctx.state, area)}
    heal = ctx.state.creatures.get(frame.secondary_target_id)
    if (
        len(selected) != len(frame.targets)
        or not selected <= eligible.keys()
        or (heal and not area.reaches(ctx.state, heal.location, heal.altitude))
        or (frame.secondary_target_id and (not heal or (heal.familiar and not heal.hp)))
        or (not selected and not heal)
    ):
        raise ValueError("Choose unique creatures within Land's Aid")
    return [eligible[key] for key in frame.targets], heal


def check_aid(ctx, actor, frame):
    require(ctx, actor, subclass="land", budget="actions", resource=WILD_SHAPE)
    if frame:
        aid_targets(ctx, frame)


def land_aid(ctx, frame):
    actor = ctx.state.creatures[frame.actor_id]
    victims, heal = aid_targets(ctx, frame)
    ctx.spend(frame, actor, action="actions", resource=WILD_SHAPE)
    count = 2 + (level(actor) >= 10) + (level(actor) >= 14)
    if victims:
        damage = sum(ctx.roll(frame, 6, "lands_aid_damage") for _ in range(count))
        for unit in victims:
            result = save(ctx, frame, unit, "con", actor.spell_dc)
            ctx.damage(
                frame, unit, damage // 2 if result else damage, damage_type="necrotic"
            )
    if heal:
        ctx.heal(
            frame,
            heal,
            sum(ctx.roll(frame, 6, "lands_aid_healing") for _ in range(count)),
        )
    ctx.finish()


def active_sanctuary(ctx, actor):
    return next(
        (
            zone
            for zone in ctx.state.zones
            if zone.effect.definition_id == SANCTUARY
            and zone.effect.source_id == actor.id
        ),
        None,
    )


def sanctuary_area(ctx, actor, frame, zone=None):
    area = area_for(ctx, frame, "cube", 15, 120)
    if frame.targets or (
        zone and at_distance(ctx.state, zone.center, frame.point) > 60
    ):
        raise ValueError("Invalid Nature's Sanctuary destination")
    return area


def check_sanctuary(ctx, actor, frame, *, move=False):
    require(
        ctx,
        actor,
        minimum=14,
        subclass="land",
        budget="bonus_actions" if move else "actions",
        resource=None if move else WILD_SHAPE,
    )
    if not actor.druid_land:
        raise ValueError("Choose a terrain for your circle")
    zone = active_sanctuary(ctx, actor) if move else None
    if move and not zone:
        raise ValueError("Nature's Sanctuary is inactive")
    if frame:
        sanctuary_area(ctx, actor, frame, zone)


def sanctuary(ctx, frame, *, move=False):
    actor = ctx.state.creatures[frame.actor_id]
    old = active_sanctuary(ctx, actor)
    area = sanctuary_area(ctx, actor, frame, old if move else None)
    ctx.spend(
        frame,
        actor,
        action="bonus_actions" if move else "actions",
        resource=None if move else WILD_SHAPE,
    )
    cells = [
        cell.location
        for cell in ctx.state.cells
        if area.reaches(ctx.state, cell.location)
    ]
    if move:
        old.center, old.cells = frame.point, cells
    else:
        if old:
            ctx.state.zones.remove(old)
        ctx.state.zones.append(
            Zone(
                effect=Effect(
                    instance_id=frame.id,
                    definition_id=SANCTUARY,
                    source_id=actor.id,
                    expires_round=effect_expiry(ctx.state, 60),
                ),
                center=frame.point,
                cells=cells,
                created_round=ctx.state.round,
            )
        )
    ctx.emit(
        "zone_moved" if move else "zone",
        frame,
        definition_id=SANCTUARY,
        point=frame.point.model_dump(),
    )
    ctx.finish()


# Circle of the Moon


def moon_destination(ctx, actor, frame):
    board = ctx.state
    if (
        not frame.point
        or frame.point == actor.location
        or len(frame.targets) > 1
        or not open_cell(board, frame.point, actor)
        or at_distance(board, actor.location, frame.point, actor.altitude) > 30
        or not visible(board, actor, frame.point)
    ):
        raise ValueError("Choose a visible free cell within 30 feet")
    if not frame.targets and frame.companion_point is None:
        return None
    ally = board.creatures.get(frame.targets[0]) if frame.targets else None
    point = frame.companion_point
    if (
        not circle(actor, "moon", 14)
        or not ally
        or not point
        or not ally.hp
        or ally is actor
        or not ctx.state.allied(ally, actor)
        or at_distance(
            board, actor.location, ally.location, actor.altitude, ally.altitude
        )
        > 10
        or point == frame.point
        or not open_cell(board, point, ally)
        or not visible(board, actor, point)
        or at_distance(board, frame.point, point) > 10
    ):
        raise ValueError("Choose a willing companion and a nearby visible cell")
    return ally


def check_moon_step(ctx, actor, frame):
    require(
        ctx,
        actor,
        minimum=10,
        subclass="moon",
        budget="bonus_actions",
        resource=MOON_STEP,
    )
    if frame:
        moon_destination(ctx, actor, frame)


def moon_step(ctx, frame):
    actor = ctx.state.creatures[frame.actor_id]
    ally = moon_destination(ctx, actor, frame)
    ctx.spend(frame, actor, action="bonus_actions", resource=MOON_STEP)
    arrivals = [(actor, frame.point)]
    if ally:
        arrivals.append((ally, frame.companion_point))
    previous = [(unit.location, unit.altitude) for unit, _ in arrivals]
    for unit, point in arrivals:
        unit.location, unit.altitude = point, 0
        ctx.emit("teleport", frame, target=unit.id, point=point.model_dump())
    buff(ctx, frame, actor, MOON_ADVANTAGE)
    for (unit, _), origin in zip(arrivals, previous):
        trigger_zones(ctx, frame, unit, previous=origin)
    ctx.finish()


def check_moon_restore(ctx, actor, frame):
    require(ctx, actor, minimum=10, subclass="moon")
    if actor.resources.get(MOON_STEP, 0) >= max(1, wisdom(actor)) or not has_slot(
        actor, 2, frame
    ):
        raise ValueError("Choose a level 2 or higher spell slot")


def moon_restore(ctx, frame):
    actor = ctx.state.creatures[frame.actor_id]
    ctx.spend(frame, actor, slot=str(frame.slot))
    restore(ctx, frame, actor, MOON_STEP)
    ctx.finish()


# Circle of the Sea


def aura_effects(unit):
    return [row for row in unit.buff if row.definition_id == SEA_AURA]


def aura_source(ctx, actor, frame):
    effects = aura_effects(actor)
    key = frame.option if frame else None
    matching = [row for row in effects if key is None or row.source_id == key]
    if not matching or (frame and len(matching) > 1):
        raise ValueError("Choose an active Sea aura source")
    return ctx.state.creatures[matching[0].source_id]


def sea_cluster(ctx, actor, frame):
    group = frame.option or "self"
    if group == "self":
        if frame.secondary_target_id:
            raise ValueError("Unexpected aura recipient")
        return [actor]
    if group not in {"ally", "both"} or not circle(actor, "sea", 14):
        raise ValueError("Oceanic Gift is unavailable")
    ally = ctx.state.creatures.get(frame.secondary_target_id)
    if (
        not ally
        or ally is actor
        or not ctx.state.allied(ally, actor)
        or disabled(ally)
        or at_distance(
            ctx.state, actor.location, ally.location, actor.altitude, ally.altitude
        )
        > 60
    ):
        raise ValueError("Select a willing creature within 60 feet")
    return [actor, ally] if group == "both" else [ally]


def sea_target(ctx, source, holder, frame, *, optional):
    if optional and not frame.targets:
        if frame.point:
            raise ValueError("Choose a target before a destination")
        return None, []
    radius = 10 if circle(source, "sea", 6) else 5
    target = (
        ctx.state.creatures.get(frame.targets[0]) if len(frame.targets) == 1 else None
    )
    if (
        not target
        or target is holder
        or not target.hp
        or not is_visible(ctx, holder, target, radius)
    ):
        raise ValueError("Target must be visible inside the Sea aura")
    if frame.point is None:
        return target, []
    if target.size > 3 or target.altitude:
        raise ValueError("This target cannot be pushed along the ground")
    queue = [(target.location, [])]
    while queue:
        origin, path = queue.pop(0)
        if origin == frame.point and path:
            return target, path
        if len(path) >= 3:
            continue
        for raw in neighbors(origin.model_dump()):
            point = Position.model_validate(raw)
            if (
                open_cell(ctx.state, point, target, transit=point != frame.point)
                and cell_at(ctx.state, point).height
                == cell_at(ctx.state, origin).height
                and at_distance(ctx.state, holder.location, point, holder.altitude)
                > at_distance(ctx.state, holder.location, origin, holder.altitude)
            ):
                queue.append((point, [*path, point]))
    raise ValueError(
        "Push destination must be at most 15 feet away and farther from the aura holder"
    )


def sea_hit(ctx, frame, source, target, path):
    if target is None or save(ctx, frame, target, "con", source.spell_dc):
        return
    amount = sum(
        ctx.roll(frame, 6, "wrath_of_the_sea") for _ in range(max(1, wisdom(source)))
    )
    ctx.damage(frame, target, amount, damage_type="cold")
    if target.hp and path:
        forced_move(ctx, frame, target, path)


def opening_strikes(frame, recipients):
    if frame.payment not in (None, "ally"):
        raise ValueError("Invalid aura to use for the first strike")
    if len(frame.targets) == 2 and len(recipients) == 2 and not frame.payment:
        return [
            (holder, frame.model_copy(update={"targets": [key], "point": point}))
            for holder, key, point in zip(
                recipients, frame.targets, (frame.point, frame.companion_point)
            )
        ]
    if (
        len(frame.targets) > 1
        or frame.companion_point
        or (len(recipients) < 2 and frame.payment)
    ):
        raise ValueError("Declare a second strike only when creating both auras")
    holder = recipients[-1] if frame.payment == "ally" else recipients[0]
    return [(holder, frame)]


def check_sea_start(ctx, actor, frame):
    require(ctx, actor, subclass="sea", budget="bonus_actions", resource=WILD_SHAPE)
    if frame:
        recipients = sea_cluster(ctx, actor, frame)
        if len(recipients) > actor.resources[WILD_SHAPE]:
            raise ValueError("Two recipients cost two Wild Shape uses")
        for holder, strike in opening_strikes(frame, recipients):
            sea_target(ctx, actor, holder, strike, optional=True)


def sea_start(ctx, frame):
    actor = ctx.state.creatures[frame.actor_id]
    recipients = sea_cluster(ctx, actor, frame)
    strikes = opening_strikes(frame, recipients)
    recipient_ids = {unit.id for unit in recipients}
    ctx.spend(
        frame,
        actor,
        action="bonus_actions",
        resource=WILD_SHAPE,
        resource_amount=len(recipients),
    )
    for unit in ctx.state.creatures.values():
        previous = next(
            (row for row in aura_effects(unit) if row.source_id == actor.id), None
        )
        if unit.id in recipient_ids:
            if previous:
                unit.buff.remove(previous)
            buff(
                ctx,
                frame,
                unit,
                SEA_AURA,
                option="stormborn" if circle(actor, "sea", 10) else None,
            )
        elif previous:
            clear_matching(
                ctx, frame, unit, lambda row: row.instance_id == previous.instance_id
            )
    ctx.state.used_this_turn.append(f"{SEA_WRATH}:{actor.id}")
    for holder, strike in strikes:
        if disabled(holder):
            continue
        # A first strike can move or defeat the second strike's target.
        target = ctx.state.creatures[strike.targets[0]] if strike.targets else None
        radius = 10 if circle(actor, "sea", 6) else 5
        if not target or not target.hp or not is_visible(ctx, holder, target, radius):
            continue
        try:
            target, path = sea_target(ctx, actor, holder, strike, optional=False)
        except ValueError:
            path = []
        sea_hit(ctx, frame, actor, target, path)
    ctx.finish()


def check_sea_use(ctx, actor, frame, *, dismiss=False):
    require(ctx, actor, budget=None if dismiss else "bonus_actions")
    source = aura_source(ctx, actor, frame)
    if not dismiss and f"{SEA_WRATH}:{source.id}" in ctx.state.used_this_turn:
        raise ValueError("The aura can strike again on a later turn")
    if frame and not dismiss:
        sea_target(ctx, source, actor, frame, optional=False)


def sea_use(ctx, frame, *, dismiss=False):
    actor = ctx.state.creatures[frame.actor_id]
    source = aura_source(ctx, actor, frame)
    if dismiss:
        clear_matching(
            ctx,
            frame,
            actor,
            lambda row: row.definition_id == SEA_AURA and row.source_id == source.id,
        )
    else:
        target, path = sea_target(ctx, source, actor, frame, optional=False)
        ctx.spend(frame, actor, action="bonus_actions")
        sea_hit(ctx, frame, source, target, path)
    ctx.finish()


# Circle of the Stars


def arrow_target(ctx, actor, frame, *, optional):
    if not frame.targets and optional:
        return None
    target = (
        ctx.state.creatures.get(frame.targets[0]) if len(frame.targets) == 1 else None
    )
    if (
        not target
        or not target.hp
        or target is actor
        or not is_visible(ctx, actor, target, 60)
    ):
        raise ValueError("Choose a visible Archer target within 60 feet")
    return target


def check_starry(ctx, actor, frame):
    require(ctx, actor, subclass="stars", budget="bonus_actions", resource=WILD_SHAPE)
    if frame:
        if frame.option not in CONSTELLATIONS or (
            frame.option != "archer" and frame.targets
        ):
            raise ValueError("Choose one constellation")
        if frame.option == "archer":
            arrow_target(ctx, actor, frame, optional=True)


def star_arrow(ctx, frame, actor, target):
    spell_strike(
        ctx,
        frame,
        target,
        Weapon(
            id="starry-archer",
            kind="spell",
            mode="ranged",
            reach=60,
            attack_bonus=actor.spell_attack,
            damage_dice=2 if circle(actor, "stars", 10) else 1,
            damage_sides=8,
            damage_bonus=wisdom(actor),
            damage_type="radiant",
        ),
    )


def starry(ctx, frame):
    actor = ctx.state.creatures[frame.actor_id]
    if frame.stage == "complete":
        ctx.finish()
        return
    target = (
        arrow_target(ctx, actor, frame, optional=True)
        if frame.option == "archer"
        else None
    )
    ctx.spend(frame, actor, action="bonus_actions", resource=WILD_SHAPE)
    previous = stellar_effect(actor)
    if previous:
        actor.buff.remove(previous)
    buff(ctx, frame, actor, STARRY, option=frame.option)
    ctx.state.used_this_turn.append(f"{STAR_FORM}:{actor.id}")
    settle_flight(ctx, frame, actor)
    if target and actor.hp:
        star_arrow(ctx, frame, actor, target)
    else:
        ctx.finish()


def check_star_arrow(ctx, actor, frame):
    require(ctx, actor, subclass="stars", budget="bonus_actions")
    if (
        constellation(actor) != "archer"
        or f"{STAR_FORM}:{actor.id}" in ctx.state.used_this_turn
    ):
        raise ValueError("Archer constellation is inactive")
    if frame:
        arrow_target(ctx, actor, frame, optional=False)


def archer(ctx, frame):
    actor = ctx.state.creatures[frame.actor_id]
    if frame.stage == "complete":
        ctx.finish()
        return
    target = arrow_target(ctx, actor, frame, optional=False)
    ctx.spend(frame, actor, action="bonus_actions")
    star_arrow(ctx, frame, actor, target)


def check_star_end(ctx, actor, frame):
    require(ctx, actor, subclass="stars")
    if not constellation(actor):
        raise ValueError("Starry Form is inactive")


def star_end(ctx, frame):
    clear_matching(
        ctx,
        frame,
        ctx.state.creatures[frame.actor_id],
        lambda row: row.definition_id == STARRY,
    )
    ctx.finish()


def offer_star_switch(ctx, frame, unit):
    old = constellation(unit)
    if not old or not circle(unit, "stars", 10) or disabled(unit):
        return
    ctx.state.pending = PendingAction(action_id=STAR_SWITCH_ACTION, frame=frame)
    ctx.offer(
        frame,
        unit,
        STAR_SWITCH,
        unit.id,
        target_ids=(key for key in CONSTELLATIONS if key != old),
    )


def switch_star(ctx, frame, unit):
    stellar_effect(unit).option = ctx.chosen_target_id
    unit.movement = movement_budget(unit)
    settle_flight(ctx, frame, unit)
    ctx.emit("constellation", frame, target=unit.id, option=ctx.chosen_target_id)


def check_switch(ctx, actor, frame):
    raise ValueError("Constellations switch only through the start-of-turn prompt")


def omen_option(ctx, owner, subject, purpose):
    if (
        circle(owner, "stars", 6)
        and owner.star_omen
        and owner.reactions
        and owner.resources.get(OMEN)
        and not disabled(owner)
        and not has(owner, BLINDED)
        and is_visible(ctx, owner, subject, 30)
    ):
        return owner.star_omen
    return None


def apply_omen(ctx, frame, owner):
    ctx.spend(frame, owner, action="reactions", resource=OMEN)
    amount = ctx.roll(frame, 6, OMEN)
    return amount if owner.star_omen == "weal" else -amount


def refresh_druid_effects(ctx, frame):
    ctx.state.zones[:] = [
        zone
        for zone in ctx.state.zones
        if zone.effect.definition_id != SANCTUARY
        or not disabled(ctx.state.creatures[zone.effect.source_id])
    ]
    for unit in ctx.state.creatures.values():
        if disabled(unit):
            if unit.form:
                from .forms import revert

                revert(ctx, frame, unit)
            if aura_effects(unit) or stellar_effect(unit):
                clear_matching(
                    ctx,
                    frame,
                    unit,
                    lambda row: row.definition_id in {SEA_AURA, STARRY},
                )


def action(key, source, check, handler):
    return Action(key, f"feature:{source}", check, handler, CastFrame)


DRUID_ACTIONS = (
    action(COMPANION, "druid-2-wild-companion", check_companion, companion),
    action(RESURGENCE, "druid-5-wild-resurgence", check_resurgence, resurgence),
    action(
        RESURGENCE_SLOT, "druid-5-wild-resurgence", check_shape_to_slot, shape_to_slot
    ),
    action(
        ARCHDRUID_SLOT,
        "druid-20-archdruid",
        lambda c, a, f: check_shape_to_slot(c, a, f, archdruid=True),
        lambda c, f: shape_to_slot(c, f, archdruid=True),
    ),
    action(LAND_AID, "circle-of-the-land-3-land-s-aid", check_aid, land_aid),
    action(
        SANCTUARY,
        "circle-of-the-land-14-nature-s-sanctuary",
        check_sanctuary,
        sanctuary,
    ),
    action(
        SANCTUARY_MOVE,
        "circle-of-the-land-14-nature-s-sanctuary",
        lambda c, a, f: check_sanctuary(c, a, f, move=True),
        lambda c, f: sanctuary(c, f, move=True),
    ),
    action(
        MOON_STEP, "circle-of-the-moon-10-moonlight-step", check_moon_step, moon_step
    ),
    action(
        MOON_RESTORE,
        "circle-of-the-moon-10-moonlight-step",
        check_moon_restore,
        moon_restore,
    ),
    action(
        SEA_WRATH, "circle-of-the-sea-3-wrath-of-the-sea", check_sea_start, sea_start
    ),
    action(SEA_STRIKE, "circle-of-the-sea-3-wrath-of-the-sea", check_sea_use, sea_use),
    action(
        SEA_END,
        "circle-of-the-sea-3-wrath-of-the-sea",
        lambda c, a, f: check_sea_use(c, a, f, dismiss=True),
        lambda c, f: sea_use(c, f, dismiss=True),
    ),
    action(STAR_FORM, "circle-of-the-stars-3-starry-form", check_starry, starry),
    action(STAR_ARCHER, "circle-of-the-stars-3-archer", check_star_arrow, archer),
    action(STAR_END, "circle-of-the-stars-3-starry-form", check_star_end, star_end),
    action(
        STAR_SWITCH_ACTION,
        "circle-of-the-stars-10-twinkling-constellations",
        check_switch,
        lambda c, f: c.finish(),
    ),
)
DRUID_BUFFS = (
    Buff(MOON_ADVANTAGE, "feature:circle-of-the-moon-10-moonlight-step"),
    Buff(STARRY, "feature:circle-of-the-stars-3-starry-form"),
    Buff(GUIDED, "spell:guiding-bolt"),
    Buff(SEA_AURA, "feature:circle-of-the-sea-3-wrath-of-the-sea"),
)
DRUID_DECISIONS = (
    Decision(
        STAR_SWITCH,
        "feature:circle-of-the-stars-10-twinkling-constellations",
        switch_star,
    ),
)

DRUID_TEST_REACTIONS = (
    TestReaction(
        OMEN, "feature:circle-of-the-stars-6-cosmic-omen", omen_option, apply_omen
    ),
)
DRUID_ATTACK_DAMAGE = (
    AttackDamageRule(PRIMAL_STRIKE, "feature:druid-7-elemental-fury", primal_strike),
    AttackDamageRule(
        LUNAR_FORM, "feature:circle-of-the-moon-14-lunar-form", lunar_damage
    ),
)
