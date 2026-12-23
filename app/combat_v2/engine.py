"""Command boundary for the isolated combat slice."""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from pydantic import Field

from .actions import refresh_conditions
from .content import REGISTRY
from .d20 import TestInterrupted, TestJournal, test
from .registry import Registry
from .resolution import Context
from .state import (
    AttackFrame,
    BattleState,
    DeferredTest,
    ActionFrame,
    CastFrame,
    MoveFrame,
    MetamagicChoice,
    MonkStrike,
    PendingAction,
    Position,
    Record,
    UtilityFrame,
)


class Act(Record):
    action_id: str
    actor_id: str
    target_id: str | None = None
    weapon_id: str | None = None
    item_id: str | None = None
    weapon_use: Literal["melee", "ranged", "thrown"] | None = None
    two_handed: bool | None = None
    mastery: bool | None = None
    mastery_override: Literal["push", "sap", "slow"] | None = None
    replace_attack: bool = False
    light_points: list[Position] = Field(default_factory=list, max_length=4)
    area_points: list[Position] = Field(default_factory=list, max_length=10)
    reckless: bool | None = None
    cunning_strikes: list[
        Literal["poison", "trip", "withdraw", "daze", "knockout", "obscure", "stealth"]
    ] = Field(default_factory=list, max_length=2)
    brutal_strikes: list[
        Literal["forceful", "hamstring", "staggering", "sundering"]
    ] = Field(default_factory=list, max_length=2)
    path_power: str | None = None
    long_travel: bool = False
    travel_allies: dict[str, Position] = Field(default_factory=dict, max_length=6)
    primal_type: Literal["cold", "fire", "lightning", "thunder"] | None = None
    lunar_bonus: bool = True
    push_distance: Literal[0, 5, 10] = 10
    cleave_target_id: str | None = None
    path: list[Position] = Field(default_factory=list)
    altitude: int | None = None
    targets: list[str] = Field(default_factory=list)
    protected: list[str] = Field(default_factory=list)
    monk_strikes: list[MonkStrike] = Field(default_factory=list, max_length=3)
    point: Position | None = None
    option: str | None = None
    payment: str | None = None
    overchannel: bool = False
    pact_charisma: bool = True
    psychic_damage: bool = False
    through_gaze: bool = False
    through_duplicate: bool = False
    quickened: bool = False
    metamagic: list[MetamagicChoice] = Field(default_factory=list, max_length=4)
    free_metamagic: str | None = None
    allocations: dict[str, int] = Field(default_factory=dict)
    shape_choices: dict[str, str] = Field(default_factory=dict)
    recover_slot: int | None = Field(default=None, ge=1, le=5)
    secondary_target_id: str | None = None
    companion_point: Position | None = None
    independent_summon: bool = False
    slot: int = 0
    dice_count: int | None = Field(default=None, ge=1)
    use_haste: bool = False
    skill: (
        Literal[
            "stealth",
            "perception",
            "investigation",
            "athletics",
            "acrobatics",
            "intimidation",
            "persuasion",
            "deception",
            "performance",
        ]
        | None
    ) = None
    interaction: str | None = None
    revision: int


class Answer(Record):
    window_id: str
    target_id: str | None = None
    accept: bool
    radiant: bool = False
    lunar_bonus: bool = True
    revision: int


@dataclass(frozen=True)
class Outcome:
    state: BattleState
    events: list[dict] = field(default_factory=list)


