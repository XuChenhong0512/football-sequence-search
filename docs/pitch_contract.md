# Static pitch diagrams

After building the pinned development database, draw one result from the same
query used by the search command:

~~~bash
uv run python -m football_sequence_search.cli plot --engine index --query examples/query.json --db data/processed/dev.sqlite --result 1 --output data/processed/plots/example.png
~~~

`--result` is a **1-based position** in the stable, ordered search response,
not an event index. It defaults to 1. Both `scan` and `index` are supported;
the default remains `scan`. The command reports the selected match, period,
official possession, target team, and matched event indices, then writes:

- The requested PNG, with a 120 by 80 equal-aspect pitch, numbered actions,
  time/player/index details, outcomes, evidence-span counts, and notices.
- An adjacent JSON file with the same basename. It contains the full original
  `SearchResult`, source commit/hashes/UUIDs, all intervening events, plot
  coordinates, omitted-point notices, and the stated limits of the diagram.

Zero hits and invalid result numbers return an error with exit code 2 before
creating images. The PNG and JSON may not overwrite the input query/database,
or files under `data/raw` and `data/manifests` relative to the repository root.
Local bulk output belongs under ignored `data/processed/plots/`; three small,
reviewed examples are committed in [examples/figures](../examples/figures).

## Source coordinates and geometry

`source_to_plot(PitchPoint)` applies `(x, y) -> (x, 80 - y)`. The Matplotlib
axes use x=0–120 and y=0–80, with one unit having the same displayed size on
both axes. Thus source y=0 is at the top (the executing team's left), source
y=80 is at the bottom, and attack is toward increasing x. No coordinates are
changed in the source event. A Shot endpoint's third height coordinate stays
in the evidence, while the diagram projects only x/y.

Only matched Pass/Carry/Shot actions performed by the target team are plotted.
Each action has a start circle and end cross where the source provides valid
points. An arrow is drawn only when both recorded points are in bounds and
different, with no endpoint shortening. A same-location action has points
and a notice, rather than an invented directional arrow. Number labels may
move in display space to remain legible; the underlying action points do not.

There are **no lines between separate events**. An action arrow represents
recorded displacement, not exact ball/player travel between frames. Pass
arrows do not imply successful completion: an explicit outcome such as
`Incomplete` appears in the action details and notices. The displayed event
span is the first-to-last event timestamp difference, not the travel time
of a shot or pass.

## Missing positions and opponent events

Missing and out-of-bounds points stay in source evidence but are not plotted,
clamped, or replaced. A surviving start/end point can be shown alone; its
marker and the source details distinguish which endpoint it is. No arrow is
drawn without both valid points. Notices appear beside/below the diagram
and in JSON; long notice lists are summarized visually and preserved in full
in the JSON file. A result can produce an empty pitch with notices when all
selected positions are unavailable.

Opponent and unmatched actions remain in `source_result.span_events`, not on
the pitch. Opponents use their own attacking coordinate perspective; this
version does not overlay them onto the target team's frame. The diagram
labels the span's opponent count and states that an official group is a search
boundary, not proof of uninterrupted control.

## API and rendering

`prepare_pitch(result)` returns an immutable `PitchDiagram` with source events,
exact transformed points, an arrow flag per action, and notices. It rejects
mixed target teams, unsupported action types, non-increasing/reused matched
indices, or matched events that disagree with the original span evidence.

`draw_pitch(diagram)` returns a Matplotlib `Figure` using the noninteractive Agg
canvas. The manual Streamlit workspace displays and exports PNG bytes from this
same figure on request. It does not call
`show()` or require a GUI. `write_pitch(diagram, output)` stages a PNG and JSON
before replacing either destination. Rendering/JSON-generation failures leave
existing outputs intact; the two final replacements are individually atomic,
not an atomic transaction across the pair. Temporary files are cleaned up.

See [pitch validation](../reports/pitch_validation.md) for inspected examples,
source identities, and limitations of the current data sample.
