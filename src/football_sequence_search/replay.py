"""Build an auditable, sequential event replay without inventing tracking data."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

from football_sequence_search.domain import Event, PitchPoint
from football_sequence_search.results import SearchResult


REPLAY_SCHEMA_VERSION = 1
MAX_SAFE_MS = 2**53 - 1
MOTION_TYPES = {"Pass", "Carry", "Shot"}
BACKGROUND_TYPES = {
    "Pressure", "Starting XI", "Half Start", "Half End", "Tactical Shift",
    "Substitution", "Injury Stoppage", "Player On", "Player Off",
}


class ReplayError(ValueError):
    """A result or playback option violates the event replay contract."""


@dataclass(frozen=True, slots=True)
class ReplayTimeline:
    """Immutable serialized payload; callers receive a fresh dictionary."""

    _json: str

    def to_dict(self) -> dict:
        return json.loads(self._json)


def _xy(point: PitchPoint | None) -> list[float] | None:
    return list(point.xy) if point is not None and point.in_pitch else None


def _color(player_id: int) -> str:
    # Identity determines color, rather than event number or playback history.
    return f"hsl({player_id * 137 % 360}, 63%, 40%)"


def _validate_result(result: SearchResult) -> None:
    if not 1 <= len(result.matched_steps) <= 5 or not result.span_events:
        raise ReplayError("replay requires a nonempty source span and one to five matched steps")
    key = (result.match.match_id, result.period, result.possession)
    indices = tuple(event.index for event in result.span_events)
    if any(right <= left for left, right in zip(indices, indices[1:])):
        raise ReplayError("source span indices must strictly increase without reuse")
    if not 1 <= result.period <= 4 or any(event.official_group_key != key for event in result.span_events):
        raise ReplayError("source events must share one ordinary-attack official group")
    rows = {event.index: event for event in result.span_events}
    previous = 0
    for number, step in enumerate(result.matched_steps, start=1):
        if step.step_number != number or step.event.team_id != result.target_team_id:
            raise ReplayError("matched steps must be numbered and belong to the target team")
        if step.event.index <= previous or rows.get(step.event.index) != step.event:
            raise ReplayError("matched events must be ordered and agree with the source span")
        previous = step.event.index


def build_replay(
    result: SearchResult, *, fallback_duration_ms: int = 1000,
    cue_duration_ms: int = 200, zero_hold_ms: int = 200,
) -> ReplayTimeline:
    """Convert every source event to a motion, observed cue, or explicit jump.

    The presentation clock is sequential in source index order, not a claim of
    synchronized tracking. Recorded durations are not shortened by overlapping
    events; fallback and reading holds are labeled. Only target-team actions
    have geometry. Intended recipients never establish possession by themselves.
    """
    for name, value in (
        ("fallback_duration_ms", fallback_duration_ms), ("cue_duration_ms", cue_duration_ms),
        ("zero_hold_ms", zero_hold_ms),
    ):
        if type(value) is not int or not 1 <= value <= 60_000:
            raise ReplayError(f"{name} must be an integer from 1 to 60000")
    _validate_result(result)
    source_result = result.to_dict()
    matched = {step.event.index: step.step_number for step in result.matched_steps}
    players = {}
    segments = []
    notices = [
        "Event-based schematic: intermediate positions are interpolated, not measured tracking.",
        "Playback time includes sequential actions and reading holds; source event times remain separate.",
    ]
    clock = 0
    previous_source_ms = None
    latest_source_end = None
    last_ball = None

    for event in result.span_events:
        notes = []
        source_ms = event.timestamp.milliseconds
        duration = event.duration_ms
        start, end = _xy(event.start_location), _xy(event.end_location)
        target = event.team_id == result.target_team_id
        reset = False
        observed = None
        confirmed = False
        instant = False
        timing_source = "cue"
        play_duration = cue_duration_ms

        if target and event.type_name in MOTION_TYPES and start is not None and end is not None:
            kind = "motion"
            if duration is None:
                play_duration, timing_source = fallback_duration_ms, "estimated"
                notes.append("Source duration is missing; movement uses a labeled illustrative duration.")
            elif duration == 0:
                play_duration, timing_source, instant = zero_hold_ms, "zero_hold", True
                notes.append("Recorded duration is zero; endpoint is shown instantly with a separate reading hold.")
            else:
                play_duration, timing_source = duration, "recorded"
            if last_ball is not None and any(abs(a - b) > 1e-6 for a, b in zip(last_ball, start)):
                reset = True
                notes.append("Recorded ball positions are discontinuous; jump to this observed start without a connecting path.")
            if event.type_name == "Pass":
                notes.append("Recipient is intended only; possession is not assigned without a later observed receipt or carry.")
                if event.outcome_name is not None:
                    notes.append(f"Recorded Pass outcome: {event.outcome_name}.")
            last_ball = end
        elif target and event.type_name == "Ball Receipt*" and start is not None and event.outcome_name is None:
            kind = "cue"
            observed, confirmed = start, event.player_id is not None
            start, end = None, None
            last_ball = observed
            notes.append("Actual receipt event supplies this observed position; no approach path is inferred.")
        elif event.type_name in BACKGROUND_TYPES:
            kind = "cue"
            start, end = None, None
            notes.append("Background event retained in the event list; it supplies no ball trajectory.")
        else:
            kind = "jump"
            start, end, last_ball, reset = None, None, None, True
            if not target:
                notes.append("Opponent action: its coordinate frame is not overlaid; ball and player positions are hidden for this segment.")
            elif event.type_name in MOTION_TYPES:
                notes.append("Required source point is missing or outside the pitch; no movement is fabricated.")
            else:
                notes.append("This event does not have a supported ball trajectory; show an explicit transition.")

        if previous_source_ms is not None and source_ms < previous_source_ms:
            reset = True
            notes.append("Source timestamps regress; retain index order and use an explicit transition.")
        if latest_source_end is not None:
            if source_ms < latest_source_end - 1:
                notes.append("Source event times overlap; playback remains sequential and recorded durations are preserved.")
            elif source_ms - latest_source_end > 1000:
                reset = True
                notes.append("A gap separates source events; no movement is inferred across the gap.")
        if reset and kind == "cue" and observed is None:
            last_ball = None
        previous_source_ms = source_ms
        event_end = source_ms + (duration or 0)
        latest_source_end = event_end if latest_source_end is None else max(latest_source_end, event_end)
        if clock + play_duration > MAX_SAFE_MS:
            raise ReplayError("playback duration exceeds the browser's safe integer range")

        if target and event.player_id is not None and (kind == "motion" or observed is not None):
            players[event.player_id] = {
                "id": event.player_id, "name": event.player_name, "color": _color(event.player_id),
            }
        segments.append({
            "segment_index": len(segments), "event_index": event.index,
            "raw_event_id": event.raw_event_id, "type_name": event.type_name,
            "team_id": event.team_id, "team_name": event.team_name,
            "player_id": event.player_id, "player_name": event.player_name,
            "recipient_id": event.recipient_id, "recipient_name": event.recipient_name,
            "source_timestamp": event.timestamp.raw, "source_timestamp_ms": source_ms,
            "source_duration_ms": duration, "start_ms": clock,
            "end_ms": clock + play_duration, "play_duration_ms": play_duration,
            "timing_source": timing_source, "kind": kind, "start": start, "end": end,
            "matched_step": matched.get(event.index), "outcome_name": event.outcome_name,
            "notices": notes, "reset_before": reset, "instant": instant,
            "observed_position": observed, "ownership_confirmed": confirmed,
        })
        clock += play_duration

    payload = {
        "schema_version": REPLAY_SCHEMA_VERSION, "source_result": source_result,
        "data_version": result.data_version.to_dict(), "target_team_id": result.target_team_id,
        "players": [players[key] for key in sorted(players)],
        "source_span_ms": source_result["duration_ms"], "playback_duration_ms": clock,
        "notices": notices, "segments": segments,
    }
    serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    payload["timeline_id"] = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    return ReplayTimeline(json.dumps(payload, ensure_ascii=False, sort_keys=True, allow_nan=False))


def write_replay(timeline: ReplayTimeline, output: Path) -> tuple[Path, Path]:
    """Stage standalone HTML and source timeline before individual replacements."""
    from football_sequence_search.replay_component import replay_html

    if output.suffix.lower() != ".html":
        raise ReplayError("replay output must have a .html extension")
    sidecar = output.with_suffix(".json")
    payload = timeline.to_dict()
    content = replay_html(payload)
    evidence = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    output.parent.mkdir(parents=True, exist_ok=True)
    staged = []
    try:
        for suffix, text in ((".html", content), (".json", evidence)):
            with tempfile.NamedTemporaryFile(
                dir=output.parent, prefix=".replay-", suffix=suffix, mode="w",
                encoding="utf-8", delete=False,
            ) as handle:
                staged.append(Path(handle.name))
                handle.write(text)
        os.replace(staged[0], output)
        os.replace(staged[1], sidecar)
        return output, sidecar
    finally:
        for path in staged:
            path.unlink(missing_ok=True)
