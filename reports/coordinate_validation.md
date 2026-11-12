# Coordinate validation on the pinned development set

Scope: the eight matches and 31,378 imported events in
[`data/manifests/dev.json`](../data/manifests/dev.json), using the local
`data/processed/dev.sqlite` rebuilt from that manifest. The first ordinary
attack view contains 31,330 events in periods 1–4; period 5 contributes 48
retained events but is excluded from this check. The source version and
file hashes are recorded in the [import report](import_report.md).

The [StatsBomb coordinate clarification](https://github.com/hudl/open-data/issues/7)
establishes that each event uses its executing team's attacking perspective.
The [StatsBomb pitch guide](https://blogarchive.statsbomb.com/articles/soccer/doing-more-with-statsbomb-data-in-r/)
gives the 0–120 × 0–80 bounds and y=0 on that team's left. The counts below
check that our selected data and parser are compatible with the project's
[query bands](../docs/query_contract.md#spatial-convention); they do not by
themselves establish a physical orientation shared by both teams.

| Action | Point | Events | Missing | Out of bounds | Left `y<32` | Center `32≤y<48` | Right `y≥48` | Observed x | Observed y |
|---|---|---:|---:|---:|---:|---:|---:|---|---|
| Pass | start | 9,030 | 0 | 0 | 3,429 | 1,727 | 3,874 | 1.7–120.0 | 0.1–80.0 |
| Pass | end | 9,030 | 0 | 0 | 3,436 | 1,723 | 3,871 | 1.0–120.0 | 0.1–80.0 |
| Carry | start | 7,207 | 0 | 0 | 2,785 | 1,279 | 3,143 | 1.7–118.8 | 0.1–80.0 |
| Carry | end | 7,207 | 0 | 0 | 2,781 | 1,266 | 3,160 | 1.7–119.1 | 0.1–79.8 |
| Shot | start | 173 | 0 | 0 | 42 | 97 | 34 | 82.3–119.6 | 20.1–79.2 |
| Shot | end | 173 | 0 | 0 | 13 | 148 | 12 | 95.0–120.0 | 24.6–80.0 |

All three action types have recorded start and end points in this sample.
That is an observed property, not a guarantee for later data. The full audit
found 310 missing starts among other event types. `zones.py` therefore still
returns no zone for missing or out-of-bounds points. There are 29 action starts
exactly at y=32 and 11 exactly at y=48; their endpoints have 30 and 11 such
values. Boundary assignments are meaningful and covered by tests.

Two source-derived checks:

- Match `3857264`, period 1, possession 20: Argentina Carry `index=356`
  begins at `(92.6, 49.0)`, in our right band. Argentina Shot `index=357`
  begins at `(94.3, 40.5)` 956 ms later. This is a concrete positive candidate
  for the [example query](../examples/query.json) once search is implemented.
- Match `3869685`, period 1, possession 18: Argentina Pass `index=324`
  starts at `(88.0, 23.9)` while France Interception `index=326` starts at
  `(26.4, 59.8)` under the same official possession label. Their points are
  stored in each event team's view; this label does not make them a single
  physical trajectory or prove Argentina maintained control.

To reproduce the distribution, group `ordinary_attack_events` by `type_name`
for Pass, Carry, and Shot. For each of `start_x/start_y` and `end_x/end_y`,
count SQL `NULL`, coordinates outside inclusive x=0–120/y=0–80, and the
three mutually exclusive y ranges in the table. The sums of the three bands
equal the event totals for these action types in this selected sample.

For example, the start-point counts can be checked with this read-only query;
substitute `end_x/end_y` for the endpoint table:

~~~sql
SELECT type_name,
       COUNT(*) AS events,
       SUM(start_x IS NULL) AS missing,
       SUM(start_x < 0 OR start_x > 120 OR start_y < 0 OR start_y > 80) AS out_of_bounds,
       SUM(start_x BETWEEN 0 AND 120 AND start_y >= 0 AND start_y < 32) AS left_count,
       SUM(start_x BETWEEN 0 AND 120 AND start_y >= 32 AND start_y < 48) AS center_count,
       SUM(start_x BETWEEN 0 AND 120 AND start_y >= 48 AND start_y <= 80) AS right_count
FROM ordinary_attack_events
WHERE type_name IN ('Pass', 'Carry', 'Shot')
GROUP BY type_name
ORDER BY type_name;
~~~
