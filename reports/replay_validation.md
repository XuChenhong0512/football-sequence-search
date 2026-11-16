# Event replay validation

Validated on 2026-11-15 using the eight-match pinned development sample and database schema 2. Raw source files and generated SQLite remain local and ignored.

## Verified behavior

- Rebuilt all 31,378 events across eight matches with zero skipped/failed records. Action duration and intended recipient metadata survive normalization and storage; schema-1 readers give a rebuild instruction.
- Compared the schema-2 scan response with the previously saved schema-1 response for `examples/query.json`: all 56 results, their order, chains, source-span events, and existing evidence fields match. Only database schema version and the three new per-event metadata fields differ. No retrieval predicate or canonical-chain rule changed.
- The complete test suite passes: **246 pytest tests**. Its JavaScript wrapper runs **13 Node semantic cases**, which are included within one pytest item, not 13 extra pytest items. This run found and used the existing bundled Node v24.22.1; no JavaScript test was skipped.
- Replay-specific checks include missing/zero/positive duration, final-shot duration, intended versus observed receipt, background/opponent/unmatched events, geometry failures and shot z, source overlap/regression, deterministic identity/hash and seeking, pause/speed/clock behavior, safe HTML embedding, and schema-2 round trips. CLI integration tests compare complete scan/index timeline JSON and HTML and protect input paths.
- Built the distributable wheel offline and inspected it: all three packaged HTML/CSS/JS assets are included; local caches are absent.

Reproduce tests:

```bash
uv run pytest -q
```

For the JavaScript semantic suite, install Node 18+ or use the existing bundled runtime detected by `tests/test_replay_frontend.py`. It is a test dependency only; Python application users need no Node installation.

## Three real search results

| Case | Evidence | Observed result |
| --- | --- | --- |
| Poland–Argentina five-step | Match 3857264, period 1, possession 61, target 779; indices 1403/1405/1406/1408/1409 | Otamendi Pass → Mac Allister Carry/Pass → Álvarez Carry/Shot. Seven span events include two receipts; all recorded durations retained. Source span 7,864 ms; presentation 8,586 ms. |
| Argentina–France with opponent events | Match 3869685, period 2, possession 107, target 779; matched 2195/2204 | All ten source events retained, including French Pass 2196 and failed receipt 2197. Opponent segments hide objects and show an explicit coordinate-frame notice; incomplete pass outcome stays visible. Presentation 10,757 ms. |
| Single shot | Match 3869685, period 1, possession 14, target 779; index 192 | Source span between event starts is zero, but recorded action duration is 948 ms and the ball travels to its recorded endpoint. |

The [committed HTML/JSON examples](../examples/replays/README.md) contain exact source evidence and regeneration commands. Older static figure JSON records remain historical schema-1 artifacts; new exports include schema-2 metadata.

## Browser checks

Ran the actual Streamlit app in Chrome against the rebuilt local database:

- Confirmed ball/player drawing, five-step timeline, matched-step badges and separate source/presentation clocks.
- Played and paused mid-carry; the paused position stayed fixed. Previous/next, restart, direct event selection, range endpoints and 2× speed worked.
- Switched to the single-shot result while another result played: the new timeline initialized paused at zero, with its own event and 948 ms duration.
- Selected French Pass 2196: diagnostics showed ball hidden and zero player objects; source event and notice stayed visible.
- Seeked to the five-step end: presentation reached 8,586 ms and the final shot endpoint was visible.
- Fixed an observed integration issue: active-row `scrollIntoView` could move the page and dismiss Streamlit's open selector. Scrolling now changes only the internal event list. Retested switching through the selector during playback successfully.

![Five-step replay in the local Streamlit preview](replay_preview.jpg)

## Limits

These checks validate recorded-event presentation on the development sample. They do not validate continuous tracking, physical ball speeds, synchronized off-ball movement, a 22-player formation, the complete search UI, or a model parser. The player uses sequential presentation timing and explicit reading holds, not a simulation of every elapsed source millisecond.
