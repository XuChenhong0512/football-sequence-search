"""Operational pitch bands in the executing team's attacking perspective."""

from __future__ import annotations

from football_sequence_search.domain import PitchPoint


ZONE_NAMES = ("left_channel", "center_channel", "right_channel")
LEFT_END_Y = 32.0
CENTER_END_Y = 48.0


def zone_for_point(point: PitchPoint | None) -> str | None:
    """Return a band only for a recorded point inside the 120 by 80 pitch."""
    if point is None or not point.in_pitch:
        return None
    if point.y < LEFT_END_Y:
        return "left_channel"
    if point.y < CENTER_END_Y:
        return "center_channel"
    return "right_channel"


def point_in_zone(point: PitchPoint | None, zone: str) -> bool:
    """Check a canonical zone without filling, clamping, or flipping a point."""
    if zone not in ZONE_NAMES:
        raise ValueError(f"unknown zone: {zone!r}")
    return zone_for_point(point) == zone
