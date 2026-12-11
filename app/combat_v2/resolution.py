"""Controlled state changes and resumable callbacks for a single command."""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .d20 import TestJournal

from .registry import Registry, Timing
from .effects import damage_effects
from .state import AttackFrame, BattleState, CastFrame, Creature, Effect, Window


@dataclass
class Context:
    state: BattleState
    registry: Registry
    dice: Callable[[int], int]
    events: list[dict] = field(default_factory=list)
    shared_damage_frames: set[str] = field(default_factory=set)
    chosen_target_id: str | None = None
    journal: "TestJournal | None" = None
    radiant: bool = False
    lunar_bonus: bool = True

    def emit(self, kind, frame, **details):
        if kind in {"move", "forced_move", "teleport"}:
            from .rogue import MOVED

            unit = self.state.current
            if details.get(
                "target", details.get("actor")
            ) == unit.id and unit.classes.get("rogue"):
                key = f"{MOVED}:{unit.id}"
                if key not in self.state.used_this_turn:
                    self.state.used_this_turn.append(key)
        self.events.append(dict(kind=kind, attack_id=frame.id, actor_id=frame.actor_id, **details))

    def finish(self):
        frame = self.state.pending.frame
        if frame.dimensional_travel:
            from .feats import dimensional_step

            dimensional_step(self, frame, self.state.creatures[frame.actor_id])
        self.state.pending = self.state.pending.parent

    def offer(self, frame, owner, rule_id, key, *, target_ids=()):
        self.state.pending.window = Window(
            id=f"{frame.id}:{rule_id}:{key}",
            rule_id=rule_id,
            target_ids=list(target_ids),
            owner_id=owner.id,
            controller=self.state.controller_for(owner),
            attack_id=frame.id,
            revision=self.state.revision,
        )

    def heal(self, frame, target, amount):
        from .rogue_paths import spell_blocked

        if spell_blocked(self, frame, target):
            return
        from .effects import has
        from .spells.cantrips.attacks import NO_HEAL
        from .fighter_expansion_maneuvers import MORTAL

        if (
            target.dead
            or target.banished
            or has(target, NO_HEAL)
            or has(target, MORTAL)
        ):
            return
        from .spells.level_09.effects import affected

        healed = max(0, min(amount, target.max_hp - target.hp))
        if healed:
            from .feats import fortitude_healing

            healed = fortitude_healing(self, frame, target, healed)
            affected(self,frame,target)
        target.hp += healed
        if healed:
            target.stable = False
            target.death_successes = target.death_failures = 0
        self.emit("heal", frame, target=target.id, amount=healed)

    def grant_temp_hp(self, frame, target, amount, *, source=None):
        if amount > target.temp_hp:
            from .spells.level_09.effects import affected

            affected(self,frame,target)
            if target.beast_form:
                from .spells.level_04.polymorph import end_form, ends_with_temp_hp

                if ends_with_temp_hp(target):
                    end_form(self, frame, target)
            target.temp_hp = amount
            target.temp_hp_source = source
        self.emit("temp_hp", frame, target=target.id, amount=target.temp_hp)

    def roll(self, frame, sides, purpose, *, maximized=False):
        if maximized:
            self.emit(
                "roll", frame, sides=sides, value=sides, purpose=purpose, maximized=True
            )
            return sides
        value = (
            self.journal.roll(self.dice, sides) if self.journal else self.dice(sides)
        )
        if type(value) is not int or not 1 <= value <= sides:
            raise ValueError("Invalid dice result")
        self.emit("roll", frame, sides=sides, value=value, purpose=purpose)
        if purpose in {"damage", "healing", "battle_medic_healing"} and (
            unit := self.state.creatures.get(frame.actor_id)
        ):
            from .fighter import heroic_reroll
            from .d20 import ask
            from .feats import has_feat

            value = heroic_reroll(self, frame, unit, sides, value, purpose)
            if (
                value == 1 and self.journal and has_feat(unit, "healer")
                and (purpose == "battle_medic_healing" or purpose == "healing" and getattr(frame, "spell_id", None))
                and ask(self, frame, unit, "feat.healer.reroll", unit, purpose)
            ):
                value = self.roll(frame, sides, "healer-reroll")
        return value

    def spend(
        self,
        frame,
        owner: Creature,
        *,
        action=None,
        resource=None,
        slot=None,
        resource_amount=1,
        magic=False,
    ):
        if magic:
            from .spells.level_08.protection import prevents_magic

            prevents_magic(self, owner)
        if type(resource_amount) is not int or resource_amount < 1:
            raise ValueError("Invalid resource amount")
        if action not in (None, "actions", "bonus_actions", "reactions"):
            raise ValueError("Unknown action budget")
        if (
            action
            and (
                getattr(owner, action) < 1
                or action == "actions"
                and magic
                and owner.actions <= owner.fighter_surge_actions
            )
            or resource
            and owner.resources.get(resource, 0) < resource_amount
            or slot
            and owner.spell_slots.get(slot, 0) < 1
        ):
            raise ValueError("Insufficient action or resource")
        if action:
            from .paladin import allowed_budget
            from .feats import has_feat

            allowed_budget(self, owner, action, spend=True)
            if action == "actions" and magic and has_feat(owner, "boon-of-dimensional-travel"):
                frame.dimensional_travel = True
            if action == "actions" and owner.fighter_surge_actions:
                if not magic:
                    owner.fighter_surge_actions -= 1
            setattr(owner, action, getattr(owner, action) - 1)
            self.emit("spent", frame, owner=owner.id, resource=action, amount=1)
            from .feats import end_night_spirit
            from .state import AttackFrame

            if not isinstance(frame, AttackFrame) or frame.stage != "build" or frame.actor_id != owner.id:
                end_night_spirit(self, frame, owner)
            if action == "bonus_actions":
                from .monk import WIND, subclass
                from .monk_subclasses import fleet_key

                if (
                    subclass(owner, "open-hand", 11)
                    and self.state.pending
                    and frame is self.state.pending.frame
                    and self.state.pending.action_id != WIND
                ):
                    self.state.used_this_turn.append(fleet_key(owner))
        if resource:
            owner.resources[resource] -= resource_amount
            self.emit(
                "spent",
                frame,
                owner=owner.id,
                resource=resource,
                amount=resource_amount,
            )
        if slot:
            owner.spell_slots[slot] -= 1
            if owner.created_slots.get(slot, 0):
                owner.created_slots[slot] -= 1
            self.emit("spent", frame, owner=owner.id, resource=f"slot:{slot}", amount=1)

    def refresh_self_buff(
        self, frame, owner, definition_id, *, spell_id=None, rank=None
    ):
        if definition_id not in self.registry.buffs:
            raise ValueError("Expected registered buff")
        owner.buff[:] = [
            buff
            for buff in owner.buff
            if (buff.definition_id, buff.source_id) != (definition_id, owner.id)
        ]
        owner.buff.append(
            Effect(
                instance_id=f"{frame.id}:{definition_id}:{owner.id}",
                definition_id=definition_id,
                source_id=owner.id,
                expires_on_owner_turn_start=True,
                spell_id=spell_id,
                spell_rank=rank,
            )
        )
        self.emit("buff", frame, owner=owner.id, definition_id=definition_id)

    def damage_object(self, frame, obj, amount, damage_type):
        from .rogue_paths import spell_blocked
        from .spells.level_09.prismatic import break_layer, wall_of
        from .spells.level_09.effects import affected

        if obj.hp is None or obj.condition == "destroyed" or spell_blocked(self, frame, obj):
            return 0
        if zone := wall_of(self.state,obj):
            break_layer(self,frame,zone,damage_type,amount)
            return 0
        if damage_type in obj.damage_immunities:
            return 0
        if amount and (owner := self.state.creatures.get(obj.carried_by or obj.weapon_owner)):
            affected(self,frame,owner)
        if damage_type in obj.damage_vulnerabilities:
            amount *= 2
        lost = min(obj.hp, max(0, amount))
        obj.hp -= lost
        self.emit("object_damage", frame, target=obj.id, amount=lost, damage_type=damage_type)
        if obj.hp == 0:
            self.destroy_object(frame, obj)
        return lost

    def destroy_object(self, frame, obj):
        if obj.condition == "destroyed":
            return
        obj.hp = 0
        obj.condition = "destroyed"
        obj.burning = False
        self.emit("object_destroyed", frame, target=obj.id)
        from .spells.level_06.freezing import implode
        from .spells.level_06.walls import breached

        implode(self, frame, obj)
        breached(self, frame, obj)

    def armor_class(self, owner, source=None, *, ignores_cover=False):
        definitions = {buff.definition_id for buff in owner.buff}
        from .druid_traits import sanctuary_source
        from .wizard import MAGE_ARMOR

        from .paladin import half_cover
        from .spells.level_05.hand import cover as hand_cover
        from .spells.level_06.walls import cover as blade_cover

        cover = 0 if ignores_cover else max(
            hand_cover(self, owner, source),
            blade_cover(self.state, owner, source),
            half_cover(self, owner),
            2 if next(sanctuary_source(self.state, owner), None) else 0,
        )
        base = owner.ac
        from .bard import charisma
        from .bard_colleges import dancing

        if dancing(owner):
            base = max(
                base,
                10 + charisma(owner) + (owner.ability_scores.get("dex", 10) - 10) // 2,
            )
        from .monk import level as monk_level, modifier, unarmored
        from .barbarian import level as barbarian_level

        if barbarian_level(owner) and not owner.armor_worn and not owner.form:
            base = max(
                base,
                10
                + modifier(owner, "dex")
                + modifier(owner, "con")
                + 2 * int(owner.shield_worn),
            )

        if monk_level(owner) and unarmored(owner):
            base = max(base, 10 + modifier(owner, "dex") + modifier(owner, "wis"))
        from .sorcerer import charisma, subclass

        if subclass(owner, "draconic", 3) and not owner.armor_worn:
            dex = (owner.ability_scores.get("dex", 10) - 10) // 2
            base = max(
                base, 10 + dex + charisma(owner) + (2 if owner.shield_worn else 0)
            )
        if MAGE_ARMOR in definitions:
            base = max(base, 13 + (owner.ability_scores.get("dex", 10) - 10) // 2)
        from .spells.level_02.effects import BARKSKIN

        ac = base + sum(
            self.registry.buffs[key].ac_bonus(owner)
            for key in sorted(definitions)
            if key in self.registry.buffs and self.registry.buffs[key].ac_bonus
        )
        return cover + (max(17, ac) if BARKSKIN in definitions else ac)

    def adjudicate(self, frame):
        target = self.state.creatures[frame.target_id]
        source = self.state.creatures[frame.actor_id]
        origin = self.state.creatures.get(frame.attack_origin_id, source)
        if frame.attack_origin_point:
            origin = origin.model_copy(update={"location": frame.attack_origin_point, "altitude": 0})
        frame.critical = frame.natural >= frame.critical_min
        frame.hit = frame.critical or (
            frame.natural != 1
            and frame.total >= (
                self.armor_class(target, origin, ignores_cover=frame.ignores_cover)
                + frame.attack_ac_bonus
            )
        )
        from .effects import has
        from .rogue import KNOCKED, distance

        if (
            frame.hit
            and (
                has(target, KNOCKED)
                or has(target, "spell.sleep.unconscious")
                or has(target, "spell.eyebite.asleep")
                or has(target, "condition.paralyzed")
            )
            and distance(self, self.state.creatures[frame.actor_id], target) <= 5
        ):
            frame.critical = True

    def damage(
        self,
        frame,
        target,
        amount,
        *,
        damage_type=None,
        extra=(),
        spell_bonus=(),
        spell=False,
        bypass_resistance=False,
        mirrored=False,
    ):
        from .druid_traits import resistance
        from .geometry import at_distance

        def nearby_distance(state, a, b):
            return at_distance(state, a.location, b.location, a.altitude, b.altitude)

        from .wizard import school
        from .warlock import AGONIZING, charisma, invoked, protector
        from .warlock_patrons import (
            after_damage,
            before_damage,
            DISAPPEAR,
            patron,
            RADIANT,
        )
        from .d20 import ask
        from .effects import clear_matching

        from .rogue_paths import clear_veil, spell_blocked
        from .effects import has
        from .spells.level_09.effects import affected

        if target.banished or target.dead or spell_blocked(self, frame, target):
            return 0
        if amount or extra:
            affected(self,frame,target)
        source = self.state.creatures.get(frame.actor_id)
        spell_id = getattr(frame, "spell_id", None)
        if amount and spell and source and spell_id:
            from .metamagic import damage_type as transformed_damage, save_mode
            from .sorcerer import affinity_damage
            from .cleric import potent_damage

            if "protected" in save_mode(self, frame, target):
                return 0
            damage_type = transformed_damage(self, frame, damage_type)
            amount = affinity_damage(self, frame, source, damage_type, amount)

            amount = potent_damage(self, frame, source, target, spell_id, amount)
            if invoked(source, AGONIZING, spell_id):
                amount = max(0, amount + charisma(source))
            key = f"{RADIANT}:{source.id}"
            if (
                damage_type in {"radiant", "fire"}
                and patron(source, "celestial", 6)
                and key not in self.state.used_this_turn
                and self.journal
                and ask(
                    self, frame, source, RADIANT, target, "damage", option=damage_type
                )
            ):
                amount = max(0, amount + charisma(source))
                self.state.used_this_turn.append(key)
            parent = self.state.pending
            conversion = getattr(frame, "psychic_damage", False)
            while parent and not conversion:
                candidate = parent.frame
                conversion = getattr(
                    candidate, "spell_id", None
                ) == spell_id and getattr(candidate, "psychic_damage", False)
                parent = parent.parent
            if conversion:
                damage_type = "psychic"
        if source and amount:
            clear_matching(self, frame, source, lambda e: e.definition_id == DISAPPEAR)
        from .spells.level_02.conditions import WEAK
        from .spells.level_02.effects import bond_source, refresh_bonds
        from .spells.level_02.terrain import ignite_web_at
        from .effects import has

        bond = None if mirrored else bond_source(self.state, target)
        parts = {damage_type or "untyped": amount}
        for extra_type, value in extra:
            parts[extra_type] = parts.get(extra_type, 0) + value
        from .spells.level_03.conditions import cursed_damage
        from .state import AttackFrame

        if not mirrored and (spell or isinstance(frame, AttackFrame)):
            cursed_damage(self, frame, source, target, parts)
        from .bard import cutting_damage
        from .spells.level_02.areas import silenced

        from .ranger import hunter_resist
        from .ranger_companion import dismiss

        from .fighter_expansion_maneuvers import demoralized_damage

        if not mirrored and source and has(source, WEAK):
            penalty = (
                self.roll(frame, 8, "enfeeblement_damage")
                if sum(parts.values()) + sum(n for _, n in spell_bonus)
                else 0
            )
            for kind in parts:
                reduction = min(penalty, parts[kind])
                parts[kind] -= reduction
                penalty -= reduction
            if penalty:
                reduced = []
                for kind, value in spell_bonus:
                    reduction = min(penalty, value)
                    reduced.append((kind, value - reduction))
                    penalty -= reduction
                spell_bonus = reduced
        demoralized_damage(self, frame, source, target, parts)
        warded = (
            getattr(frame, "fighter_warded", False) and frame.target_id == target.id
        )
        cutting_damage(self, frame, source, parts)
        from .spells.cantrips.effects import reduce_damage

        spell_bonus = list(spell_bonus)
        reduce_damage(self, frame, target, parts, spell_bonus)
        from .feats import PHYSICAL_DAMAGE, has_feat, proficiency_bonus, recover_from_zero, redirect_energy, skip_resistance, typed_hit

        if (
            not mirrored and isinstance(frame, AttackFrame) and frame.hit
            and target.id == frame.target_id and target.heavy_armor
            and has_feat(target, "heavy-armor-master")
        ):
            for kind in PHYSICAL_DAMAGE:
                if kind in parts:
                    parts[kind] = max(0, parts[kind] - proficiency_bonus(target))
        if not bypass_resistance:
            hunter_resist(self, frame, target, parts)
        for key, value in parts.items():
            if not bypass_resistance:
                if (
                    key in target.damage_immunities
                    or key == "poison" and has(target, "condition.petrified")
                    or key == "thunder"
                    and silenced(self.state, target)
                ):
                    value = 0
                if (
                    warded
                    or has(target, "condition.petrified")
                    or bond is not None
                    or (spell and school(target, "abjurer", 14))
                    or (key != "untyped" and resistance(self.state, target, key))
                ) and not skip_resistance(source, key, spell=spell and not mirrored):
                    value //= 2
            from .sorcerer_surge import PIERCING, PLANT

            if (
                not mirrored
                and key in target.damage_vulnerabilities
                or has(target, PLANT)
                or key == "piercing"
                and any(
                    has(other, PIERCING)
                    and nearby_distance(self.state, other, target) <= 30
                    for other in self.state.creatures.values()
                )
            ):
                value *= 2
            parts[key] = value
        for key, value in spell_bonus:
            if not bypass_resistance:
                if key in target.damage_immunities or key == "poison" and has(target, "condition.petrified"):
                    value = 0
                if (
                    warded
                    or has(target, "condition.petrified")
                    or bond is not None
                    or school(target, "abjurer", 14)
                    or resistance(self.state, target, key)
                ) and not skip_resistance(source, key, spell=not mirrored):
                    value //= 2
            if not mirrored and key in target.damage_vulnerabilities:
                value *= 2
            parts[key] = parts.get(key, 0) + value
        if (
            getattr(frame, "halve_damage", False)
            and getattr(frame, "target_id", None) == target.id
        ):
            parts = {key: value // 2 for key, value in parts.items()}
        amount = before_damage(self, frame, target, sum(parts.values()))
        if source and target.id != source.id:
            from .paladin import interception

            amount = interception(self, frame, source, target, amount)
        for rule in self.registry.damage_filters.values():
            amount = rule.apply(self, frame, target, amount)
        from .monk import deflect

        amount = deflect(self, frame, target, source, parts, amount)
        from .rogue import uncanny_dodge

        from .fighter_maneuvers import parry
        from .fighter_psi import protective_field

        amount = uncanny_dodge(self, frame, target, source, amount)
        amount = parry(self, frame, target, source, amount)
        amount = protective_field(self, frame, target, amount)
        if amount:
            from .spells.level_01.effects import end_sanctuary
            from .spells.level_01.areas import end_sleep

            clear_veil(self, frame, source)
            end_sanctuary(self, frame, source)
            end_sleep(self, frame, target)
            if parts.get("fire", 0) and not mirrored:
                ignite_web_at(self, frame, target.location, target.altitude)
        before_hp = target.hp
        absorbed = min(target.temp_hp, amount)
        target.temp_hp -= absorbed
        if not target.temp_hp:
            target.temp_hp_source = None
        hp_lost = min(target.hp, amount - absorbed)
        target.hp -= hp_lost
        self.emit(
            "damage",
            frame,
            target=target.id,
            amount=amount,
            **({"damage_type": damage_type} if damage_type else {}),
            **({"parts": parts} if (extra or spell_bonus) else {}),
            temp_hp_lost=absorbed,
            hp_lost=hp_lost,
        )
        if (
            source and amount and not mirrored and isinstance(frame, AttackFrame)
            and frame.hit and target.id == frame.target_id
        ):
            typed_hit(self, frame, source, target, parts)
        if target.beast_form and not target.temp_hp:
            from .spells.level_04.polymorph import end_form, ends_with_temp_hp

            if not target.hp or ends_with_temp_hp(target):
                end_form(self, frame, target)
        fell = bool(before_hp and not target.hp)
        from .spells.level_04.effects import death_ward
        from .sorcerer_surge import revive_on_fatal_hit
        from .barbarian import relentless
        from .barbarian_paths import (
            after_damage as barbarian_after_damage,
            revivification,
            GODS_FORM,
        )

        if fell and death_ward(self, frame, target):
            target.hp = 1
            fell = False
        if fell and recover_from_zero(self, frame, target):
            fell = False
        if fell and revive_on_fatal_hit(self, frame, target):
            fell = False
        from .paladin import damage_done, sentinel

        if fell and revivification(self, frame, target):
            fell = False
        dropped = fell
        instant_death = (
            target.familiar
            or target.summon_cast
            or amount - absorbed - before_hp >= target.max_hp
        )
        if fell and relentless(self, frame, target, instant_death):
            fell = False
        if fell:
            if target.side != "party" or instant_death:
                target.dead = True
            else:
                protector(self, frame, target)
                if not target.hp and sentinel(self, frame, target):
                    fell = False
        elif (
            not before_hp
            and amount > absorbed
            and target.side == "party"
            and not target.dead
        ):
            target.stable = False
            target.death_failures = min(
                3,
                target.death_failures + (2 if getattr(frame, "critical", False) else 1),
            )
            target.dead = (
                target.death_failures >= 3 or amount - absorbed >= target.max_hp
            )
        if dropped:
            clear_matching(
                self, frame, target, lambda effect: effect.definition_id == GODS_FORM
            )
        if amount:
            from .spells.level_02.prayer import maintain_targets

            damage_effects(self, frame, target, amount)
            from .domination import after_damage as dominate_after_damage

            dominate_after_damage(self, frame, target)
            if source:
                from .spells.level_08.compulsion import recover

                recover(self,frame,target,attacker=source.id)
            maintain_targets(self, frame)
        if target.dead and target.died_round is None:
            target.died_round = self.state.round
        damage_done(self, frame, target, amount, fell)
        after_damage(self, frame, target, source, parts, amount, fell)
        if amount:
            redirect_energy(self, frame, target, parts)
        barbarian_after_damage(self, frame, target, source, amount)
        if amount and spell and source and spell_id:
            from .cleric import potent_temp_hp

            potent_temp_hp(self, frame, source, spell_id)
        dismiss(self, frame, target)
        from .spells.level_01.effects import refresh_armor
        from .spells.level_01.attacks import hellish_rebuke

        refresh_armor(self, frame, target)
        if amount:
            if bond and bond.hp:
                copy = CastFrame(id=frame.id + ":warding-bond", actor_id=frame.actor_id)
                self.damage(
                    copy,
                    bond,
                    amount,
                    damage_type=damage_type,
                    bypass_resistance=True,
                    mirrored=True,
                )
            refresh_bonds(self, frame)
            hellish_rebuke(self, frame, target, source)
            from .spells.level_04.spirits import lash
            from .spells.level_04.auras import react as moonlight_reaction

            if not mirrored:
                lash(self, frame, target, source)
                moonlight_reaction(self, frame, target, source)
        return amount

    def hooks(self, frame: AttackFrame, timing: Timing):
        # A rule can belong to the attacker, target or any other unit.
        # Its predicate decides whose action or range is relevant.
        entries = [
            (rule, creature)
            for creature in self.state.creatures.values()
            for rule in self.registry.rules.values()
            if rule.timing == timing and (rule.innate or rule.id in creature.feature)
        ]
        entries.sort(key=lambda entry: (entry[0].priority, entry[0].id, entry[1].id))
        while frame.next_hook < len(entries):
            rule, owner = entries[frame.next_hook]
            frame.next_hook += 1
            if not rule.applies(self, frame, owner):
                continue
            if rule.kind == "optional":
                self.offer(frame, owner, rule.id, frame.next_hook)
                return True
            rule.handler(self, frame, owner)
        frame.next_hook = 0
        return False
