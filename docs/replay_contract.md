# Event replay contract

The replay is a presentation of a `SearchResult`'s recorded events. It does not reconstruct continuous player tracking or prove uninterrupted possession. The search and static-pitch contracts remain unchanged.

## Input and output

`build_replay(result) -> ReplayTimeline` consumes the complete `span_events`, including unmatched and opposing-team events. It validates one ordinary-attack official group, strictly increasing indices, one to five ordered matched steps, actual target team, and agreement between matched and span events. It never selects a different search chain.

The immutable timeline returns fresh dictionaries via `to_dict()`. Replay schema 1 is separate from database schema 2. The payload includes the complete source result and dataset provenance, a deterministic timeline hash, player identities/colors, source span, playback duration, notices, and one segment per source event. Segments retain UUID, index, team, player, intended recipient, raw timestamp, normalized duration, outcome, matched-step number, and presentation timing.

## Geometry and identities

- SVG uses source coordinates directly: x increases toward the target team's opponent goal at 120; y=0 appears at the top. Unlike the Matplotlib renderer, SVG needs no `80-y` conversion. The pitch is 120×80 with equal aspect ratio.
- A target-team Pass, Carry, or Shot with both valid points becomes a motion segment. Shot z is retained in source evidence but only x/y are drawn. Missing and outside-pitch geometry is never clamped or fabricated.
- Pass/Shot: the actor stays at the recorded start while the ball interpolates between endpoints. Carry: the actor and ball interpolate together. Interpolation is linear; it does not estimate real speed variations or shot height.
- Player color is deterministic from source ID. Players appear only after an observed action or successful Ball Receipt event. Older positions fade and are explicitly labeled last known; they are not current positions of off-ball players.
- `pass.recipient` is an intended recipient. It never creates a receiver position or confirms successful possession. A valid target-team Ball Receipt without a failure outcome can supply an observed receipt position. Carry supplies its actor's movement independently.
- Paths are separate recorded action segments. No connector is drawn across the space between separate actions. Earlier paths remain faded history even across a jump; moving objects reset.

## Two clocks

Source timestamps and source durations are retained unchanged after normalization. Playback follows source **index** order on a separate sequential presentation clock:

| Source event | Presentation |
| --- | --- |
| Valid motion, positive recorded duration | Use the entire normalized duration, including the final shot |
| Valid motion, missing duration | Labeled estimated 1,000 ms motion |
| Valid motion, source duration zero | Instant endpoint, then separately labeled 200 ms reading hold |
| Receipt, background cue, unsupported/opponent event | 200 ms event cue/transition |

The three configurable reading/fallback durations must be integers from 1 to 60,000 ms. A total above JavaScript's safe integer range is rejected. Presentation duration is not the source span between first and last event starts. Reading holds and sequential treatment of overlapping events can make it longer; long source gaps are not played as invented movement.

Timestamp regression, source intervals overlapping by more than 1 ms, gaps over 1,000 ms from the latest preceding recorded end, and discontinuous ball endpoints receive explicit notices. Overlap never truncates a recorded action. Gaps/regression/discontinuous points reset known objects before the next event. Background cues supply no trajectory; absent a reset they may hold a faded last-known ball.

Opponent ball actions use a jump segment and hide moving objects, because coordinates are relative to the executing team and this renderer does not overlay both teams. Unsupported target actions or missing/outside required points also jump. All remain selectable evidence rows. No source event is dropped to suggest a clean attack.

## Player controls and lifecycle

The shared SVG component supports play/pause, restart, previous/next source event, event-row selection, range seeking, and 0.5×/1×/2× speed. Seeking or selecting an event pauses. Playing at the end restarts. Changing speed preserves current position; the end stops playback.

Every frame is a pure function of the timeline and requested time, rebuilding state from the prefix. Backward and direct seeking therefore reproduce the same ball, players and paths as forward playback. This favors reproducibility over optimization for very long sequences. Time reconstruction is O(k), with at most k paths/players for k preceding events. DOM rendering also rebuilds these small SVG groups each frame.

Each mount owns its clock, animation callback and abortable event listeners. Cleanup cancels its callback and listeners; a disposed guard prevents stale drawing. Timeline hashes distinguish Streamlit results. Active event scrolling moves only the event list, so it does not scroll the containing page or dismiss its result selector.

## Entry points and exports

- `render_replay(timeline_dict, key=...)`: lazy Streamlit v2 component with packaged HTML/CSS/JS assets.
- `replay --engine scan|index --query ... --db ... --result N --output FILE.html`: same validated search pipeline, 1-based result selection, exports self-contained HTML and same-basename JSON. No result or invalid selection fails before writing. Input query/database and project raw/manifest paths are protected from overwrite.
- HTML and JSON are staged before individual file replacements. Each replacement is atomic; the pair is not one atomic transaction.
- Names/notices enter the DOM through `textContent`. Embedded JSON escapes `<`, `>` and `&`; a source string cannot close the data script. No CDN, model call, or external asset is required by the exported player.
- `app.py` uses a manual single-match query builder, result selection, statistics, and source evidence. Each selected search result uses this same replay builder and renderer. Natural-language parsing remains subsequent work. See the [manual workspace contract](manual_ui_contract.md).

See [real validation and reproduction](../reports/replay_validation.md).
