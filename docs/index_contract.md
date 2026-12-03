# Inverted-index retrieval

The indexed engine accelerates candidate selection while keeping the exact
[search contract](search_contract.md):

~~~bash
uv run python -m football_sequence_search.cli search --engine index --query examples/query.json --db data/processed/dev.sqlite
~~~

The existing `--engine scan` remains available and is still the CLI default.
Both engines load data through the same read-only `load_dataset` path, use the
same query validator, and return the same ordered `SearchResult` evidence.
The engine name and index diagnostics differ. This step adds no new football
filters: incomplete passes and intervening opponent actions retain their
previous meanings.

## Units and postings

`SequenceIndex(dataset)` builds one reusable, in-memory index tied to that
dataset snapshot. It includes only periods 1–4. The unit key is:

~~~text
(match_id, period, possession, actual_executing_team_id)
~~~

`units` maps each key to the **complete** official group, including both teams'
events. `by_team` stores unit keys for each actual team. `postings` maps
`(action, zone, point)` to an immutable set of keys. It contains:

- Action-only postings, such as `("pass", null, null)`, independent of whether
  a coordinate exists or is in bounds.
- Spatial postings for each valid action start/end point, such as
  `("pass", "right_channel", "start")`. Missing/out-of-bounds points are not
  inserted into spatial postings.

There are at most 21 action/spatial posting keys (three source actions, each
with one action-only posting and up to six spatial postings). Units also
include actual teams whose events have no indexed action, so absence of a
posting is meaningful. The public mappings are read-only and membership sets
are frozen. Rebuild the index when loading a different dataset; there is no
cross-dataset global cache or persisted index in this version.

A single `shot` step can return several recorded shots from one candidate unit.
`SearchResult.key` retains the unit key above. `SearchResult.result_key` appends
the first matched event index so
each returned shot has a distinct result identity.

## Candidate selection and exact verification

For each query step, retrieve its posting. `pass_or_carry` takes the union of
the corresponding Pass and Carry postings. Intersect all step postings and
the optional team posting, beginning with the smallest set. This can rule out
units missing a required predicate, but says nothing about action order,
repeated-event counts, durations, or continuous control.

Every candidate is therefore checked by `match_group_results`, using the
unfiltered original group. A single `shot` step enumerates every matching
recorded shot, including same-team rebounds in one official group. Other
queries delegate to `match_group` for one canonical chain per unit. The same
team, zone, period, and duration rules apply as in the scan. Successful chains
go through the same `make_result` formatter and sorting rule as the scan.
A missing posting could lose a match. Tests inject that fault and compare
complete evidence against the scan and reference.

Construction performs a constant number of set insertions per event and
retains O(U + P) keys/memberships in addition to references to the loaded
dataset, where U is the unit count and P is total posting memberships. The
expected construction time is O(E + U + P) for E events, assuming normal
hash-table operations. Query work consists of posting unions/intersections,
exact verification of the candidate units, result construction, and sorting.
There is no claim that all queries are faster: a broad query can keep most
units, while each fresh CLI invocation also pays the index-build cost.

## Response diagnostics

The existing query, version, coverage counts, result count, and result evidence
keep the same meaning. `searched_group_count` describes all eligible official
groups in the selected dataset for both engines; it is not the number of units
passed to the indexed verifier. The indexed response adds `index_stats`:

| Field | Meaning |
|---|---|
| `total_units` | All ordinary-attack official group/actual-team units in the snapshot. |
| `eligible_units` | All units for the requested team, or all units when `team_id=null`. |
| `candidate_units` | Units surviving the posting intersections and team filter. |
| `verified_units` | Candidate units checked by the exact matcher, including candidates that fail sequence/time rules. |

On the pinned development set the example keeps 64 candidates from 1,157
Argentina-eligible units (2,632 units across all teams), and still returns
the same 56 complete evidence chains as the scan.

## Reproduce correctness and performance checks

~~~bash
uv run pytest -q
uv run python -m football_sequence_search.cli benchmark --db data/processed/dev.sqlite --queries evals/benchmark_queries.json --repeats 7
~~~

The benchmark refuses to report performance if the engines disagree in query,
source version, coverage, result count, or any serialized event evidence. It
uses eight fixed development queries, including broad queries and repeated
steps. [The Markdown report](../reports/benchmark.md) and
[JSON measurements](../reports/benchmark.json) separate reusable hot-query
latency from fresh data-load/build/search latency. Timings exclude output JSON
serialization and process startup; fresh loads may use warm OS file caches.
Python allocation measurements run separately from timing and are not total
process RSS. This eight-match run is not a larger-scale result.

The permanent suite compares all eight saved real cases and 300 fixed-seed
small datasets across scan, index, and the independent exhaustive reference.
It also removes a spatial posting and checks that full-evidence comparison
detects the lost result. In a separate fault experiment, a temporary copy
omitted every endpoint posting at construction time; the actual index test
module then failed three checks, including a real Shot endpoint case. The
published implementation was not modified by that experiment.
