# Development data audit

Source: [StatsBomb Open Data](https://github.com/hudl/open-data/tree/4b73468fc5b0f1950f9f66fada70ad3a4f9327cb) at commit `4b73468fc5b0f1950f9f66fada70ad3a4f9327cb`. Input file hashes are pinned in [the manifest](../data/manifests/dev.json).

This sample contains **8 selected matches** from 64 listed matches in the season, **31,378 events**, and 26,872,964 source JSON bytes. It is a development sample, not a complete-season analysis.

Selection: All seven Argentina matches at the 2022 FIFA World Cup plus France vs Morocco semifinal. The Argentina vs France final contains the known mixed-team possession example.

## Per-match checks

| Match | Date | Teams | Events | Periods | Pass / Carry / Shot | Official groups | Mixed-team groups | Team ≠ possession_team | Missing location | Timestamp regressions |
|---|---|---|---:|---|---:|---:|---:|---:|---:|---:|
| 3857300 | 2022-11-22 | Argentina–Saudi Arabia | 3,329 | 1:1687, 2:1642 | 932 / 755 / 18 | 162 | 141 | 595 | 42 | 0 |
| 3857289 | 2022-11-26 | Argentina–Mexico | 3,375 | 1:1619, 2:1756 | 970 / 748 / 9 | 157 | 141 | 575 | 38 | 0 |
| 3857264 | 2022-11-30 | Poland–Argentina | 4,052 | 1:1809, 2:2243 | 1246 / 1015 / 28 | 133 | 115 | 479 | 31 | 0 |
| 3869151 | 2022-12-03 | Argentina–Australia | 4,150 | 1:2157, 2:1993 | 1206 / 966 / 19 | 158 | 138 | 658 | 31 | 0 |
| 3869321 | 2022-12-09 | Netherlands–Argentina | 4,708 | 1:1903, 2:1698, 3:562, 4:518, 5:27 | 1331 / 1044 / 31 | 234 | 203 | 807 | 60 | 0 |
| 3869519 | 2022-12-13 | Argentina–Croatia | 3,806 | 1:1965, 2:1841 | 1080 / 925 / 21 | 185 | 148 | 596 | 28 | 0 |
| 3869552 | 2022-12-14 | France–Morocco | 3,551 | 1:1740, 2:1811 | 1002 / 814 / 27 | 151 | 135 | 613 | 25 | 0 |
| 3869685 | 2022-12-18 | Argentina–France | 4,407 | 1:1751, 2:1689, 3:537, 4:409, 5:21 | 1263 / 940 / 38 | 259 | 212 | 845 | 55 | 2 |

The official [event specification](https://github.com/hudl/open-data/blob/4b73468fc5b0f1950f9f66fada70ad3a4f9327cb/doc/Open%20Data%20Events%20v4.0.0.pdf) defines `index` as event order and describes `possession_team` as the team that started the possession; opposition events may carry that label. The code will use the actual event `team` when testing which team executed a search step.

## Known mixed-team sequence

In match 3869685, events 324–327 all have official possession 18:

| Index | Time | Action | Event team | possession_team |
|---:|---|---|---|---|
| 324 | 00:07:25.776 | Pass | Argentina | Argentina |
| 325 | 00:07:26.358 | Ball Receipt* | Argentina | Argentina |
| 326 | 00:07:26.358 | Interception | France | Argentina |
| 327 | 00:07:26.358 | Carry | France | Argentina |

France's interception and carry are recorded inside a group labeled Argentina. The group is useful as a search boundary but does not prove continuous Argentina control or that every event belongs to Argentina.

## Data-quality findings and handling rules

- Raw event IDs and indices are unique in every selected match. No record was removed by this audit.
- Missing event locations are retained for the evidence timeline; a missing point cannot satisfy a spatial filter or appear as a plotted point.
- Pass, carry, and shot endpoints were present in this sample. Shot endpoints may include a third height coordinate; the 2D view will use only x and y.
- No selected start or end point lies outside the 0–120 by 0–80 pitch bounds. Future out-of-bounds points will be retained and reported, not silently clamped into a zone.
- Period 5 occurs in matches 3869321 and 3869685. These penalty-shootout events remain in storage but are excluded from the first ordinary-attack search.
- Event order comes from `index`. Two Ball Receipt* events in the final have timestamps that move backward within their period; the time-window matcher must not assume timestamps are always monotonic.

### Timestamp regressions observed

| Match | Period | Previous index / time | Current index / time | Current action |
|---:|---:|---|---|---|
| 3869685 | 2 | 3437 / 00:53:35.867 | 3438 / 00:00:00.275 | Ball Receipt* |
| 3869685 | 3 | 3974 / 00:16:02.515 | 3975 / 00:00:00.620 | Ball Receipt* |

Full type distributions, missing endpoints, duplicate counts, and other checks are in [data_audit.json](data_audit.json). The raw JSON is downloaded locally from the pinned upstream commit and is not committed to this repository.
