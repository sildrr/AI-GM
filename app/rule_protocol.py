"""Persisted decision/event protocol shapes and pure transition validation."""

from typing import Literal, Annotated, Union
from pydantic import Field, model_validator
from .rule_contract import Contract, Identifier, Symbol, Nonnegative, Positive

StateId = Annotated[str, Field(min_length=1, max_length=160)]


class WorldPoint(Contract):
    plane_id: StateId
    map_id: StateId
    x_ft: Annotated[float, Field(allow_inf_nan=False)]
    y_ft: Annotated[float, Field(allow_inf_nan=False)]
    z_ft: Annotated[float, Field(allow_inf_nan=False)] = 0.0


class ActorValue(Contract):
    kind: Literal["actor"]
    actor_ids: Annotated[list[StateId], Field(min_length=0, max_length=100)]


class PointValue(Contract):
    kind: Literal["point", "location"]
    position: WorldPoint


class DirectionValue(Contract):
    kind: Literal["direction"]
    x: Annotated[float, Field(allow_inf_nan=False)]
    y: Annotated[float, Field(allow_inf_nan=False)]
    z: Annotated[float, Field(allow_inf_nan=False)] = 0.0

    @model_validator(mode="after")
    def nonzero(self):
        if self.x == self.y == self.z == 0:
            raise ValueError("Direction cannot be zero")
        return self


class ScalarChoice(Contract):
    kind: Literal[
        "ability",
        "option",
        "entry",
        "token",
        "form",
        "recipe",
        "effect",
        "object",
        "text",
    ]
    value: StateId


class IntegerValue(Contract):
    kind: Literal["integer"]
    value: int


class NumberValue(Contract):
    kind: Literal["number"]
    value: Annotated[float, Field(allow_inf_nan=False)]


class AllocationEntry(Contract):
    actor_id: StateId
    amount: Positive


class AllocationValue(Contract):
    kind: Literal["allocation"]
    entries: Annotated[list[AllocationEntry], Field(min_length=1, max_length=100)]


class ActorOptionEntry(Contract):
    actor_id: StateId
    option: StateId


class ActorOptionsValue(Contract):
    kind: Literal["actor_options"]
    entries: Annotated[list[ActorOptionEntry], Field(min_length=1, max_length=100)]


class SlotEntry(Contract):
    rank: Annotated[int, Field(ge=1, le=9)]
    count: Positive


class SlotValue(Contract):
    kind: Literal["slot_selection"]
    slots: Annotated[list[SlotEntry], Field(min_length=1, max_length=9)]


ChoiceValue = Annotated[
    Union[
        ActorValue,
        PointValue,
        DirectionValue,
        ScalarChoice,
        IntegerValue,
        NumberValue,
        AllocationValue,
        ActorOptionsValue,
        SlotValue,
    ],
    Field(discriminator="kind"),
]


class Selection(Contract):
    id: Symbol
    value: ChoiceValue


class RuleIntent(Contract):
    schema_version: Literal["0.2.0"]
    request_id: StateId
    definition_id: Identifier
    trigger_id: Symbol
    actor_id: StateId
    expected_revision: Nonnegative
    expected_control_version: Nonnegative
    selections: list[Selection] = Field(default_factory=list)

    @model_validator(mode="after")
    def unique_choices(self):
        if len({s.id for s in self.selections}) != len(self.selections):
            raise ValueError("Duplicate intent parameter")
        return self


class Reservation(Contract):
    id: StateId
    actor_id: StateId
    pool_id: Identifier
    amount: Positive
    rank: Annotated[int, Field(ge=1, le=9)] | None = None
    state: Literal["reserved", "committed", "released"]
    commit_at: Literal["attempt", "resolution", "hit", "failed_save"]


class RecordedRoll(Contract):
    id: StateId
    origin_event_id: StateId
    sides: Annotated[int, Field(ge=2, le=10000)]
    faces: Annotated[list[Positive], Field(min_length=1, max_length=100)]
    modifier: int = 0
    total: int
    visibility: Literal["public", "owner", "gm", "participants"]
    visible_to_controller_ids: list[StateId] = Field(default_factory=list)

    @model_validator(mode="after")
    def consistent(self):
        if (
            any(x > self.sides for x in self.faces)
            or sum(self.faces) + self.modifier != self.total
        ):
            raise ValueError("Recorded roll faces and total disagree")
        return self


class EventFrame(Contract):
    id: StateId
    parent_id: StateId | None = None
    event: Symbol
    stage: Literal["before", "resolving", "after"]
    status: Literal["pending", "waiting", "ready", "settled", "cancelled"]
    source_actor_id: StateId
    target_actor_ids: list[StateId] = Field(default_factory=list)
    definition_id: Identifier
    trigger_id: Symbol | None = None
    selections: list[Selection] = Field(default_factory=list)
    definition_revision: Positive


