# SQLite build and storage contract

Run from the repository root after fetching the pinned development files:

~~~bash
uv run python -m football_sequence_search.cli build --manifest data/manifests/dev.json --db data/processed/dev.sqlite
~~~

The builder in [`storage.py`](../src/football_sequence_search/storage.py)
verifies every file's byte length, SHA-256, JSON shape, and manifest event count.
It then converts each selected match and event using the
[data contract](data_contract.md). The SQLite file is generated locally and
ignored by Git; the deterministic [import report](../reports/import_report.md)
and [JSON report](../reports/import_report.json) are committed as development
evidence.

## Schema version 2

| Object | Purpose | Key and important fields |
|---|---|---|
| `build_info` | Identify the database's schema, manifest, upstream repository/commit, competition, and season. | One row with `id=1`. |
| `source_files` | Trace rows to the verified JSON files and their pinned hashes. | `path` primary key; `kind`, `match_id`, `size_bytes`, `sha256`, `event_count`, `source_commit`. |
| `matches` | Store the selected match metadata. | `match_id` primary key; date, stage, teams, scores, `source_path`. |
| `events` | Store every normalized source event, including period 5. | `(match_id, event_index)` primary key; globally unique `raw_event_id`; actual `team_id` separate from `possession_team_id`; timestamp, type, player, coordinates, outcome, `source_path`, optional `duration_ms`, `recipient_id`, and `recipient_name`. |
| `ordinary_attack_events` | Expose events eligible for the first ordinary-attack search. | A view over `events` with `period BETWEEN 1 AND 4`. |

`idx_events_official_group_order` covers
`(match_id, period, possession, event_index)`. A caller reading one official
group must still use `ORDER BY event_index`; SQL does not guarantee row order
without it. The source UUID and file path remain available for evidence lookup.
Missing coordinates are SQL `NULL`; a 3D shot endpoint stores its height in
`end_height`. The database does not replace missing coordinates or infer ball
control from `possession_team_id`.

Version 2 adds three source-derived replay fields to `events`:

| Column | Source and storage rule |
|---|---|
| `duration_ms` | Convert event `duration` seconds with `Decimal(str(value)) × 1000`, rounded using `ROUND_HALF_UP`. Store a nonnegative integer; missing/null becomes SQL `NULL`, while recorded zero remains `0`. |
| `recipient_id` | Optional positive integer from `pass.recipient.id`; present only on Pass events. |
| `recipient_name` | Optional nonempty source name from `pass.recipient.name`; present or absent together with the ID. |

The Event model validates these fields before import. SQLite also checks
nonnegative duration, positive recipient IDs, paired recipient nullability,
and that a recipient is attached only to a Pass. The loader reconstructs the
same optional fields and the event evidence JSON includes them. A named
recipient is the intended target of a pass, not proof that it arrived; a
recorded Incomplete Pass retains that name without transferring possession.
Missing source metadata is not replaced by playback estimates in the database.

Example evidence lookup:

~~~sql
SELECT event_index, type_name, team_name, possession_team_name,
       start_x, start_y, end_x, end_y, duration_ms,
       recipient_id, recipient_name, raw_event_id
FROM events
WHERE match_id = 3869685 AND period = 1 AND possession = 18
ORDER BY event_index;
~~~

## Rebuild and failure behavior

The database loader and query team-catalog reader reject schema 1 (or another
unsupported version) with a message to rebuild. There is no in-place migration
for the generated local database. Recreate it with the same pinned inputs:

~~~bash
uv run python -m football_sequence_search.cli build --manifest data/manifests/dev.json --db data/processed/dev.sqlite
~~~

This rebuild is also how another developer obtains the new replay columns;
the generated SQLite file remains ignored by Git. The manifest format itself
remains version 1 and is distinct from SQLite schema version 2.

Every invocation creates a new temporary SQLite file in the destination
directory. It checks source counts, database counts, foreign keys, and SQLite
integrity before atomically replacing the requested `.sqlite` path. Repeating
the command builds from the pinned source again, so records cannot accumulate.
An invalid checksum, malformed JSON/event, or duplicate event key stops the
build and leaves the previous published database unchanged. The command shows
the source file and event index/UUID when an event conversion fails.

The successful report includes input, imported, skipped, and failed counts per
match, plus retained conditions such as missing positions and timestamp
regressions. Errors that stop a build are printed to stderr; they do not
overwrite an earlier successful report. In the eight-match development set,
31,378 of 31,378 events are imported, with zero skipped and zero failed.
