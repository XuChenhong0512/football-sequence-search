"""Reproducible scan/index comparisons with explicit timing and memory scopes."""

from __future__ import annotations

import gc
import hashlib
import json
import math
import os
import platform
import statistics
import subprocess
import time
import tracemalloc
from datetime import datetime, timezone
from pathlib import Path

from football_sequence_search.query import validate_query
from football_sequence_search.repository import load_dataset
from football_sequence_search.scan_search import ScanSearch
from football_sequence_search.sequence_index import SequenceIndex


class BenchmarkError(ValueError):
    """A benchmark configuration or correctness comparison is invalid."""


def latency_summary(values: list[float]) -> dict:
    """Summarize milliseconds; nearest-rank p95 is explicit for small samples."""
    if not values or any(not math.isfinite(value) or value < 0 for value in values):
        raise BenchmarkError("latency samples must be nonempty finite nonnegative numbers")
    ordered = sorted(values)
    return {
        "samples": len(values),
        "median_ms": statistics.median(values),
        "p95_ms": ordered[math.ceil(0.95 * len(ordered)) - 1],
        "min_ms": ordered[0],
        "max_ms": ordered[-1],
    }


def require_equal_results(scan_response, index_response) -> None:
    """Compare full event evidence, not engine identity or diagnostic counters."""
    scan = scan_response.to_dict()
    index = index_response.to_dict()
    for field in (
        "query", "data_version", "searched_match_count", "searched_group_count",
        "result_count", "results",
    ):
        if scan[field] != index[field]:
            raise BenchmarkError(f"scan/index mismatch in {field}; performance is not reported")


def _elapsed(function):
    start = time.perf_counter_ns()
    result = function()
    return (time.perf_counter_ns() - start) / 1_000_000, result


def _memory_profile(database: Path) -> dict:
    """Measure fresh Python allocations separately from all timed searches."""
    gc.collect()
    tracemalloc.start()
    try:
        dataset = load_dataset(database)
        gc.collect()
        dataset_retained, dataset_peak = tracemalloc.get_traced_memory()
        tracemalloc.reset_peak()
        index = SequenceIndex(dataset)
        gc.collect()
        combined_retained, combined_peak = tracemalloc.get_traced_memory()
        result = {
            "dataset_retained_bytes": dataset_retained,
            "dataset_peak_bytes": dataset_peak,
            "index_incremental_retained_bytes": max(0, combined_retained - dataset_retained),
            "index_incremental_peak_bytes": max(0, combined_peak - dataset_retained),
            "dataset_plus_index_peak_bytes": max(dataset_peak, combined_peak),
            "method": (
                "Separate tracemalloc session loading a fresh dataset and building one index; "
                "retained values follow gc.collect. Index values subtract the retained dataset "
                "baseline. These are traced Python allocations, not process RSS or serialized size."
            ),
        }
        del index, dataset
        return result
    finally:
        tracemalloc.stop()


def _query_set(path: Path) -> tuple[dict, str]:
    content = path.read_bytes()
    config = json.loads(content)
    rows = config.get("queries") if isinstance(config, dict) else None
    if not isinstance(rows, list) or not 1 <= len(rows) <= 30:
        raise BenchmarkError("query set must contain 1 to 30 queries")
    names = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("name"), str) or not row["name"]:
            raise BenchmarkError("every benchmark query requires a nonempty name")
        if not isinstance(row.get("query"), dict):
            raise BenchmarkError(f"{row['name']}: query must be an object")
        names.append(row["name"])
    if len(set(names)) != len(names):
        raise BenchmarkError("benchmark query names must be unique")
    return config, hashlib.sha256(content).hexdigest()


def _machine_info() -> dict:
    machine = {
        "platform": platform.platform(), "machine": platform.machine(),
        "processor": platform.processor(), "logical_cpu_count": os.cpu_count(),
        "python": platform.python_version(), "python_implementation": platform.python_implementation(),
    }
    if platform.system() == "Darwin":
        # Public hardware descriptors improve reproducibility without recording hostnames.
        for name, key in (("cpu_model", "machdep.cpu.brand_string"), ("hardware_model", "hw.model"), ("physical_memory_bytes", "hw.memsize")):
            try:
                value = subprocess.run(
                    ["/usr/sbin/sysctl", "-n", key], capture_output=True, text=True,
                    check=True, timeout=2,
                ).stdout.strip()
            except (OSError, subprocess.SubprocessError):
                continue
            machine[name] = int(value) if name == "physical_memory_bytes" and value.isdigit() else value
    return machine