class CombatEngine:
    def __init__(self, dice: Callable[[int], int], registry: Registry = REGISTRY):
        self.dice = dice
        self.registry = registry

    def context(self, state, journal=None):
        return Context(state, self.registry, self.dice, journal=journal)

    def act(self, state: BattleState, controller: str, command: Act) -> Outcome:
        return self._execute(state, "act", controller, command.model_dump())

    def answer(self, state: BattleState, controller: str, command: Answer) -> Outcome:
        deferred = state.deferred_test
        if deferred is None:
            return self._execute(state, "answer", controller, command.model_dump())
        window = deferred.window
        if command.revision != state.revision or command.window_id != window.id:
            raise ValueError("Decision changed")
        if window.controller != controller:
            raise PermissionError("Decision belongs to another player")
        if command.radiant or not command.lunar_bonus:
            raise ValueError("Invalid option for this decision")
        if command.accept and window.target_ids:
            if command.target_id not in window.target_ids:
                raise ValueError("Choose an eligible decision target")
        elif command.target_id is not None:
            raise ValueError("This decision does not accept a target")
        base = state.model_copy(
            update={"revision": deferred.base_revision, "deferred_test": None}
        )
        return self._execute(
            base,
            deferred.operation,
            deferred.controller,
            deferred.arguments,
            journal=TestJournal(
                [list(roll) for roll in deferred.rolls],
                [
                    *deferred.answers,
                    (
                        command.target_id
                        if command.target_id is not None
                        else command.accept
                    ),
                ],
            ),
            visible_revision=state.revision + 1,
        )

    def end_turn(self, state: BattleState, controller: str, revision: int) -> Outcome:
        return self._execute(state, "end_turn", controller, {"revision": revision})

    def roll_initiative(self, state: BattleState, revision: int, *, surprised=()) -> Outcome:
        """Initialize a new roster in the combat server before accepting turns."""
        return self._execute(state, "initiative", "", {"revision": revision, "surprised": surprised})

    def _execute(
        self,
        state,
        operation,
        controller,
        arguments,
        *,
        journal=None,
        visible_revision=None,
    ):
        if state.deferred_test:
            raise ValueError("Resolve the pending D20 reaction first")
        # A D20 reaction checkpoints the command's input and its dice. Resume
        # against that same input so no costs, movement or damage are applied twice.
        journal = journal or TestJournal()
        visible_revision = visible_revision or state.revision + 1
        try:
            if operation == "act":
                outcome = self._act(
                    state, controller, Act.model_validate(arguments), journal
                )
            elif operation == "answer":
                outcome = self._answer(
                    state, controller, Answer.model_validate(arguments), journal
                )
            elif operation == "end_turn":
                outcome = self._end_turn(
                    state, controller, arguments["revision"], journal
                )
            else:
                outcome = self._initiative(
                    state, arguments["revision"], journal, arguments.get("surprised", ()),
                )
        except TestInterrupted as pause:
            draft = state.model_copy(deep=True)
            draft.revision = visible_revision
            pause.window.revision = visible_revision
            draft.deferred_test = DeferredTest(
                window=pause.window,
                operation=operation,
                arguments=arguments,
                controller=controller,
                base_revision=state.revision,
                rolls=journal.rolls,
                answers=journal.answers,
            )
            return Outcome(draft)
        outcome.state.revision = visible_revision
        if outcome.state.decision:
            outcome.state.decision.revision = visible_revision
        return outcome

    def _initiative(self, state, revision, journal, surprised):
        from .feats import FATE, has_feat, proficiency_bonus, swap_initiative
        from .druid import evergreen
        from .effects import burn_objects_at_round_start, start_creature_turn
        from .monk import initiative
        from . import fighter, fighter_maneuvers, ranger
        from .bard import initiative as bard_initiative
        from .bard_colleges import tandem
        from .rogue import subclass as rogue_subclass
        from .barbarian import (
            initiative as barbarian_initiative,
            level as barbarian_level,
        )

        if state.initiative_rolled or state.revision != 0 or state.pending:
            raise ValueError("Initiative can only be rolled for a new battle")
        if (
            not isinstance(surprised, (list, tuple))
            or any(not isinstance(key, str) or key not in state.creatures for key in surprised)
            or len(set(surprised)) != len(surprised)
        ):
            raise ValueError("surprised 必须列出不重复的开战队员ID或敌人ref。")
        surprised = set(surprised)
        draft = self.new_draft(state, revision)
        ctx = self.context(draft, journal)
        for unit in draft.creatures.values():
            bard_initiative(
                ctx,
                ActionFrame(id=f"{draft.id}:initiative:{unit.id}", actor_id=unit.id),
                unit,
            )
        tandem_bonus = tandem(
            ctx, ActionFrame(id=f"{draft.id}:tandem", actor_id=draft.current.id)
        )
        for key in draft.order:
            unit = draft.creatures[key]
            if unit.ranger_beast:
                continue
            if FATE in unit.resources:
                unit.resources[FATE] = 1
            frame = ActionFrame(id=f"{draft.id}:initiative:{key}", actor_id=key)
            evergreen(ctx, frame, unit)
            natural, omen = test(
                ctx,
                frame,
                unit,
                "initiative",
                advantage=barbarian_level(unit) >= 7
                or rogue_subclass(unit, "assassin", 3)
                or fighter.subclass(unit, "champion"),
                disadvantage=key in surprised,
            )
            initiative(ctx, frame, unit)
            barbarian_initiative(ctx, frame, unit)
            from .warlock_patrons import dark_luck

            total = (
                natural
                + (unit.ability_scores.get("dex", 10) - 10) // 2
                + omen
                + (proficiency_bonus(unit) if has_feat(unit, "alert") else 0)
                + tandem_bonus.get(unit.id, 0)
                + fighter_maneuvers.check_bonus(ctx, frame, unit, "initiative")
                + (ranger.wisdom(unit) if ranger.subclass(unit, "gloom-stalker") else 0)
            )
            unit.initiative = total + dark_luck(
                ctx, frame, unit, "initiative", total, None
            )
            ctx.emit(
                "initiative", frame, target=key, total=unit.initiative,
                **({"surprised": True} if key in surprised else {}),
            )
        swap_initiative(ctx)
        draft.initiative_rolled = True
        draft.order.sort(key=lambda key: draft.creatures[key].initiative, reverse=True)
        draft.turn_index = 0
        from .ranger_companion import setup

        setup(ctx)
        draft.opening_started = [draft.current.id]
        burn_objects_at_round_start(ctx)
        self.record_turn(ctx)
        start_creature_turn(ctx, draft.current)
        if draft.reaction_attacks:
            self.resume(ctx)
        return Outcome(draft, ctx.events)

    def valid_act(self, state: BattleState, actor_id: str):
        """Available action IDs are a projection, not authoritative saved data."""
        if state.deferred_test:
            return []
        ctx = self.context(state)
        from .spells.level_04.polymorph import validate_action

        actor = state.creatures[actor_id]
        available = []
        for entry in self.registry.actions.values():
            try:
                validate_action(actor, entry.id)
                entry.check(ctx, actor, None)
            except ValueError:
                continue
            available.append(entry.id)
        return available

    @staticmethod
    def new_draft(state, revision):
        if state.revision != revision:
            raise ValueError("Battle revision changed")
        draft = state.model_copy(deep=True)
        draft.revision += 1
        return draft

    def _act(
        self, state: BattleState, controller: str, command: Act, journal
    ) -> Outcome:
        draft = self.new_draft(state, command.revision)
        entry = self.registry.actions.get(command.action_id)
        actor = draft.creatures.get(command.actor_id)
        if entry is None or actor is None:
            raise ValueError("Unknown action or actor")
        if draft.controller_for(actor) != controller:
            raise PermissionError("Actor is controlled by another player")
        from .spells.level_04.polymorph import validate_action

        validate_action(actor, entry.id)
        if entry.id in {"spell.spirit-guardians", "spell.prismatic-wall"}:
            # Both spells use targets as their exemption list, not as victims.
            from .geometry import sees_creature
            if command.targets and command.protected and set(command.targets) != set(command.protected):
                raise ValueError("免伤名单冲突，请只填 targets")
            exempt = command.targets or command.protected
            if not exempt:
                exempt = [u.id for u in draft.creatures.values()
                          if u.id != actor.id and draft.allied(actor, u) and sees_creature(draft, actor, u)]
            command = command.model_copy(update={"targets": exempt, "protected": []})
        if command.protected and not entry.allows_protection:
            raise ValueError("Protection is only available for area spells")
        if command.use_haste and not entry.allows_haste:
            raise ValueError("Haste cannot pay for this action")
        identity = dict(
            id=f"{draft.id}:{draft.revision}",
            actor_id=actor.id,
            use_haste=command.use_haste,
        )
        if entry.frame is AttackFrame:
            frame = AttackFrame(
                **identity,
                target_id=command.target_id,
                weapon_id=command.weapon_id,
                weapon_use=command.weapon_use,
                two_handed=command.two_handed,
                mastery=command.mastery,
                mastery_override=command.mastery_override,
                reckless=command.reckless,
                cunning_strikes=command.cunning_strikes,
                brutal_strikes=command.brutal_strikes,
                secondary_target_id=command.secondary_target_id,
                damage_choice=command.option,
                pact_charisma=command.pact_charisma,
                primal_type=command.primal_type,
                lunar_bonus=command.lunar_bonus,
                push_distance=command.push_distance,
                cleave_target_id=command.cleave_target_id,
            )
        elif entry.frame is MoveFrame:
            frame = MoveFrame(**identity, path=command.path, altitude=command.altitude)
        elif entry.frame is UtilityFrame:
            frame = UtilityFrame(
                **identity,
                target_id=command.target_id,
                skill=command.skill,
                interaction=command.interaction,
            )
        else:
            frame = CastFrame(
                **identity,
                item_id=command.item_id,
                targets=command.targets,
                protected=command.protected,
                point=command.point,
                slot=command.slot,
                dice_count=command.dice_count,
                option=command.option,
                payment=command.payment,
                overchannel=command.overchannel,
                psychic_damage=command.psychic_damage,
                through_gaze=command.through_gaze,
                through_duplicate=command.through_duplicate,
                quickened=command.quickened,
                barb_path=command.path,
                path_power=command.path_power,
                long_travel=command.long_travel,
                travel_allies=command.travel_allies,
                monk_strikes=command.monk_strikes,
                metamagic=command.metamagic,
                free_metamagic=command.free_metamagic,
                allocations=command.allocations,
                shape_choices=command.shape_choices,
                altitude=command.altitude,
                recover_slot=command.recover_slot,
                secondary_target_id=command.secondary_target_id,
                companion_point=command.companion_point,
                independent_summon=command.independent_summon,
                replace_attack=command.replace_attack,
                light_points=command.light_points,
                area_points=command.area_points,
            )
        ctx = self.context(draft, journal)
        entry.check(ctx, actor, frame)
        ctx.emit(
            "action_used",
            frame,
            round=draft.round,
            action_id=entry.id,
            targets=command.targets or ([command.target_id] if command.target_id else []),
        )
        if entry.id != "core.move" and not isinstance(frame, AttackFrame):
            actor.charge_origin = None
        if (
            actor.fighter_moved_straight
            and entry.id != "core.move"
            and not isinstance(frame, AttackFrame)
        ):
            actor.fighter_moved_straight = False
        from .monk_subclasses import FLEET, fleet_key

        if command.action_id != FLEET and fleet_key(actor) in draft.used_this_turn:
            draft.used_this_turn.remove(fleet_key(actor))
        if actor.summon_cast and draft.current is actor:
            draft.used_this_turn.append(f"commanded:{actor.id}")
        draft.pending = PendingAction(action_id=entry.id, frame=frame)
        self.resume(ctx)
        return Outcome(draft, ctx.events)

    def _answer(
        self, state: BattleState, controller: str, command: Answer, journal
    ) -> Outcome:
        draft = self.new_draft(state, command.revision)
        pending = draft.pending
        if pending is None or pending.window is None:
            raise ValueError("No pending decision")
        window = pending.window
        if command.window_id != window.id or window.revision != state.revision:
            raise ValueError("Decision changed")
        owner = draft.creatures[window.owner_id]
        if (
            draft.controller_for(owner) != controller
            or window.controller != controller
        ):
            raise PermissionError("Decision belongs to another player")
        if command.accept and window.target_ids:
            if command.target_id not in window.target_ids:
                raise ValueError("Choose an eligible decision target")
        elif command.target_id is not None:
            raise ValueError("This decision does not accept a target")
        ctx = self.context(draft, journal)
        from .actions import OPPORTUNITY

        if (command.radiant or not command.lunar_bonus) and not (
            command.accept and window.rule_id == OPPORTUNITY
        ):
            raise ValueError("Only an accepted opportunity attack takes these choices")
        ctx.chosen_target_id = command.target_id
        ctx.radiant = command.radiant
        ctx.lunar_bonus = command.lunar_bonus
        frame = pending.frame
        pending.window = None
        ctx.emit(
            "decision", frame, rule_id=window.rule_id, owner=owner.id,
            accepted=command.accept, round=draft.round, chosen_target=command.target_id,
        )
        if command.accept:
            decision = self.registry.decisions.get(window.rule_id)
            if decision:
                decision.accept(ctx, frame, owner)
            else:
                self.registry.rules[window.rule_id].handler(ctx, frame, owner)
        self.resume(ctx)
        return Outcome(draft, ctx.events)

    def resume(self, ctx):
        from .actions import ATTACK, attack_weapon, legal_attack_target
        from .equipment import ammunition
        from .effects import disabled
        from .spells.level_01.attacks import ORB
        from .spells.level_02.attacks import RAYS

        state = ctx.state
        while not (state.pending and state.pending.window):
            if state.reaction_moves:
                move = state.reaction_moves.pop(0)
                state.pending = PendingAction(
                    action_id="core.move", frame=move, parent=state.pending
                )
            elif state.reaction_attacks and not (
                state.pending
                and isinstance(state.pending.frame, AttackFrame)
                and state.pending.frame.spell_id == RAYS
                and state.reaction_attacks[0].spell_id == RAYS
            ):
                strike = state.reaction_attacks.pop(0)
                actor = state.creatures[strike.actor_id]
                target = state.creatures[strike.target_id]
                try:
                    weapon = attack_weapon(actor, strike)
                    if strike.spell_weapon is None and not strike.generated_ammunition:
                        ammunition(actor, weapon)
                except ValueError:
                    weapon = None
                queued_spell_attack = (
                    strike.spell_id in {ORB, RAYS}
                    and strike.spell_weapon is not None
                    and target.hp
                    and not target.banished
                )
                if not disabled(actor) and (
                    queued_spell_attack
                    or weapon
                    and legal_attack_target(state, actor, target, weapon)
                ):
                    state.pending = PendingAction(
                        action_id=ATTACK, frame=strike, parent=state.pending
                    )
                elif queued_spell_attack or strike.spell_id == RAYS:
                    continue
            pending = state.pending
            if pending is None:
                if state.reaction_attacks or state.reaction_moves:
                    continue
                break
            self.registry.actions[pending.action_id].handler(ctx, pending.frame)
            refresh_conditions(ctx, pending.frame)
            if ctx.state.pending is pending and not pending.window:
                raise RuntimeError("Action handler did not finish or suspend")

    def _end_turn(
        self, state: BattleState, controller: str, revision: int, journal
    ) -> Outcome:
        draft = self.new_draft(state, revision)
        if draft.pending:
            raise ValueError("Resolve the pending decision first")
        if draft.controller_for(draft.current) != controller:
            raise PermissionError("Turn is controlled by another player")
        from .druid import offer_star_switch
        from .effects import (
            burn_objects_at_round_start,
            end_creature_turn,
            resolve_death_save,
            start_creature_turn,
        )

        ctx = self.context(draft, journal)
        active = draft.current
        if (
            active.summon_cast
            and active.actions
            and f"commanded:{active.id}" not in draft.used_this_turn
        ):
            from .actions import EVASION
            from .effects import disabled

            if not disabled(active):
                frame = ActionFrame(
                    id=f"{draft.id}:summon-dodge:{draft.revision}", actor_id=active.id
                )
                ctx.spend(frame, active, action="actions")
                ctx.refresh_self_buff(frame, active, EVASION)
        end_creature_turn(ctx, active)
        from .sorcerer_surge import skip_exiled_turn
        from .rogue import subclass as rogue_subclass
        from .rogue_paths import next_opening

        def eligible():
            unit = draft.current
            return (
                not unit.ranger_beast
                and not skip_exiled_turn(ctx, unit)
                and not (unit.banished or unit.dead)
                and (
                    unit.hp
                    or unit.side == "party"
                    and not (unit.familiar or unit.summon_cast)
                )
            )

        opening = draft.round == 1 and any(
            rogue_subclass(unit, "thief", 17) for unit in draft.creatures.values()
        )
        if opening and not draft.opening_done and not draft.opening_bonus:
            draft.opening_done.extend(draft.order[: draft.turn_index])
            for key in draft.opening_done:
                if key not in draft.opening_started:
                    draft.opening_started.append(key)
        if draft.round == 1 and active.id not in draft.opening_started:
            draft.opening_started.append(active.id)
        from .spells.level_09.effects import extra_turn
        transition = ActionFrame(id=f"{draft.id}:advance:{draft.revision}",actor_id=active.id)
        if not extra_turn(ctx, transition, active) and (not opening or not next_opening(ctx, active, eligible)):
            for _ in range(len(draft.order) + 1):
                draft.turn_index = (draft.turn_index + 1) % len(draft.order)
                if draft.turn_index == 0:
                    draft.round += 1
                    burn_objects_at_round_start(ctx)
                if eligible():
                    break
        if draft.round == 1 and draft.current.id not in draft.opening_started:
            draft.opening_started.append(draft.current.id)

        draft.used_this_turn.clear()
        for unit in draft.creatures.values():
            unit.sentinel_stopped = False
        active = draft.current
        active.actions = active.bonus_actions = active.reactions = 1
        self.record_turn(ctx)
        start_creature_turn(ctx, active)
        frame = CastFrame(
            id=f"{draft.id}:transition:{draft.revision}", actor_id=active.id
        )
        from .spells.level_04.protection import life_start

        life_start(ctx, frame, active)
        resolve_death_save(ctx, frame, active)
        refresh_conditions(ctx, frame)
        from .cleric import retreat
        from .spells.level_01.command import commanded_turn
        from .spells.level_03.effects import fear_turn
        from .spells.level_06.control import panic_turn
        from .spells.level_08.compulsion import compelled_turn
        from .spells.level_03.support import start_turn as vitality_start_turn
        from .spells.level_04.behavior import CONFUSED, compulsion_turn, confusion_turn
        from .effects import has

        vitality_start_turn(ctx, frame, active)

        acted_under_command = any(
            effect.definition_id == "spell.command.commanded" for effect in active.buff
        )
        if (
            commanded_turn(ctx, frame, active)
            or not acted_under_command
            and has(active, CONFUSED)
            and confusion_turn(ctx, frame, active)
            or not acted_under_command
            and not has(active, CONFUSED)
            and compulsion_turn(ctx, frame, active)
            or not acted_under_command
            and not has(active, CONFUSED)
            and (panic_turn(ctx, frame, active) or fear_turn(ctx, frame, active) or compelled_turn(ctx, frame, active))
            or not acted_under_command
            and not has(active, CONFUSED)
            and retreat(ctx, frame, active)
        ):
            self.resume(ctx)
        else:
            offer_star_switch(ctx, frame, active)
        if draft.reaction_attacks:
            self.resume(ctx)
        return Outcome(draft, ctx.events)

    def record_turn(self, ctx):
        state = ctx.state
        frame = ActionFrame(id=f"{state.id}:turn:{state.revision}", actor_id=state.current.id)
        ctx.emit("turn_started", frame, round=state.round)
