"""Fetch and verify a pinned StatsBomb Open Data manifest."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from urllib.parse import quote

import httpx


REPOSITORY = "https://github.com/hudl/open-data"
RAW_BASE = "https://raw.githubusercontent.com/hudl/open-data"
SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
COMMIT_RE = re.compile(r"[0-9a-f]{40}\Z")


class ManifestError(ValueError):
    """The committed data manifest is malformed or inconsistent."""


class DataSourceError(RuntimeError):
    """A source file could not be downloaded or failed verification."""


@dataclass(frozen=True)
class ManifestFile:
    kind: str
    path: str
    size_bytes: int
    sha256: str
    match_id: int | None = None
    event_count: int | None = None


@dataclass(frozen=True)
class DataManifest:
    path: Path
    name: str
    selection: str
    commit: str
    competition_id: int
    season_id: int
    match_ids: tuple[int, ...]
    files: tuple[ManifestFile, ...]

    @property
    def repository_root(self) -> Path:
        # data/manifests/dev.json -> repository root
        return self.path.parents[2]

    def local_path(self, item: ManifestFile) -> Path:
        return self.repository_root / "data" / "raw" / self.commit / item.path

    def source_url(self, item: ManifestFile) -> str:
        return f"{RAW_BASE}/{self.commit}/{quote(item.path, safe='/')}"


def _positive_int(value: object, field: str) -> int:
    if type(value) is not int or value <= 0:
        raise ManifestError(f"{field} must be a positive integer")
    return value


def _safe_data_path(value: object) -> str:
    if not isinstance(value, str) or not value or "\\" in value:
        raise ManifestError("file path must be a POSIX data path")
    path = PurePosixPath(value)
    if (
        path.is_absolute()
        or not path.parts
        or path.parts[0] != "data"
        or any(part in {".", ".."} for part in value.split("/"))
        or str(path) != value
        or path.suffix != ".json"
    ):
        raise ManifestError(f"unsafe or unexpected data path: {value}")
    return value


def load_manifest(path: str | Path) -> DataManifest:
    manifest_path = Path(path).resolve()
    if manifest_path.parent.name != "manifests" or manifest_path.parent.parent.name != "data":
        raise ManifestError("manifest must be under data/manifests/")
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ManifestError(f"cannot read manifest {manifest_path}: {exc}") from exc
    if not isinstance(raw, dict) or raw.get("schema_version") != 1:
        raise ManifestError("unsupported manifest schema_version")

    source = raw.get("source")
    if not isinstance(source, dict) or source.get("repository") != REPOSITORY:
        raise ManifestError(f"source.repository must be {REPOSITORY}")
    commit = source.get("commit")
    if not isinstance(commit, str) or not COMMIT_RE.fullmatch(commit):
        raise ManifestError("source.commit must be a full 40-character Git SHA")
    name = raw.get("name")
    if not isinstance(name, str) or not name:
        raise ManifestError("manifest name is required")
    selection = raw.get("selection")
    if not isinstance(selection, str) or not selection:
        raise ManifestError("manifest selection rationale is required")

    competition = raw.get("competition")
    if not isinstance(competition, dict):
        raise ManifestError("competition object is required")
    competition_id = _positive_int(competition.get("competition_id"), "competition_id")
    season_id = _positive_int(competition.get("season_id"), "season_id")

    matches = raw.get("matches")
    if not isinstance(matches, list) or not matches:
        raise ManifestError("matches must be a nonempty list")
    match_ids = []
    for row in matches:
        if not isinstance(row, dict):
            raise ManifestError("each match must be an object")
        match_ids.append(_positive_int(row.get("match_id"), "match_id"))
    if len(match_ids) != len(set(match_ids)):
        raise ManifestError("duplicate match_id in manifest")

    raw_files = raw.get("files")
    if not isinstance(raw_files, list) or not raw_files:
        raise ManifestError("files must be a nonempty list")
    files = []
    paths = set()
    event_ids = set()
    for row in raw_files:
        if not isinstance(row, dict):
            raise ManifestError("each file must be an object")
        kind = row.get("kind")
        if kind not in {"competitions", "matches", "events"}:
            raise ManifestError(f"unknown file kind: {kind}")
        file_path = _safe_data_path(row.get("path"))
        if file_path in paths:
            raise ManifestError(f"duplicate file path: {file_path}")
        paths.add(file_path)
        size_bytes = _positive_int(row.get("bytes"), f"{file_path}.bytes")
        digest = row.get("sha256")
        if not isinstance(digest, str) or not SHA256_RE.fullmatch(digest):
            raise ManifestError(f"{file_path}.sha256 must be 64 lowercase hex characters")
        match_id = None
        event_count = None
        if kind == "competitions":
            expected = "data/competitions.json"
        elif kind == "matches":
            expected = f"data/matches/{competition_id}/{season_id}.json"
        else:
            match_id = _positive_int(row.get("match_id"), f"{file_path}.match_id")
            event_count = _positive_int(row.get("event_count"), f"{file_path}.event_count")
            event_ids.add(match_id)
            expected = f"data/events/{match_id}.json"
        if file_path != expected:
            raise ManifestError(f"{kind} path must be {expected}, got {file_path}")
        files.append(ManifestFile(kind, file_path, size_bytes, digest, match_id, event_count))

    expected_paths = {
        "data/competitions.json",
        f"data/matches/{competition_id}/{season_id}.json",
    }
    if not expected_paths.issubset(paths) or event_ids != set(match_ids):
        raise ManifestError("files must include both metadata files and one event file per match")
    return DataManifest(
        path=manifest_path,
        name=name,
        selection=selection,
        commit=commit,
        competition_id=competition_id,
        season_id=season_id,
        match_ids=tuple(match_ids),
        files=tuple(files),
    )


def _verify_bytes(content: bytes, item: ManifestFile) -> object:
    if len(content) != item.size_bytes:
        raise DataSourceError(
            f"{item.path}: expected {item.size_bytes} bytes, got {len(content)}"
        )
    digest = hashlib.sha256(content).hexdigest()
    if digest != item.sha256:
        raise DataSourceError(f"{item.path}: SHA-256 mismatch ({digest})")
    try:
        payload = json.loads(content)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DataSourceError(f"{item.path}: invalid JSON: {exc}") from exc
    if not isinstance(payload, list):
        raise DataSourceError(f"{item.path}: expected a JSON array")
    if item.kind == "events":
        if len(payload) != item.event_count:
            raise DataSourceError(f"{item.path}: unexpected event count {len(payload)}")
        if not all(
            isinstance(event, dict)
            and isinstance(event.get("id"), str)
            and type(event.get("index")) is int
            and type(event.get("period")) is int
            for event in payload
        ):
            raise DataSourceError(f"{item.path}: malformed event record")
    return payload


def verify_file(manifest: DataManifest, item: ManifestFile) -> object:
    path = manifest.local_path(item)
    try:
        return _verify_bytes(path.read_bytes(), item)
    except OSError as exc:
        raise DataSourceError(f"cannot read {path}: {exc}") from exc


def _download_file(
    manifest: DataManifest, item: ManifestFile, client: httpx.Client, attempts: int
) -> None:
    target = manifest.local_path(item)
    target.parent.mkdir(parents=True, exist_ok=True)
    url = manifest.source_url(item)
    for attempt in range(attempts):
        temporary: Path | None = None
        try:
            with client.stream("GET", url) as response:
                if response.status_code != 200:
                    if response.status_code == 429 or response.status_code >= 500:
                        raise httpx.HTTPStatusError(
                            f"HTTP {response.status_code}", request=response.request, response=response
                        )
                    raise DataSourceError(f"{item.path}: HTTP {response.status_code} from {url}")
                fd, temp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".part", dir=target.parent)
                temporary = Path(temp_name)
                with os.fdopen(fd, "wb") as output:
                    size = 0
                    for chunk in response.iter_bytes():
                        size += len(chunk)
                        if size > item.size_bytes:
                            raise DataSourceError(f"{item.path}: response exceeds expected size")
                        output.write(chunk)
            _verify_bytes(temporary.read_bytes(), item)
            os.replace(temporary, target)
            return
        except (httpx.TimeoutException, httpx.TransportError, httpx.HTTPStatusError) as exc:
            if attempt + 1 == attempts:
                raise DataSourceError(f"{item.path}: download failed after {attempts} attempts: {exc}") from exc
            time.sleep(0.5 * (2**attempt))
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)


def fetch_manifest(
    manifest: DataManifest,
    *,
    verify_only: bool = False,
    client: httpx.Client | None = None,
    attempts: int = 3,
) -> list[tuple[str, ManifestFile]]:
    """Verify cached files and download missing ones without overwriting bad data."""
    if attempts < 1:
        raise ValueError("attempts must be at least 1")
    owned_client = client is None
    if client is None:
        client = httpx.Client(timeout=httpx.Timeout(20.0, connect=10.0), follow_redirects=True)
    statuses = []
    try:
        for item in manifest.files:
            target = manifest.local_path(item)
            if target.exists():
                verify_file(manifest, item)
                statuses.append(("verified", item))
            elif verify_only:
                raise DataSourceError(f"{item.path}: missing local file {target}")
            else:
                _download_file(manifest, item, client, attempts)
                statuses.append(("downloaded", item))
    finally:
        if owned_client:
            client.close()
    return statuses
