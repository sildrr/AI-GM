"""D20 tests and their pre-roll reaction, with deterministic command continuation."""

from dataclasses import dataclass, field

from .state import Window


class TestInterrupted(Exception):
    def __init__(self, window):
        self.window = window


@dataclass
class TestJournal:
    rolls: list[list[int]] = field(default_factory=list)
    answers: list[bool | str] = field(default_factory=list)
    roll_index: int = 0
    answer_index: int = 0

    def roll(self, dice, sides):
        if self.roll_index < len(self.rolls):
            expected, value = self.rolls[self.roll_index]
            if expected != sides:
                raise RuntimeError("D20 continuation changed its recorded roll order")
        else:
            value = dice(sides)
            self.rolls.append([sides, value])
        self.roll_index += 1
        return value

    def ask(self, window):
        if self.answer_index == len(self.answers):
            raise TestInterrupted(window)
        answer = self.answers[self.answer_index]
        self.answer_index += 1
        return answer


def ask(ctx, frame, owner, rule_id, subject, purpose, *, option=None, target_ids=()):
    if ctx.state.time_stop_owner and owner.id != ctx.state.time_stop_owner:
        return False
    reply = ctx.journal.ask(
        Window(
            id=f"{frame.id}:{rule_id}:{ctx.journal.answer_index}:{owner.id}",
            rule_id=rule_id,
            owner_id=owner.id,
            controller=ctx.state.controller_for(owner),
            attack_id=frame.id,
            revision=ctx.state.revision,
            subject_id=subject.id,
            purpose=purpose,
            option=option,
            target_ids=list(target_ids),
        )
    )
    ctx.emit(
        "decision", frame, rule_id=rule_id, owner=owner.id, accepted=bool(reply),
        round=ctx.state.round, chosen_target=reply if isinstance(reply, str) else None,
    )
    return reply


def replacement(ctx, frame, unit, purpose):
    if ctx.journal is None:
        return None
    for key in ctx.state.order:
        owner = ctx.state.creatures[key]
        for rule in ctx.registry.test_replacements.values():
            choices = rule.choices(ctx, owner, unit, purpose)
            if choices:
                reply = ask(
                    ctx, frame, owner, rule.id, unit, purpose, target_ids=choices
                )
                if reply:
                    return rule.consume(ctx, frame, owner, reply)
    return None


def reaction_modifier(ctx, frame, unit, purpose):
    if ctx.journal is None:
        return 0
    bonus = 0
    for key in ctx.state.order:
        owner = ctx.state.creatures[key]
        for rule in ctx.registry.test_reactions.values():
            option = rule.option(ctx, owner, unit, purpose)
            if option is None:
                continue
            if ask(ctx, frame, owner, rule.id, unit, purpose, option=option):
                bonus += rule.modifier(ctx, frame, owner)
    return bonus


def test(
    ctx,
    frame,
    unit,
    purpose,
    *,
    advantage=False,
    disadvantage=False,
    minimum=1,
    suppress_advantage=False,
    concentration=False,
):
    from .sorcerer import d20_mode, d20_after
    from .spells.level_03.conditions import cursed_ability
    from .spells.level_04.control import NIGHTMARE
    from .spells.level_05.areas import muddled_penalty
    from .effects import has

    kind, _, key = purpose.partition(":")
    from .feats import has_feat, luck

    advantage = advantage or (
        purpose == "check:stealth" and has_feat(unit, "skulker")
    )
    if kind in {"attack", "check"} and has(unit, NIGHTMARE):
        disadvantage = True
    if kind in {"save", "check"}:
        from app.dnd_catalog import SKILLS

        ability = SKILLS[key][0] if kind == "check" and key in SKILLS else key
        disadvantage = disadvantage or cursed_ability(unit, ability)

    advantage, disadvantage, minimum = d20_mode(
        ctx, frame, unit, purpose, advantage, disadvantage, minimum
    )
    chosen = replacement(ctx, frame, unit, purpose)
    modifier = reaction_modifier(ctx, frame, unit, purpose) - muddled_penalty(
        ctx, frame, unit, kind, concentration=concentration
    )
    from .spells.level_08.effects import charisma_roll

    if chosen is not None:
        if kind == "check" and ability == "cha":
            chosen = charisma_roll(ctx,frame,unit,chosen)
        return max(chosen, minimum), modifier
    if not advantage and not suppress_advantage:
        advantage = luck(ctx, frame, unit, unit, purpose, "advantage")
    if kind == "attack" and not disadvantage:
        target = ctx.state.creatures.get(getattr(frame, "target_id", None))
        if target and target is not unit:
            disadvantage = luck(ctx, frame, target, unit, purpose, "disadvantage")
    if suppress_advantage:
        advantage = False
    from .fighter import heroic_reroll

    natural = ctx.roll(frame, 20, purpose)
    natural = heroic_reroll(ctx, frame, unit, 20, natural, purpose)
    if advantage != disadvantage:
        other = ctx.roll(frame, 20, purpose)
        other = heroic_reroll(ctx, frame, unit, 20, other, purpose)
        natural = (max if advantage else min)(natural, other)
    if kind=="check" and ability=="cha":
        natural=charisma_roll(ctx,frame,unit,natural)
    return max(natural, minimum), modifier + d20_after(
        ctx, frame, unit, purpose, natural
    )
