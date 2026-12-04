# Touchline System Specification

## What the system claims to do

Touchline finds ordered football actions in recorded StatsBomb match data. Its inputs are a selected match and structured search conditions, which users can enter directly or express as a question. Its outputs are matching recorded shots or action sequences, the source evidence for each result, and a replay and summary derived from that evidence.

The Streamlit workspace provides three ways to explore the data.

1. **Search and browse.** In catalog mode, type team names, an edition year, a competition, a date, or a stage into Match to search fixture metadata across the catalog. Browse matches also filters by competition, year, and team. Typing preserves the current fixture until a match is chosen. Selecting a fixture scopes the next query to that match. The query's Team control scopes the executing team. Manual and natural-language inputs use the same inverted index and verifier. The CLI accepts a JSON query against the supplied database and offers scan and index engines.
2. **Review an individual result.** Select a row to inspect matched events, source IDs, and the complete event span, then view an event replay or static pitch diagram. Export the selected evidence as JSON, a standalone HTML replay, or a PNG diagram. The results table also offers a CSV download.
3. **Summarize the search.** Inspect coverage, result counts by period, and source event counts within the selected match. The summary distinguishes appearances across result spans from unique recorded events.

[Setup and use](README.md) · [Workspace contract](docs/manual_ui_contract.md)

### Query and result rules

A structured query has `team_id`, `steps`, `max_duration_ms`, and `same_official_possession`. The last field must be the JSON boolean `true`. The team ID must be in scope. A null team searches the actual teams separately. A query has one to five steps. Each step has `action`, `zone`, and `point`. Supported actions are `pass`, `carry`, `shot`, and `pass_or_carry`. Pass includes incomplete attempts.

A step can specify an optional positive `player_id` for its acting player. For a Shot step, `shot_outcome` can specify one of the supported recorded outcomes, such as `Goal`, `Saved`, or `Blocked`. Omitted and null values leave these predicates unrestricted. The workspace validates player IDs against recorded actors in the selected match and checks that chosen players belong to the same side as the sequence. All predicates of a step must hold on the same event.

An unrestricted spatial step sets both `zone` and `point` to null. A spatial step checks its selected start or end point in the executing team's attacking view. The pitch has `0 ≤ x ≤ 120`. Left is `0 ≤ y < 32`, center is `32 ≤ y < 48`, and right is `48 ≤ y ≤ 80`. Missing or out-of-bounds points fail spatial predicates.

Matching steps use distinct events from the same official group and actual team, in strictly increasing source index order. Intervening events may include actions by opponents. A nonnegative `max_duration_ms` applies inclusively to the elapsed time between the first and last matched event starts. For a bounded chain, all source timestamps in its inclusive span must be nondecreasing. A null limit permits index-ordered chains through timestamp regressions and reports an unknown duration with the raw timestamp delta when that occurs.

- **Exactly one Shot step.** Return every qualifying shot in periods 1–4, including separate shots by the same team in the same group. Each result has one matched event and a zero time span, including under an explicit zero limit.
- **All other queries.** Return at most one canonical chain per official group and target team. Prefer the lowest ending index, then the highest starting index, then the lexicographically smallest complete index tuple.

Both engines order results by match ID, period, first matched index, and target team ID. The result identity appends the first event index to the official group/team key so same-team shots in one group remain distinct. Each result retains the source IDs and reasons for each match, plus every event in the inclusive source span. A valid search can return zero results.

The diagram draws recorded action points. The replay uses a separate presentation clock and illustrative interpolation between valid endpoints. Gaps due to missing positions or opposing coordinate frames are shown as transitions or evidence. The data support event replay. Continuous player tracking, uninterrupted team control, inferred pass reception, and completed-pass or match-score filters are outside this contract.

[Query contract](docs/query_contract.md) · [Search contract](docs/search_contract.md) · [Replay contract](docs/replay_contract.md)

### Natural-language input

Manual and structured CLI searches work offline. The natural-language form offers three examples based on the selected match's teams. Selecting a suggestion fills an editable question. Search submits it. The default offline demo also offers further fixed examples. With a live provider, the question, selected team context, applicable player names, IDs and aliases, any confirmed player choices, and the parser schema and instructions go to OpenRouter or OpenAI. Source event records, databases, and computed results stay within Touchline.

