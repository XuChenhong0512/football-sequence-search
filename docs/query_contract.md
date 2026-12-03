# Structured query contract

The search engine accepts one validated query. The CLI, Streamlit manual
form, and natural-language parser all call
`validate_query(raw, available_teams)` in
[`query.py`](../src/football_sequence_search/query.py). Only the resulting
immutable `PatternQuery` may enter a search engine. Model output is an
untrusted candidate query, never a match result.

## Accepted JSON

~~~json
{
  "team_id": 779,
  "steps": [
    {"action": "pass_or_carry", "zone": "right_channel", "point": "start"},
    {"action": "shot", "zone": null, "point": null}
  ],
  "max_duration_ms": 15000,
  "same_official_possession": true
}
~~~

All four top-level fields and each step's `action`, `zone`, and `point` are required.
Unknown fields are rejected with their exact path. `team_id` is a positive
integer present among the selected matches, or `null` to search each actual
executing team separately. It never refers to `possession_team_id`.

`steps` is a list of 1–5 steps. Canonical actions are `pass`, `carry`, `shot`,
and `pass_or_carry`. The latter accepts either a Pass or Carry event.
`pass` means that a Pass event occurred, regardless of its recorded outcome;
it does **not** mean a completed pass. Synonyms and different capitalization
are rejected here. The natural-language adapter translates user language into these
canonical values for validation. Successful-pass filters are outside this
version until an outcome rule is specified and tested.

`zone` is `left_channel`, `center_channel`, `right_channel`, or `null`.
When `zone` is set, `point` must be `start` or `end`; when `zone` is `null`,
`point` must also be `null`. A missing or out-of-bounds selected point cannot
satisfy a zone. A Shot end point may have source height, but the zone uses
only its x/y projection. A zone-free step does not require coordinates.

A step can also specify `player_id`, the positive source ID of the acting
player, and `shot_outcome`, the exact recorded result for a `shot` step.
Omitted or null values leave that property unrestricted. The workspace checks
that named players are in the selected match and on the same side as the
sequence. Every supplied step condition must match the same event.

`max_duration_ms` is a nonnegative integer or `null`. `0` allows only
matched events with equal timestamps; `null` adds no duration bound beyond
the official group. The matcher compares the last and first matched timestamps
within one period. A bounded chain cannot span any decrease in source timestamps,
including unmatched/opponent events between matched steps. A new chain may start
at or after the decreasing event. With a `null` bound, index order still applies;
an anomalous result exposes `duration_ms: null` and its raw timestamp delta.
`same_official_possession` must be the JSON boolean `true`. Integer
`1`, strings, and `false` are invalid.

The scan search keeps events within one `(match_id, period,
possession)` group, uses periods 1–4 only, requires each matched step to be
executed by the same target team, and orders steps by strictly increasing
source `index`. Other events, including opponent events, may occur between
matched steps. One official possession label is a grouping boundary, **not**
proof of uninterrupted control. Search result tie-breaking is defined in
the [development plan](DEVELOPMENT_PLAN.md#32-查询条件).

## Spatial convention

StatsBomb [clarifies](https://github.com/hudl/open-data/issues/7) that event
coordinates are relative to the team identified in that event, with
`x=120` at its opponent's goal line. Its
[pitch guide](https://blogarchive.statsbomb.com/articles/soccer/doing-more-with-statsbomb-data-in-r/)
uses x from 0 to 120, y from 0 to 80, and y=0 on the team's left. Our band
names are **project-defined**, not labels supplied by StatsBomb:

| Zone | Coordinate rule in executing team's attacking view |
|---|---|
| `left_channel` | `0 ≤ x ≤ 120` and `0 ≤ y < 32` |
| `center_channel` | `0 ≤ x ≤ 120` and `32 ≤ y < 48` |
| `right_channel` | `0 ≤ x ≤ 120` and `48 ≤ y ≤ 80` |

The same values and wording must be shown in the UI and supplied as the AI
parser's allowed vocabulary. A real-data check for all eight selected matches
is in the [coordinate validation report](../reports/coordinate_validation.md).
Event coordinates for opposing teams remain in their respective attacking
views. The diagram draws the matched team's recorded actions. The evidence
list identifies intervening events by either team.

## Validation and current command

After building the local database:

~~~bash
uv run football-sequence-search validate-query --query examples/query.json --db data/processed/dev.sqlite
~~~

The command reads the team catalog from the database in read-only mode and
prints canonical JSON to stdout. Invalid JSON, missing or incompatible
databases, unknown teams/actions/zones, wrong types, unsupported fields,
and missing fields fail with a field-specific message and exit code 2.
The [example query](../examples/query.json) is grounded in match `3857264`,
period 1, official possession 20: Argentina Carry `index=356` starts at
`(92.6, 49.0)` and Shot `index=357` follows 956 ms later. Validation checks
the query only. To retrieve this result, use the `search --engine scan`
command documented in the [search contract](search_contract.md).

Requests for continuous team control or 22-player trajectories are rejected.
The selected source records individual events. In the natural-language input,
the model may propose conditions, ask for clarification, or flag an unsupported
request. The application checks teams and players against the selected match,
validates the proposal and runs the search locally. Successful searches show
the applied filters, which can be edited and submitted again. [Natural-language workflow](../README.md#ask-a-question-about-a-match)
