# Source-derived event fixture

`3869685_indices_324_327.json` contains the four unmodified event objects at indices 324–327 from [StatsBomb Open Data match 3869685](https://github.com/hudl/open-data/blob/4b73468fc5b0f1950f9f66fada70ad3a4f9327cb/data/events/3869685.json). The source commit is `4b73468fc5b0f1950f9f66fada70ad3a4f9327cb`. The complete match file is downloaded through `data/manifests/dev.json`; this small extract keeps the semantic regression test runnable without downloading the dataset.

`3869685_timestamp_regressions.json` contains the unmodified events at indices 3437, 3438, 3974, and 3975 from the same match and source commit. It preserves two timestamp regressions within their respective periods.

`3869685_shot_192.json` is a field excerpt from event 192 of the same match. It retains the source ID, time, teams, location, and shot endpoint/outcome needed to test the three-coordinate shot endpoint. `3869685_match.json` is a field excerpt from [`data/matches/43/106.json`](https://github.com/hudl/open-data/blob/4b73468fc5b0f1950f9f66fada70ad3a4f9327cb/data/matches/43/106.json), retaining the final's IDs, date, stage, teams, and score. Both excerpts preserve the selected source values but omit unrelated fields; unlike the two event fixtures above, they are not complete raw records.

`3869685_goalkeeper_193.json` is another field excerpt from the final. It tests the source's `goalkeeper` detail key for a `Goal Keeper` event, including its explicit outcome.
