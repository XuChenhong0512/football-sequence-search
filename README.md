# Football Sequence Search and Review

A tool for finding ordered soccer event sequences in real match data. Enter a question or build a pattern by hand, then review the source events on a static pitch or animated replay.

## Status

The pinned development sample can be fetched, verified, audited, rebuilt into SQLite, and searched from the command line. Full-scan and inverted-index engines return equivalent event evidence. Both inputs in the Streamlit workspace search one selected match. Natural-language input opens an editable preview before a search can run. The default demo uses offline responses. The [query](docs/query_contract.md), [search](docs/search_contract.md), [index](docs/index_contract.md), [pitch](docs/pitch_contract.md), and [replay](docs/replay_contract.md) contracts define the behavior.

## Install and check the project

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and run these commands from the repository root:

~~~bash
uv sync
uv run football-sequence-search doctor
uv run pytest -q
uv run streamlit run app.py
~~~

The last command starts the workspace with manual input and the offline language demo. Build the development database using the commands below before opening the page. Rebuild older schema-1 databases to preserve recorded action durations and intended pass recipients.

By default, the page reads `data/processed/dev.sqlite` relative to the repository. To use another compatible database, optionally set `FOOTBALL_DATABASE` when starting the page:

~~~bash
FOOTBALL_DATABASE=/path/to/another.sqlite uv run streamlit run app.py
~~~

Opening the page selects the latest available match. Choose conditions and click **Search sequences** in manual mode, or follow the natural-language workflow below. A missing database produces setup instructions.

## Ask a question about a match

1. Select a match and switch **Query input** to **Natural language**. The default **Offline demo** offers five questions for that match. Three produce editable patterns, one asks for more detail, and one illustrates the limits of event data. Choose a listed question to try the demo without a key.
2. Select **Preview conditions**. Read the acting team, ordered actions, pitch channels and time limit under **Review conditions**. Expand **Edit conditions** to correct any field. **Original interpretation** keeps the original question and validated proposal available for comparison.
3. Select **Confirm and search** to run the reviewed conditions against the local database. The workspace shows the same results, event IDs, static diagrams and replays as a manual search. Changing the question or match clears the previous proposal and results. Editing the conditions clears the previous results until you confirm again.

For Argentina vs France on 18 December 2022, the first example asks for an Argentina pass or carry starting on the right followed by a shot within 15 seconds. It returns **10 matching sequences**. Changing the limit to **0 seconds** returns zero. See the [verified examples and interface preview](reports/natural_language_validation.md).

### Enable live questions when you have an API key

For questions beyond the five offline examples, copy `.env.example` to `.env` if you do not already have a local configuration. Set `FOOTBALL_AI_MODE=openai` and put your key in `OPENAI_API_KEY` in that local file. The optional `FOOTBALL_AI_MODEL` setting selects a Responses-compatible model with Structured Outputs support. Then restart Streamlit from the repository root.

~~~bash
uv run --env-file .env streamlit run app.py
~~~

