"""Audit pinned raw match events before normalization or search."""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from football_sequence_search.source import DataManifest, DataSourceError, verify_file


TIMESTAMP_RE = re.compile(r"^(\d+):([0-5]\d):([0-5]\d)\.(\d{3})$")
SEARCH_ACTIONS = {"Pass", "Carry", "Shot"}


def timestamp_ms(value: object) -> int | None:
    if not isinstance(value, str):
        return None
    match = TIMESTAMP_RE.fullmatch(value)
    if match is None:
        return None
    hours, minutes, seconds, milliseconds = map(int, match.groups())
    return ((hours * 60 + minutes) * 60 + seconds) * 1000 + milliseconds


def _point_status(value: object) -> str:
    if value is None:
        return "missing"
    if (
        not isinstance(value, list)
        or len(value) < 2
        or any(type(number) not in {int, float} for number in value[:2])
    ):
        return "invalid"
    x, y = value[:2]
    if not (0 <= x <= 120 and 0 <= y <= 80):
        return "out_of_bounds"
    return "valid"


def audit_events(
    events: list[dict[str, Any]], match_id: int, expected_team_ids: set[int]
) -> dict[str, Any]:
    """Produce counts without modifying or dropping raw events."""
    ids = [event.get("id") for event in events]
    indices = [event.get("index") for event in events]
    if not all(type(index) is int for index in indices):
        raise DataSourceError(f"match {match_id}: non-integer event index")

    period_counts: Counter[int] = Counter()
    type_counts: Counter[str] = Counter()
    missing_end: Counter[str] = Counter()
    invalid_end: Counter[str] = Counter()
    out_of_bounds_start: Counter[str] = Counter()
    out_of_bounds_end: Counter[str] = Counter()
    group_teams: dict[tuple[int, int], set[int]] = defaultdict(set)
    groups: set[tuple[int, int]] = set()
    missing_location = 0
    invalid_location = 0
    missing_team = 0
    missing_possession_team = 0
    missing_possession = 0
    unexpected_team_ids: set[int] = set()
    team_possession_mismatch = 0
    shot_3d_end = 0
    invalid_timestamps = 0
    time_regressions = []
    last_by_period: dict[int, dict[str, Any]] = {}

    for event in sorted(events, key=lambda record: record["index"]):
        period = event.get("period")
        possession = event.get("possession")
        event_type = event.get("type")
        action = event_type.get("name", "Unknown") if isinstance(event_type, dict) else "Unknown"
        period_counts[period] += 1
        type_counts[action] += 1

        team = event.get("team")
        team_id = team.get("id") if isinstance(team, dict) else None
        if type(team_id) is not int:
            missing_team += 1
        elif team_id not in expected_team_ids:
            unexpected_team_ids.add(team_id)
        possession_team = event.get("possession_team")
        possession_team_id = (
            possession_team.get("id") if isinstance(possession_team, dict) else None
        )
        if type(possession_team_id) is not int:
            missing_possession_team += 1
        elif type(team_id) is int and team_id != possession_team_id:
            team_possession_mismatch += 1
        if type(possession) is not int:
            missing_possession += 1
        elif type(period) is int:
            groups.add((period, possession))
            if type(team_id) is int:
                group_teams[(period, possession)].add(team_id)

        start_status = _point_status(event.get("location"))
        if start_status == "missing":
            missing_location += 1
        elif start_status == "invalid":
            invalid_location += 1
        elif start_status == "out_of_bounds":
            out_of_bounds_start[action] += 1

        if action in SEARCH_ACTIONS:
            details = event.get(action.lower())
            endpoint = details.get("end_location") if isinstance(details, dict) else None
            end_status = _point_status(endpoint)
            if end_status == "missing":
                missing_end[action] += 1
            elif end_status == "invalid":
                invalid_end[action] += 1
            elif end_status == "out_of_bounds":
                out_of_bounds_end[action] += 1
            if action == "Shot" and isinstance(endpoint, list) and len(endpoint) >= 3:
                shot_3d_end += 1

        current_ms = timestamp_ms(event.get("timestamp"))
        if current_ms is None:
            invalid_timestamps += 1
        elif type(period) is int:
            previous = last_by_period.get(period)
            if previous is not None and current_ms < previous["timestamp_ms"]:
                time_regressions.append(
                    {
                        "previous_index": previous["index"],
                        "previous_timestamp": previous["timestamp"],
                        "current_index": event["index"],
                        "current_timestamp": event["timestamp"],
                        "current_type": action,
                        "period": period,
                    }
                )
            last_by_period[period] = {
                "index": event["index"],
                "timestamp": event["timestamp"],
                "timestamp_ms": current_ms,
            }

    return {
        "match_id": match_id,
        "event_count": len(events),
        "period_counts": {str(key): value for key, value in sorted(period_counts.items(), key=lambda pair: str(pair[0]))},
        "type_counts": dict(sorted(type_counts.items())),
        "official_group_count": len(groups),
        "mixed_team_group_count": sum(len(teams) > 1 for teams in group_teams.values()),
        "team_possession_mismatch_count": team_possession_mismatch,
        "missing_team_count": missing_team,
        "missing_possession_team_count": missing_possession_team,
        "missing_possession_count": missing_possession,
        "unexpected_team_ids": sorted(unexpected_team_ids),
        "missing_location_count": missing_location,
        "invalid_location_count": invalid_location,
        "missing_end_location": dict(sorted(missing_end.items())),
        "invalid_end_location": dict(sorted(invalid_end.items())),
        "out_of_bounds_start": dict(sorted(out_of_bounds_start.items())),
        "out_of_bounds_end": dict(sorted(out_of_bounds_end.items())),
        "shot_3d_end_count": shot_3d_end,
        "duplicate_event_id_count": len(ids) - len(set(ids)),
        "duplicate_index_count": len(indices) - len(set(indices)),
        "source_order_regression_count": sum(
            current <= previous for previous, current in zip(indices, indices[1:])
        ),
        "invalid_timestamp_count": invalid_timestamps,
        "time_regressions": time_regressions,
    }


