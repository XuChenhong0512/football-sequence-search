"""Benchmark summaries and correctness gate; no full performance run in pytest."""

from copy import deepcopy

import pytest

from football_sequence_search.benchmark import BenchmarkError, latency_summary, require_equal_results, run_benchmark


def test_latency_summary_uses_median_and_nearest_rank_p95():
    summary = latency_summary([7, 1, 4, 3, 2, 6, 5])
    assert summary == {"samples": 7, "median_ms": 4, "p95_ms": 7, "min_ms": 1, "max_ms": 7}
    assert latency_summary(list(range(1, 101)))["p95_ms"] == 95


@pytest.mark.parametrize("values", [[], [-1], [float("nan")], [float("inf")]])
def test_latency_summary_rejects_invalid_samples(values):
    with pytest.raises(BenchmarkError):
        latency_summary(values)


class Response:
    def __init__(self, payload):
        self.payload = payload

    def to_dict(self):
        return self.payload


def _payload():
    return {
        "engine": "scan", "query": {"team_id": 779}, "data_version": {"source_commit": "abc"},
        "searched_match_count": 1, "searched_group_count": 1, "result_count": 1,
        "results": [{"matched_indices": [1, 3], "span_events": [{"index": 2, "team_id": 771}]}],
    }


def test_comparison_ignores_engine_diagnostics_but_checks_full_gap_evidence():
    scan = _payload()
    index = deepcopy(scan)
    index.update(engine="index", index_stats={"candidate_units": 1})
    require_equal_results(Response(scan), Response(index))
    index["results"][0]["span_events"][0]["team_id"] = 779
    with pytest.raises(BenchmarkError, match="results"):
        require_equal_results(Response(scan), Response(index))


@pytest.mark.parametrize("repeats", [0, 101, True, 1.5])
def test_benchmark_rejects_unbounded_or_wrong_repeat_count(tmp_path, repeats):
    with pytest.raises(BenchmarkError, match="repeats"):
        run_benchmark(tmp_path / "missing.sqlite", tmp_path / "queries.json", repeats)