A nonempty question of up to 1,200 characters can yield a `ready`, `clarify`, or `unsupported` proposal. Name resolution folds case and accents and recognizes recorded nicknames and supported shortened names. When one name matches multiple players in the selected fixture, the app presents player and team choices before contacting the provider. Selecting a player resumes the original question with that identity confirmed. The validator checks that proposed acting player IDs agree with locally recognized or confirmed IDs and that team, action, outcome, and other conditions obey the structured query contract. Only a valid ready proposal starts a search. Clarification, unsupported requests, invalid proposals, and provider errors clear the previous result and show feedback. Selecting **Apply filters** reruns the search locally with the edited conditions.

Automated provider and UI tests use simulated HTTP responses. In the deployed Euro 2024 final, the OpenRouter question “Show shots by Spain.” returned 16 individual shots. “Show Nico Williams’s goals for Spain.” applied Spain, Nicholas Williams Arthuer, and `Goal` and returned one shot. A later deployed check selected the editable Spain passing suggestion for the same match. The app applied Pass ending in the left channel with no time limit, returned 52 canonical sequences, and loaded the first replay. An earlier deployed test on Argentina–France returned ten canonical chains for the English right-channel pass-or-carry-to-shot query with a 15-second limit. Its Chinese France-shot query also returned ten under the earlier result contract. The smoke tests cover those prompts. General interpretation accuracy and repeatability remain unmeasured.

[Provider schema](src/football_sequence_search/model_client.py) · [Parser tests](tests/test_ai_parser.py) · [Workspace tests](tests/test_app.py) · [Match picker tests](tests/js/test_match_search.mjs)

## Data contract

The [match catalog](data/match_catalog.json) and [manifests](data/manifests/) pin StatsBomb Open Data commit `4b73468fc5b0f1950f9f66fada70ad3a4f9327cb`. The 249-match collection has complete editions for the 2018 and 2022 men's World Cups (64 matches each) and Euro 2020 and 2024 (51 each). It includes 19 selected matches from six earlier World Cup editions. The interface distinguishes complete editions from selected historical fixtures.

The catalog builder verifies file lengths and SHA-256 hashes, then builds one schema-2 SQLite database per edition. The workspace loads match metadata at startup and loads match events and indexes on demand with a shared cache of up to eight matches. A separate [development manifest](data/manifests/dev.json) pins eight matches and 31,378 events. Its 31,330 events in periods 1–4 are searchable. The remaining 48 are retained as shootout evidence. The timing results below use this development subset.

| StatsBomb input | Fields and transformation |
| --- | --- |
| Competition and season catalog | Verify competition and season IDs in each manifest. |
| Match metadata | Preserve match ID, competition, season, date, stage, team identities, and recorded scores. Parse the date as a calendar date and require distinct home and away teams. |
| Per-match event JSON | Preserve UUID, source index, period, actual acting team, official possession label and starting team, type, player, applicable recorded outcome, and source path. Preserve the raw period timestamp and parse it to integer milliseconds. Use source index for ordering. |
| Geometry and replay fields | Preserve locations and available Pass, Carry, and Shot endpoints. Retain shot height but use x/y for filtering and display. Convert an optional action duration from seconds to milliseconds with decimal round-half-up. Retain the intended pass recipient as optional metadata. |
| Per-match lineup JSON | Read positive player IDs, nonempty names, and optional recorded nicknames. The alias builder verifies the pinned Git tree, byte length, and Git blob hash for each lineup. It trims whitespace, discards empty and full-name-equivalent nicknames, deduplicates aliases by ID, and stores the packaged lookup. Disambiguation draws eligible players from period 1–4 event actors in the selected match. |

`Match`, `Event`, and `OfficialPossession` are immutable domain objects. Official groups are keyed by `(match_id, period, possession)`, with a unique ID and index for each event and events ordered by source index. The official starting team can differ from the actual actor. For example, France's recorded interception and carry at indices 326–327 of the 2022 final belong to an official group marked as starting with Argentina.

