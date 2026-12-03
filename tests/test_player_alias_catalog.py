import hashlib
import json

import httpx
import pytest

from scripts import build_player_aliases
from scripts.build_match_catalog import CatalogBuildError, PINNED_COMMIT


def test_alias_catalog_collects_distinct_nicknames_only_from_verified_lineups(tmp_path, monkeypatch):
    players = [
        {"player_id": 7, "player_name": "First Middle Last", "player_nickname": "First Last"},
        {"player_id": 8, "player_name": "Full Name", "player_nickname": "full name"},
        {"player_id": 9, "player_name": "Another Player", "player_nickname": None},
    ]
    payload = json.dumps([{"lineup": players}]).encode()
    blob_sha = hashlib.sha1(f"blob {len(payload)}\0".encode() + payload).hexdigest()
    tree = {
        "sha": PINNED_COMMIT,
        "truncated": False,
        "tree": [
            {"path": f"data/lineups/{match_id}.json", "type": "blob", "size": len(payload), "sha": blob_sha}
            for match_id in (10, 11)
        ],
    }
    monkeypatch.setattr(build_player_aliases, "_catalog_match_ids", lambda _root: (10, 11))

    def respond(request):
        if request.url.host == "api.github.com":
            return httpx.Response(200, json=tree)
        assert request.url.path in {f"/hudl/open-data/{PINNED_COMMIT}/data/lineups/{match_id}.json" for match_id in (10, 11)}
        return httpx.Response(200, content=payload)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        data = build_player_aliases.build_player_aliases(tmp_path, client)
        assert data == {"source_commit": PINNED_COMMIT, "match_count": 2, "aliases": {"7": ["First Last"]}}
        asset = tmp_path / build_player_aliases.ASSET_PATH
        assert json.loads(asset.read_text()) == data

        tree["tree"][0]["sha"] = "0" * 40
        with pytest.raises(CatalogBuildError, match="Git blob SHA-1 mismatch"):
            build_player_aliases.build_player_aliases(tmp_path, client)
        assert json.loads(asset.read_text()) == data