def run_benchmark(database: Path, queries_path: Path, repeats: int = 7) -> dict:
    """Measure one fixed dataset/query set without assuming index acceleration."""
    if type(repeats) is not int or not 1 <= repeats <= 100:
        raise BenchmarkError("repeats must be an integer from 1 to 100")
    config, query_hash = _query_set(queries_path)
    load_ms, dataset = _elapsed(lambda: load_dataset(database))
    build_ms, index = _elapsed(lambda: SequenceIndex(dataset))
    scan = ScanSearch(dataset)
    ordinary_groups = tuple(group for group in dataset.groups if 1 <= group.period <= 4)
    total_units = len(index.units)
    prepared = []

    # Check every query before any timing experiment is allowed to produce a report.
    for row in config["queries"]:
        query = validate_query(row["query"], dataset.available_teams)
        scan_response, index_response = scan.search(query), index.search(query)
        require_equal_results(scan_response, index_response)
        candidates = len(index.candidate_keys(query))
        eligible = sum(query.team_id is None or key[3] == query.team_id for key in index.units)
        prepared.append((row["name"], row.get("description", ""), query, len(scan_response.results), candidates, eligible))

    measurements = []
    for name, description, query, result_count, candidates, eligible in prepared:
        # Warm-ups use both engines; subsequent timings exclude SQLite load/index build.
        scan.search(query)
        index.search(query)
        hot = {"scan": [], "index": []}
        cold = {"scan": [], "index": []}
        for repeat in range(repeats):
            order = ("scan", "index") if repeat % 2 == 0 else ("index", "scan")
            for engine_name in order:
                engine = scan if engine_name == "scan" else index
                elapsed, response = _elapsed(lambda: engine.search(query))
                hot[engine_name].append(elapsed)
                del response
            for engine_name in order:
                def invoke():
                    fresh = load_dataset(database)
                    engine = ScanSearch(fresh) if engine_name == "scan" else SequenceIndex(fresh)
                    return engine.search(query)

                elapsed, response = _elapsed(invoke)
                cold[engine_name].append(elapsed)
                del response
        hot_summary = {engine: latency_summary(values) for engine, values in hot.items()}
        cold_summary = {engine: latency_summary(values) for engine, values in cold.items()}
        measurements.append({
            "name": name, "description": description, "query": query.to_dict(),
            "result_count": result_count, "full_evidence_equal": True,
            "candidate_units": candidates, "total_units": total_units,
            "eligible_target_units": eligible,
            "candidate_fraction_all_units": candidates / total_units if total_units else 0.0,
            "candidate_fraction_eligible_units": candidates / eligible if eligible else 0.0,
            "hot_query": hot_summary, "cold_invocation": cold_summary,
            "hot_median_scan_over_index": (
                hot_summary["scan"]["median_ms"] / hot_summary["index"]["median_ms"]
                if hot_summary["index"]["median_ms"] else None
            ),
        })

    return {
        "schema_version": 1,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "machine": _machine_info(),
        "data_version": dataset.version.to_dict(),
        "dataset": {
            "matches": len(dataset.matches), "ordinary_attack_events": sum(len(group.events) for group in ordinary_groups),
            "ordinary_groups": len(ordinary_groups), "actual_team_units": total_units,
        },
        "query_set": {"path": queries_path.name, "sha256": query_hash, "query_count": len(prepared)},
        "repeats_per_query_per_engine": repeats,
        "preparation_single_observation_ms": {"dataset_load": load_ms, "index_build": build_ms},
        "index_statistics": index.statistics(),
        "memory": _memory_profile(database),
        "methodology": {
            "comparison": "Exact query, data version, coverage counts, result count, and full serialized results must agree before timing.",
            "hot_query": "Same in-memory dataset for both engines; one reusable index; one warm-up per engine/query; engine.search only, excluding JSON serialization.",
            "cold_invocation": "Fresh load_dataset from the same SQLite path each run; index engine additionally builds a fresh index. Includes loading/build/search but excludes process startup, input JSON read, and output JSON serialization. OS/SQLite file pages may be warm: this is not disk-cold timing.",
            "order": "Engine order alternates each repeat; both use identical source records and matcher/evidence construction.",
            "p95": "Nearest rank: sorted samples[ceil(0.95*n)-1]; with fewer than20 samples this is the observed maximum.",
            "selection": "Fixed development query set spans common, rare, spatial, nonspatial, and repeated-step queries; it is not an unbiased workload or a scaling result.",
        },
        "queries": measurements,
    }


