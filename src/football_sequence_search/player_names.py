"""Source aliases and deterministic name variants for match-scoped player queries."""

from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path
import re
from unicodedata import combining, normalize


_ALIAS_PATH = Path(__file__).with_name("assets") / "player_aliases.json"
_NAME_PARTICLES = frozenset("af al da das de del della den der di do dos du el la le van von".split())


@lru_cache(maxsize=1)
def _recorded_alias_catalog() -> dict[str, list[str]]:
    try:
        return json.loads(_ALIAS_PATH.read_text(encoding="utf-8"))["aliases"]
    except FileNotFoundError:
        return {}


def recorded_aliases(player_id: int) -> tuple[str, ...]:
    """Look up nicknames in the pinned StatsBomb lineup data."""
    return tuple(_recorded_alias_catalog().get(str(player_id), ()))


def name_tokens(value: str) -> tuple[str, ...]:
    text = "".join(char for char in normalize("NFKD", value.casefold()) if not combining(char))
    return tuple(re.findall(r"[^\W_]+", text))


def inferred_aliases(terms: tuple[str, ...]) -> set[tuple[str, ...]]:
    """Keep literal fragments and common first-name-plus-surname shortenings."""
    aliases = {
        terms[start:end]
        for start in range(len(terms))
        for end in range(start + 1, len(terms) + 1)
        if end - start > 1 or (len(terms[start]) >= 3 and terms[start] not in _NAME_PARTICLES)
    }
    # Keep compound surnames such as "Di María" together when a middle name is omitted.
    aliases.update(
        (terms[0], *terms[start:end])
        for start in range(2, len(terms))
        for end in range(start + 1, min(len(terms), start + 3) + 1)
        if terms[end - 1] not in _NAME_PARTICLES
    )
    return aliases
