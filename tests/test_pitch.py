"""Pitch diagrams must depict source points without inventing motion or orientation."""

import json
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from matplotlib.patches import FancyArrowPatch
from matplotlib.figure import Figure

from football_sequence_search.domain import Match, OfficialPossession, PitchPoint
from football_sequence_search.normalize import normalize_event
from football_sequence_search.pitch import PitchError, draw_pitch, prepare_pitch, source_to_plot, write_pitch
from football_sequence_search.query import PatternQuery, QueryStep
from football_sequence_search.repository import DataVersion, SourceFile
from football_sequence_search.results import make_result


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = json.loads((ROOT / "tests/fixtures/retrieval_events.json").read_text())
EXCERPTS = {row["excerpt_id"]: row for row in FIXTURE["excerpts"]}


def _events(excerpt_id):
    excerpt = EXCERPTS[excerpt_id]
    return tuple(
        normalize_event(row, match_id=excerpt["match_id"], source_path=excerpt["source_path"])
        for row in excerpt["events"]
    )


def _result(events, matched_indices=None, *, target=779):
    """Use source-derived events and minimal metadata; mutate only in synthetic tests."""
    group = OfficialPossession.from_events(events)
    chain = tuple(events) if matched_indices is None else tuple(
        event for event in group.events if event.index in matched_indices
    )
    match = Match(
        group.match_id, 43, 106, date(2022, 12, 18), "Renderer test",
        779, "Argentina", 771, "France", 0, 0, "data/matches/43/106.json",
    )
    version = DataVersion(
        1, "renderer-source-excerpts", FIXTURE["source"]["repository"],
        FIXTURE["source"]["commit"],
        tuple(SourceFile(path, digest) for path, digest in {
            row["source_path"]: row["source_file_sha256"] for row in EXCERPTS.values()
        }.items()),
    )
    query = PatternQuery(
        target, tuple(QueryStep(event.type_name.lower(), None, None) for event in chain), None, True,
    )
    return make_result(version, match, group, query, target, chain)


def _by_gid(figure):
    return {
        artist.get_gid(): artist
        for artist in figure.axes[0].get_children()
        if artist.get_gid() is not None
    }


@pytest.mark.parametrize(
    "source, expected",
    [
        (PitchPoint(0, 0), (0, 80)),
        (PitchPoint(120, 0), (120, 80)),
        (PitchPoint(0, 80), (0, 0)),
        (PitchPoint(120, 80), (120, 0)),
        (PitchPoint(60, 32), (60, 48)),
        (PitchPoint(60, 48), (60, 32)),
        (PitchPoint(117.3, 38.3, 0.8), (117.3, 41.7)),
    ],
)
def test_source_to_plot_has_correct_corners_bands_and_ignores_height(source, expected):
    assert source_to_plot(source) == pytest.approx(expected)


@pytest.mark.parametrize("source", [None, PitchPoint(-0.1, 20), PitchPoint(120.1, 40), PitchPoint(40, -0.1), PitchPoint(40, 80.1)])
def test_source_to_plot_rejects_missing_or_out_of_pitch_without_clamping(source):
    with pytest.raises(PitchError):
        source_to_plot(source)


def test_real_carry_shot_points_are_exact_projections_and_evidence_is_unchanged():
    result = _result(_events("argentina_right_carry_shot"))
    diagram = prepare_pitch(result)

    assert diagram.result == result
    assert len(diagram.actions) == 2
    first, second = diagram.actions
    assert (first.step_number, second.step_number) == (1, 2)
    assert first.event.index == 356 and second.event.index == 357
    assert first.start == pytest.approx((92.6, 31.0))
    assert first.end == pytest.approx((94.3, 39.5))
    assert second.start == pytest.approx((94.3, 39.5))
    assert first.arrow_drawn and second.arrow_drawn
    evidence = diagram.to_dict()
    assert evidence["source_result"] == result.to_dict()
    assert evidence["source_result"]["matched_steps"][0]["event"]["start_location"] == [92.6, 49.0]


def test_three_dimensional_shot_end_remains_in_source_but_not_plot_geometry():
    result = _result(_events("final_shot_start_end"))
    diagram = prepare_pitch(result)
    action = diagram.actions[0]
    assert action.end == pytest.approx((117.3, 41.7))
    assert len(action.end) == 2
    assert diagram.to_dict()["source_result"]["matched_steps"][0]["event"]["end_location"] == [117.3, 38.3, 0.8]