def audit_manifest(manifest: DataManifest) -> dict[str, Any]:
    """Verify all local source files, then cross-check metadata and event quality."""
    files_by_path = {item.path: item for item in manifest.files}
    competitions = verify_file(manifest, files_by_path["data/competitions.json"])
    if not any(
        row.get("competition_id") == manifest.competition_id
        and row.get("season_id") == manifest.season_id
        for row in competitions
        if isinstance(row, dict)
    ):
        raise DataSourceError("competition and season absent from competitions.json")
    metadata_path = f"data/matches/{manifest.competition_id}/{manifest.season_id}.json"
    metadata = verify_file(manifest, files_by_path[metadata_path])
    by_id = {row["match_id"]: row for row in metadata if isinstance(row, dict)}
    if not set(manifest.match_ids).issubset(by_id):
        raise DataSourceError("selected match IDs absent from match metadata")

    match_audits = []
    trap = None
    for match_id in manifest.match_ids:
        match = by_id[match_id]
        expected_teams = {
            match["home_team"]["home_team_id"],
            match["away_team"]["away_team_id"],
        }
        events = verify_file(manifest, files_by_path[f"data/events/{match_id}.json"])
        summary = audit_events(events, match_id, expected_teams)
        summary["match_date"] = match["match_date"]
        summary["stage"] = match["competition_stage"]["name"]
        summary["home_team"] = match["home_team"]["home_team_name"]
        summary["away_team"] = match["away_team"]["away_team_name"]
        match_audits.append(summary)
        if match_id == 3869685:
            selected = [event for event in events if event.get("index") in {324, 325, 326, 327}]
            if [event["index"] for event in selected] != [324, 325, 326, 327]:
                raise DataSourceError("known possession counterexample is incomplete")
            trap = [
                {
                    "index": event["index"],
                    "timestamp": event["timestamp"],
                    "type": event["type"]["name"],
                    "team": event["team"]["name"],
                    "possession": event["possession"],
                    "possession_team": event["possession_team"]["name"],
                }
                for event in selected
            ]

    return {
        "manifest_name": manifest.name,
        "selection": manifest.selection,
        "source_repository": "https://github.com/hudl/open-data",
        "source_commit": manifest.commit,
        "competition_id": manifest.competition_id,
        "season_id": manifest.season_id,
        "season_match_count": len(metadata),
        "selected_match_count": len(match_audits),
        "total_event_count": sum(row["event_count"] for row in match_audits),
        "source_file_bytes": sum(item.size_bytes for item in manifest.files),
        "matches": match_audits,
        "known_possession_example": trap,
    }


