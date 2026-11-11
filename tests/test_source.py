"""Check manifest integrity and safe, repeatable source downloads."""

import hashlib
import json
from pathlib import Path

import httpx
import pytest

from football_sequence_search.source import (
    DataSourceError,
    ManifestError,
    fetch_manifest,
    load_manifest,
)


COMMIT = "a" * 40


def make_manifest(tmp_path: Path) -> tuple[Path, dict[str, bytes]]:
    payloads = {
        "data/competitions.json": [{"competition_id": 43, "season_id": 106}],
        "data/matches/43/106.json": [
            {
                "match_id": 1,
                "match_date": "2022-12-18",
                "competition_stage": {"name": "Final"},
                "home_team": {"home_team_id": 779, "home_team_name": "Argentina"},
                "away_team": {"away_team_id": 771, "away_team_name": "France"},
            }
        ],
        "data/events/1.json": [
            {
                "id": "event-1",
                "index": 1,
                "period": 1,
                "timestamp": "00:00:00.000",
                "type": {"name": "Pass"},
                "team": {"id": 779},
                "possession_team": {"id": 779},
                "possession": 1,
            }
        ],
    }
    encoded = {path: json.dumps(data).encode() for path, data in payloads.items()}
    files = []
    for path, content in encoded.items():
        kind = "events" if "/events/" in path else "matches" if "/matches/" in path else "competitions"
        item = {
            "kind": kind,
            "path": path,
            "bytes": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
        }
        if kind == "events":
            item.update(match_id=1, event_count=1)
        files.append(item)
    manifest = {
        "schema_version": 1,
        "name": "test",
        "selection": "One controlled match for source tests",
        "source": {
            "repository": "https://github.com/hudl/open-data",
            "commit": COMMIT,
        },
        "competition": {"competition_id": 43, "season_id": 106},
        "matches": [{"match_id": 1}],
        "files": files,
    }
    path = tmp_path / "data/manifests/dev.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(manifest))
    return path, encoded


def test_download_then_verify_cache_and_detect_corruption(tmp_path: Path) -> None:
    path, payloads = make_manifest(tmp_path)
    manifest = load_manifest(path)
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        source_path = str(request.url).split(f"/{COMMIT}/", 1)[1]
        requests.append(source_path)
        return httpx.Response(200, content=payloads[source_path])

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        statuses = fetch_manifest(manifest, client=client)
        assert [action for action, _ in statuses] == ["downloaded"] * 3
        assert len(requests) == 3

        cached = fetch_manifest(manifest, verify_only=True, client=client)
        assert [action for action, _ in cached] == ["verified"] * 3
        assert len(requests) == 3

        event_file = manifest.local_path(manifest.files[-1])
        event_file.write_text("[]")
        with pytest.raises(DataSourceError, match="expected .* bytes"):
            fetch_manifest(manifest, client=client)
        assert event_file.read_text() == "[]"
        assert len(requests) == 3


def test_missing_remote_file_does_not_leave_partial_file(tmp_path: Path) -> None:
    path, payloads = make_manifest(tmp_path)
    manifest = load_manifest(path)

    def handler(request: httpx.Request) -> httpx.Response:
        source_path = str(request.url).split(f"/{COMMIT}/", 1)[1]
        if source_path == "data/events/1.json":
            return httpx.Response(404)
        return httpx.Response(200, content=payloads[source_path])

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(DataSourceError, match="HTTP 404"):
            fetch_manifest(manifest, client=client)
    assert not manifest.local_path(manifest.files[-1]).exists()
    assert not list((tmp_path / "data/raw").rglob("*.part"))


def test_manifest_rejects_path_traversal(tmp_path: Path) -> None:
    path, _ = make_manifest(tmp_path)
    raw = json.loads(path.read_text())
    raw["files"][-1]["path"] = "data/../private.json"
    path.write_text(json.dumps(raw))

    with pytest.raises(ManifestError, match="unsafe or unexpected data path"):
        load_manifest(path)


def test_valid_checksum_does_not_make_invalid_json_acceptable(tmp_path: Path) -> None:
    path, payloads = make_manifest(tmp_path)
    payloads["data/events/1.json"] = b"not JSON"
    raw = json.loads(path.read_text())
    raw["files"][-1]["bytes"] = len(payloads["data/events/1.json"])
    raw["files"][-1]["sha256"] = hashlib.sha256(payloads["data/events/1.json"]).hexdigest()
    path.write_text(json.dumps(raw))
    manifest = load_manifest(path)

    def handler(request: httpx.Request) -> httpx.Response:
        source_path = str(request.url).split(f"/{COMMIT}/", 1)[1]
        return httpx.Response(200, content=payloads[source_path])

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(DataSourceError, match="invalid JSON"):
            fetch_manifest(manifest, client=client)
    assert not manifest.local_path(manifest.files[-1]).exists()


def test_transient_server_error_is_retried(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path, payloads = make_manifest(tmp_path)
    manifest = load_manifest(path)
    attempts = 0
    monkeypatch.setattr("football_sequence_search.source.time.sleep", lambda _: None)

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        source_path = str(request.url).split(f"/{COMMIT}/", 1)[1]
        if source_path == "data/competitions.json":
            attempts += 1
            if attempts == 1:
                return httpx.Response(503)
        return httpx.Response(200, content=payloads[source_path])

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        statuses = fetch_manifest(manifest, client=client, attempts=2)
    assert attempts == 2
    assert len(statuses) == 3