class WindowAnswer(Contract):
    controller_id: StateId
    choice: Symbol
    at_revision: Nonnegative
    control_version: Nonnegative
    selections: list[Selection] = Field(default_factory=list)


class PendingWindow(Contract):
    id: StateId
    spec_id: Identifier
    event_id: StateId
    actor_id: StateId
    eligible_controller_ids: Annotated[list[StateId], Field(min_length=1)]
    offered_choices: Annotated[list[Symbol], Field(min_length=2)]
    decline_choice: Symbol
    information: Literal[
        "before_roll", "after_roll_before_result", "after_result", "public_event"
    ]
    visible_roll_ids: list[StateId] = Field(default_factory=list)
    expected_revision: Nonnegative
    expected_control_version: Nonnegative
    status: Literal["pending", "answered", "cancelled", "expired"]
    answer: WindowAnswer | None = None
    on_disconnect: Literal["wait", "authorized_handoff"] = "wait"
    timeout_result: Literal["wait", "decline"] = "wait"
    resume_program: Symbol

    @model_validator(mode="after")
    def answer_shape(self):
        if (
            len(set(self.offered_choices)) != len(self.offered_choices)
            or self.decline_choice not in self.offered_choices
        ):
            raise ValueError("Window choices must be unique and include decline")
        if self.status == "answered":
            if self.answer is None or self.answer.choice not in self.offered_choices:
                raise ValueError("Answered windows require an offered choice")
            if self.answer.controller_id not in self.eligible_controller_ids:
                raise ValueError("Controller cannot answer this decision")
            if (
                self.answer.at_revision != self.expected_revision
                or self.answer.control_version != self.expected_control_version
            ):
                raise ValueError("Stale revision or control version")
        elif self.answer is not None:
            raise ValueError("Only answered windows carry answers")
        return self


class TaskProgress(Contract):
    id: StateId
    spec_id: Identifier
    phase: Symbol
    status: Literal["running", "waiting", "completed", "interrupted"]
    started_at_seconds: Nonnegative
    progress_seconds: Nonnegative
    deadline_seconds: Nonnegative | None = None
    last_transition: (
        Literal[
            "duration_elapsed",
            "trigger_observed",
            "controller_release",
            "interrupted",
            "cancelled",
            "concentration_lost",
            "turn_deadline",
        ]
        | None
    ) = None


class TokenState(Contract):
    id: StateId
    spec_id: Identifier
    kind: Literal["rolled_result", "die_to_roll", "marker"]
    grantor_actor_id: StateId
    holder_actor_id: StateId
    source_event_id: StateId
    state: Literal["available", "consumed", "expired"]
    created_at_seconds: Nonnegative
    expires_at_seconds: Nonnegative | None = None
    source_roll_id: StateId | None = None
    dice_sides: Annotated[int, Field(ge=2, le=10000)] | None = None
    marker: Identifier | None = None
    consumed_by_event_id: StateId | None = None

    @model_validator(mode="after")
    def token_value(self):
        values = [
            self.source_roll_id is not None,
            self.dice_sides is not None,
            self.marker is not None,
        ]
        expected = {"rolled_result": 0, "die_to_roll": 1, "marker": 2}[self.kind]
        if sum(values) != 1 or not values[expected]:
            raise ValueError("Token payload disagrees with its kind")
        if (self.state == "consumed") != (self.consumed_by_event_id is not None):
            raise ValueError("Consumed tokens require their unique consuming event")
        if (
            self.expires_at_seconds is not None
            and self.expires_at_seconds < self.created_at_seconds
        ):
            raise ValueError("Token cannot expire before creation")
        return self


