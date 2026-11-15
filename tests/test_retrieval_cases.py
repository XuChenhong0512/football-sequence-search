"""Explicit positive and negative annotations on pinned, bounded raw excerpts."""

import json
from pathlib import Path

import pytest

from football_sequence_search.domain import OfficialPossession
from football_sequence_search.matcher import match_group
from football_sequence_search.normalize import normalize_event
from football_sequence_search.query import validate_query
from football_sequence_search.reference_search import reference_match_group


ROOT = Path(__file__).resolve().parents[1]
ANNOTATIONS = json.loads((ROOT / "evals/retrieval_cases.json").read_text())
FIXTURE = json.loads((ROOT / ANNOTATIONS["fixture_path"]).read_text())
EXCERPTS = {row["excerpt_id"]: row for row in FIXTURE["excerpts"]}


def test_real_excerpt_provenance_agrees_with_pinned_manifest() -> None:
    manifest = json.loads((ROOT / "data/manifests/dev.json").read_text())
    sources = {row["path"]: row for row in manifest["files"]}
    assert FIXTURE["source"] == manifest["source"]
    assert set(FIXTURE["available_team_ids"]) == {
        team["id"]
        for match in manifest["matches"]
        for team in (match["home_team"], match["away_team"])
    }
    for excerpt in EXCERPTS.values():
        assert excerpt["source_file_sha256"] == sources[excerpt["source_path"]]["sha256"]
        assert excerpt["source_path"] == f"data/events/{excerpt['match_id']}.json"
        assert [row["index"] for row in excerpt["events"]] == list(
            range(excerpt["first_index"], excerpt["last_index"] + 1)
        )
        assert 1 <= len(excerpt["events"]) <= 24


@pytest.mark.parametrize("case", ANNOTATIONS["cases"], ids=lambda row: row["case_id"])
def test_pinned_real_cases_have_expected_chains_in_both_engines(case: dict) -> None:
    excerpt = EXCERPTS[case["excerpt_id"]]
    group = OfficialPossession.from_events(
        normalize_event(
            row, match_id=excerpt["match_id"], source_path=excerpt["source_path"]
        )
        for row in excerpt["events"]
    )
    query = validate_query(case["query"], set(FIXTURE["available_team_ids"]))

    actual = match_group(group, query, case["target_team_id"])
    reference = reference_match_group(group, query, case["target_team_id"])

    indices = None if actual is None else [event.index for event in actual]
    assert indices == case["expected_indices"], case["explanation"]
    assert actual == reference, case["explanation"]
