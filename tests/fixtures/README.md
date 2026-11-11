# Source-derived event fixture

`3869685_indices_324_327.json` contains the four unmodified event objects at indices 324–327 from [StatsBomb Open Data match 3869685](https://github.com/hudl/open-data/blob/4b73468fc5b0f1950f9f66fada70ad3a4f9327cb/data/events/3869685.json). The source commit is `4b73468fc5b0f1950f9f66fada70ad3a4f9327cb`. The complete match file is downloaded through `data/manifests/dev.json`; this small extract keeps the semantic regression test runnable without downloading the dataset.

`3869685_timestamp_regressions.json` contains the unmodified events at indices 3437, 3438, 3974, and 3975 from the same match and source commit. It preserves two timestamp regressions within their respective periods.
