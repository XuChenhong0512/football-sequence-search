# Match search workspace contract

The Streamlit application in `app.py` provides question-first search for a
selected match, an event-based replay, and optional evidence and exports. The
main panel pairs the match selector with the question input. **Search** validates
the interpreted conditions and retrieves the real match sequences in one step.
Manual input and filter adjustments use the same validator, index, matcher,
result formatter, and renderers. [Natural-language setup](../README.md#ask-a-question-about-a-match)

## Dataset and match scope

The application opens the built catalog under `data/processed/catalog/` when
available. Its inventory covers 249 World Cup and Euro matches across ten
tournament years. **Match** searches metadata for the entire catalog by team,
edition, competition, date, or stage. Typing keeps the current match selected
until a result is chosen. **Browse matches** offers **Competition**, **Year**,
and **Team** filters. Historical World Cup editions with partial coverage display
**Selected matches**. A team selected here filters the fixture list. The query's
team field specifies the desired actor within the selected match.

The compact development workflow reads `data/processed/dev.sqlite`.
`FOOTBALL_DATABASE` selects a compatible standalone database. Loading uses
the repository's read-only, versioned snapshot. A loading error clears active
results and displays recovery commands.

`SearchWorkspace.matches` is a tuple ordered by match date, then match ID,
descending. The selector defaults to the latest available match. Every search
has exactly one selected match; the dataset's match inventory does not mean that
all of those matches are searched together.

`match_id` is a workspace scope argument, separate from the
`PatternQuery` schema. `SearchWorkspace.search(match_id, raw_query)` validates
the match ID, then passes the query through the shared validator using only the
selected match's two team IDs. Unknown/nonpositive IDs, noninteger IDs including
booleans, and teams outside that match receive English `QueryValidationError`
messages. Choosing **Either team** submits `team_id: null`: each returned
sequence still uses one actual executing team for all matched steps. It does
not combine one team's pass with another team's shot.

## Search controls

**Natural language** is the default under **Search options**. Three example
questions below the input use the current match's teams. Clicking a question
fills the input for editing. In offline mode, **More offline examples** offers
additional prewritten questions. In live mode, submitting a
question sends it to the configured parser. The app displays its clarification
or validation feedback when it cannot run the search.

Choose **Manual** under **Search options** to enter conditions directly. After
a question search, **Adjust filters** lets you revise the interpreted conditions.
**Apply filters** validates and searches locally.

The query controls support an ordered sequence of one to five steps. Each
step has an action, zone, and point, with optional player and shot outcome filters.

- **Action** can be Pass, Carry, Shot, or Pass or carry. Pass includes incomplete
  passes.
- **Zone** can be Any location, Left channel, Center channel, or Right channel.
- **Point** selects the Start or End of the action when a zone is selected.
  Any location normalizes both `zone` and `point` to `null`.
- **Player** selects the actor from this match's event records.
- **Shot outcome** selects a recorded result, such as Goal or Saved, for a Shot step.

Zones use the executing team's attacking coordinate view: left is
`0 ≤ y < 32`, center is `32 ≤ y < 48`, and right is `48 ≤ y ≤ 80`.
The point must have valid source geometry to satisfy a zone. See the shared
[query contract](query_contract.md) for the full validation rules.

The optional time limit is entered in seconds and converted to integer
milliseconds using decimal arithmetic and round-half-up. For example,
`1.2345` seconds becomes `1235` ms. Nonfinite or negative values are rejected.
An enabled limit of zero remains `0`, allowing only equal event-start
timestamps; disabling the limit submits `null`. The bound measures the time
between the first and last matched event starts, not an action's recorded
duration or the replay's presentation length. Every query sets
`same_official_possession: true`, including queries without a time limit.

## Matching and evidence

Scoping retains the selected match's original official groups and every event
inside them. Selecting a team never removes opponent events before matching
or evidence construction. Searches cover periods 1–4; penalty-shootout events
are excluded by the existing engine.

The index selects candidates. For exactly one Shot step, the shared retrieval
path returns each matching recorded shot, including same-team rebounds in the
same official group. Team and selected-point/zone predicates remain in force.
A one-event span satisfies every valid duration bound. This behavior applies to
manual input and validated natural-language conditions. Every other query
returns one deterministic canonical chain per matching official group and
target team, without enumerating every possible subsequence or applying a new
ranking.
An official `possession` group is a search boundary, not proof of uninterrupted
team control. See the [search contract](search_contract.md) for canonical
selection and timestamp-anomaly rules.

The evidence panel distinguishes matched steps from the full source span. A
span includes all original events between the first and last matched event
indices, including unmatched actions, incomplete passes, and opponent actions.
It does not include the entire official group outside those endpoints. Tables
retain event UUIDs, source timestamps, teams, players, outcomes, geometry, and
match reasons. Missing positions remain missing; they are not reconstructed.

## Summary semantics

`WorkspaceSearch` contains the selected `match`, validated `query`, search
`response`, and immutable `summary`. The summary covers the whole submitted
query within the selected match, not only the currently selected result.

| Field | Meaning |
| --- | --- |
| `result_count` | Matching recorded shots for a single Shot step. Canonical group/team sequences for other queries. |
| `searched_match_count` | Match coverage, retained even when no result matches. |
| `searched_group_count` | Official groups in periods 1–4 searched within that match, before candidate filtering. |
| `matched_step_count` | Sum of matched steps across returned results. |
| `span_event_count` | Sum of full-span event appearances across returned results; overlaps count again. |
| `unique_span_event_count` | Distinct `(match_id, event index)` pairs across all returned spans. |
| `period_counts` | Returned result counts for each period 1–4, including zero entries. |

`period_counts` is an immutable tuple of pairs in Python; `summary.to_dict()`
turns it into a dictionary. JSON serialization represents its period keys as
strings. Zero hits is a successful search: result/event totals are zero while
search coverage remains available. Unique span events are not a count of
players, frames, or all events in the match.

The visible results table is the all-result listing. **Search summary** keeps
the query-wide period counts, search coverage, and distinct source-event count.

## Selectable results table

A successful search with matches displays a selectable results table above the
replay. The first row is selected by default. Selecting another row updates
the replay, source details, and exports locally. Rows initially follow the
search engine's result order. A single Shot step shows **matching shots** in the
count heading and uses **Shot** as the first column label. Other queries use
**matching sequences** and **Sequence**.

| Column | Display meaning |
| --- | --- |
| **Sequence** / **Shot** | One-based position in the submitted query's ordered results. **Shot** is used for a single Shot step. |
| **Match time** | Nominal period start plus the first matched event's recorded elapsed time, accompanied by the period label. Nominal starts are 0, 45, 90, and 105 minutes for periods 1–4. |
| **Players** | Source names of matched-action actors, deduplicated in first-appearance order. |
| **Shot outcome** | Recorded outcomes of matched shots in sequence order. **No shot** denotes a sequence without a matched shot. **Not recorded** indicates a missing source outcome for a matched shot. |
| **Team** | The actual target team that performed the matched actions. |
| **Actions** | The matched source action types in sequence order. |

## Drafts, active results, and selection

Typing in the question form preserves the last submitted results and their
applied conditions. **Search** submits the question. **Search sequences**
submits the manual form, and **Apply filters** submits revised conditions.
Each submission replaces the active result.

Changing the selected match or input mode clears the active search, selected
result, and static-diagram toggle. A changed database snapshot also clears
them. In manual mode, changing the step count or time-limit toggle also clears
the active search. Submission clears the old result state before validation. A failed
submission displays feedback. Successful searches with zero hits show the
applied conditions and summary.

Table selection maps the chosen row to `SearchResult.result_key`, the stable
`(match_id, period, official possession, target team_id, first event index)`
key. Separate shots in one official group therefore select separate evidence
and replays. `SearchResult.key` remains the four-field group/team key. Replay
component keys include the timeline hash, separating timelines when the selected
result or its evidence changes. A new query resets selection to its first row.

## Caching and session boundaries

The workspace cache tracks the resolved database path, `(mtime_ns, file size,
inode)`, and the in-process identities of the workspace and pitch point classes.
Replacing the database clears the search. When Streamlit reloads the code for
the same database, it rebuilds the typed events and indexes, then reruns the
already submitted conditions locally. The selected sequence stays selected if
its result key still exists. Ordinary widget interactions reuse the current
snapshot. The database's source commit and hashes identify the underlying data.

The catalog opens each tournament database for metadata at startup. On search,
it loads the selected match's searchable events through SQLite and builds its
index. A bounded cache reuses recent match workspaces. A lock coordinates
cache access across sessions. Draft inputs, active results, and result selection
belong to each session.

Static PNGs are generated only when **Show static pitch diagram** is enabled.
The data cache retains up to 32 images, keyed by the replay timeline hash that
covers the complete evidence and dataset version. The result argument is
excluded from Streamlit hashing; the hash is the image cache identity. Cached
PNG bytes serve both the display and download button.

## Review and exports

Each successful search displays the result count. If it finds sequences, the
page displays the selectable results table and the first result's event
timeline. Selecting a row changes which result is reviewed.
**Evidence and exports** contains the source evidence and downloads.
The optional static plot draws recorded matched-action endpoints
and individual action arrows, without connecting separate events. Opponent
events remain in evidence rather than being overlaid in the target team's
coordinate frame.

- **Export replay HTML** downloads a standalone player for the selected
  timeline, including its source result and provenance.
- **Download evidence JSON** includes the selected match ID, submitted
  normalized query, query-wide summary, selected full result, replay timeline,
  and static-diagram metadata. The result retains its source commit, manifest,
  relevant source paths/hashes, event UUIDs, and intervening source events.
- **Download static PNG** exports the same image currently displayed. The
  accompanying evidence JSON carries the machine-readable provenance.

File names identify the match, period, official group, and target team.
Single-shot filenames also append the matched event index, for example
`replay-3869685-4-228-779-4070.html`; evidence JSON and static PNG downloads use
the same identifier fields. Other query filenames retain their existing form.
These downloads represent one selected result. The summary covers all
results from that submitted query. The UI also exposes all-result overview
rows in the visible results table and separate tabs for matched steps,
full-span events, the submitted query, and selected-result JSON.

## Current limits

This is event-based analysis, not continuous tracking, video, a reconstructed
22-player formation, or proof of uninterrupted possession. Replay movement is
presentation interpolation between recorded endpoints; source gaps and
unsupported/opponent events retain the existing replay notices and transitions.
The static plot and replay do not invent missing player positions.

Both inputs run an exact structured search confined to an official group
within one match. The manual form works independently of model configuration.
The language input can propose or request clarification about the same
conditions. Only the local search engine supplies event evidence.
