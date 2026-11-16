"""Command-line entry point for pinned data and validated queries."""

import argparse
import json
import platform
import sys
from importlib.metadata import version
from pathlib import Path

from football_sequence_search.audit import audit_manifest, write_audit
from football_sequence_search.benchmark import BenchmarkError, run_benchmark, write_benchmark
from football_sequence_search.query import (
    QueryCatalogError,
    QueryValidationError,
    load_available_teams,
    validate_query,
)
from football_sequence_search.source import DataSourceError, ManifestError, fetch_manifest, load_manifest
from football_sequence_search.storage import BuildError, build_database, write_import_report
from football_sequence_search.repository import RepositoryError, load_dataset
from football_sequence_search.scan_search import ScanSearch
from football_sequence_search.sequence_index import SequenceIndex


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Football event sequence search and review"
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {version('football-sequence-search')}",
    )
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("doctor", help="Check the installed project skeleton")
    fetch_parser = commands.add_parser("fetch", help="Fetch or verify a pinned data manifest")
    fetch_parser.add_argument("--manifest", required=True, type=Path)
    fetch_parser.add_argument(
        "--verify-only", action="store_true", help="Check local files without network requests"
    )
    audit_parser = commands.add_parser("audit", help="Audit verified local match data")
    audit_parser.add_argument("--manifest", required=True, type=Path)
    audit_parser.add_argument("--report", type=Path)
    audit_parser.add_argument("--json-report", type=Path)
    build_parser = commands.add_parser("build", help="Rebuild SQLite from verified local data")
    build_parser.add_argument("--manifest", required=True, type=Path)
    build_parser.add_argument("--db", required=True, type=Path)
    build_parser.add_argument("--report", type=Path)
    build_parser.add_argument("--json-report", type=Path)
    validate_parser = commands.add_parser(
        "validate-query", help="Validate query JSON against selected SQLite match teams"
    )
    validate_parser.add_argument("--query", required=True, type=Path)
    validate_parser.add_argument("--db", required=True, type=Path)
    search_parser = commands.add_parser("search", help="Find ordered action sequences with event evidence")
    search_parser.add_argument("--engine", choices=("scan", "index"), default="scan")
    search_parser.add_argument("--query", required=True, type=Path)
    search_parser.add_argument("--db", required=True, type=Path)
    benchmark_parser = commands.add_parser("benchmark", help="Compare scan/index evidence and measured latency")
    benchmark_parser.add_argument("--db", required=True, type=Path)
    benchmark_parser.add_argument("--queries", required=True, type=Path)
    benchmark_parser.add_argument("--repeats", type=int, default=7)
    benchmark_parser.add_argument("--report", type=Path, default=Path("reports/benchmark.md"))
    benchmark_parser.add_argument("--json-report", type=Path, default=Path("reports/benchmark.json"))
    plot_parser = commands.add_parser("plot", help="Draw one matched sequence on a static pitch with JSON evidence")
    plot_parser.add_argument("--engine", choices=("scan", "index"), default="scan")
    plot_parser.add_argument("--query", required=True, type=Path)
    plot_parser.add_argument("--db", required=True, type=Path)
    plot_parser.add_argument("--result", type=int, default=1, help="1-based result number in the ordered search response")
    plot_parser.add_argument("--output", required=True, type=Path, help="PNG path; JSON evidence is written beside it")
    replay_parser = commands.add_parser("replay", help="Export an interactive event replay with source evidence")
    replay_parser.add_argument("--engine", choices=("scan", "index"), default="scan")
    replay_parser.add_argument("--query", required=True, type=Path)
    replay_parser.add_argument("--db", required=True, type=Path)
    replay_parser.add_argument("--result", type=int, default=1)
    replay_parser.add_argument("--output", required=True, type=Path, help="Standalone HTML; timeline JSON is written beside it")
    args = parser.parse_args(argv)

    if args.command == "doctor":
        print(f"Python {platform.python_version()}")
        print("Pinned data fetch, audit, SQLite build, query validation, scan/index search, static pitch plots, and event replay are available.")
        return 0

    if args.command == "fetch":
        try:
            manifest = load_manifest(args.manifest)
            statuses = fetch_manifest(manifest, verify_only=args.verify_only)
        except (ManifestError, DataSourceError) as exc:
            print(f"Data source error: {exc}", file=sys.stderr)
            return 2
        for action, item in statuses:
            print(f"{action}: {item.path} ({item.size_bytes} bytes)")
        print(f"Verified {len(statuses)} files for {len(manifest.match_ids)} matches at {manifest.commit}")
        return 0

    if args.command == "audit":
        try:
            manifest = load_manifest(args.manifest)
            audit = audit_manifest(manifest)
            report = args.report or manifest.repository_root / "reports/data_audit.md"
            json_report = args.json_report or manifest.repository_root / "reports/data_audit.json"
            write_audit(audit, report, json_report)
        except (ManifestError, DataSourceError, OSError) as exc:
            print(f"Data audit error: {exc}", file=sys.stderr)
            return 2
        print(
            f"Audited {audit['total_event_count']} events from "
            f"{audit['selected_match_count']} matches"
        )
        print(f"Reports: {report} and {json_report}")
        return 0

    if args.command == "build":
        try:
            manifest = load_manifest(args.manifest)
            report = args.report or manifest.repository_root / "reports/import_report.md"
            json_report = args.json_report or manifest.repository_root / "reports/import_report.json"
            destinations = {path.expanduser().resolve() for path in (args.db, report, json_report)}
            if len(destinations) != 3 or report.suffix != ".md" or json_report.suffix != ".json":
                raise BuildError("database, Markdown report, and JSON report need distinct output paths")
            raw_root = manifest.repository_root / "data/raw"
            if any(
                path.expanduser().resolve() == manifest.path
                or path.expanduser().resolve().is_relative_to(raw_root)
                for path in (report, json_report)
            ):
                raise BuildError("report paths cannot overwrite the manifest or raw source files")
            result = build_database(manifest, args.db)
            write_import_report(result, report, json_report)
        except (ManifestError, DataSourceError, BuildError, OSError) as exc:
            print(f"Database build error: {exc}", file=sys.stderr)
            return 2
        print(
            f"Built {args.db}: {result['imported_events']} events from "
            f"{result['match_count']} matches; skipped={result['skipped_events']}, "
            f"failed={result['failed_events']}"
        )
        print(f"Reports: {report} and {json_report}")
        return 0

    if args.command == "validate-query":
        try:
            raw = json.loads(args.query.read_text(encoding="utf-8"))
            query = validate_query(raw, load_available_teams(args.db))
        except (OSError, UnicodeError, json.JSONDecodeError, QueryCatalogError, QueryValidationError) as exc:
            print(f"Query validation error: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(query.to_dict(), ensure_ascii=False, indent=2))
        return 0

    if args.command == "search":
        try:
            raw = json.loads(args.query.read_text(encoding="utf-8"))
            dataset = load_dataset(args.db)
            query = validate_query(raw, dataset.available_teams)
            engine = SequenceIndex(dataset) if args.engine == "index" else ScanSearch(dataset)
            response = engine.search(query)
        except (OSError, UnicodeError, json.JSONDecodeError, RepositoryError, QueryValidationError) as exc:
            print(f"Search error: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(response.to_dict(), ensure_ascii=False, indent=2))
        return 0

    if args.command == "benchmark":
        try:
            outputs = (args.report.resolve(), args.json_report.resolve())
            protected = {args.db.resolve(), args.queries.resolve()}
            if len(set(outputs)) != 2 or args.report.suffix != ".md" or args.json_report.suffix != ".json":
                raise BenchmarkError("Markdown and JSON reports need distinct .md and .json paths")
            if any(path in protected for path in outputs):
                raise BenchmarkError("reports cannot overwrite the database or query set")
            if any(
                path.is_relative_to(Path.cwd() / directory)
                for path in outputs for directory in ("data/raw", "data/manifests")
            ):
                raise BenchmarkError("reports cannot overwrite raw source files or manifests")
            result = run_benchmark(args.db, args.queries, args.repeats)
            write_benchmark(result, args.report, args.json_report)
        except (OSError, UnicodeError, json.JSONDecodeError, RepositoryError, QueryValidationError, BenchmarkError) as exc:
            print(f"Benchmark error: {exc}", file=sys.stderr)
            return 2
        print(f"Verified equal event evidence for {len(result['queries'])} benchmark queries.")
        print(f"Reports: {args.report} and {args.json_report}")
        return 0

    if args.command == "plot":
        # Import plotting only for this command; ordinary search does not need a graphics backend.
        from football_sequence_search.pitch import PitchError, prepare_pitch, write_pitch

        try:
            if args.result < 1:
                raise PitchError("result number must be at least 1")
            if args.output.suffix.lower() != ".png":
                raise PitchError("pitch output must have a .png extension")
            outputs = (args.output.resolve(), args.output.with_suffix(".json").resolve())
            if any(path in {args.db.resolve(), args.query.resolve()} for path in outputs):
                raise PitchError("image and JSON evidence cannot overwrite the database or query")
            if any(
                path.is_relative_to(Path.cwd() / directory)
                for path in outputs for directory in ("data/raw", "data/manifests")
            ):
                raise PitchError("image and JSON evidence cannot overwrite raw sources or manifests")
            raw = json.loads(args.query.read_text(encoding="utf-8"))
            dataset = load_dataset(args.db)
            query = validate_query(raw, dataset.available_teams)
            engine = SequenceIndex(dataset) if args.engine == "index" else ScanSearch(dataset)
            response = engine.search(query)
            if not response.results:
                raise PitchError("no matching sequences; no diagram was written")
            if args.result > len(response.results):
                raise PitchError(f"result number exceeds the {len(response.results)} matching sequences")
            hit = response.results[args.result - 1]
            diagram = prepare_pitch(hit)
            png, evidence = write_pitch(diagram, args.output)
        except (OSError, UnicodeError, json.JSONDecodeError, RepositoryError, QueryValidationError, PitchError) as exc:
            print(f"Pitch plot error: {exc}", file=sys.stderr)
            return 2
        print(f"Plotted result {args.result}/{len(response.results)}: match={hit.match.match_id}, "
              f"period={hit.period}, possession={hit.possession}, team={hit.target_team_id}, "
              f"indices={list(hit.matched_indices)}")
        print(f"Image: {png}")
        print(f"Evidence: {evidence}")
        for notice in diagram.notices:
            print(f"Note: {notice}")
        return 0

    if args.command == "replay":
        from football_sequence_search.replay import ReplayError, build_replay, write_replay

        try:
            if args.result < 1:
                raise ReplayError("result number must be at least 1")
            if args.output.suffix.lower() != ".html":
                raise ReplayError("replay output must have a .html extension")
            outputs = (args.output.resolve(), args.output.with_suffix(".json").resolve())
            if any(path in {args.db.resolve(), args.query.resolve()} for path in outputs):
                raise ReplayError("HTML and JSON evidence cannot overwrite the database or query")
            if any(
                path.is_relative_to(Path.cwd() / directory)
                for path in outputs for directory in ("data/raw", "data/manifests")
            ):
                raise ReplayError("HTML and JSON evidence cannot overwrite raw sources or manifests")
            dataset = load_dataset(args.db)
            raw = json.loads(args.query.read_text(encoding="utf-8"))
            query = validate_query(raw, dataset.available_teams)
            engine = SequenceIndex(dataset) if args.engine == "index" else ScanSearch(dataset)
            response = engine.search(query)
            if not response.results:
                raise ReplayError("no matching sequences; no replay was written")
            if args.result > len(response.results):
                raise ReplayError(f"result number exceeds the {len(response.results)} matching sequences")
            hit = response.results[args.result - 1]
            timeline = build_replay(hit)
            html, evidence = write_replay(timeline, args.output)
        except (OSError, UnicodeError, json.JSONDecodeError, RepositoryError, QueryValidationError, ReplayError) as exc:
            print(f"Replay error: {exc}", file=sys.stderr)
            return 2
        print(f"Replay result {args.result}/{len(response.results)}: match={hit.match.match_id}, "
              f"period={hit.period}, possession={hit.possession}, indices={list(hit.matched_indices)}")
        print(f"Playback: {timeline.to_dict()['playback_duration_ms']} ms including labeled holds")
        print(f"HTML: {html}")
        print(f"Evidence: {evidence}")
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
