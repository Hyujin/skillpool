"""Request contracts for performance evaluations."""

from datetime import date, datetime, timezone
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator


Track = Literal["employee", "manager", "project"]
Note = Annotated[str, Field(min_length=1, max_length=4000, pattern=r"^[^\x00]+$")]
Key = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
Rating = Annotated[int, Field(strict=True, ge=1, le=5)]
Identifier = Annotated[int, Field(gt=0, le=2147483647)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Criterion(Input):
    key: Key
    label: Note
    weight: int = Field(strict=True, ge=1, le=100)


class Template(Input):
    criteria: list[Criterion] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def validate_weights(self):
        if sum(item.weight for item in self.criteria) != 100 or len({item.key for item in self.criteria}) != len(self.criteria):
            raise ValueError("Criterion keys must be unique and weights must total 100.")
        return self


class RatedItem(Input):
    rating: Rating | None = None
    evidence: str = Field(default="", max_length=4000, pattern=r"^[^\x00]*$")


class Assessment(Input):
    criteria: dict[Key, RatedItem] = Field(max_length=20)
    comments: str = Field(default="", max_length=4000, pattern=r"^[^\x00]*$")
    development: Note | None = None


class Review(Input):
    # Preserve the OpenAPI identifier shared with clients when schema names collide.
    __module__ = "app.modules.performance"

    ratings: dict[Key, Rating | None] = Field(max_length=20)
    reasons: dict[Key, Note] = Field(default_factory=dict, max_length=20)
    comments: Note
    development: Note | None = None


class Discussion(Input):
    kind: Literal["in_person", "external_video", "exception", "consultation"]
    scheduled_at: datetime | None = None
    meeting_url: HttpUrl | None = None
    completed: bool = False
    notes: Note

    @model_validator(mode="after")
    def validate_meeting(self):
        if self.kind == "exception":
            if not any(character.isalnum() for character in self.notes):
                raise ValueError("Explain why a one-on-one meeting is not required.")
            if self.scheduled_at or self.completed:
                raise ValueError("A one-on-one waiver cannot include meeting scheduling or completion.")
        if self.scheduled_at and self.scheduled_at.utcoffset() is None:
            raise ValueError("Use a timezone-aware meeting timestamp.")
        if self.completed and self.scheduled_at and self.scheduled_at > datetime.now(timezone.utc):
            raise ValueError("A future discussion cannot be recorded as completed.")
        if self.meeting_url and self.kind != "external_video":
            raise ValueError("Meeting links are for external video discussions.")
        return self


class Start(Input):
    track: Track
    year: int | None = Field(default=None, ge=2000, le=2200)
    quarter: int | None = Field(default=None, ge=1, le=4)
    project_id: Identifier | None = None
    assignment_id: Identifier | None = None
    post_project: bool = False
    calendar: Literal["fiscal", "legacy"] = "legacy"


class Action(Input):
    version: int = Field(gt=0)
    action: Literal["save", "submit", "begin_review", "return", "review", "respond", "discussion",
                    "finalize", "amend", "reassign", "discard"]
    assessment: Assessment | None = None
    review: Review | None = None
    discussion: Discussion | None = None
    note: Note | None = None
    reviewer_id: Identifier | None = None


class Designation(Input):
    reviewer_id: Identifier


class AuthorityCorrection(Input):
    version: int = Field(gt=0)
    subject_id: Identifier
    reviewer_id: Identifier
    reason: Note


class CycleChange(Input):
    year: int | None = Field(default=None, ge=2000, le=2200)
    quarter: int | None = Field(default=None, ge=1, le=4)
    project_id: Identifier | None = None
    is_open: bool
    reason: Note


class EarlyReviewException(Input):
    reason: Note


class FiscalDeadlineException(Input):
    phase: Literal["self_evaluation", "discussion", "counterremarks"]
    until: date
    reason: Note