def render_markdown(audit: dict[str, Any]) -> str:
    commit = audit["source_commit"]
    lines = [
        "# Development data audit",
        "",
        f"Source: [StatsBomb Open Data](https://github.com/hudl/open-data/tree/{commit}) "
        f"at commit `{commit}`. Input file hashes are pinned in "
        "[the manifest](../data/manifests/dev.json).",
        "",
        f"This sample contains **{audit['selected_match_count']} selected matches** from "
        f"{audit['season_match_count']} listed matches in the season, "
        f"**{audit['total_event_count']:,} events**, and "
        f"{audit['source_file_bytes']:,} source JSON bytes. "
        "It is a development sample, not a complete-season analysis.",
        "",
        f"Selection: {audit['selection']}",
        "",
        "## Per-match checks",
        "",
        "| Match | Date | Teams | Events | Periods | Pass / Carry / Shot | Official groups | Mixed-team groups | Team ≠ possession_team | Missing location | Timestamp regressions |",
        "|---|---|---|---:|---|---:|---:|---:|---:|---:|---:|",
    ]
    for match in audit["matches"]:
        types = match["type_counts"]
        periods = ", ".join(f"{key}:{value}" for key, value in match["period_counts"].items())
        lines.append(
            f"| {match['match_id']} | {match['match_date']} | "
            f"{match['home_team']}–{match['away_team']} | {match['event_count']:,} | "
            f"{periods} | {types.get('Pass', 0)} / {types.get('Carry', 0)} / "
            f"{types.get('Shot', 0)} | {match['official_group_count']} | "
            f"{match['mixed_team_group_count']} | "
            f"{match['team_possession_mismatch_count']} | "
            f"{match['missing_location_count']} | {len(match['time_regressions'])} |"
        )
    lines.extend(
        [
            "",
            "The official [event specification](https://github.com/hudl/open-data/blob/"
            f"{commit}/doc/Open%20Data%20Events%20v4.0.0.pdf) defines `index` as event order "
            "and describes `possession_team` as the team that started the possession; "
            "opposition events may carry that label. The code will use the actual event "
            "`team` when testing which team executed a search step.",
            "",
            "## Known mixed-team sequence",
            "",
            "In match 3869685, events 324–327 all have official possession 18:",
            "",
            "| Index | Time | Action | Event team | possession_team |",
            "|---:|---|---|---|---|",
        ]
    )
    if audit["known_possession_example"]:
        for event in audit["known_possession_example"]:
            lines.append(
                f"| {event['index']} | {event['timestamp']} | {event['type']} | "
                f"{event['team']} | {event['possession_team']} |"
            )
    lines.extend(
        [
            "",
            "France's interception and carry are recorded inside a group labeled Argentina. "
            "The group is useful as a search boundary but does not prove continuous "
            "Argentina control or that every event belongs to Argentina.",
            "",
            "## Data-quality findings and handling rules",
            "",
            "- Raw event IDs and indices are unique in every selected match. No record was removed by this audit.",
            "- Missing event locations are retained for the evidence timeline; a missing point cannot satisfy a spatial filter or appear as a plotted point.",
            "- Pass, carry, and shot endpoints were present in this sample. Shot endpoints may include a third height coordinate; the 2D view will use only x and y.",
            "- No selected start or end point lies outside the 0–120 by 0–80 pitch bounds. Future out-of-bounds points will be retained and reported, not silently clamped into a zone.",
            "- Period 5 occurs in matches 3869321 and 3869685. These penalty-shootout events remain in storage but are excluded from the first ordinary-attack search.",
            "- Event order comes from `index`. Two Ball Receipt* events in the final have timestamps that move backward within their period; the time-window matcher must not assume timestamps are always monotonic.",
            "",
            "### Timestamp regressions observed",
            "",
            "| Match | Period | Previous index / time | Current index / time | Current action |",
            "|---:|---:|---|---|---|",
        ]
    )
    for match in audit["matches"]:
        for anomaly in match["time_regressions"]:
            lines.append(
                f"| {match['match_id']} | {anomaly['period']} | "
                f"{anomaly['previous_index']} / {anomaly['previous_timestamp']} | "
                f"{anomaly['current_index']} / {anomaly['current_timestamp']} | "
                f"{anomaly['current_type']} |"
            )
    lines.extend(
        [
            "",
            "Full type distributions, missing endpoints, duplicate counts, and other checks "
            "are in [data_audit.json](data_audit.json). The raw JSON is downloaded locally "
            "from the pinned upstream commit and is not committed to this repository.",
            "",
        ]
    )
    return "\n".join(lines)


def write_audit(audit: dict[str, Any], report: Path, json_report: Path) -> None:
    report.parent.mkdir(parents=True, exist_ok=True)
    json_report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(render_markdown(audit), encoding="utf-8")
    json_report.write_text(json.dumps(audit, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
