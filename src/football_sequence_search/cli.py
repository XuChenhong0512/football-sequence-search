"""Command-line entry point for the project setup stage."""

import argparse
import platform
from importlib.metadata import version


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
    args = parser.parse_args(argv)

    if args.command == "doctor":
        print(f"Python {platform.python_version()}")
        print("Project skeleton ready; data ingestion and search are not implemented yet.")
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
