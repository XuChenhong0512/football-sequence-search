"""Translate a model's proposed conditions into the shared match query contract."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
from decimal import Decimal
import json
import re
from typing import Literal, Protocol
from unicodedata import normalize

from football_sequence_search.domain import MatchPlayer
from football_sequence_search.player_names import inferred_aliases, name_token_spans, name_tokens, recorded_aliases
from football_sequence_search.query import PatternQuery, QueryStep, QueryValidationError, validate_query


MAX_QUESTION_CHARS = 1200
TEAM_CODES = {
    "Argentina": "ARG", "France": "FRA", "Poland": "POL", "Morocco": "MAR",
    "Croatia": "CRO", "Netherlands": "NED", "Australia": "AUS",
    "Mexico": "MEX", "Saudi Arabia": "KSA", "Spain": "ESP", "England": "ENG", "Portugal": "POR",
}
_NICKNAMES = {
    "Argentina": ("Argentine", "Argentinian", "La Albiceleste", "阿根廷"),
    "France": ("French", "Les Bleus", "法国"), "Poland": ("Polish", "波兰"),
    "Morocco": ("Moroccan", "摩洛哥"), "Croatia": ("Croatian", "克罗地亚"),
    "Netherlands": ("Dutch", "Holland", "荷兰"), "Australia": ("Australian", "澳大利亚"),
    "Mexico": ("Mexican", "墨西哥"), "Saudi Arabia": ("Saudi", "沙特阿拉伯", "沙特"),
    "Spain": ("西班牙",), "England": ("英格兰", "英格蘭"),
}
CLARIFICATIONS = {
    "team": "Choose an acting team from this match, or specify either team.",
    "actions": "Which passes, carries or shots should appear, and in what order?",
    "zone": "Which channel should be checked, and at the start or end of which action?",
    "time": "Give the time limit between the first and last event starts, or say any duration.",
    "player": "Name the player who performed the action. Use a fuller name if it matches several players.",
    "shot_outcome": "Specify the shot outcome, such as goal, saved or blocked.",
}
UNSUPPORTED = {
    "tracking": "Formation changes and continuous movement require player tracking.",
    "control": "Official event groups can contain opponent actions. Continuous control is unavailable.",
    "filter": "The available filters are acting team, ordered actions, acting player, shot outcome, channel and time limit.",
}
_RESPONSE_FIELDS = {"status", "team", "steps", "max_duration_ms", "reason"}
_OUTCOME_WORDING = {
    "Goal": re.compile(
        r"\b(?:goals|scored)\b|(?:\b(?:show|find|list)(?: me)? (?:a |the )?|['’]s )goal\b"
        r"(?!\s+(?:area|line|kick|mouth))"
    ),
    "Saved to Post": re.compile(r"\bsaved (?:on)?to (?:the )?post\b"),
    "Saved Off Target": re.compile(r"\bsaved off[ -]target\b"),
    "Saved": re.compile(r"\bsaved shots?\b|\bshots? (?:was |were )?saved\b(?!\s+(?:off[ -]target|(?:on)?to\b))"),
    "Blocked": re.compile(r"\bblocked\s+shots?\b|\bshots? (?:was |were )?blocked\b"),
    "Off T": re.compile(r"(?<!saved )\boff[ -]target\b"),
    "Wayward": re.compile(r"\bwayward\b"),
    "Post": re.compile(r"\b(?:hit|struck) (?:the )?post\b"),
}


class InterpretationError(ValueError):
    """A user-displayable input, provider, or model-output error."""


class ModelClient(Protocol):
    def propose(
        self, question: str, team_names: tuple[str, ...], *, players: tuple[MatchPlayer, ...] = (),
        player_selections: tuple[tuple[str, int], ...] = (),
    ) -> str:
        """Return one JSON proposal. Match data and search execution stay local."""
        ...


@dataclass(frozen=True, slots=True)
class Interpretation:
    status: Literal["ready", "clarify", "unsupported"]
    query: PatternQuery | None = None
    message: str = ""
    player_reference: str | None = None
    player_options: tuple[MatchPlayer, ...] = ()


@dataclass(frozen=True, slots=True)
class _PlayerMention:
    reference: str
    player_ids: frozenset[int]
    start: int
    end: int


def team_aliases(name: str, *, is_home: bool | None = None) -> tuple[str, ...]:
    code = TEAM_CODES.get(name)
    aliases = ((code,) if code else ()) + _NICKNAMES.get(name, ())
    if is_home is None:
        return aliases
    return aliases + (("home team", "home side", "主队") if is_home else ("away team", "away side", "客队"))


def _fold(value: str) -> str:
    return " ".join(normalize("NFKC", value).casefold().split())


def _mentioned(question: str, term: str) -> bool:
    # Word boundaries prevent a short code such as ARG matching "target".
    if term.isascii():
        return re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", question) is not None
    return term in question


def _resolve_team(
    spelling: str | None, question: str, teams: dict[int, str], player_team: int | None,
) -> int | None:
    question = _fold(question)
    vocabulary = {
        team_id: {_fold(alias) for alias in (name, *team_aliases(name, is_home=index == 0))}
        for index, (team_id, name) in enumerate(teams.items())
    }
    mentioned = {
        team_id for team_id, terms in vocabulary.items()
        if any(_mentioned(question, term) for term in terms)
    }
    either = any(_mentioned(question, label) for label in ("either team", "both teams", "任一方", "双方球队"))
    foreign_names = TEAM_CODES.keys() - set(teams.values())
    if any(_mentioned(question, _fold(term)) for name in foreign_names for term in (name, *team_aliases(name))):
        raise QueryValidationError("team", CLARIFICATIONS["team"])
    if player_team is not None and (either or (mentioned and player_team not in mentioned)):
        raise QueryValidationError("team", CLARIFICATIONS["team"])
    if spelling is None:
        if player_team is not None:
            return player_team
        if either or not mentioned:
            return None
        raise QueryValidationError("team", CLARIFICATIONS["team"])
    matches = {team_id for team_id, terms in vocabulary.items() if spelling and _fold(spelling) in terms}
    allowed = {player_team} if player_team is not None else mentioned
    if either or len(matches) != 1 or not matches.intersection(allowed):
        raise QueryValidationError("team", CLARIFICATIONS["team"])
    return matches.pop()


def _mentioned_players(
    question: str, players: dict[int, MatchPlayer], team_names: tuple[str, ...],
) -> tuple[_PlayerMention, ...]:
    """Resolve the longest mention and give recorded names priority over derived forms."""
    team_terms = {
        name_tokens(term) for index, name in enumerate(team_names)
        for term in (name, *team_aliases(name, is_home=index == 0))
    }
    recorded: dict[tuple[str, ...], set[int]] = defaultdict(set)
    inferred: dict[tuple[str, ...], set[int]] = defaultdict(set)
    for player in players.values():
        for name in (player.name, *recorded_aliases(player.player_id)):
            if (parts := name_tokens(name)) and parts not in team_terms:
                recorded[parts].add(player.player_id)
        for parts in inferred_aliases(name_tokens(player.name)) - team_terms:
            inferred[parts].add(player.player_id)
    aliases = inferred | recorded

    spans = name_token_spans(question)
    words = tuple(word for word, _, _ in spans)
    remaining = 0
    mentions = []
    max_length = max(map(len, aliases), default=0)
    for start in range(len(words)):
        if start < remaining:
            continue
        for size in range(min(max_length, len(words) - start), 0, -1):
            fragment = words[start:start + size]
            end = start + size
            # An unmarked token like "Long" may be an ordinary modifier.
            if size == 1 and fragment not in recorded and not (
                (start > 0 and words[start - 1] in {"by", "from"}) or (end < len(words) and words[end] == "s")
            ):
                continue
            if ids := aliases.get(fragment):
                mentions.append(_PlayerMention(" ".join(fragment), frozenset(ids), spans[start][1], spans[end - 1][2]))
                remaining = end
                break
    return tuple(mentions)


def _resolve_players(
    steps: tuple[QueryStep, ...], mentioned_ids: frozenset[int], players: dict[int, MatchPlayer],
) -> int | None:
    proposed = {step.player_id for step in steps if step.player_id is not None}
    if proposed != mentioned_ids:
        raise QueryValidationError("player", CLARIFICATIONS["player"])
    teams = {players[player_id].team_id for player_id in proposed}
    if len(teams) > 1:
        raise QueryValidationError("team", CLARIFICATIONS["team"])
    return next(iter(teams), None)


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


def interpret_question(
    question: str, teams: dict[int, str], client: ModelClient, *, players: dict[int, MatchPlayer] | None = None,
    player_selections: dict[str, int] | None = None,
) -> Interpretation:
    if not isinstance(question, str) or not 0 < len(question.strip()) <= MAX_QUESTION_CHARS:
        raise InterpretationError(f"Enter a question of 1 to {MAX_QUESTION_CHARS} characters.")
    question = question.strip()
    team_names = tuple(teams.values())
    players = players or {}
    mentions = _mentioned_players(question, players, team_names) if players else ()
    ambiguities = {mention.reference: mention.player_ids for mention in mentions if len(mention.player_ids) > 1}
    selections = player_selections or {}
    if any(type(player_id) is not int or player_id not in ambiguities.get(reference, ())
           for reference, player_id in selections.items()):
        raise InterpretationError("That player choice does not match the submitted question and selected match.")
    for reference, ids in ambiguities.items():
        if reference not in selections:
            options = tuple(sorted((players[player_id] for player_id in ids), key=lambda player: (
                player.name.casefold(), player.player_id,
            )))
            return Interpretation(
                "clarify", message=f"Which player did you mean by “{reference.title()}”? Choose one to continue.",
                player_reference=reference, player_options=options,
            )
    mentioned_ids = frozenset(
        selections[mention.reference] if mention.reference in selections else next(iter(mention.player_ids))
        for mention in mentions
    )
    if selections:
        # Work backwards so names of different lengths cannot shift a later span.
        provider_question = question
        for mention in reversed(mentions):
            if player_id := selections.get(mention.reference):
                provider_question = (
                    provider_question[:mention.start] + players[player_id].name + provider_question[mention.end:]
                )
        reply = client.propose(provider_question, team_names, players=tuple(players.values()),
                               player_selections=tuple(selections.items()))
    elif players:
        reply = client.propose(question, team_names, players=tuple(players.values()))
    else:
        reply = client.propose(question, team_names)
    try:
        if not isinstance(reply, str) or len(reply) > 16_384:
            raise ValueError("invalid response length")
        proposal = json.loads(reply, object_pairs_hook=_unique_object)
    except (ValueError, RecursionError) as exc:
        raise InterpretationError("The parser returned unreadable JSON. Try again or use Manual.") from exc
    if not isinstance(proposal, dict) or set(proposal) != _RESPONSE_FIELDS:
        raise InterpretationError("The parser returned unexpected fields. Try again or use Manual.")

    status, reason = proposal["status"], proposal["reason"]
    team, steps, duration = proposal["team"], proposal["steps"], proposal["max_duration_ms"]
    if status in ("clarify", "unsupported"):
        messages = CLARIFICATIONS if status == "clarify" else UNSUPPORTED
        if not isinstance(reason, str) or reason not in messages or (team, steps, duration) != (None, [], None):
            raise InterpretationError("The parser returned conflicting instructions. Try rephrasing.")
        message = messages[reason]
        if reason == "team":
            message += " Available teams: " + ", ".join(teams.values()) + "."
        return Interpretation(status, message=message)
    if status != "ready" or reason is not None or (team is not None and not isinstance(team, str)):
        raise InterpretationError("The parser returned an invalid proposal. Try again or use Manual.")
    try:
        query = validate_query({
            "team_id": None, "steps": steps, "max_duration_ms": duration,
            "same_official_possession": True,
        }, frozenset(teams))
    except QueryValidationError as exc:
        raise InterpretationError(f"The proposed conditions failed validation ({exc.message}). Try rephrasing.") from exc
    try:
        player_team = _resolve_players(query.steps, mentioned_ids, players)
        team_id = _resolve_team(team, question, teams, player_team)
    except QueryValidationError as exc:
        if exc.field == "team":
            return Interpretation("clarify", message=f"Choose {' or '.join(team_names)}, or specify either team.")
        return Interpretation("clarify", message=exc.message)
    outcomes = {step.shot_outcome for step in query.steps}
    if any(outcome not in outcomes and wording.search(_fold(question)) for outcome, wording in _OUTCOME_WORDING.items()):
        return Interpretation("clarify", message=CLARIFICATIONS["shot_outcome"])
    # The editable seconds field travels to the browser as a JavaScript number.
    if duration is not None and (duration > 2**53 - 1 or Decimal(str(duration / 1000)) * 1000 != duration):
        raise InterpretationError("The proposed time limit is too large to edit precisely.")
    return Interpretation("ready", query=replace(query, team_id=team_id))
