# Ordered event search and evidence

Run from the repository root after fetching and building the pinned dataset:

~~~bash
uv run python -m football_sequence_search.cli search --engine scan --query examples/query.json --db data/processed/dev.sqlite
~~~

The CLI loads one read-only SQLite snapshot and passes the input through the
shared query validator using that snapshot's actual match teams. It prints a
JSON response. No model API or network request is needed to search local data.
`validate-query` remains a separate way to inspect accepted conditions without
running a search. Invalid queries, incompatible/missing databases, and malformed
database records produce an error on stderr and exit code 2.
The [indexed engine](index_contract.md) is also available via `--engine index`.
It preserves this contract and returns identical event evidence after reducing
candidate units. The scan remains the correctness and performance baseline.

## Matching rules

- Search units are official `(match_id, period, possession)` groups; only
  periods 1–4 participate. `repository.py` explicitly sorts by source index and
  preserves actual executing teams, positions, outcomes, IDs, and provenance.
- All matched actions belong to one actual target team, advance strictly in
  `index`, and use distinct events. Other events may appear between steps.
  `team_id=null` searches the actual teams separately and does not merge hits.
- The action/point/zone predicates follow the [query contract](query_contract.md).
  Missing or out-of-bounds selected coordinates cannot satisfy a spatial filter.
- A non-null time bound is inclusive and uses integer milliseconds. All source
  timestamps in the inclusive matched span must be nondecreasing, including
  opponent and unmatched events. A decrease clears existing prefix states
  before that event is tested as a possible new start. This avoids treating an
  anomalous timestamp as an artificially short duration. A null time bound
  permits index-ordered chains through such anomalies.
- A query with exactly one `shot` step returns every recorded Shot event that
  satisfies the actual-team and selected-point/zone predicates, including
  separate shots by the same team in the same official group. Each result has
  one matched event and a zero first-to-last span, so it satisfies every valid
  nonnegative duration bound, including zero. Period 5 remains excluded.
- Every other query returns at most one chain per
  `(match_id, period, possession, target_team_id)`:
  minimum ending index, then maximum starting index, then lexicographically
  minimum complete index tuple. These queries do not enumerate all combinations.
- Result order is match ID, period, starting index, and target team ID. Both
  retrieval rules use the official groups as source boundaries.

## Algorithm and independent reference

Both engines call `matcher.match_group_results`. For a single `shot` step it
iterates over the group's source events and yields each matching event as a
one-event chain. For every other query it delegates to
`matcher.match_group(group, query, target_team_id)`, which uses one preferred chain
per query prefix. For any future ending event, the later starting chain wins
the result tie-break; within a monotonic segment it is also at least as good
for a duration constraint. Equal starts retain the lexicographically smaller
chain. Reverse step updates prevent an event from extending itself, and the
first completion has the minimum ending index. Prefix states reset at source
time decreases for bounded queries only.

For a group of n events and k query steps, there are O(nk) step checks. This
implementation copies/compares tuples of at most k events, so the conservative
worst-case time is O(nk²) and retained prefix storage is O(k²); k is limited to
five. `ScanSearch` visits every searchable group on each query. The loaded
dataset and returned evidence occupy additional memory proportional to their
event counts. The indexed engine now reduces candidate units while reusing
the same query-specific retrieval path. Single-shot enumeration requires O(n)
event checks per group before evidence construction and result sorting.

`reference_search.reference_match_group` independently enumerates combinations
on excerpts of at most 24 events and restates action, zone, team, time, and
tie-break rules without calling the production matcher or its predicates.
It is a small-sample correctness oracle; the normal scan has no 24-event limit.
Tests compare complete event chains, not just counts. Source-derived annotated
cases live in [evals/retrieval_cases.json](../evals/retrieval_cases.json).

## Response

`ScanSearch(dataset).search(query)` returns `SearchResponse`; its JSON includes:

| Field | Meaning |
|---|---|
| `engine`, `query` | Engine identity (`scan` or `index`) and the validated, canonical conditions. |
| `data_version` | Database schema, manifest, upstream commit/repository, and source file hashes. |
| `searched_match_count`, `searched_group_count` | Dataset coverage: all selected matches and ordinary-attack groups, including groups with no target-team hit. |
| `result_count`, `results` | Count and list of matching recorded shots for a single `shot` step. Count and list of canonical group/team results for other queries. Zero hits is a successful response with `results: []`. |
| `index_stats` | Added only by the indexed engine: total/target-eligible/candidate/verified group-team unit counts. |

Each `SearchResult` contains match/date/team metadata, period/official label,
the actual target team, matched UUIDs/indices, per-step conditions and reasons,
source commit/file hashes, and every group event from the first to last
matched step in `span_events`. `between_step_ranges` contains the first/last
intervening event index for each adjacent matched pair, or null for no gap.
These ranges are source indices, not a count of records.

In Python, `SearchResult.key` remains the official group/team key
`(match_id, period, possession, target_team_id)`. `SearchResult.result_key`
appends the first matched event index. It distinguishes individual shot results
that share an official group and team, without changing the source grouping.

`duration_ms` is the source timestamp difference when the full span is
monotonic. With an unbounded query through a time regression it is null;
`timestamps_monotonic` is false and `source_timestamp_delta_ms` preserves the
raw difference. No physical duration is inferred from inconsistent timestamps.

The full raw source remains under the pinned commit in ignored `data/raw/`.
Hash fields describe the verified build provenance; search reads the local
database rather than re-downloading or rehashing source JSON. The CLI returns
recorded events and positions; the [plot command](pitch_contract.md) renders
one result with adjacent JSON evidence. The Streamlit result browser is a later step.
