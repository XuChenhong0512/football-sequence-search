"""Canonical match and event objects shared by import, search, and diagrams."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Iterable
from uuid import UUID


TIMESTAMP_RE = re.compile(r"^(\d+):([0-5]\d):([0-5]\d)\.(\d{3})$")
PITCH_LENGTH = 120.0
PITCH_WIDTH = 80.0


class DataContractError(ValueError):
    """A source record cannot be represented without inventing information."""


def _positive_int(value: object, field_name: str) -> None:
    if type(value) is not int or value <= 0:
        raise DataContractError(f"{field_name} must be a positive integer")


def _nonempty_text(value: object, field_name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise DataContractError(f"{field_name} must be nonempty text")


@dataclass(frozen=True, slots=True)
class EventTime:
    """A timestamp measured from the start of its period, in milliseconds."""

    raw: str
    milliseconds: int = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.raw, str):
            raise DataContractError("timestamp must be HH:MM:SS.mmm text")
        match = TIMESTAMP_RE.fullmatch(self.raw)
        if match is None:
            raise DataContractError(f"invalid timestamp: {self.raw!r}")
        hours, minutes, seconds, milliseconds = map(int, match.groups())
        value = ((hours * 60 + minutes) * 60 + seconds) * 1000 + milliseconds
        object.__setattr__(self, "milliseconds", value)


@dataclass(frozen=True, slots=True)
class PitchPoint:
    """Source coordinates in the executing team's attacking perspective."""

    x: float
    y: float
    height: float | None = None

    def __post_init__(self) -> None:
        for name, value in (("x", self.x), ("y", self.y), ("height", self.height)):
            if value is None and name == "height":
                continue
            try:
                valid = type(value) in {int, float} and math.isfinite(value)
            except OverflowError:
                valid = False
            if not valid:
                raise DataContractError(f"{name} must be a finite number")

    @classmethod
    def from_statsbomb(
        cls, value: object, *, field_name: str, allow_height: bool = False
    ) -> PitchPoint:
        allowed_lengths = {2, 3} if allow_height else {2}
        if not isinstance(value, list) or len(value) not in allowed_lengths:
            expected = "two or three" if allow_height else "two"
            raise DataContractError(f"{field_name} must contain {expected} coordinates")
        if any(type(number) not in {int, float} for number in value):
            raise DataContractError(f"{field_name} coordinates must be finite numbers")
        try:
            coordinates = tuple(float(number) for number in value)
        except OverflowError as exc:
            raise DataContractError(f"{field_name} coordinates must be finite numbers") from exc
        return cls(*coordinates)

    @property
    def in_pitch(self) -> bool:
        return 0 <= self.x <= PITCH_LENGTH and 0 <= self.y <= PITCH_WIDTH

    @property
    def xy(self) -> tuple[float, float]:
        return self.x, self.y


@dataclass(frozen=True, slots=True)
class Match:
    match_id: int
    competition_id: int
    season_id: int
    match_date: date
    stage_name: str
    home_team_id: int
    home_team_name: str
    away_team_id: int
    away_team_name: str
    home_score: int
    away_score: int
    source_path: str

    def __post_init__(self) -> None:
        for name in ("match_id", "competition_id", "season_id", "home_team_id", "away_team_id"):
            _positive_int(getattr(self, name), name)
        if not isinstance(self.match_date, date):
            raise DataContractError("match_date must be a date")
        for name in ("stage_name", "home_team_name", "away_team_name", "source_path"):
            _nonempty_text(getattr(self, name), name)
        if self.home_team_id == self.away_team_id:
            raise DataContractError("home and away teams must differ")
        for name in ("home_score", "away_score"):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise DataContractError(f"{name} must be a nonnegative integer")


@dataclass(frozen=True, slots=True)
class MatchPlayer:
    """An acting player identified in a selected match's eligible events."""

    player_id: int
    name: str
    team_id: int

    def __post_init__(self) -> None:
        _positive_int(self.player_id, "player_id")
        _nonempty_text(self.name, "name")
        _positive_int(self.team_id, "team_id")


