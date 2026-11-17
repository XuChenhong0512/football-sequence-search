# Manual-query workspace validation

Validated locally on 2026-11-17 with Python 3.12, the pinned eight-match schema-2
development database, and the existing dark Touchline stadium theme. This is
Step 9: structured manual search. No model API call or natural-language parser
was added.

## Automated checks

~~~bash
MPLCONFIGDIR=.cache/matplotlib UV_CACHE_DIR=.uv-cache UV_PYTHON_INSTALL_DIR=.uv-python uv run pytest -q
~~~

Result: **276 passed**, with no skipped tests in this environment. This includes
the earlier 246 tests and 30 new workspace/UI checks:

- `tests/test_workspace.py`: 20 checks covering match scope, equality with the
  original full-dataset index's matching result subset, complete opponent
  evidence, invalid match/team rejection, zero-hit coverage, summaries, index
  reuse, and concurrent access. The bounded local development-data integration
  check ran here; it skips when its optional database is absent or too large.
- `tests/test_app.py`: 10 Streamlit AppTest cases using a portable synthetic
  manifest built through the real importer. They cover explicit submission,
  scoped matches and teams, exact event chains, result switching, submitted
  query versus draft state, spatial start/end filters, zero versus unlimited
  time, clearing stale results, and a missing database without creating a file.

AppTest checks server-side UI behavior; it does not execute the SVG animation.
The existing JavaScript replay checks and the browser observations below cover
different parts of the workflow. The shared CLI/query/matcher/index contracts
were not changed.

## Real-data browser checks

The initial page selected Argentina–France, the latest imported match, without
running a query or showing old demo results. The manual builder, labels, help,
empty states, and evidence controls were in English. The existing stadium
background, slate cards, mint accents, and replay style were retained.

| Submitted query | Match and team | Observed result |
| --- | --- | --- |
| Pass → Carry → Shot, 15 s | 3869685, Argentina | 15 results; 250 official groups searched; first selected indices 189, 191, 192 with all four source events retained |
| Pass or carry starting in the right channel → Shot, 15 s | 3869685, Argentina | 10 results; 250 official groups; one match in scope |
| Five Shots, 0 s, any location | 3869685, Argentina | 0 results; still 250 official groups searched; no old player, result selector, or export controls |
| Pass → Carry → Pass → Carry → Shot, 15 s | 3857264, Argentina | 15 results; 133 official groups; period counts 8 first-half and 7 second-half |

The two-step query's fourth result, period 2 / official group 107, selected
indices **2195 and 2204**. The replay and evidence retained all ten source
events, including France's Pass at 2196 and Ball Receipt at 2197. The first
Argentina Pass is explicitly incomplete. This demonstrates ordered actions in
an official group, not an assertion of continuous Argentine control.

Changing the result selector replaced the displayed source events. Play
advanced the presentation clock; selecting event 2200 paused and jumped to
that event. Enabling the static diagram produced its image and PNG download
control. The browser downloaded `evidence-3869685-2-107-779.json`; inspection
confirmed match scope 3869685, the submitted right-channel query, 10-result
summary, selected source result, replay timeline, and diagram evidence.

Changing to Poland–Argentina cleared the old results, and the team menu offered
only Either team, Poland, and Argentina. The five-step query's sixth result,
period 1 / group 61, selected indices **1403, 1405, 1406, 1408, 1409**, with all
seven source events. The summary and matched-step evidence tables showed the
same query and source values. The replay jumped to Carry 1408.

HTML, evidence JSON, and static PNG controls are available for the selected
result. This browser run downloaded and inspected JSON; it displayed the PNG.
Standalone HTML behavior and pitch geometry also retain their existing
dedicated renderer and export tests.

## Layout observations

The desktop layout was inspected at 1280 pixels wide. At 390 × 844 the sidebar
collapsed, match statistics wrapped, and the pitch retained its aspect ratio;
document width and viewport width were both 390 pixels. Temporary viewport
overrides were reset after checking. These are bounded layout observations,
not a claim of coverage for every browser/device.

![Initial query state](manual_query_initial.jpg)

![Five-step query and selected replay](manual_query_results.jpg)

![Zero-result state](manual_query_empty.jpg)

![Narrow result layout](manual_query_mobile.jpg)

## Limits

- Searches use the locally imported eight matches, not all StatsBomb matches.
- One canonical chain is returned per official group and actual target team;
  results are not every possible event combination.
- Official groups may include opponent events; evidence remains visible.
- Geometry is recorded action endpoints and illustrative interpolation, not
  continuous tracking, full-team movement, or video.
- No retrieval accuracy percentage or production deployment claim is inferred
  from these tests. Natural-language parsing and larger-scale evaluation remain
  later development steps.
