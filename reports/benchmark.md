# Scan versus inverted-index benchmark

Measured at `2026-11-15T22:30:14.351568+00:00` on macOS-26.5-arm64-arm-64bit, arm64, Python 3.12.14.

CPU: arm; logical CPUs: 10; hardware model: not reported; physical memory bytes: not reported.

Pinned source commit: `4b73468fc5b0f1950f9f66fada70ad3a4f9327cb`. The dataset has 8 matches, 31,330 searchable events, 1,419 official groups, and 2,632 actual-team units.

Query set: `benchmark_queries.json` (SHA-256 `b06cc7843c2f8114340e147035cf4a6ac79cb7503272ce718045a08896b3a4a9`); 7 repetitions per query per engine. Every query passed an exact full-evidence comparison before timing.

## Query latency and candidate filtering

All latency values are milliseconds. Each cell is median / p95. Candidate percentages use target-eligible units as denominator.

| Query | Results | Candidates / eligible | Hot scan | Hot index | Fresh-load scan | Fresh-load index |
|---|---:|---:|---:|---:|---:|---:|
| common_all_team_pass | 1,610 | 1,610 / 2,632 (61.2%) | 5.947 / 18.038 | 4.416 / 4.476 | 219.838 / 236.822 | 228.933 / 246.826 |
| common_pass_or_carry | 1,665 | 1,665 / 2,632 (63.3%) | 5.892 / 6.144 | 4.654 / 4.797 | 222.024 / 237.992 | 240.869 / 254.145 |
| argentina_right_to_shot | 56 | 64 / 1,157 (5.5%) | 4.051 / 4.133 | 0.778 / 0.801 | 222.190 / 235.522 | 225.540 / 245.146 |
| argentina_pass_carry_shot | 68 | 71 / 1,157 (6.1%) | 4.142 / 4.235 | 0.823 / 0.882 | 235.228 / 241.144 | 226.334 / 228.647 |
| left_pass_end_then_shot | 59 | 86 / 2,632 (3.3%) | 7.452 / 7.475 | 0.773 / 0.791 | 224.644 / 243.678 | 229.421 / 242.728 |
| right_start_center_shot_end | 36 | 76 / 2,632 (2.9%) | 7.216 / 7.385 | 0.644 / 0.675 | 223.561 / 226.807 | 242.771 / 249.078 |
| five_passes | 276 | 736 / 1,157 (63.6%) | 5.335 / 5.395 | 4.900 / 5.101 | 225.808 / 243.310 | 236.731 / 256.810 |
| rare_five_shots_zero_window | 0 | 152 / 2,632 (5.8%) | 8.623 / 8.640 | 0.919 / 0.934 | 229.517 / 231.487 | 227.098 / 247.260 |

## Preparation and memory

One initial untraced observation: dataset load 198.036 ms; index build 8.217 ms. These are separate from reusable-query timings.

Index structure: 2,632 units, 21 posting keys, 14,057 posting memberships.

| Python allocation measurement | Bytes |
|---|---:|
| `dataset_retained_bytes` | 31,629,388 |
| `dataset_peak_bytes` | 31,658,831 |
| `index_incremental_retained_bytes` | 1,561,196 |
| `index_incremental_peak_bytes` | 2,377,116 |
| `dataset_plus_index_peak_bytes` | 34,006,504 |

Separate tracemalloc session loading a fresh dataset and building one index; retained values follow gc.collect. Index values subtract the retained dataset baseline. These are traced Python allocations, not process RSS or serialized size.

## Method and limits

- **comparison**: Exact query, data version, coverage counts, result count, and full serialized results must agree before timing.
- **hot_query**: Same in-memory dataset for both engines; one reusable index; one warm-up per engine/query; engine.search only, excluding JSON serialization.
- **cold_invocation**: Fresh load_dataset from the same SQLite path each run; index engine additionally builds a fresh index. Includes loading/build/search but excludes process startup, input JSON read, and output JSON serialization. OS/SQLite file pages may be warm: this is not disk-cold timing.
- **order**: Engine order alternates each repeat; both use identical source records and matcher/evidence construction.
- **p95**: Nearest rank: sorted samples[ceil(0.95*n)-1]; with fewer than20 samples this is the observed maximum.
- **selection**: Fixed development query set spans common, rare, spatial, nonspatial, and repeated-step queries; it is not an unbiased workload or a scaling result.

## Interpretation

Index filtering only selects candidate units; the same exact matcher checks order, repeated steps, time bounds, and the unchanged result-selection rules. A high candidate fraction can leave little work to skip, and index construction can outweigh saved matching time on a one-off invocation. The table reports these costs rather than assuming every query accelerates.

All selected queries had a lower indexed hot median in this run; this does not establish a guarantee for other queries or larger datasets.

Reproduce from the repository root:

~~~bash
uv run python -m football_sequence_search.cli benchmark --db data/processed/dev.sqlite --queries evals/benchmark_queries.json --repeats 7
~~~

The JSON companion stores complete measured summaries, canonical queries, data version, candidate fractions against both denominators, and explicit methodology.
