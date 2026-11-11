"""Command-line entry point for the project setup stage."""

import argparse
import platform
import sys
from importlib.metadata import version
from pathlib import Path

from football_sequence_search.audit import audit_manifest, write_audit
from football_sequence_search.source import DataSourceError, ManifestError, fetch_manifest, load_manifest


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
    args = parser.parse_args(argv)

    if args.command == "doctor":
        print(f"Python {platform.python_version()}")
        print("Raw data fetch and audit are available; normalization and search are not implemented yet.")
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

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