@pytest.mark.parametrize(
    "changes, expected_start, expected_end",
    [
        ({"start_location": None}, None, (117.3, 41.7)),
        ({"end_location": None}, (92.4, 50.0), None),
        ({"start_location": PitchPoint(121, 30)}, None, (117.3, 41.7)),
        ({"end_location": PitchPoint(117.3, 81)}, (92.4, 50.0), None),
        ({"start_location": None, "end_location": None}, None, None),
    ],
)
def test_missing_or_out_of_bounds_points_are_retained_with_notice_but_no_arrow(changes, expected_start, expected_end):
    source = _events("final_shot_start_end")[0]
    event = replace(source, **changes)
    result = _result((event,))
    diagram = prepare_pitch(result)
    action = diagram.actions[0]

    assert action.start == expected_start if expected_start is None else action.start == pytest.approx(expected_start)
    assert action.end == expected_end if expected_end is None else action.end == pytest.approx(expected_end)
    assert not action.arrow_drawn
    assert action.notices or diagram.notices
    assert action.event == event
    assert diagram.to_dict()["source_result"] == result.to_dict()
    figure = draw_pitch(diagram)
    try:
        artists = _by_gid(figure)
        assert "step-1-arrow" not in artists
        assert ("step-1-start" in artists) is (expected_start is not None)
        assert ("step-1-end" in artists) is (expected_end is not None)
        figure.canvas.draw()
    finally:
        figure.clear()


def test_equal_endpoints_do_not_manufacture_an_arrow():
    source = _events("final_shot_start_end")[0]
    event = replace(source, end_location=source.start_location)
    diagram = prepare_pitch(_result((event,)))
    assert diagram.actions[0].start == diagram.actions[0].end
    assert not diagram.actions[0].arrow_drawn
    figure = draw_pitch(diagram)
    try:
        assert "step-1-arrow" not in _by_gid(figure)
    finally:
        figure.clear()


def test_drawing_uses_equal_pitch_aspect_exact_arrow_endpoints_and_numbered_artists():
    diagram = prepare_pitch(_result(_events("argentina_right_carry_shot")))
    figure = draw_pitch(diagram)
    try:
        axes = figure.axes[0]
        assert axes.get_xlim() == pytest.approx((0, 120))
        assert axes.get_ylim() == pytest.approx((0, 80))
        assert axes.get_aspect() == 1.0
        artists = _by_gid(figure)
        for action in diagram.actions:
            prefix = f"step-{action.step_number}"
            assert f"{prefix}-start" in artists
            assert f"{prefix}-end" in artists
            arrow = artists[f"{prefix}-arrow"]
            assert isinstance(arrow, FancyArrowPatch)
            assert tuple(arrow._posA_posB[0]) == pytest.approx(action.start)
            assert tuple(arrow._posA_posB[1]) == pytest.approx(action.end)
            assert arrow.shrinkA == 0 and arrow.shrinkB == 0
        figure.canvas.draw()
    finally:
        figure.clear()


def test_opponents_and_unmatched_actions_stay_in_evidence_not_on_pitch():
    rows = _events("final_mixed_team_group")
    # Synthetic unmatched Pass and target-team last action leave France in the gap.
    unmatched = replace(rows[1], type_name="Pass", type_id=30, end_location=PitchPoint(100, 25))
    last = replace(rows[-1], team_id=779, team_name="Argentina")
    result = _result((rows[0], unmatched, rows[2], last), (324, 327))
    diagram = prepare_pitch(result)
    assert [action.event.index for action in diagram.actions] == [324, 327]
    assert [row["index"] for row in diagram.to_dict()["source_result"]["span_events"]] == [324, 325, 326, 327]
    assert diagram.to_dict()["source_result"]["span_events"][2]["team_name"] == "France"
    figure = draw_pitch(diagram)
    try:
        artists = _by_gid(figure)
        step_arrows = [gid for gid in artists if gid.startswith("step-") and gid.endswith("-arrow")]
        assert sorted(step_arrows) == ["step-1-arrow", "step-2-arrow"]
        assert not any("connector" in gid or "opponent" in gid for gid in artists)
    finally:
        figure.clear()


def test_target_team_mismatch_is_rejected_before_overlaying_opposing_coordinates():
    result = _result(_events("argentina_right_carry_shot"))
    with pytest.raises(PitchError):
        prepare_pitch(replace(result, target_team_id=771))


def test_matched_events_must_agree_with_span_evidence():
    result = _result(_events("argentina_right_carry_shot"))
    with pytest.raises(PitchError, match="span evidence"):
        prepare_pitch(replace(result, span_events=()))


def test_reversed_matched_steps_are_rejected():
    result = _result(_events("argentina_right_carry_shot"))
    with pytest.raises(PitchError, match="strictly increase"):
        prepare_pitch(replace(result, matched_steps=tuple(reversed(result.matched_steps))))


def test_render_failure_keeps_existing_files_and_removes_staged_files(tmp_path, monkeypatch):
    output = tmp_path / "existing.png"
    output.write_bytes(b"previous image")
    sidecar = output.with_suffix(".json")
    sidecar.write_text("previous evidence")

    def broken_save(self, filename, *args, **kwargs):
        Path(filename).write_bytes(b"unfinished render")
        raise OSError("simulated render failure")

    monkeypatch.setattr(Figure, "savefig", broken_save)
    diagram = prepare_pitch(_result(_events("argentina_right_carry_shot")))
    with pytest.raises(OSError, match="render failure"):
        write_pitch(diagram, output)
    assert output.read_bytes() == b"previous image"
    assert sidecar.read_text() == "previous evidence"
    assert not list(tmp_path.glob(".pitch-*"))
