# Football Sequence Search and Review

A tool for finding ordered soccer event sequences in real match data. Enter a question or build a pattern by hand, then review the source events on a static pitch or animated replay.

[Open Touchline on Streamlit](https://touchline-football.streamlit.app/). The hosted app is private. Sign in with the email address that received your invitation.

## Status

The Streamlit workspace supports a pinned 249-match catalog and a smaller development dataset. Each search uses one selected match. You can adjust the filters after a search or switch to manual input. The default demo uses offline responses. See the [query](docs/query_contract.md), [search](docs/search_contract.md), [index](docs/index_contract.md), [pitch](docs/pitch_contract.md), and [replay](docs/replay_contract.md) contracts.

## Install and check the project

Install [uv](https://docs.astral.sh/uv/getting-started/installation/). For the full test suite, have Node.js 18 or later on your PATH for the browser tests. Run these commands from the repository root. The fetch and build steps prepare the eight-match database used by the integration test and the app.

~~~bash
uv sync
uv run football-sequence-search doctor
uv run python -m football_sequence_search.cli fetch --manifest data/manifests/dev.json
uv run python -m football_sequence_search.cli build --manifest data/manifests/dev.json --db data/processed/dev.sqlite
uv run pytest -q
uv run streamlit run app.py
~~~

The last command starts the workspace with the offline language demo. To explore all 249 matches, follow the catalog instructions below.

The page uses the catalog under `data/processed/catalog/` when it has been built. The development setup reads `data/processed/dev.sqlite`. To choose another compatible database, set `FOOTBALL_DATABASE` when starting the page:

~~~bash
FOOTBALL_DATABASE=/path/to/another.sqlite uv run streamlit run app.py
~~~

Opening the page selects the latest available match. A missing database produces setup instructions.

## Build the 249-match catalog

There are 64 matches each from the 2018 and 2022 men's World Cups and 51 each
from Euro 2020 and Euro 2024. The catalog adds 19 historical World Cup matches
from 1958, 1962, 1970, 1974, 1986, and 1990. The app labels those years
**Selected matches**.

~~~bash
uv run python scripts/build_match_catalog.py
uv run streamlit run app.py
~~~

The first command downloads about 769 MB of event JSON from the pinned [StatsBomb
Open Data revision](https://github.com/hudl/open-data/tree/4b73468fc5b0f1950f9f66fada70ad3a4f9327cb),
verifies the source files against the committed manifests, and builds one
SQLite database per tournament year. Source files and databases stay in the
ignored data directories. Subsequent builds can reuse verified files and
compatible databases.

Type teams, a season year, a competition, or a stage in **Match** to search the
entire catalog. For example, `2018 Portugal Spain` finds **Portugal vs Spain · 15 Jun 2018**.
Open **Browse matches** to filter by **Competition**, **Year**, and **Team**.
Selecting a fixture sets the match for the question below. The catalog loads
one match's events when its players or search results are requested.

## Ask a question about a match

1. Select a match and enter a question, or click a suggestion below the input to fill it in. Suggestions use the selected teams and cover passes, carries, and timed sequences. **More offline examples** offers additional questions in demo mode.
2. Select **Search**. The app validates the interpreted conditions and searches the local match data. Successful searches show the result count and a selectable results table. The first row is selected automatically. Select another row to update its replay and details locally.
3. Open **Adjust filters** to change the team, actions, players, shot outcomes, zones, or time limit. **Apply filters** reruns the search locally. Use **Evidence and exports** for the source events, static pitch diagram, and downloads.

Select **Portugal vs Spain · 15 Jun 2018**, then ask “Show me all of Cristiano Ronaldo’s goals in this match”. The resulting **Shot** step filters on Ronaldo as the actor and **Goal** as the recorded outcome, returning his three goals. The same filters are available in **Manual**.

Player queries also recognize the names recorded in StatsBomb's lineups. For the same match, “Show me all of Diego Costa’s goals in this match” matches Diego da Silva Costa's two goals. If you enter “Show me all of Costa’s goals in this match”, choose **Diego Costa · Spain** or **João Mário · Portugal** to continue with your original question. Name matching supports accents and the omission of middle names.

After changing the match catalog, run `uv run python -m scripts.build_player_aliases` to refresh the packaged names from the pinned lineups. Searches use the packaged names locally.

For Argentina vs France on 18 December 2022, one example asks for an Argentina pass or carry starting on the right followed by a shot within 15 seconds. It returns **10 matching sequences**. Setting the limit to **0 seconds** and applying the filters returns zero. See the [verified examples](reports/natural_language_validation.md).

### Enable live questions when you have an API key

For questions beyond the offline examples, copy `.env.example` to `.env` if you do not already have a local configuration. In OpenRouter, create a key under **API Keys**. Set `FOOTBALL_AI_MODE=openrouter` and enter the key as `OPENROUTER_API_KEY` in your local `.env`. OpenRouter defaults to `openai/gpt-4.1-mini`. You can set `FOOTBALL_AI_MODEL` to another OpenRouter model that supports Structured Outputs. [OpenRouter API Keys](https://openrouter.ai/settings/keys) · [Structured Outputs](https://openrouter.ai/docs/guides/features/structured-outputs)

To use the OpenAI Responses API directly, use `FOOTBALL_AI_MODE=openai` with `OPENAI_API_KEY` and leave `FOOTBALL_AI_MODEL` empty to use that provider's default.

Restart Streamlit from the repository root.

~~~bash
uv run --env-file .env streamlit run app.py --server.address 127.0.0.1
~~~

In live mode, the app sends the question, selected teams, match player names and aliases, any confirmed player choices, and the query format to the selected provider. It waits for a player choice when a name is ambiguous in the selected match. Validation, match retrieval, filter adjustments, and replay run locally. Git ignores `.env`. Tests simulate the providers' HTTP responses.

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
opponent events are allowed and shown. For this pattern, each official
group and target team returns at most one canonical chain. See the
[validation report](reports/retrieval_validation.md) for the real evidence and
tests. The source provides recorded match events.
The CLI searches the supplied database. The workspace restricts each search
to one selected match, so its result count can differ.

A query containing exactly one **Shot** step lists each matching recorded shot
in periods 1–4, including separate rebounds by the same team in the same
official group. Team and start/end zone filters still apply. Every other query
keeps the canonical-chain rule. The verified raw-data baseline for Argentina in
regulation and extra time of the 2022 final is **20 shots, including 3 goals**.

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

After building the database, run `uv run streamlit run app.py`. Open **Search options** and choose **Manual** to enter your own conditions.

1. Select a match. The initial selection is the latest available match, and every search uses the events of the selected match.
2. Select a team or **Either team**, and define 1–5 ordered steps. Actions are **Pass**, **Carry**, **Shot**, and **Pass or carry**. **Either team** searches each team's sequences separately.
3. For each step, choose **Any location** or a left, center, or right channel and whether to test the action's **Start** or **End**. The point selector has no effect for Any location. The matching help explains the executing-team perspective and that Pass includes incomplete passes.
4. Set an optional nonnegative time limit in seconds. Zero is a real zero-second limit; unchecking **Limit sequence duration** removes the extra time bound. The limit measures the first-to-last matched event start times, not playback duration. The initial draft is Pass → Carry → Shot within 15 seconds.
5. Click **Search sequences** to see the result count, selectable results table, and the first result's replay. Each row shows **Sequence**, **Match time**, **Players**, **Shot outcome**, **Team**, and **Actions**. For a single Shot step, the heading counts **matching shots** and the first column is **Shot**. **Search summary** retains the query's period counts and search coverage.
6. Select a result row and open **Evidence and exports** to review matched-step reasons, UUIDs and indices, locations, outcomes, and every source event between matched steps. Row selection updates the replay and details locally without another model request. Enable **Show static pitch diagram** to view and download a PNG. You can also download the replay as standalone HTML or download its evidence JSON.

**Match time** adds the nominal period start to the recorded elapsed time and includes the period label. **Players** lists the matched actors once each, in first-appearance order. **Shot outcome** lists the outcomes of matched shots in order. **No shot** denotes a sequence without a matched shot. **Not recorded** indicates a missing source outcome for a matched shot.

The match-scoped workspace service shares the validator and indexed verifier across input modes. It keeps complete official groups and lazily reuses an index for each searched match. A single Shot step returns each matching recorded shot. Other queries return one canonical chain per official group and target team. Both rules apply to manual input and validated natural-language conditions.

Typing a new question keeps the prior search visible until you press **Search**. Changing the selected match or input mode clears prior results. A new submission or applying revised filters replaces them. Database replacement or a changed file identity also invalidates the loaded snapshot and active result. A search with zero matches shows that outcome.

Each new submitted query selects its first result. A source-code reload for the same database restores the selected result by its stable result key, including its first event index, when that result still exists. Single-shot export filenames also include the event index to distinguish rebounds in the same official group.

Replay controls include play/pause, restart, previous/next event, timeline selection, progress dragging, and 0.5×/1×/2× speed. The player uses the same pitch and timeline styling in standalone HTML exports; compact layouts stack them vertically.

The website interface, notices, evidence table labels, and standalone playback controls are all in English.

The workspace uses a night-stadium backdrop with floodlights, stands, grass and pitch markings, slate panels, and mint accents. Dark overlays keep labels readable. The image is a local decorative asset, served using the project's Streamlit configuration. The pitch retains its 3:2 coordinate aspect ratio, and playback controls wrap on narrow screens. [Background source and generation notes](static/README.md)

The [workspace contract](docs/manual_ui_contract.md) describes query state, scope, and exports. The [manual workspace validation report](reports/manual_ui_validation.md) records earlier automated checks and browser examples.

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
