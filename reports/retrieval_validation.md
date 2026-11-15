# Scan retrieval validation

Dataset: the eight matches pinned by
[`data/manifests/dev.json`](../data/manifests/dev.json), upstream commit
`4b73468fc5b0f1950f9f66fada70ad3a4f9327cb`. SQLite contains 31,378 events;
31,330 period 1–4 events in 1,419 official groups are searchable. The 48
period-5 events remain in storage and are not searched.

## Full-dataset example

~~~bash
uv run python -m football_sequence_search.cli search --engine scan --query examples/query.json --db data/processed/dev.sqlite
~~~

The query requests an Argentina Pass or Carry starting in the right band,
followed by a Shot within 15,000 ms, inside one official group. Observed output:

| Measurement | Value |
|---|---:|
| Searched matches | 8 |
| Searched official groups | 1,419 |
| Canonical result chains | 56 |
| Matches with a result | 7 |

These are deduplicated group/team chains under the deterministic selection
rule, not every possible pair of events and not a claim of continuous control.

One verified result is Poland–Argentina, match `3857264`, period 1,
official possession 20:

| Step | Index | Timestamp | Actual team | Action | Start | Source UUID |
|---|---:|---|---|---|---|---|
| 1 | 356 | 00:08:52.225 | Argentina | Carry | (92.6, 49.0) | `c93332ae-be77-4bf2-8add-9f3195d593c7` |
| 2 | 357 | 00:08:53.181 | Argentina | Shot | (94.3, 40.5) | `00eb4001-cfd4-4f22-afb6-97c51d5de77a` |

The first point is in the right band and the timestamp difference is exactly
956 ms. The CLI returned these indices/UUIDs automatically. The saved bounded
excerpt also tests that 956 ms is accepted and 955 ms is rejected.

Additional complete-dataset checks:

- A one-step Pass-or-Carry query with `team_id=null` returns separate results
  for final `3869685`, period 1, possession 18: Argentina `index=299` and France
  `index=327`. Raw JSON confirms these are each team's first eligible action in
  the **complete** group. The four-event fixture begins at 324 and intentionally
  has a different Argentina first result; bounded excerpts are not full-group
  annotations.
- A query for five distinct Shots at equal timestamps (`max_duration_ms=0`)
  returned zero results with `searched_match_count=8` and a successful response.

## Correctness checks

- Eight developer-checked positive/negative annotations on unmodified pinned
  excerpts cover the 956/955 ms boundary, actual team versus official starting
  team, event non-reuse, and Shot start/end spatial rules. Both production and
  independent exhaustive matchers agree with all expected evidence chains.
  These are development regression cases, not an independent human holdout.
- A fixed-seed test generates 1,200 small groups and compares both actual-team
  targets against the independently written exhaustive implementation. It
  varies 1–5 steps, overlapping actions, exact band boundaries, missing and
  out-of-bounds points, equal/backward timestamps, and null/zero/finite limits.
- Integration tests build a temporary SQLite database from source-derived
  records, search it read-only, preserve outcomes and opponent gap events,
  distinguish both teams in one official group, reject unknown teams, prevent
  cross-match/period/possession chains, and exclude stored period 5 events.
- For a deliberate fault experiment, a temporary copy changed
  `event.team_id != target_team_id` to
  `event.possession_team_id != target_team_id`. Running
  `tests/test_retrieval_cases.py` against that copy failed two annotated cases
  (France's carry disappeared and Argentina incorrectly claimed it). The
  published implementation was not changed by this experiment.

Run the permanent checks with `uv run pytest -q`. The reference implementation
only accepts excerpts of at most 24 events, while production scans complete
groups. No model API is called by this evaluation. Larger-scale performance
measurement and inverted-index comparisons belong to later development steps.
