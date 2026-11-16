# Data contract: pinned StatsBomb event data

This is the shared input contract for the database import, sequence matcher,
static pitch view, and event replay. It applies to the files listed in
[`data/manifests/dev.json`](../data/manifests/dev.json), pinned to StatsBomb Open
Data commit `4b73468fc5b0f1950f9f66fada70ad3a4f9327cb`. The source layout is
described in the [upstream README](https://github.com/hudl/open-data/blob/4b73468fc5b0f1950f9f66fada70ad3a4f9327cb/README.md).
The [data audit](../reports/data_audit.md) records what was observed in all
eight selected matches. The converter accepts a single verified JSON record;
the [SQLite builder](../src/football_sequence_search/storage.py) verifies the
manifest and every file hash before conversion and publication.
The accepted search fields and project-defined pitch bands are specified
separately in the [query contract](query_contract.md).

## Canonical objects and field mapping

[`domain.py`](../src/football_sequence_search/domain.py) defines immutable
`Match`, `Event`, `EventTime`, `PitchPoint`, and `OfficialPossession` objects.
[`normalize.py`](../src/football_sequence_search/normalize.py) maps one raw match
or event to these objects. `source_path` is the manifest-relative path so a
result can be traced back to the verified source file. No synthetic event ID or
coordinate is created.

| Canonical field | StatsBomb source | Meaning and handling |
|---|---|---|
| `Match.match_id`, `competition_id`, `season_id` | match metadata `match_id`, `competition.competition_id`, `season.season_id` | Positive IDs; the match metadata source is `data/matches/<competition>/<season>.json`. |
| `Match.match_date`, `stage_name`, home/away team ID and name, scores | match metadata `match_date`, `competition_stage.name`, `home_team.*`, `away_team.*`, `home_score`, `away_score` | Date is parsed as a calendar date; team IDs must differ. |
| `Event.match_id`, `source_path` | event file name and manifest path | The raw event does not have to contain `match_id`; any supplied value must agree with the file name. |
| `raw_event_id`, `index`, `period` | `id`, `index`, `period` | Preserve the upstream UUID and positive integer order/period values. `index` is the ordering key. |
| `timestamp` | `timestamp` | Preserve `HH:MM:SS.mmm` and derive exact integer milliseconds within its period. |
| `type_id`, `type_name` | `type.id`, `type.name` | Preserve the source event type; a `Pass` event does not by itself mean a completed pass. |
| `team_id`, `team_name` | `team.id`, `team.name` | The team that **actually performed** this event. Search steps filter on this team. |
| `possession`, `possession_team_id`, `possession_team_name` | `possession`, `possession_team.id`, `possession_team.name` | Preserve the upstream official label and its starting team; do not substitute it for `team`. |
| `player_id`, `player_name` | `player.id`, `player.name` | Both are `None` when the event has no player. |
| `start_location` | `location` | `PitchPoint(x, y)` or `None`; never invent a point. |
| `end_location` | `pass.end_location`, `carry.end_location`, `shot.end_location` | `PitchPoint(x, y[, height])` or `None`; other event types have no canonical end point in this version. |
| `outcome_id`, `outcome_name` | the event's nested action `outcome.id/name`, if supplied | Preserve the explicit outcome; `None` means the source omitted it, not an inferred success. |
| `duration_ms` | event-level `duration`, in seconds | Optional nonnegative integer milliseconds, converted with `Decimal(str(value)) × 1000` and `ROUND_HALF_UP`; missing stays `None`, and a recorded zero stays `0`. |
| `recipient_id`, `recipient_name` | `pass.recipient.id/name` | Optional pair for Pass events only. Preserve the intended recipient; it does not prove receipt, completion, possession, or a previously known player position. |

The source uses `goalkeeper` for the `Goal Keeper` event's detail object;
the converter handles this exception explicitly so its outcome is retained.

`normalize_match(raw, source_path=...)` and
`normalize_event(raw, match_id=..., source_path=...)` are deterministic: the
same input yields equal immutable objects. They do not reorder, drop, or mutate
raw records. The full JSON remains available in the pinned raw file for fields
outside this first canonical model (for example, shot freeze frames).

## Replay metadata in schema 2

An event's source `duration` must be a finite, nonnegative JSON number; boolean,
text, negative, and non-finite values are contract errors. Conversion rounds
half milliseconds upward deterministically: `0.0005` seconds becomes `1` ms,
`1.2345` becomes `1235` ms, and an explicit `0` remains `0`. Missing or null
duration remains `None`; the converter does not substitute an animation
fallback into the source event. Any illustrative playback duration or reading
hold is recorded separately by the replay layer.

`recipient_id` and `recipient_name` are both present or both absent. A present
ID must be a positive integer and its name nonempty text. The normalizer reads
this identity only from Pass events. An Incomplete Pass can still name an
intended recipient, so the replay must use a later actual receipt or Carry
event to establish the observed receiver or carrier. It must not automatically
give the ball to the intended recipient.

`Event.duration_ms` describes one source action. It is separate from
`SearchResult.duration_ms`, the first-to-last matched timestamp difference,
and from query `max_duration_ms`, which still checks that timestamp span.
Adding replay metadata does not change the action/region/order predicates.
The loader and event JSON export retain all three new fields.

These fields require database schema version 2. An older database is rejected
with an instruction to rebuild from the existing pinned raw files:

~~~bash
uv run python -m football_sequence_search.cli build --manifest data/manifests/dev.json --db data/processed/dev.sqlite
~~~

## Order, grouping, and search eligibility

- An official group key is `(match_id, period, possession)`. `OfficialPossession`
  checks that all its events share this key and stores them sorted by `index`.
  Duplicate indices or event UUIDs within a group are errors.
- The group's `actual_team_ids` may contain both teams. The upstream
  [event specification](https://github.com/hudl/open-data/blob/4b73468fc5b0f1950f9f66fada70ad3a4f9327cb/doc/Open%20Data%20Events%20v4.0.0.pdf)
  describes `possession_team` as the team that started the possession, so the
  label does not prove uninterrupted control. In match `3869685`, indices
  `324–327` all have `possession=18`, while the last two are France events and
  `possession_team` remains Argentina.
- `index` determines sequence order even if multiple events share one
  timestamp or a timestamp moves backward. The audit found two backward
  timestamps in the final. Duration checks use integer milliseconds only
  within the same period; a time-regressing candidate chain cannot satisfy a
  bounded duration query. This check covers every source event in the matched
  span, including unmatched/opponent events. Without a duration bound, index
  order remains valid and the response labels an anomalous duration as unknown.
- Period `5` is retained as source evidence but `eligible_for_ordinary_attack`
  is false. The first ordinary-attack matcher uses periods `1–4`.

## Coordinates and spatial eligibility

StatsBomb event locations use the **executing team's** attacking perspective:
`x=120` is its opponent's goal line. The [upstream coordinate clarification](https://github.com/hudl/open-data/issues/7)
explains this. `PitchPoint.in_pitch` checks inclusive `0 ≤ x ≤ 120` and
`0 ≤ y ≤ 80`. It does not change the stored values. Coordinates from opposing
teams must be put into a common perspective before a diagram overlays them as
one physical trajectory.

`location` and applicable action endpoints may be absent. A missing point is
stored as `None`, cannot satisfy a spatial filter, and cannot produce a plotted
point or arrow. A finite but out-of-bounds point remains stored for evidence
and audit, but also fails spatial eligibility. A malformed coordinate array
(wrong length, non-numeric, boolean, or non-finite value) is a contract error.
Only `shot.end_location` may contain a third height value; the 2D diagram
uses its `xy` projection and retains the height in the object. We never clamp
or impute coordinates.

## Error and reporting policy

| Condition | Conversion behavior | Build/report behavior |
|---|---|---|
| Missing source file, bad hash, invalid JSON | Source verification fails before conversion. | Stop the build; do not publish a partial database. |
| Missing/malformed required ID, type, team, possession, period, timestamp, match metadata, or malformed coordinate value | Raise `DataContractError` with the field or record context. | Stop the build and report the source file and event index/ID. |
| Malformed duration or Pass recipient identity | Raise `DataContractError`; do not guess a duration or recipient. | Stop the build with source file/event context; keep any earlier published database intact. |
| Missing player, outcome, start point, or applicable endpoint | Retain the event with the corresponding optional field as `None`. | Count missing player/point fields; an omitted outcome is normal for many event types and is not labeled a data error. The audit reports 310 missing starts and no missing Pass/Carry/Shot endpoints in this sample. |
| Missing duration or Pass recipient | Retain `None` for duration or the absent recipient pair; recorded zero duration stays zero. | Preserve the event. These optional metadata absences are not added to the existing missing-player/point audit counts. |
| Finite point outside pitch bounds | Retain its exact values; `in_pitch=False`. | Count it and exclude it from spatial filters and plotting. |
| Period 5 or backward timestamp | Retain the original record and ordering. | Count it; exclude period 5 from ordinary-attack search and reject time-regressing bounded chains. |
| Duplicate event UUID or index in a match/group | Group construction or database constraints fail. | Stop the build rather than silently deduplicating. |

No record is skipped by the converter. The importer counts input, imported,
skipped, failed, and retained conditions per match in the
[import report](../reports/import_report.md). Its totals reconcile with the
[source audit](../reports/data_audit.json). A file that fails the contract
raises a contextual error and cannot replace an existing database.

## Regression evidence

The [test fixtures](../tests/fixtures/README.md) include the real mixed-team
group, two timestamp regressions, a shot with a three-coordinate endpoint,
a goalkeeper outcome, and the final's match metadata. Tests check team identity, index ordering,
missing/out-of-bounds points, period 5, malformed required fields, and source
provenance. The complete eight-match development sample was converted and
imported: 8 matches and 31,378 events; 310 events had no start point, no
Pass/Carry/Shot endpoint was missing, and 48 events belonged to period 5.
