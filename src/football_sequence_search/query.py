"""One validated query contract for the CLI, manual form, and natural-language parser."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from football_sequence_search.domain import Event
from football_sequence_search.storage import SCHEMA_VERSION
from football_sequence_search.zones import ZONE_NAMES, point_in_zone


ACTION_NAMES = ("pass", "carry", "shot", "pass_or_carry")
POINT_NAMES = ("start", "end")
SHOT_OUTCOMES = (
    "Goal", "Saved", "Blocked", "Off T", "Wayward", "Post", "Saved Off Target", "Saved to Post",
)
EVENT_TYPES = {
    "pass": frozenset({"Pass"}),
    "carry": frozenset({"Carry"}),
    "shot": frozenset({"Shot"}),
    "pass_or_carry": frozenset({"Pass", "Carry"}),
}
QUERY_FIELDS = ("team_id", "steps", "max_duration_ms", "same_official_possession")
STEP_FIELDS = ("action", "zone", "point")
OPTIONAL_STEP_FIELDS = ("player_id", "shot_outcome")
UNSUPPORTED_FIELDS = {
    "successful": "completed-pass filtering is not defined; pass means any Pass event",
    "successful_pass": "completed-pass filtering is not defined; pass means any Pass event",
    "continuous_possession": "official possession does not prove uninterrupted team control",
    "player_trajectories": "continuous player tracking is not available in this event dataset",
}


class QueryValidationError(ValueError):
    """A caller-provided query violates the shared search contract."""

    def __init__(self, field: str, message: str) -> None:
        self.field = field
        self.message = message
        super().__init__(f"{field}: {message}")


class QueryCatalogError(RuntimeError):
    """The selected SQLite database cannot supply a trustworthy team catalog."""


@dataclass(frozen=True, slots=True)
class QueryStep:
    action: str
    zone: str | None
    point: str | None
    player_id: int | None = None
    shot_outcome: str | None = None

    def __post_init__(self) -> None:
        if self.action not in ACTION_NAMES:
            raise QueryValidationError(
                "action", f"must be one of {', '.join(ACTION_NAMES)}; synonyms are not accepted"
            )
        if self.zone is None:
            if self.point is not None:
                raise QueryValidationError("point", "must be null when zone is null")
        else:
            if self.zone not in ZONE_NAMES:
                raise QueryValidationError("zone", f"must be one of {', '.join(ZONE_NAMES)}")
            if self.point not in POINT_NAMES:
                raise QueryValidationError("point", "must be start or end when zone is set")
        if self.player_id is not None and (type(self.player_id) is not int or self.player_id <= 0):
            raise QueryValidationError("player_id", "must be a positive integer or null")
        if self.shot_outcome is not None:
            if self.action != "shot":
                raise QueryValidationError("shot_outcome", "can only be set when the action is shot")
            if self.shot_outcome not in SHOT_OUTCOMES:
                raise QueryValidationError("shot_outcome", f"must be one of {', '.join(SHOT_OUTCOMES)}")

    def matches_event(self, event: Event) -> bool:
        """Match all predicates against the same source event."""
        if event.type_name not in EVENT_TYPES[self.action]:
            return False
        if self.player_id is not None and event.player_id != self.player_id:
            return False
        if self.shot_outcome is not None and event.outcome_name != self.shot_outcome:
            return False
        if self.zone is None:
            return True
        location = event.start_location if self.point == "start" else event.end_location
        return point_in_zone(location, self.zone)

    def to_dict(self) -> dict[str, object]:
        step: dict[str, object] = {"action": self.action, "zone": self.zone, "point": self.point}
        if self.player_id is not None:
            step["player_id"] = self.player_id
        if self.shot_outcome is not None:
            step["shot_outcome"] = self.shot_outcome
        return step


@dataclass(frozen=True, slots=True)
class PatternQuery:
    team_id: int | None
    steps: tuple[QueryStep, ...]
    max_duration_ms: int | None
    same_official_possession: bool

    def __post_init__(self) -> None:
        if self.team_id is not None and (type(self.team_id) is not int or self.team_id <= 0):
            raise QueryValidationError("team_id", "must be a positive integer or null")
        if not isinstance(self.steps, tuple) or not 1 <= len(self.steps) <= 5:
            raise QueryValidationError("steps", "must contain 1 to 5 steps")
        if not all(isinstance(step, QueryStep) for step in self.steps):
            raise QueryValidationError("steps", "must contain QueryStep objects")
        if self.max_duration_ms is not None and (
            type(self.max_duration_ms) is not int or self.max_duration_ms < 0
        ):
            raise QueryValidationError("max_duration_ms", "must be a nonnegative integer or null")
        if self.same_official_possession is not True:
            raise QueryValidationError(
                "same_official_possession", "must be true in the first search version"
            )

    @property
    def is_single_shot(self) -> bool:
        """A shot-only query lists individual attempts."""
        return len(self.steps) == 1 and self.steps[0].action == "shot"

    def to_dict(self) -> dict[str, object]:
        return {
            "team_id": self.team_id,
            "steps": [step.to_dict() for step in self.steps],
            "max_duration_ms": self.max_duration_ms,
            "same_official_possession": self.same_official_possession,
        }


def _check_fields(
    row: dict[object, object], required: tuple[str, ...], prefix: str, *, optional: tuple[str, ...] = (),
) -> None:
    for key in row:
        if not isinstance(key, str):
            raise QueryValidationError(prefix or "query", "field names must be text")
        if key not in required and key not in optional:
            field = f"{prefix}.{key}" if prefix else key
            raise QueryValidationError(field, UNSUPPORTED_FIELDS.get(key, "unsupported field"))
    for key in required:
        if key not in row:
            field = f"{prefix}.{key}" if prefix else key
            raise QueryValidationError(field, "required field is missing")


class QueryValidator:
    """Convert untrusted query dictionaries into immutable, checked objects."""

    def __init__(
        self, available_teams: set[int] | frozenset[int], *, available_players: frozenset[int] | None = None,
    ) -> None:
        if not isinstance(available_teams, (set, frozenset)) or any(
            type(team_id) is not int or team_id <= 0 for team_id in available_teams
        ):
            raise QueryValidationError("available_teams", "must be a set of positive team IDs")
        self.available_teams = frozenset(available_teams)
        self.available_players = available_players

    def validate(self, raw: dict) -> PatternQuery:
        if not isinstance(raw, dict):
            raise QueryValidationError("query", "must be a JSON object")
        _check_fields(raw, QUERY_FIELDS, "")

        team_id = raw["team_id"]
        if team_id is not None:
            if type(team_id) is not int or team_id <= 0:
                raise QueryValidationError("team_id", "must be a positive integer or null")
            if team_id not in self.available_teams:
                raise QueryValidationError("team_id", "team is not in the selected dataset")

        steps_raw = raw["steps"]
        if not isinstance(steps_raw, list) or not 1 <= len(steps_raw) <= 5:
            raise QueryValidationError("steps", "must be a list containing 1 to 5 steps")
        steps = []
        for index, row in enumerate(steps_raw):
            prefix = f"steps[{index}]"
            if not isinstance(row, dict):
                raise QueryValidationError(prefix, "must be a JSON object")
            _check_fields(row, STEP_FIELDS, prefix, optional=OPTIONAL_STEP_FIELDS)
            try:
                step = QueryStep(row["action"], row["zone"], row["point"],
                                 player_id=row.get("player_id"), shot_outcome=row.get("shot_outcome"))
            except QueryValidationError as exc:
                raise QueryValidationError(f"{prefix}.{exc.field}", exc.message) from exc
            if (step.player_id is not None and self.available_players is not None
                    and step.player_id not in self.available_players):
                raise QueryValidationError(f"{prefix}.player_id", "player is not in the selected match")
            steps.append(step)

        return PatternQuery(
            team_id=team_id,
            steps=tuple(steps),
            max_duration_ms=raw["max_duration_ms"],
            same_official_possession=raw["same_official_possession"],
        )


def validate_query(
    raw: dict, available_teams: set[int] | frozenset[int], *, available_players: frozenset[int] | None = None,
) -> PatternQuery:
    """Shared entry point for manual forms, CLI JSON, and proposed model conditions."""
    return QueryValidator(available_teams, available_players=available_players).validate(raw)


def load_available_teams(database: Path) -> frozenset[int]:
    """Read the selected match teams without creating or changing a database."""
    if not database.is_file():
        raise QueryCatalogError(f"database does not exist: {database}")
    try:
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
            row = conn.execute("SELECT schema_version FROM build_info WHERE id = 1").fetchone()
            if row is None or row[0] != SCHEMA_VERSION:
                raise QueryCatalogError(
                    f"database schema version is missing or unsupported (expected {SCHEMA_VERSION}); "
                    "rebuild with the build command"
                )
            teams = frozenset(
                team_id for (team_id,) in conn.execute(
                    "SELECT home_team_id FROM matches UNION SELECT away_team_id FROM matches"
                )
            )
            if not teams:
                raise QueryCatalogError("database contains no selected match teams")
            return teams
    except sqlite3.Error as exc:
        raise QueryCatalogError(f"cannot read team catalog from {database}: {exc}") from exc