class SuspendedIntent(Contract):
    protocol_version: Literal["0.2.0"]
    request_id: StateId
    room_id: StateId
    root_event_id: StateId
    frames: Annotated[list[EventFrame], Field(min_length=1, max_length=128)]
    reservations: list[Reservation] = Field(default_factory=list)
    rolls: list[RecordedRoll] = Field(default_factory=list)
    windows: list[PendingWindow] = Field(default_factory=list)
    tasks: list[TaskProgress] = Field(default_factory=list)
    tokens: list[TokenState] = Field(default_factory=list)
    state: Literal["resolving", "waiting", "committed", "cancelled"]

    @model_validator(mode="after")
    def relationships(self):
        frames = {f.id: f for f in self.frames}
        if len(frames) != len(self.frames) or self.root_event_id not in frames:
            raise ValueError("Invalid event identity")
        for frame in self.frames:
            seen = {frame.id}
            parent = frame.parent_id
            while parent:
                if parent not in frames or parent in seen:
                    raise ValueError("Cyclic or missing parent event")
                seen.add(parent)
                parent = frames[parent].parent_id
            if frame.id != self.root_event_id and self.root_event_id not in seen:
                raise ValueError("Event is outside root intent")
        for values in (
            self.reservations,
            self.rolls,
            self.windows,
            self.tasks,
            self.tokens,
        ):
            if len({v.id for v in values}) != len(values):
                raise ValueError("Duplicate ledger identity")
        roll_ids = {r.id for r in self.rolls}
        roll_by_id = {r.id: r for r in self.rolls}
        for token in self.tokens:
            if token.source_roll_id and token.source_roll_id not in roll_ids:
                raise ValueError("Stored token references an unknown server roll")
        for window in self.windows:
            if (
                window.event_id not in frames
                or not set(window.visible_roll_ids) <= roll_ids
            ):
                raise ValueError("Window references an unknown event or roll")
            for key in window.visible_roll_ids:
                roll = roll_by_id[key]
                if (
                    window.information == "before_roll"
                    and roll.origin_event_id == window.event_id
                ):
                    raise ValueError(
                        "Before-roll choices cannot expose the current test result"
                    )
                if roll.visibility != "public" and not set(
                    window.eligible_controller_ids
                ) <= set(roll.visible_to_controller_ids):
                    raise ValueError("Decision window leaks a private roll")
        if self.state == "waiting" and not (
            any(w.status == "pending" for w in self.windows)
            or any(t.status in {"running", "waiting"} for t in self.tasks)
        ):
            raise ValueError("Waiting intent needs a pending decision or workflow")
        if self.state in {"committed", "cancelled"} and (
            any(w.status == "pending" for w in self.windows)
            or any(r.state == "reserved" for r in self.reservations)
        ):
            raise ValueError(
                "Terminal intents cannot retain pending choices or reservations"
            )
        return self


def validate_resume(
    before: SuspendedIntent,
    after: SuspendedIntent,
    *,
    live_revision: int,
    live_control_version: int
):
    """Check snapshots only. Authorization/persistence remain server responsibilities."""
    if (before.request_id, before.room_id, before.root_event_id) != (
        after.request_id,
        after.room_id,
        after.root_event_id,
    ):
        raise ValueError("Cannot resume a different intent")
    if before.state in {"committed", "cancelled"} and before != after:
        raise ValueError("Terminal intent cannot be replayed")
    for old in before.rolls:
        if next((r for r in after.rolls if r.id == old.id), None) != old:
            raise ValueError("Resuming cannot replace or discard recorded dice")
    for old in before.frames:
        current = next((f for f in after.frames if f.id == old.id), None)
        if not current or current.model_dump(
            exclude={"status", "stage"}
        ) != old.model_dump(exclude={"status", "stage"}):
            raise ValueError("Event definition revision and participants are pinned")
        if old.status in {"settled", "cancelled"} and current != old:
            raise ValueError("Terminal event cannot reopen")
    allowed = {
        "reserved": {"reserved", "committed", "released"},
        "committed": {"committed"},
        "released": {"released"},
    }
    for old in before.reservations:
        current = next((r for r in after.reservations if r.id == old.id), None)
        if (
            not current
            or current.model_dump(exclude={"state"})
            != old.model_dump(exclude={"state"})
            or current.state not in allowed[old.state]
        ):
            raise ValueError("Invalid reservation transition")
    for old in before.windows:
        current = next((w for w in after.windows if w.id == old.id), None)
        if not current:
            raise ValueError("Cannot discard a decision window")
        if old.status != "pending" and current != old:
            raise ValueError("Resolved decision is immutable")
        if old.status == "pending" and current.status == "answered":
            if (
                old.expected_revision != live_revision
                or old.expected_control_version != live_control_version
            ):
                raise ValueError("Live state changed; reoffer the decision")
            if old.model_dump(exclude={"status", "answer"}) != current.model_dump(
                exclude={"status", "answer"}
            ):
                raise ValueError("Cannot change an offer while accepting it")
    for old in before.tokens:
        current = next((t for t in after.tokens if t.id == old.id), None)
        if not current:
            raise ValueError("Cannot discard a token ledger entry")
        immutable = {"state", "holder_actor_id", "consumed_by_event_id"}
        if current.model_dump(exclude=immutable) != old.model_dump(exclude=immutable):
            raise ValueError("Token value and source are immutable")
        if old.state != "available" and current != old:
            raise ValueError("Consumed or expired tokens cannot be reused")
    for old in before.tasks:
        current = next((t for t in after.tasks if t.id == old.id), None)
        if (
            not current
            or current.spec_id != old.spec_id
            or current.started_at_seconds != old.started_at_seconds
        ):
            raise ValueError("Task identity is immutable")
        if current.progress_seconds < old.progress_seconds:
            raise ValueError("Task progress cannot rewind")
        if old.status in {"completed", "interrupted"} and current != old:
            raise ValueError("Terminal tasks cannot restart implicitly")
    return True
