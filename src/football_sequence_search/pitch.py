"""Recorded action displacements on a pitch, with source evidence beside them."""

from __future__ import annotations

import json
import os
import tempfile
import textwrap
from dataclasses import dataclass
from pathlib import Path

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import Arc, Circle, FancyArrowPatch, Rectangle

from football_sequence_search.domain import Event, PITCH_LENGTH, PITCH_WIDTH, PitchPoint
from football_sequence_search.results import SearchResult, event_to_dict


COLORS = ("#126CB1", "#C4483C", "#8062AB", "#167C69", "#AD6B10")


class PitchError(ValueError):
    """An action diagram cannot be produced without violating its source contract."""


def source_to_plot(point: PitchPoint) -> tuple[float, float]:
    """Source y=0 is the team's left/top; plotting y increases upward."""
    if not isinstance(point, PitchPoint) or not point.in_pitch:
        raise PitchError("only a recorded in-bounds PitchPoint can be projected")
    return point.x, PITCH_WIDTH - point.y


@dataclass(frozen=True, slots=True)
class PitchAction:
    step_number: int
    event: Event
    start: tuple[float, float] | None
    end: tuple[float, float] | None
    arrow_drawn: bool
    notices: tuple[str, ...]

    def to_dict(self) -> dict:
        return {
            "step_number": self.step_number, "source_event": event_to_dict(self.event),
            "plot_start": list(self.start) if self.start is not None else None,
            "plot_end": list(self.end) if self.end is not None else None,
            "arrow_drawn": self.arrow_drawn, "notices": list(self.notices),
        }


@dataclass(frozen=True, slots=True)
class PitchDiagram:
    result: SearchResult
    actions: tuple[PitchAction, ...]
    notices: tuple[str, ...]

    def to_dict(self) -> dict:
        return {
            "diagram_type": "recorded_action_displacements",
            "coordinate_system": {
                "source_bounds": {"x": [0, 120], "y": [0, 80]},
                "perspective": "each matched event's actual executing team",
                "plot_transform": "(x, y) -> (x, 80 - y)",
                "attack_direction": "+x", "shot_height_used_in_2d": False,
            },
            "source_result": self.result.to_dict(),
            "plotted_actions": [action.to_dict() for action in self.actions],
            "notices": list(self.notices),
            "limits": [
                "Arrows join an action's recorded endpoints; exact travel paths are unknown.",
                "There are no connectors between separate events.",
                "Opponent and unmatched events remain in source_result.span_events, not on the pitch.",
                "An official possession group is not a claim of uninterrupted control.",
            ],
        }


def prepare_pitch(result: SearchResult) -> PitchDiagram:
    """Keep source values intact and explicitly report every unplottable point."""
    if not 1 <= len(result.matched_steps) <= 5:
        raise PitchError("a pitch diagram requires one to five matched steps")
    indices = tuple(step.event.index for step in result.matched_steps)
    if any(right <= left for left, right in zip(indices, indices[1:])):
        raise PitchError("matched event indices must strictly increase without reuse")
    span = {event.index: event for event in result.span_events}
    if len(span) != len(result.span_events) or any(
        span.get(step.event.index) != step.event for step in result.matched_steps
    ):
        raise PitchError("matched events must agree with the original span evidence")
    actions, notices = [], []
    for number, step in enumerate(result.matched_steps, start=1):
        event = step.event
        if step.step_number != number or event.team_id != result.target_team_id:
            raise PitchError("matched steps must be numbered and belong to the target team")
        if event.official_group_key != (result.match.match_id, result.period, result.possession):
            raise PitchError("matched events must belong to the result's official group")
        if event.type_name not in {"Pass", "Carry", "Shot"}:
            raise PitchError(f"unsupported plotted action: {event.type_name}")
        points, action_notices = {}, []
        for label, point in (("start", event.start_location), ("end", event.end_location)):
            if point is None:
                points[label] = None
                action_notices.append(f"Step {number}: {label} point is missing; no point is invented.")
            elif not point.in_pitch:
                points[label] = None
                action_notices.append(
                    f"Step {number}: {label} point {point.xy} is outside pitch bounds; kept in evidence."
                )
            else:
                points[label] = source_to_plot(point)
        if points["start"] is not None and points["start"] == points["end"]:
            action_notices.append(f"Step {number}: start equals end; a point replaces a zero-length arrow.")
        if event.type_name == "Pass" and event.outcome_name is not None:
            action_notices.append(f"Step {number}: recorded Pass outcome is {event.outcome_name}.")
        actions.append(PitchAction(
            number, event, points["start"], points["end"],
            points["start"] is not None and points["end"] is not None and points["start"] != points["end"],
            tuple(action_notices),
        ))
        notices.extend(action_notices)
    opponent_count = sum(event.team_id != result.target_team_id for event in result.span_events)
    if opponent_count:
        notices.append(
            f"{opponent_count} opponent event(s) retained in JSON evidence; not overlaid on this team view."
        )
    if not result.to_dict()["timestamps_monotonic"]:
        notices.append("Source timestamps regress in this span; a reliable duration is not shown.")
    return PitchDiagram(result, tuple(actions), tuple(notices))