def write_benchmark(report: dict, markdown_path: Path, json_path: Path) -> None:
    """Save measured values and their interpretation without inventing speedups."""
    for path in (markdown_path, json_path):
        path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    data, prep, memory = report["dataset"], report["preparation_single_observation_ms"], report["memory"]
    lines = [
        "# Scan versus inverted-index benchmark", "",
        f"Measured at `{report['generated_at_utc']}` on {report['machine']['platform']}, "
        f"{report['machine']['machine']}, Python {report['machine']['python']}.", "",
        f"CPU: {report['machine'].get('cpu_model', report['machine']['processor'])}; "
        f"logical CPUs: {report['machine']['logical_cpu_count']}; hardware model: "
        f"{report['machine'].get('hardware_model', 'not reported')}; physical memory bytes: "
        f"{report['machine'].get('physical_memory_bytes', 'not reported')}.", "",
        f"Pinned source commit: `{report['data_version']['source_commit']}`. "
        f"The dataset has {data['matches']:,} matches, {data['ordinary_attack_events']:,} searchable events, "
        f"{data['ordinary_groups']:,} official groups, and {data['actual_team_units']:,} actual-team units.", "",
        f"Query set: `{report['query_set']['path']}` (SHA-256 `{report['query_set']['sha256']}`); "
        f"{report['repeats_per_query_per_engine']} repetitions per query per engine. "
        "Every query passed an exact full-evidence comparison before timing.", "",
        "## Query latency and candidate filtering", "",
        "All latency values are milliseconds. Each cell is median / p95. "
        "Candidate percentages use target-eligible units as denominator.", "",
        "| Query | Results | Candidates / eligible | Hot scan | Hot index | Fresh-load scan | Fresh-load index |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    def cell(summary):
        return f"{summary['median_ms']:.3f} / {summary['p95_ms']:.3f}"
    for row in report["queries"]:
        lines.append(
            f"| {row['name']} | {row['result_count']:,} | {row['candidate_units']:,} / "
            f"{row['eligible_target_units']:,} ({100*row['candidate_fraction_eligible_units']:.1f}%) | "
            f"{cell(row['hot_query']['scan'])} | {cell(row['hot_query']['index'])} | "
            f"{cell(row['cold_invocation']['scan'])} | {cell(row['cold_invocation']['index'])} |"
        )
    lines.extend([
        "", "## Preparation and memory", "",
        f"One initial untraced observation: dataset load {prep['dataset_load']:.3f} ms; "
        f"index build {prep['index_build']:.3f} ms. These are separate from reusable-query timings.", "",
        f"Index structure: {report['index_statistics']['unit_count']:,} units, "
        f"{report['index_statistics']['posting_key_count']:,} posting keys, "
        f"{report['index_statistics']['posting_memberships']:,} posting memberships.", "",
        "| Python allocation measurement | Bytes |", "|---|---:|",
    ])
    for field in (
        "dataset_retained_bytes", "dataset_peak_bytes", "index_incremental_retained_bytes",
        "index_incremental_peak_bytes", "dataset_plus_index_peak_bytes",
    ):
        lines.append(f"| `{field}` | {memory[field]:,} |")
    lines.extend(["", memory["method"], "", "## Method and limits", ""])
    lines.extend(f"- **{name}**: {description}" for name, description in report["methodology"].items())
    slower = [row["name"] for row in report["queries"] if row["hot_query"]["index"]["median_ms"] >= row["hot_query"]["scan"]["median_ms"]]
    lines.extend([
        "", "## Interpretation", "",
        "Index filtering only selects candidate units; the same exact matcher checks order, "
        "repeated steps, time bounds, and the unchanged result-selection rules. "
        "A high candidate fraction can leave little work to skip, and index construction "
        "can outweigh saved matching time on a one-off invocation. The table reports these "
        "costs rather than assuming every query accelerates.", "",
        ("Queries with no hot-median improvement in this run: " + ", ".join(f"`{name}`" for name in slower) + ".")
        if slower else "All selected queries had a lower indexed hot median in this run; this does not establish a guarantee for other queries or larger datasets.",
        "", "Reproduce from the repository root:", "", "~~~bash",
        f"uv run python -m football_sequence_search.cli benchmark --db data/processed/dev.sqlite --queries evals/benchmark_queries.json --repeats {report['repeats_per_query_per_engine']}",
        "~~~", "",
        "The JSON companion stores complete measured summaries, canonical queries, data version, "
        "candidate fractions against both denominators, and explicit methodology.", "",
    ])
    markdown_path.write_text("\n".join(lines), encoding="utf-8")
