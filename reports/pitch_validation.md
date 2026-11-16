# Static pitch validation

Source: the eight-match development manifest at upstream commit
`4b73468fc5b0f1950f9f66fada70ad3a4f9327cb`. Rendering uses Matplotlib 3.11.2,
the same canonical `SearchResult` as scan/index retrieval, and the coordinate
contract in [pitch_contract.md](../docs/pitch_contract.md).

## Three real, inspected results

| Example | Actual result key (match, period, possession, team) | Matched indices | What was checked |
|---|---|---|---|
| [Poland–Argentina](../examples/figures/poland_argentina.png) | `(3857264, 1, 20, 779)` | `356, 357` | Recorded Carry then Shot; matching coordinates and 956 ms event span. |
| [Final with opponent events](../examples/figures/final_opponent_events.png) | `(3869685, 2, 107, 779)` | `2195, 2204` | Incomplete Pass outcome shown; France Pass 2196 and Ball Receipt 2197 retained in JSON, absent from pitch. |
| [Final Shot height](../examples/figures/final_shot_height.png) | `(3869685, 1, 14, 779)` | `192` | Endpoint `(117.3, 38.3, 0.8)` remains in source evidence; plot endpoint is `(117.3, 41.7)`, ignoring height. |

Each PNG has a same-basename JSON file in the same directory containing the
full result plus plotted action geometry. All three were rendered and visually
inspected. A separate real five-Pass result in Poland–Argentina (period 1,
possession 5; indices 37, 39, 41, 44, 47) was also inspected to check the
five-step sidebar and label layout. An initially overlapping legend/footer
was corrected with a dedicated legend row before these examples were saved.

Reproduce the three committed examples with the pinned database:

~~~bash
uv run python -m football_sequence_search.cli plot --engine index --query examples/query.json --db data/processed/dev.sqlite --result 1 --output examples/figures/poland_argentina.png
uv run python -m football_sequence_search.cli plot --engine index --query examples/query.json --db data/processed/dev.sqlite --result 50 --output examples/figures/final_opponent_events.png
uv run python -m football_sequence_search.cli plot --engine index --query examples/shot_query.json --db data/processed/dev.sqlite --result 74 --output examples/figures/final_shot_height.png
~~~

These result positions refer to this exact query/data version. The CLI prints
the selected key and event indices so changes can be detected. The first two
queries have 56 results; the single-Shot query has 91 canonical group/team
results, not every Shot event.

## Geometry and source checks

- Source corners `(0,0)`, `(120,0)`, `(0,80)`, `(120,80)` project to
  `(0,80)`, `(120,80)`, `(0,0)`, `(120,0)`. Exact y=32/48 band boundaries
  and a 3D Shot endpoint are covered by tests.
- Figure axes retain exact 120 by 80 bounds and equal scale. Arrow endpoints
  equal the transformed source endpoints with zero shrink; no extra event
  connectors are created. Points at the boundary are not visually clipped.
- Original event coordinates, heights, UUIDs, outcomes, and the entire
  matched source span are unchanged in accompanying evidence.
- Opponent/unmatched events are preserved but not given pitch artists. No
  unverified cross-team coordinate conversion is used.

## Missing-coordinate coverage is synthetic

The selected raw data has **zero missing start/end points among Pass, Carry,
and Shot events** (including period 5). Therefore it cannot honestly supply a
real matched action with a missing coordinate. The third real example above
tests height projection instead. Missing/out-of-bounds tests use explicitly
source-derived synthetic variants, including a modified Shot 192 with its
start removed. That variant retains the valid endpoint, omits the arrow,
preserves the missing source value, and reports it. No raw file or SQLite row
was changed to manufacture a real example.

## Automated checks

The complete suite passed **181 tests** with:

~~~bash
uv run pytest -q
~~~

Renderer/CLI checks cover source projection, missing/out-of-bounds points,
zero displacement, exact arrow geometry, no opponent/extra-event arrows,
source-span consistency, PNG and JSON generation for both search engines,
invalid result numbers, zero hits, and protection against overwriting a query
through the automatic sidecar filename. A simulated render failure preserves
earlier output files and cleans up staged files. Tests check semantics and
geometry rather than brittle pixel snapshots.

The original query semantics, scan/index evidence, and 56-result example are
unchanged. This stage renders static event displacements; it does not provide
continuous player movement, tactical formation inference, or an interactive
result browser.
