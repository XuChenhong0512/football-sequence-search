# Football Sequence Search and Review

An AI-assisted tool for finding ordered soccer event sequences in real match data, checking the source events behind each result, and reviewing recorded actions on a static 2D pitch.

## Status

Repository setup is complete. Data ingestion, search, visualization, and the user interface have not been implemented yet.

## Planned workflow

1. Download a pinned subset of [StatsBomb Open Data](https://github.com/hudl/open-data) and build a reproducible local dataset.
2. Convert a manually specified pattern, or a natural-language question parsed by an AI API, into a validated structured query.
3. Search ordered events using a scan baseline and an inverted index with exact sequence verification.
4. Show match and event IDs, the events between matched steps, a static 2D event diagram, and summary statistics.
5. Evaluate retrieval correctness, AI parsing, and performance on larger match sets.

The [technical development plan](docs/DEVELOPMENT_PLAN.md) defines the implementation steps, interfaces, tests, and completion criteria.

## Collaboration

- Work on a task branch and open a pull request before merging into `main`.
- Keep raw match data, generated databases, local environments, and API keys out of Git.
- Add runnable setup and test instructions here as the code is implemented.
