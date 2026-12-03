"""Source aliases and deterministic name variants for match-scoped player queries."""

from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path
import re
from unicodedata import combining, normalize


_ALIAS_PATH = Path(__file__).with_name("assets") / "player_aliases.json"
_NAME_PARTICLES = frozenset("af al da das de del della den der di do dos du el la le van von".split())
_NAME_WORD = re.compile(r"[^\W_]+")


@lru_cache(maxsize=1)
def _recorded_alias_catalog() -> dict[str, list[str]]:
    try:
        return json.loads(_ALIAS_PATH.read_text(encoding="utf-8"))["aliases"]
    except FileNotFoundError:
        return {}


def recorded_aliases(player_id: int) -> tuple[str, ...]:
    """Look up nicknames in the pinned StatsBomb lineup data."""
    return tuple(_recorded_alias_catalog().get(str(player_id), ()))


def _fold_name(value: str) -> str:
    return "".join(char for char in normalize("NFKD", value.casefold()) if not combining(char))


def name_tokens(value: str) -> tuple[str, ...]:
    return tuple(_NAME_WORD.findall(_fold_name(value)))


def name_token_spans(value: str) -> tuple[tuple[str, int, int], ...]:
    """Find normalized tokens and their character bounds in the original text."""
    folded = []
    source_offsets = []
    for offset, char in enumerate(value):
        text = _fold_name(char)
        folded.append(text)
        source_offsets.extend([offset] * len(text))
    spans = []
    for word in _NAME_WORD.finditer("".join(folded)):
        end = source_offsets[word.end() - 1] + 1
        while end < len(value) and combining(value[end]):
            end += 1
        spans.append((word[0], source_offsets[word.start()], end))
    return tuple(spans)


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
