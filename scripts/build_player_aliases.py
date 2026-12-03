"""Refresh the packaged player nicknames from the pinned StatsBomb lineups.

From the repository root, run `uv run python -m scripts.build_player_aliases`.
Raw lineups are verified against the Git tree and kept only in memory.
"""

from __future__ import annotations

import json
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from football_sequence_search.source import RAW_BASE, load_manifest
from scripts.build_match_catalog import PINNED_COMMIT, CatalogBuildError, _check_blob, _get, _json_write


ASSET_PATH = Path("src/football_sequence_search/assets/player_aliases.json")


def _catalog_match_ids(root: Path) -> tuple[int, ...]:
    catalog = json.loads((root / "data/match_catalog.json").read_text(encoding="utf-8"))
    match_ids = []
    for season in catalog["seasons"]:
        manifest = load_manifest(root / season["manifest"])
        if manifest.commit != PINNED_COMMIT or len(manifest.match_ids) != season["match_count"]:
            raise CatalogBuildError(f"{season['id']}: lineup source does not match the season manifest")
        match_ids.extend(manifest.match_ids)
    if not match_ids or len(match_ids) != len(set(match_ids)):
        raise CatalogBuildError("lineup catalog must have unique match IDs")
    return tuple(sorted(match_ids))


def _lineup_aliases(path: str, teams: list) -> list[tuple[int, str]]:
    aliases = []
    for team in teams:
        if not isinstance(team, dict) or not isinstance(team.get("lineup"), list):
            raise CatalogBuildError(f"{path}: invalid lineup")
        for player in team["lineup"]:
            if not isinstance(player, dict):
                raise CatalogBuildError(f"{path}: invalid player record")
            player_id, name = player.get("player_id"), player.get("player_name")
            nickname = player.get("player_nickname")
            if type(player_id) is not int or player_id <= 0 or not isinstance(name, str) or not name.strip():
                raise CatalogBuildError(f"{path}: invalid player identity")
            if nickname is not None and not isinstance(nickname, str):
                raise CatalogBuildError(f"{path}: invalid player nickname")
            if nickname := " ".join((nickname or "").split()):
                if nickname.casefold() != " ".join(name.split()).casefold():
                    aliases.append((player_id, nickname))
    return aliases


def build_player_aliases(root: Path, client: httpx.Client) -> dict:
    match_ids = _catalog_match_ids(root)
    tree_url = f"https://api.github.com/repos/hudl/open-data/git/trees/{PINNED_COMMIT}?recursive=1"
    tree = json.loads(_get(client, tree_url, attempts=3))
    if tree.get("sha") != PINNED_COMMIT or tree.get("truncated") is not False:
        raise CatalogBuildError("authoritative Git tree is incomplete or has the wrong commit")
    entries = {row["path"]: row for row in tree["tree"] if row["type"] == "blob"}

    def download(match_id: int) -> list[tuple[int, str]]:
        path = f"data/lineups/{match_id}.json"
        if path not in entries:
            raise CatalogBuildError(f"{path}: absent from pinned Git tree")
        content = _get(client, f"{RAW_BASE}/{PINNED_COMMIT}/{path}", attempts=3)
        return _lineup_aliases(path, _check_blob(path, content, entries[path]))

    nicknames: dict[int, set[str]] = defaultdict(set)
    with ThreadPoolExecutor(max_workers=6) as pool:
        for aliases in pool.map(download, match_ids):
            for player_id, nickname in aliases:
                nicknames[player_id].add(nickname)

    result = {
        "source_commit": PINNED_COMMIT,
        "match_count": len(match_ids),
        "aliases": {str(player_id): sorted(nicknames[player_id]) for player_id in sorted(nicknames)},
    }
    _json_write(root / ASSET_PATH, result)
    return result


if __name__ == "__main__":
    with httpx.Client(timeout=httpx.Timeout(60, connect=15), follow_redirects=True) as http:
        result = build_player_aliases(Path(__file__).resolve().parents[1], http)
    print(f"Verified {result['match_count']} lineups and recorded nicknames for {len(result['aliases'])} players.")
