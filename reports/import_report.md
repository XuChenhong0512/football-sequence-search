# Development database import

Source: [StatsBomb Open Data](https://github.com/hudl/open-data/tree/4b73468fc5b0f1950f9f66fada70ad3a4f9327cb) at commit `4b73468fc5b0f1950f9f66fada70ad3a4f9327cb`. File hashes are pinned in [the manifest](../data/manifests/dev.json).

Imported **31,378 of 31,378 events** from **8 matches** and 10 verified files. Skipped: 0; failed: 0.

| Match ID | Input | Imported | Skipped | Failed | Missing start | Missing endpoint | Period 5 | Timestamp regressions |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3857300 | 3,329 | 3,329 | 0 | 0 | 42 | 0 | 0 | 0 |
| 3857289 | 3,375 | 3,375 | 0 | 0 | 38 | 0 | 0 | 0 |
| 3857264 | 4,052 | 4,052 | 0 | 0 | 31 | 0 | 0 | 0 |
| 3869151 | 4,150 | 4,150 | 0 | 0 | 31 | 0 | 0 | 0 |
| 3869321 | 4,708 | 4,708 | 0 | 0 | 60 | 0 | 27 | 0 |
| 3869519 | 3,806 | 3,806 | 0 | 0 | 28 | 0 | 0 | 0 |
| 3869552 | 3,551 | 3,551 | 0 | 0 | 25 | 0 | 0 | 0 |
| 3869685 | 4,407 | 4,407 | 0 | 0 | 55 | 0 | 21 | 2 |

## Retained data-quality conditions

- `missing_start_location`: 310
- `missing_end_location`: 0
- `out_of_bounds_start`: 0
- `out_of_bounds_end`: 0
- `missing_player`: 169
- `period_5`: 48
- `timestamp_regressions`: 2

All source events remain in `events`; `ordinary_attack_events` is a view limited to periods 1–4. Missing and out-of-bounds points remain in the database and are not imputed. The database file is generated locally under `data/processed/` and is not committed.