@dataclass(frozen=True, slots=True)
class Event:
    match_id: int
    raw_event_id: str
    index: int
    period: int
    timestamp: EventTime
    type_id: int
    type_name: str
    team_id: int
    team_name: str
    possession: int
    possession_team_id: int
    possession_team_name: str
    player_id: int | None
    player_name: str | None
    start_location: PitchPoint | None
    end_location: PitchPoint | None
    outcome_id: int | None
    outcome_name: str | None
    source_path: str
    duration_ms: int | None = None
    recipient_id: int | None = None
    recipient_name: str | None = None

    def __post_init__(self) -> None:
        for name in (
            "match_id", "index", "period", "type_id", "team_id", "possession",
            "possession_team_id",
        ):
            _positive_int(getattr(self, name), name)
        for name in ("type_name", "team_name", "possession_team_name", "source_path"):
            _nonempty_text(getattr(self, name), name)
        if not isinstance(self.timestamp, EventTime):
            raise DataContractError("timestamp must be an EventTime")
        if not isinstance(self.raw_event_id, str):
            raise DataContractError("raw_event_id must be a UUID string")
        try:
            UUID(self.raw_event_id)
        except ValueError as exc:
            raise DataContractError("raw_event_id must be a UUID string") from exc
        if (self.player_id is None) != (self.player_name is None):
            raise DataContractError("player ID and name must both be present or absent")
        if self.player_id is not None:
            _positive_int(self.player_id, "player_id")
            _nonempty_text(self.player_name, "player_name")
        if (self.outcome_id is None) != (self.outcome_name is None):
            raise DataContractError("outcome ID and name must both be present or absent")
        if self.outcome_id is not None:
            _positive_int(self.outcome_id, "outcome_id")
            _nonempty_text(self.outcome_name, "outcome_name")
        if self.duration_ms is not None and (
            type(self.duration_ms) is not int or self.duration_ms < 0
        ):
            raise DataContractError("duration_ms must be a nonnegative integer or None")
        if (self.recipient_id is None) != (self.recipient_name is None):
            raise DataContractError("recipient ID and name must both be present or absent")
        if self.recipient_id is not None:
            _positive_int(self.recipient_id, "recipient_id")
            _nonempty_text(self.recipient_name, "recipient_name")
            if self.type_name != "Pass":
                raise DataContractError("recipient is only defined for Pass events")
        for name in ("start_location", "end_location"):
            point = getattr(self, name)
            if point is not None and not isinstance(point, PitchPoint):
                raise DataContractError(f"{name} must be a PitchPoint or None")

    @property
    def official_group_key(self) -> tuple[int, int, int]:
        return self.match_id, self.period, self.possession

    @property
    def eligible_for_ordinary_attack(self) -> bool:
        return 1 <= self.period <= 4


@dataclass(frozen=True, slots=True)
class OfficialPossession:
    """An official label group, not a claim of uninterrupted team control."""

    match_id: int
    period: int
    possession: int
    events: tuple[Event, ...]

    def __post_init__(self) -> None:
        for name in ("match_id", "period", "possession"):
            _positive_int(getattr(self, name), name)
        if not self.events:
            raise DataContractError("official possession must contain events")
        key = (self.match_id, self.period, self.possession)
        if any(event.official_group_key != key for event in self.events):
            raise DataContractError("official possession contains an event from another group")
        ordered = tuple(sorted(self.events, key=lambda event: event.index))
        if len({event.index for event in ordered}) != len(ordered):
            raise DataContractError("duplicate event index within official possession")
        if len({event.raw_event_id for event in ordered}) != len(ordered):
            raise DataContractError("duplicate event ID within official possession")
        object.__setattr__(self, "events", ordered)

    @classmethod
    def from_events(cls, events: Iterable[Event]) -> OfficialPossession:
        rows = tuple(events)
        if not rows:
            raise DataContractError("official possession must contain events")
        match_id, period, possession = rows[0].official_group_key
        return cls(match_id, period, possession, rows)

    @property
    def actual_team_ids(self) -> frozenset[int]:
        return frozenset(event.team_id for event in self.events)