def _draw_field(ax) -> None:
    ax.set_facecolor("#EDF4E9")
    # Broad bands are project-defined, with boundaries exactly at source y=32/48.
    for bottom, color in ((0, "#E6EFDF"), (32, "#EDF4E9"), (48, "#E6EFDF")):
        height = 32 if bottom != 32 else 16
        ax.add_patch(Rectangle((0, bottom), 120, height, facecolor=color, edgecolor="none", zorder=0))
    field = "#788A76"
    for x, y, width, height in (
        (0, 0, 120, 80), (0, 18, 18, 44), (102, 18, 18, 44),
        (0, 30, 6, 20), (114, 30, 6, 20),
    ):
        ax.add_patch(Rectangle((x, y), width, height, fill=False, edgecolor=field, linewidth=1.2, zorder=1))
    ax.plot((60, 60), (0, 80), color=field, linewidth=1.0, zorder=1)
    ax.add_patch(Circle((60, 40), 10, fill=False, edgecolor=field, linewidth=1.0))
    ax.add_patch(Arc((12, 40), 20, 20, theta1=-53, theta2=53, color=field, linewidth=1.0))
    ax.add_patch(Arc((108, 40), 20, 20, theta1=127, theta2=233, color=field, linewidth=1.0))
    for x in (12, 60, 108):
        ax.add_patch(Circle((x, 40), 0.25, facecolor=field, edgecolor="none"))
    for x in (0, 120):
        ax.plot((x, x), (36, 44), color="#344E41", linewidth=4, zorder=2)
    ax.set_xlim(0, PITCH_LENGTH)
    ax.set_ylim(0, PITCH_WIDTH)
    ax.set_aspect("equal", adjustable="box")
    ax.set_xticks([])
    ax.set_yticks([])
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.text(0, 83, "TEAM LEFT  /  source y = 0", color="#687367", fontsize=8, va="bottom")
    ax.text(0, -3, "TEAM RIGHT  /  source y = 80", color="#687367", fontsize=8, va="top")
    ax.annotate("ATTACK", xy=(117, 84), xytext=(98, 84), fontsize=8, color="#344E41",
                va="center", arrowprops={"arrowstyle": "->", "color": "#344E41"}, annotation_clip=False)


def _point_label(point: PitchPoint | None) -> str:
    if point is None:
        return "missing"
    suffix = " [outside]" if not point.in_pitch else ""
    return f"({point.x:g}, {point.y:g}){suffix}"


