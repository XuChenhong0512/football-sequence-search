"""Map verified StatsBomb JSON records to the shared domain objects."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from football_sequence_search.domain import (
    DataContractError,
    Event,
    EventTime,
    Match,
    PitchPoint,
)


ENDPOINT_ACTIONS = {"Pass", "Carry", "Shot"}
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}\Z")
SPECIAL_DETAIL_KEYS = {"Goal Keeper": "goalkeeper"}


def _object(value: object, field_name: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise DataContractError(f"{field_name} must be an object")
    return value


def _identity(value: object, field_name: str, *, optional: bool = False) -> tuple[int | None, str | None]:
    if value is None and optional:
        return None, None
    record = _object(value, field_name)
    identifier, name = record.get("id"), record.get("name")
    if type(identifier) is not int or identifier <= 0:
        raise DataContractError(f"{field_name}.id must be a positive integer")
    if not isinstance(name, str) or not name.strip():
        raise DataContractError(f"{field_name}.name must be nonempty text")
    return identifier, name


def _point(value: object, field_name: str, *, allow_height: bool = False) -> PitchPoint | None:
    if value is None:
        return None
    return PitchPoint.from_statsbomb(value, field_name=field_name, allow_height=allow_height)


def _duration_ms(value: object) -> int | None:
    """Round source seconds to exact integer milliseconds, with half values up."""
    if value is None:
        return None
    if type(value) not in {int, float}:
        raise DataContractError("duration must be a finite nonnegative number of seconds")
    try:
        seconds = Decimal(str(value))
        if not seconds.is_finite() or seconds < 0:
            raise DataContractError("duration must be a finite nonnegative number of seconds")
        return int((seconds * 1000).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError, OverflowError) as exc:
        raise DataContractError("duration must be a finite nonnegative number of seconds") from exc


def _details(raw: dict[str, Any], type_name: str) -> dict[str, Any]:
    # StatsBomb uses goalkeeper, while "Goal Keeper" normally maps to goal_keeper.
    key = SPECIAL_DETAIL_KEYS.get(type_name) or re.sub(
        r"[^a-z0-9]+", "_", type_name.lower()
    ).strip("_")
    value = raw.get(key)
    return {} if value is None else _object(value, key)


def normalize_event(raw: dict[str, Any], *, match_id: int, source_path: str) -> Event:
    """Convert one event; missing coordinates stay missing, malformed fields fail clearly."""
    row = _object(raw, "event")
    if type(match_id) is not int or match_id <= 0:
        raise DataContractError("match_id must be a positive integer")
    expected_path = f"data/events/{match_id}.json"
    if source_path != expected_path:
        raise DataContractError(f"source_path must be {expected_path}")
    if "match_id" in row and row["match_id"] != match_id:
        raise DataContractError("event match_id differs from its source file")

    type_id, type_name = _identity(row.get("type"), "type")
    team_id, team_name = _identity(row.get("team"), "team")
    possession_team_id, possession_team_name = _identity(
        row.get("possession_team"), "possession_team"
    )
    player_id, player_name = _identity(row.get("player"), "player", optional=True)
    details = _details(row, type_name)
    recipient_id, recipient_name = (None, None)
    if type_name == "Pass":
        recipient_id, recipient_name = _identity(
            details.get("recipient"), "pass.recipient", optional=True
        )
    outcome_id, outcome_name = _identity(
        details.get("outcome"), f"{type_name}.outcome", optional=True
    )
    end_location = None
    if type_name in ENDPOINT_ACTIONS:
        end_location = _point(
            details.get("end_location"),
            f"{type_name}.end_location",
            allow_height=type_name == "Shot",
        )

    return Event(
        match_id=match_id,
        raw_event_id=row.get("id"),
        index=row.get("index"),
        period=row.get("period"),
        timestamp=EventTime(row.get("timestamp")),
        type_id=type_id,
        type_name=type_name,
        team_id=team_id,
        team_name=team_name,
        possession=row.get("possession"),
        possession_team_id=possession_team_id,
        possession_team_name=possession_team_name,
        player_id=player_id,
        player_name=player_name,
        start_location=_point(row.get("location"), "location"),
        end_location=end_location,
        outcome_id=outcome_id,
        outcome_name=outcome_name,
        source_path=source_path,
        duration_ms=_duration_ms(row.get("duration")),
        recipient_id=recipient_id,
        recipient_name=recipient_name,
    )


def normalize_match(raw: dict[str, Any], *, source_path: str) -> Match:
    """Convert one match metadata row while retaining its metadata-file provenance."""
    row = _object(raw, "match")
    competition = _object(row.get("competition"), "competition")
    season = _object(row.get("season"), "season")
    stage = _object(row.get("competition_stage"), "competition_stage")
    home = _object(row.get("home_team"), "home_team")
    away = _object(row.get("away_team"), "away_team")
    competition_id = competition.get("competition_id")
    season_id = season.get("season_id")
    expected_path = f"data/matches/{competition_id}/{season_id}.json"
    if source_path != expected_path:
        raise DataContractError(f"source_path must be {expected_path}")
    date_text = row.get("match_date")
    if not isinstance(date_text, str) or not DATE_RE.fullmatch(date_text):
        raise DataContractError("match_date must be YYYY-MM-DD")
    try:
        match_date = date.fromisoformat(date_text)
    except (TypeError, ValueError) as exc:
        raise DataContractError("match_date must be YYYY-MM-DD") from exc
    return Match(
        match_id=row.get("match_id"),
        competition_id=competition_id,
        season_id=season_id,
        match_date=match_date,
        stage_name=stage.get("name"),
        home_team_id=home.get("home_team_id"),
        home_team_name=home.get("home_team_name"),
        away_team_id=away.get("away_team_id"),
        away_team_name=away.get("away_team_name"),
        home_score=row.get("home_score"),
        away_score=row.get("away_score"),
        source_path=source_path,
    )
