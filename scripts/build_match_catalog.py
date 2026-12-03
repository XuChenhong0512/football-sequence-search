"""Acquire and build the explicitly selected StatsBomb match catalog.

Normal use trusts only committed schema-v1 manifests and reuses the existing
fetch/build pipeline. --refresh-manifests is an explicit maintainer operation:
it checks every raw file against the Git tree at the fixed source commit before
recording its SHA-256 and event count. Full JSON and SQLite shards stay local.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import closing
from pathlib import Path
from typing import Callable

import httpx

from football_sequence_search.source import REPOSITORY, RAW_BASE, fetch_manifest, load_manifest
from football_sequence_search.storage import SCHEMA_VERSION, build_database


PINNED_COMMIT = "4b73468fc5b0f1950f9f66fada70ad3a4f9327cb"
SEASONS = (
    ("world-cup-2022", "FIFA World Cup", 2022, 43, 106, 64, "complete"),
    ("world-cup-2018", "FIFA World Cup", 2018, 43, 3, 64, "complete"),
    ("euro-2024", "UEFA Euro", 2024, 55, 282, 51, "complete"),
    ("euro-2020", "UEFA Euro", 2020, 55, 43, 51, "complete"),
    ("world-cup-1990", "FIFA World Cup", 1990, 43, 55, 1, "selected"),
    ("world-cup-1986", "FIFA World Cup", 1986, 43, 54, 3, "selected"),
    ("world-cup-1974", "FIFA World Cup", 1974, 43, 51, 6, "selected"),
    ("world-cup-1970", "FIFA World Cup", 1970, 43, 272, 6, "selected"),
    ("world-cup-1962", "FIFA World Cup", 1962, 43, 270, 1, "selected"),
    ("world-cup-1958", "FIFA World Cup", 1958, 43, 269, 2, "selected"),
)


class CatalogBuildError(RuntimeError):
    """A catalog source, manifest, or shard is incompatible or unavailable."""


def _atomic_bytes(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix=f".{path.name}-", suffix=".part", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(content)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _json_write(path: Path, payload: dict) -> None:
    _atomic_bytes(path, (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode())


def _get(client: httpx.Client, url: str, attempts: int) -> bytes:
    for attempt in range(attempts):
        try:
            response = client.get(url)
            response.raise_for_status()
            return response.content
        except (httpx.TimeoutException, httpx.TransportError, httpx.HTTPStatusError) as exc:
            retryable = not isinstance(exc, httpx.HTTPStatusError) or (
                exc.response.status_code == 429 or exc.response.status_code >= 500
            )
            if not retryable or attempt + 1 == attempts:
                raise CatalogBuildError(f"cannot download {url}: {exc}") from exc
            time.sleep(0.5 * 2**attempt)
    raise AssertionError("unreachable retry state")


def _check_blob(path: str, content: bytes, entry: dict) -> list:
    if len(content) != entry["size"]:
        raise CatalogBuildError(f"{path}: Git tree byte count mismatch")
    header = f"blob {len(content)}\0".encode()
    if hashlib.sha1(header + content).hexdigest() != entry["sha"]:
        raise CatalogBuildError(f"{path}: Git blob SHA-1 mismatch")
    payload = json.loads(content)
    if not isinstance(payload, list):
        raise CatalogBuildError(f"{path}: expected a JSON array")
    return payload


def refresh_manifests(
    root: Path, *, workers: int = 4, attempts: int = 3,
    progress: Callable[[str], None] | None = None,
) -> dict:
    """Generate the ten manifests only after checking authoritative Git blobs."""
    root = root.resolve()
    if not 1 <= workers <= 8 or not 1 <= attempts <= 5:
        raise CatalogBuildError("workers must be 1–8 and attempts must be 1–5")
    emit = progress or (lambda message: None)
    timeout = httpx.Timeout(60.0, connect=15.0)
    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        tree_url = f"https://api.github.com/repos/hudl/open-data/git/trees/{PINNED_COMMIT}?recursive=1"
        tree = json.loads(_get(client, tree_url, attempts))
        if tree.get("sha") != PINNED_COMMIT or tree.get("truncated") is not False:
            raise CatalogBuildError("authoritative Git tree is incomplete or has the wrong commit")
        blobs = {row["path"]: row for row in tree["tree"] if row["type"] == "blob"}

        def acquire(path: str) -> tuple[str, list, dict]:
            entry = blobs.get(path)
            if entry is None:
                raise CatalogBuildError(f"{path}: absent from pinned Git tree")
            target = root / "data/raw" / PINNED_COMMIT / path
            if target.exists():
                content = target.read_bytes()
                payload = _check_blob(path, content, entry)
            else:
                content = _get(client, f"{RAW_BASE}/{PINNED_COMMIT}/{path}", attempts)
                payload = _check_blob(path, content, entry)
                _atomic_bytes(target, content)
            item = {
                "path": path, "bytes": len(content),
                "sha256": hashlib.sha256(content).hexdigest(),
                "git_blob_sha1": entry["sha"],
            }
            return path, payload, item

        _, competitions, competition_file = acquire("data/competitions.json")
        available = {(row["competition_id"], row["season_id"]) for row in competitions}
        metadata = {}
        metadata_files = {}
        wanted_paths = set()
        for slug, name, year, competition_id, season_id, expected_count, coverage in SEASONS:
            if (competition_id, season_id) not in available:
                raise CatalogBuildError(f"{slug}: absent from pinned competition catalog")
            path = f"data/matches/{competition_id}/{season_id}.json"
            _, rows, item = acquire(path)
            if len(rows) != expected_count:
                raise CatalogBuildError(f"{slug}: expected {expected_count} matches, got {len(rows)}")
            rows = sorted(rows, key=lambda row: (row["match_date"], row["match_id"]))
            metadata[slug], metadata_files[slug] = rows, item
            wanted_paths.update(f"data/events/{row['match_id']}.json" for row in rows)
        if len(wanted_paths) != 249:
            raise CatalogBuildError(f"selected seasons contain {len(wanted_paths)} unique matches, expected 249")

        event_files = {}
        def acquire_event(path: str) -> tuple[str, dict]:
            path, rows, item = acquire(path)
            if not rows or not all(isinstance(row, dict) and isinstance(row.get("id"), str) for row in rows):
                raise CatalogBuildError(f"{path}: empty or malformed event list")
            item.update(kind="events", match_id=int(Path(path).stem), event_count=len(rows))
            # Completed Futures must not retain hundreds of parsed match files.
            return path, item

        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(acquire_event, path): path for path in sorted(wanted_paths)}
            total = len(futures)
            for completed, future in enumerate(as_completed(futures), start=1):
                path, item = future.result()
                event_files[path] = item
                futures.pop(future)
                if completed % 10 == 0 or completed == total:
                    emit(f"Verified {completed}/{total} pinned event files")

    seasons = []
    for slug, name, year, competition_id, season_id, expected_count, coverage in SEASONS:
        selection = (
            f"All {expected_count} publicly available matches in this complete tournament edition."
            if coverage == "complete" else
            f"The {expected_count} selected historical matches available at the pinned source commit; not the complete tournament."
        )
        rows = metadata[slug]
        manifest = {
            "schema_version": 1, "name": slug,
            "source": {"repository": REPOSITORY, "commit": PINNED_COMMIT},
            "competition": {"competition_id": competition_id, "season_id": season_id, "name": name, "season": str(year)},
            "selection": selection,
            "matches": [
                {
                    "match_id": row["match_id"], "match_date": row["match_date"],
                    "stage": row["competition_stage"]["name"],
                    "home_team": {"id": row["home_team"]["home_team_id"], "name": row["home_team"]["home_team_name"]},
                    "away_team": {"id": row["away_team"]["away_team_id"], "name": row["away_team"]["away_team_name"]},
                } for row in rows
            ],
            "files": [
                dict(competition_file, kind="competitions"),
                dict(metadata_files[slug], kind="matches"),
                *(event_files[f"data/events/{row['match_id']}.json"] for row in rows),
            ],
        }
        manifest_path = root / "data/manifests" / f"{slug}.json"
        _json_write(manifest_path, manifest)
        load_manifest(manifest_path)
        seasons.append({
            "id": slug, "competition": name, "year": year, "coverage": coverage,
            "match_count": expected_count, "competition_id": competition_id, "season_id": season_id,
            "manifest": f"data/manifests/{slug}.json",
        })
    catalog = {"schema_version": 1, "source": {"repository": REPOSITORY, "commit": PINNED_COMMIT}, "seasons": seasons}
    _json_write(root / "data/match_catalog.json", catalog)
    return catalog


def _reuse_summary(database: Path, manifest) -> dict | None:
    if not database.is_file():
        return None
    try:
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
            row = connection.execute("SELECT schema_version, manifest_name, source_commit FROM build_info WHERE id=1").fetchone()
            if row != (SCHEMA_VERSION, manifest.name, manifest.commit):
                return None
            expected_sources = {(item.path, item.sha256, item.size_bytes) for item in manifest.files}
            actual_sources = set(connection.execute("SELECT path, sha256, size_bytes FROM source_files"))
            actual_ids = {row[0] for row in connection.execute("SELECT match_id FROM matches")}
            if actual_sources != expected_sources or actual_ids != set(manifest.match_ids):
                return None
            expected_counts = {item.match_id: item.event_count for item in manifest.files if item.kind == "events"}
            actual_counts = dict(connection.execute("SELECT match_id, COUNT(*) FROM events GROUP BY match_id"))
            if actual_counts != expected_counts or connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                return None
            if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
                return None
            if connection.execute("SELECT COUNT(*) FROM source_files WHERE source_commit != ?", (manifest.commit,)).fetchone()[0]:
                return None
            issues = connection.execute("""
                SELECT SUM(start_x IS NULL),
                       SUM(type_name IN ('Pass','Carry','Shot') AND end_x IS NULL),
                       SUM(start_x < 0 OR start_x > 120 OR start_y < 0 OR start_y > 80),
                       SUM(end_x < 0 OR end_x > 120 OR end_y < 0 OR end_y > 80),
                       SUM(player_id IS NULL), SUM(period = 5)
                FROM events
            """).fetchone()
            regressions = connection.execute("""
                SELECT COUNT(*) FROM (
                    SELECT timestamp_ms,
                           LAG(timestamp_ms) OVER (
                               PARTITION BY match_id, period ORDER BY event_index
                           ) AS previous_ms
                    FROM events
                ) WHERE timestamp_ms < previous_ms
            """).fetchone()[0]
            names = ("missing_start_location", "missing_end_location", "out_of_bounds_start",
                     "out_of_bounds_end", "missing_player", "period_5")
            return {
                "match_count": len(actual_ids), "event_count": sum(actual_counts.values()),
                "retained_issue_counts": dict(zip(names, (value or 0 for value in issues)), timestamp_regressions=regressions),
            }
    except sqlite3.Error:
        return None


def build_catalog(
    root: Path, *, workers: int = 3, attempts: int = 3, verify_only: bool = False,
    reuse_existing: bool = True, season_ids: set[str] | None = None,
    progress: Callable[[str], None] | None = None,
) -> dict:
    """Fetch/verify committed manifests and build reusable per-season DB shards.

    Pass an explicit application cache root containing data/match_catalog.json
    and data/manifests/*.json. SQLite and source files stay under that root;
    no global state or hard-coded machine paths are used.
    """
    root = root.resolve()
    if not 1 <= workers <= 8 or not 1 <= attempts <= 5:
        raise CatalogBuildError("workers must be 1–8 and attempts must be 1–5")
    catalog = json.loads((root / "data/match_catalog.json").read_text())
    if not isinstance(catalog, dict) or catalog.get("schema_version") != 1:
        raise CatalogBuildError("unsupported match catalog schema")
    all_seasons = catalog.get("seasons")
    if not isinstance(all_seasons, list) or not all_seasons:
        raise CatalogBuildError("catalog must contain a nonempty season list")
    known_ids = {row[0] for row in SEASONS}
    for row in all_seasons:
        if not isinstance(row, dict) or row.get("id") not in known_ids:
            raise CatalogBuildError("catalog contains an unsupported season ID")
        if row.get("manifest") != f"data/manifests/{row['id']}.json":
            raise CatalogBuildError(f"{row['id']}: manifest path must be catalog-relative")
    if len({row["id"] for row in all_seasons}) != len(all_seasons):
        raise CatalogBuildError("catalog contains duplicate season IDs")
    if season_ids is not None and season_ids - {row["id"] for row in all_seasons}:
        raise CatalogBuildError("unknown season requested")
    selected = [row for row in all_seasons if season_ids is None or row["id"] in season_ids]
    if not selected:
        raise CatalogBuildError("no seasons selected")
    emit = progress or (lambda message: None)

    def one_season(row: dict) -> dict:
        manifest = load_manifest(root / row["manifest"])
        if manifest.commit != PINNED_COMMIT or len(manifest.match_ids) != row["match_count"]:
            raise CatalogBuildError(f"{row['id']}: catalog/manifest version or count mismatch")
        database = root / "data/processed/catalog" / f"{row['id']}.sqlite"
        reused = _reuse_summary(database, manifest) if reuse_existing else None
        if reused is not None:
            emit(f"Reused {row['id']}: {reused['match_count']} matches, {reused['event_count']} events")
            return {"id": row["id"], "database_path": str(database), "status": "reused", **reused}
        fetch_manifest(manifest, verify_only=verify_only, attempts=attempts)
        report = build_database(manifest, database)
        _json_write(database.with_suffix(".import.json"), report)
        emit(f"Built {row['id']}: {report['match_count']} matches, {report['imported_events']} events")
        return {
            "id": row["id"], "database_path": str(database), "status": "built",
            "match_count": report["match_count"], "event_count": report["imported_events"],
            "retained_issue_counts": report["retained_issue_counts"],
        }

    by_id = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(one_season, row): row["id"] for row in selected}
        for future in as_completed(futures):
            try:
                result = future.result()
            except Exception as exc:
                emit(f"Failed {futures[future]}: {exc}")
                raise
            by_id[result["id"]] = result
    summaries = [by_id[row["id"]] for row in selected]
    return {
        "source_commit": PINNED_COMMIT, "seasons": summaries,
        "match_count": sum(row["match_count"] for row in summaries),
        "event_count": sum(row["event_count"] for row in summaries),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--attempts", type=int, default=3)
    parser.add_argument("--refresh-manifests", action="store_true")
    parser.add_argument("--verify-only", action="store_true")
    parser.add_argument("--rebuild", action="store_true")
    parser.add_argument("--season", action="append", dest="seasons")
    args = parser.parse_args()
    if args.refresh_manifests:
        refresh_manifests(args.root, workers=args.workers, attempts=args.attempts, progress=lambda text: print(text, flush=True))
    result = build_catalog(
        args.root, workers=args.workers, attempts=args.attempts, verify_only=args.verify_only,
        reuse_existing=not args.rebuild, season_ids=set(args.seasons) if args.seasons else None,
        progress=lambda text: print(text, flush=True),
    )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