def draw_pitch(diagram: PitchDiagram) -> Figure:
    """Build an equal-aspect, headless figure; caller may pass it to Streamlit."""
    result = diagram.result
    serialized = result.to_dict()
    fig = Figure(figsize=(14, 8.8), facecolor="#FAFAF7")
    FigureCanvasAgg(fig)
    ax = fig.add_axes((0.055, 0.275, 0.59, 0.56))
    _draw_field(ax)
    side = fig.add_axes((0.695, 0.23, 0.285, 0.62))
    side.set_axis_off()

    fig.text(0.055, 0.95, f"{serialized['target_team_name']}  |  recorded action sequence",
             fontsize=21, weight="bold", color="#23372C")
    duration = serialized["duration_ms"]
    duration_text = f"Event span {duration / 1000:g} s" if duration is not None else "Event span duration unknown"
    fig.text(0.055, 0.91,
             f"{result.match.home_team_name} v {result.match.away_team_name}  |  {result.match.match_date}  |  "
             f"Period {result.period}  |  Official group {result.possession}  |  {duration_text}",
             fontsize=10, color="#626C61")
    side.text(0, 1.035, "MATCHED EVENTS", fontsize=10, weight="bold", color="#687367")

    for action in diagram.actions:
        color = COLORS[action.step_number - 1]
        prefix = f"step-{action.step_number}"
        if action.arrow_drawn:
            arrow = FancyArrowPatch(
                action.start, action.end, arrowstyle="-|>", mutation_scale=17,
                linewidth=2.3, color=color, shrinkA=0, shrinkB=0, zorder=4, clip_on=False,
            )
            arrow.set_gid(f"{prefix}-arrow")
            ax.add_patch(arrow)
        if action.start is not None:
            artist, = ax.plot(*action.start, marker="o", markersize=6.5, color=color, zorder=5, clip_on=False)
            artist.set_gid(f"{prefix}-start")
        if action.end is not None:
            artist, = ax.plot(*action.end, marker="x", markersize=7.0, markeredgewidth=1.6, color=color, zorder=6, clip_on=False)
            artist.set_gid(f"{prefix}-end")
        anchor = action.start if action.start is not None else action.end
        if anchor is not None:
            # Only the number is offset in display points; action geometry is unchanged.
            offsets = ((0, 15), (0, 28), (18, 15), (-18, 15), (0, -17))
            offset_x, offset_y = offsets[action.step_number - 1]
            if anchor[1] > 72:
                offset_y = -abs(offset_y)
            elif anchor[1] < 8:
                offset_y = abs(offset_y)
            if anchor[0] < 5:
                offset_x = abs(offset_x) + 12
            elif anchor[0] > 115:
                offset_x = -abs(offset_x) - 12
            ax.annotate(
                str(action.step_number), anchor, xytext=(offset_x, offset_y),
                textcoords="offset points", ha="center", va="center", fontsize=10,
                weight="bold", color="white", annotation_clip=False,
                bbox={"boxstyle": "circle,pad=0.3", "facecolor": color, "edgecolor": "white"}, zorder=7,
            )
        event = action.event
        y = 0.97 - (action.step_number - 1) * 0.19
        side.text(0, y, f"{action.step_number}  {event.type_name.upper()}   /   index {event.index}",
                  fontsize=11, weight="bold", color=color)
        side.text(0, y - 0.043, f"{event.timestamp.raw}   |   " + textwrap.shorten(event.player_name or "No player recorded", 37),
                  fontsize=8.7, color="#3C4A3E")
        side.text(0, y - 0.082, f"start {_point_label(event.start_location)}  >  end {_point_label(event.end_location)}",
                  fontsize=8.5, color="#3C4A3E")
        outcome = f"Outcome: {event.outcome_name}" if event.outcome_name is not None else "Outcome: not explicitly recorded"
        side.text(0, y - 0.121, outcome, fontsize=8.5, color="#697367")

    fig.legend(
        handles=[
            Line2D([], [], color="#465B49", marker="o", linestyle="none", label="Recorded start"),
            Line2D([], [], color="#465B49", marker="x", linestyle="none", label="Recorded end"),
            Line2D([], [], color="#465B49", linewidth=2, label="Action displacement"),
        ], loc="upper left", bbox_to_anchor=(0.055, 0.24), ncol=3, frameon=False,
        fontsize=8, borderaxespad=0,
    )
    opponents = sum(event.team_id != result.target_team_id for event in result.span_events)
    fig.text(0.055, 0.20,
             f"EVIDENCE SPAN   {len(result.span_events)} events  |  {len(diagram.actions)} matched  |  "
             f"{opponents} opponent events retained in JSON, not drawn",
             fontsize=9, color="#465B49", weight="bold")
    notes = list(diagram.notices[:3])
    if len(diagram.notices) > 3:
        notes.append(f"{len(diagram.notices) - 3} additional note(s) in JSON evidence.")
    if notes:
        fig.text(0.055, 0.17, "\n".join(textwrap.fill(note, 140) for note in notes),
                 fontsize=8.5, color="#8C4B32", va="top", linespacing=1.35)
    fig.text(0.055, 0.065,
             "Arrows join recorded endpoints, not continuous tracking. No lines connect separate events.\n"
             "An official group is a search boundary, not proof of uninterrupted control. Shot height is not drawn.",
             fontsize=8.5, color="#687367", linespacing=1.5)
    fig.text(0.055, 0.023,
             f"Source: StatsBomb Open Data  |  match {result.match.match_id}  |  commit {result.data_version.source_commit[:12]}  |  "
             "Original event IDs and coordinates: accompanying JSON evidence",
             fontsize=8, color="#7B8378")
    return fig


def write_pitch(diagram: PitchDiagram, output: Path) -> tuple[Path, Path]:
    """Stage PNG and JSON first, then replace each destination individually."""
    if output.suffix.lower() != ".png":
        raise PitchError("pitch output must have a .png extension")
    sidecar = output.with_suffix(".json")
    output.parent.mkdir(parents=True, exist_ok=True)
    staged: list[Path] = []
    fig = None
    try:
        for suffix in (".png", ".json"):
            with tempfile.NamedTemporaryFile(dir=output.parent, prefix=".pitch-", suffix=suffix, delete=False) as handle:
                staged.append(Path(handle.name))
        fig = draw_pitch(diagram)
        fig.savefig(staged[0], format="png", dpi=150, facecolor=fig.get_facecolor())
        staged[1].write_text(json.dumps(diagram.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(staged[0], output)
        os.replace(staged[1], sidecar)
        return output, sidecar
    finally:
        if fig is not None:
            fig.clear()
        for path in staged:
            path.unlink(missing_ok=True)
