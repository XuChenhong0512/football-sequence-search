# Football Sequence Search and Review

An AI-assisted tool for finding ordered soccer event sequences in real match data, checking the source events behind each result, and reviewing recorded actions on a static 2D pitch.

## Status

The Python package and placeholder Streamlit page are set up. A pinned development sample can be fetched, verified, audited, and rebuilt into SQLite. The [data contract](docs/data_contract.md), canonical match/event objects, and per-record converters are implemented. A [structured-query validator](docs/query_contract.md) and pitch-zone predicates now work against that dataset. Sequence search and the 2D pitch diagram have not been implemented yet.

## Run the current skeleton

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and run these commands from the repository root:

~~~bash
uv sync
uv run football-sequence-search doctor
uv run pytest -q
uv run streamlit run app.py
~~~

The last command starts a local web page. It currently shows setup status only.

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
It does not run sequence search yet. The [query contract](docs/query_contract.md)
and [real-data coordinate check](reports/coordinate_validation.md) define the
same rules that later manual and AI entry points will use.

Data source: [StatsBomb Open Data](https://github.com/hudl/open-data). Follow its attribution and logo requirements when publishing or sharing analysis based on the data.

## Planned workflow

1. Download a pinned subset of [StatsBomb Open Data](https://github.com/hudl/open-data) and build a reproducible local dataset.
2. Convert a manually specified pattern, or a natural-language question parsed by an AI API, into a validated structured query.
3. Search ordered events using a scan baseline and an inverted index with exact sequence verification.
4. Show match and event IDs, the events between matched steps, a static 2D event diagram, and summary statistics.
5. Evaluate retrieval correctness, AI parsing, and performance on larger match sets.

The [technical development plan](docs/DEVELOPMENT_PLAN.md) defines the implementation steps, interfaces, tests, and completion criteria.

## Collaboration

- For subsequent features, work on a task branch and open a pull request before merging into `main`.
- Keep raw match data, generated databases, local environments, and API keys out of Git.
- Update these instructions as data ingestion, search, and the UI are implemented.