Missing optional values stay missing. Finite coordinates outside the pitch remain available in the raw evidence and cannot satisfy a zone or be plotted. Missing files, bad hashes, malformed required data or geometry, duplicate event IDs or indices, and failed database checks stop publication. A failed build leaves the previous database in place. Results retain source commit, paths, and hashes. Search covers eligible recorded events in the selected source scope.

[Build instructions](README.md#build-the-249-match-catalog) · [Field mapping](docs/data_contract.md) · [Storage contract](docs/storage_contract.md) · [Source audit](reports/data_audit.md) · [Lineup alias builder](scripts/build_player_aliases.py)

## DS&A decision

The full-scan baseline sends each eligible official group and actual team to the shared verifier. Touchline's inverted index maps action or action/zone/point predicates to sets of group/team pairs. Pass-or-carry takes the union of the action postings. Search intersects the postings for all steps and the requested team, starting with the smallest set. Candidates keep their entire source group. The verifier checks order, distinct events, time, player, and shot outcome where applicable.

For canonical queries, the verifier keeps one preferred chain per query prefix. Within a monotonic span, a later start preserves at least as much time for a future end and wins the specified tie break. Backward step updates prevent event reuse. A bounded query resets prefixes at timestamp regressions before evaluating the current event. The single-shot verifier instead visits each event once and emits each qualifying one-event result.

Let `M` be the number of matches, `E` searchable events, `k ≤ 5` query steps, `U` group/team pairs, `P` action-posting memberships, `C` candidate pairs, `E_C` the sum of complete group lengths across those pairs, and `R` results. The bounds below cover search on an already loaded dataset, including evidence construction and result sorting. The benchmark timings exclude JSON serialization.

| Operation | Full scan | Inverted index |
| --- | --- | --- |
| Prepare the dataset for search | No index to build. | Expected `O(M + E + U + P)` time and `O(M + U + P)` additional retained memory under ordinary hash-table behavior. |
| Canonical query | `O(M + E k² + R log R)` time. | Expected `O(kU + k log k + C log C + E_C k² + R log R)` time. |
| Single Shot query | `O(M + E + R log R)` time. | Expected `O(U + C log C + E_C + R log R)` time. |

For a canonical query on a group of `n` events, the verifier makes `O(nk)` step checks. Tuple copies and comparisons cost up to `O(k)` each, yielding `O(nk²)` time and `O(k²)` working space. For a single-shot query, visiting the group and constructing `q` one-event results costs `O(n + q)` before result sorting. The index uses the same verifier and reduces the amount of data passed to it.

The recorded eight-match benchmark compared eight fixed queries with exact evidence equality before timing. For the Argentina right-channel-to-shot query, indexing reduced 1,157 team-eligible pairs to 64 candidates and returned the same 56 chains. The in-memory median was 4.051 ms for scan and 0.778 ms for index. Including fresh data loading and index construction, the corresponding medians were 222.190 ms and 225.540 ms. The benefit depends on query selectivity and index reuse. These timings characterize the development subset and workload. The same eight queries also returned identical scan and index evidence when rerun on commit `dd7b8c2`.

[Index details](docs/index_contract.md) · [Eight-match benchmark](reports/benchmark.md)

## Falsification line

**The retrieval contract is falsified if either production engine returns different ordered matched event-index tuples from the independent oracle on an annotated or generated test input, using per-event enumeration for a single Shot step and exhaustive within-group combinations for other queries.**

The suite checks real annotated cases and seeded groups against the independent oracle. The player/outcome fixture checks that a saved shot by the right player and a goal by the wrong player both fail the combined predicate, while two valid goals survive. The single-shot tests also verify same-group rebounds, distinct result identities, spatial predicates, and zero duration limits. The posting fault test detects the loss of an eligible chain when an index posting is removed.

Run the annotated oracle and player/outcome checks with:

```bash
uv run pytest -q \
  tests/test_index.py::test_saved_real_cases_have_identical_index_scan_and_reference_evidence \
  tests/test_index.py::test_player_and_outcome_require_the_same_shot_and_preserve_individual_goals
```

[Annotated cases](evals/retrieval_cases.json) · [Oracle and regression tests](tests/test_index.py)