Only **Preview conditions** calls OpenAI. The request contains the question, the selected teams and their aliases, and the allowed query format. Editing, confirming, searching, and replaying run locally. Git ignores `.env`. The adapter has been exercised with simulated HTTP responses. Live interpretation accuracy still needs evaluation with a real key. [OpenAI key setup](https://developers.openai.com/api/docs/quickstart) · [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs)

## Reproduce the development dataset

The [development manifest](data/manifests/dev.json) selects all seven Argentina matches at the 2022 FIFA World Cup plus France–Morocco's semifinal. It pins the StatsBomb Open Data commit, 10 source files, exact byte counts, and SHA-256 hashes. The eight event files contain 31,378 events (about 26.9 MB including metadata). Only the manifest and small regression fixtures are committed; full raw JSON goes under ignored `data/raw/`.

~~~bash
uv run python -m football_sequence_search.cli fetch --manifest data/manifests/dev.json
uv run python -m football_sequence_search.cli fetch --manifest data/manifests/dev.json --verify-only
uv run python -m football_sequence_search.cli audit --manifest data/manifests/dev.json
uv run python -m football_sequence_search.cli build --manifest data/manifests/dev.json --db data/processed/dev.sqlite
~~~

The fetch command downloads missing files from the pinned upstream commit and checks all existing files. A changed or malformed cached file causes an error; the tool does not silently replace it. The audit writes [a readable report](reports/data_audit.md) and [machine-readable counts](reports/data_audit.json).

The build command verifies every source file, writes a temporary SQLite database, checks per-match counts, then replaces `data/processed/dev.sqlite`. Re-running it rebuilds the same dataset without duplicate events. A failed build leaves an existing database in place. Its [import report](reports/import_report.md) and [JSON counts](reports/import_report.json) record retained anomalies and zero skipped events. The [storage contract](docs/storage_contract.md) describes the tables, keys, and rebuild behavior.

The generated database is ignored by Git. This sample is for development and is not the full 2022 World Cup dataset.

## Validate a structured query

After building the database, validate the [example JSON](examples/query.json):

~~~bash
uv run football-sequence-search validate-query --query examples/query.json --db data/processed/dev.sqlite
~~~

This checks field types, the selected team catalog, action names, pitch bands,
and time limit. The command prints canonical JSON or a field-specific error.
The [query contract](docs/query_contract.md) and
[real-data coordinate check](reports/coordinate_validation.md) define the
same rules used by both entries in the workspace.

## Search real match sequences

~~~bash
uv run python -m football_sequence_search.cli search --engine scan --query examples/query.json --db data/processed/dev.sqlite
~~~

This prints JSON with dataset provenance, the number of searched matches/groups,
and each selected result's match, period, official possession, actual target
team, matched event UUIDs/indices, spatial reasons, recorded duration, and all
events between the first and last matched step. Redirect stdout to a local file
if you want to inspect the full response. A legal query with no hits returns
`result_count: 0` and an empty results list; invalid inputs exit with code 2.

The example means Argentina starts a Pass or Carry in the right band, then
shoots within 15 seconds in the same official group. On the pinned eight-match
sample it returns 56 results, including Poland–Argentina indices 356 and 357,
956 ms apart. These are ordered actions under an official label; intervening
opponent events are allowed and shown. Each official group/target team returns
at most one canonical chain, not every possible combination. See the
[validation report](reports/retrieval_validation.md) for the real evidence and
tests. The source has events, not video clips or continuous player trajectories.
The CLI searches the supplied database. The workspace restricts each search
to one selected match, so its result count can differ.

## Indexed search and measured performance

~~~bash
uv run python -m football_sequence_search.cli search --engine index --query examples/query.json --db data/processed/dev.sqlite
~~~

The index selects candidate official group/actual-team units, then reuses the
same sequence verifier and evidence formatter. The example returns the same
56 results after checking 64 candidates; the returned `index_stats` explains
the counts. `searched_match_count` and `searched_group_count` still describe
the selected dataset's search coverage. The existing scan command and default
behavior remain available for comparison.

~~~bash
uv run python -m football_sequence_search.cli benchmark --db data/processed/dev.sqlite --queries evals/benchmark_queries.json --repeats 7
~~~

This first checks full scan/index evidence equality for every fixed query and
then measures reusable-query latency, fresh-load latency, construction, and
Python allocations. See the measured [benchmark report](reports/benchmark.md)
and [JSON results](reports/benchmark.json). Broad queries and one-off index
construction can limit or remove any speed benefit; the report includes them.

## Draw a static pitch diagram

~~~bash
uv run python -m football_sequence_search.cli plot --engine index --query examples/query.json --db data/processed/dev.sqlite --result 1 --output data/processed/plots/example.png
~~~

This draws the first search result and writes a same-basename JSON evidence
file. Use `--result 2`, etc. to select another result; the printed match key and
event indices identify what was drawn. Only the target team's matched action
endpoints are connected. Missing positions are reported without filling them,
and opponent events stay in the evidence rather than being overlaid.

![Recorded Carry then Shot in Poland–Argentina](examples/figures/poland_argentina.png)

The three reviewed [example images and evidence](examples/figures),
[plot contract](docs/pitch_contract.md), and
[validation report](reports/pitch_validation.md) explain coordinates, limits,
and reproducible commands. This is a static recorded-action diagram; arrows
do not reconstruct continuous tracking or guarantee that a pass completed.

Data source: [StatsBomb Open Data](https://github.com/hudl/open-data). Follow its attribution and logo requirements when publishing or sharing analysis based on the data.

## Search and review in the workspace

After building the database, run `uv run streamlit run app.py`. **Manual** opens the query builder in the sidebar.

1. Select one match. The initial selection is the latest available match; every search stays within that match. The dataset card reports all imported matches, not the search scope.
2. Select one of that match's teams, or **Either team**, and define 1–5 ordered steps. Actions are **Pass**, **Carry**, **Shot**, and **Pass or carry**. Either team searches each actual executing team separately; one sequence never combines steps from both teams.
3. For each step, choose **Any location** or a left, center, or right channel and whether to test the action's **Start** or **End**. The point selector has no effect for Any location. The matching help explains the executing-team perspective and that Pass includes incomplete passes.
4. Set an optional nonnegative time limit in seconds. Zero is a real zero-second limit; unchecking **Limit sequence duration** removes the extra time bound. The limit measures the first-to-last matched event start times, not playback duration. The initial draft is Pass → Carry → Shot within 15 seconds.
5. Click **Search sequences**. The page shows the submitted criteria and validated JSON, matching-sequence and searched-group counts, one-match coverage, per-period counts, and a table of all returned results. No matches is an explicit zero-result state with search coverage.
6. Select a result to review its replay, matched-step reasons, UUIDs/indices, locations, outcomes, and every source event between matched steps, including opponents. Enable **Show static pitch diagram** to view and download a PNG. Download the selected replay as standalone HTML, or JSON containing the match scope, submitted query, summary, source result, replay, and diagram evidence.

The shared validator and indexed verifier are reused through a match-scoped workspace service. It keeps complete official groups intact and lazily reuses an index for each searched match. One canonical chain is returned per official group and target team; this does not establish uninterrupted possession.

In the manual form, results remain tied to the submitted query while you edit a draft. Changing the selected match, number of steps, or time-limit toggle clears prior results. Submitting a new query replaces them. Database replacement or a changed file identity also invalidates the loaded snapshot and active result. An empty search has no old player or downloads left on screen.

Replay controls include play/pause, restart, previous/next event, timeline selection, progress dragging, and 0.5×/1×/2× speed. The player uses the same pitch and timeline styling in standalone HTML exports; compact layouts stack them vertically.

The website interface, notices, evidence table labels, and standalone playback controls are all in English.

The workspace uses a night-stadium backdrop with floodlights, stands, grass and pitch markings, slate panels, and mint accents. Dark overlays keep labels readable. The image is a local decorative asset, served using the project's Streamlit configuration; its [source and generation notes](static/README.md) distinguish it from match data. The pitch retains its 3:2 coordinate aspect ratio. On narrow screens the sidebar starts closed and playback controls wrap within the card.

![Touchline manual query and five-step sequence replay](reports/manual_query_results.jpg)

The [manual workspace contract](docs/manual_ui_contract.md) and [validation report](reports/manual_ui_validation.md) describe query state, scope, exports, automated checks, and inspected browser examples.

Players keep a color determined by their source ID. Passes and shots move the ball; carries move the player and ball together. Faded players show their last observed positions. Opponent actions and unsupported geometry use explicit transitions. Positions between recorded endpoints are illustrative interpolation, not measured tracking.

Export any selected search result as a self-contained HTML player plus JSON evidence:

~~~bash
uv run python -m football_sequence_search.cli replay --engine index --query examples/five_step_query.json --db data/processed/dev.sqlite --result 6 --output data/processed/replays/five_step.html
~~~

Open the generated HTML in a browser. It contains the renderer and timeline, uses no CDN, and needs no running Python server or model API. The [three committed replays](examples/replays/README.md), [replay contract](docs/replay_contract.md), and [validation report](reports/replay_validation.md) document source IDs, timing, and limits. The manual page uses this same replay builder for each selected result.

Development tests exercise the JavaScript state and clock with Node 18+ (or the existing Codex bundled Node). Application users do not need Node. Without either runtime, pytest explicitly skips that one JavaScript-test wrapper; the remaining Python tests still run.

[Workspace-service tests](tests/test_workspace.py) check match scoping, canonical evidence equivalence, preserved opponent events, summaries, and index reuse. [Streamlit AppTest cases](tests/test_app.py) exercise explicit submission, result switching, zones, zero/unlimited time, stale-result clearing, and a missing database using a small synthetic dataset. These tests are separate from browser playback checks.

## Planned workflow

1. Download a pinned subset of [StatsBomb Open Data](https://github.com/hudl/open-data) and build a reproducible local dataset.
2. Convert a manually specified pattern, or a natural-language question parsed by an AI API, into a validated structured query.
3. Search ordered events using a scan baseline and an inverted index with exact sequence verification.
4. Show match and event IDs, the events between matched steps, static diagrams, event replay, and summary statistics.
5. Evaluate retrieval correctness, AI parsing, and performance on larger match sets.

The [technical development plan](docs/DEVELOPMENT_PLAN.md) defines the implementation steps, interfaces, tests, and completion criteria.

## Collaboration

- For subsequent features, work on a task branch and open a pull request before merging into `main`.
- Keep raw match data, generated databases, local environments, and API keys out of Git.
- Update these instructions as data ingestion, search, and the UI are implemented.
