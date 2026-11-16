# Touchline workspace review

Reviewed on 2026-11-16 against the existing eight-match development database.

## Changes

The replay preview uses a night-stadium photograph with dark overlays, slate panels, mint accents, a persistent case library, a compact actual-match summary, a dark teal pitch, and a numbered event timeline. English display labels and accessibility hooks are retained. The evidence section provides the full-span event table, query JSON, and source JSON; both HTML replay and JSON evidence can be downloaded without rerunning the page. These are fixed-case previews; the full manual search interface remains future work.

The Streamlit theme is defined in `.streamlit/config.toml`, application styles in `assets/workspace.css`, and player styles in the existing isolated replay assets. The player scales its actual SVG box in a 3:2 ratio instead of leaving wide empty bands inside the pitch. Transport controls and both clocks are grouped beneath it; notices are visible beneath the event list, and empty notices have no spacer. The generated backdrop is saved locally under `static/`; it is decorative and does not depict a source match. No external image host or font service is used.

## Validation

- Final pre-upload suite: **246 pytest tests passed**, including the wrapper running all **13 Node replay cases**, with no skips. Earlier targeted frontend checks also passed after the display-text/style adjustments.
- One-off Streamlit AppTest: all three case selections produced no exceptions and both download buttons. Actual summaries are 5 matched / 7 source / 8.59 s, 2 / 10 / 10.76 s, and 1 / 1 / 0.95 s.
- Chrome desktop: exercised play/pause, restart, previous/next, speed, seek to the end, selecting evidence rows, switching cases during playback, expanding evidence, and switching query tabs. A new case starts paused at zero; the final five-step endpoint remains (114.2, 32) at 8,586 ms.
- Chrome at 390×844 CSS viewport: exercised sidebar collapse/expand, case selection and playback. The player stacks into one column, SVG remains 3:2, and the main scroll width is exactly 390 px. Fixed an initial stylesheet issue that hid the sidebar reopen button. Restored the normal desktop viewport afterward.
- Dark layout checks: at 1512×805, the progress section ends at about y=768 and the source clock at y=789; at 1366×768, they end at y=733 and y=754. All playback controls and clocks fit in the first viewport. At 390×844, the player stacks correctly and its control strip has no horizontal overflow. Tested play/pause, restart, previous/next, speed, switching during playback, and opponent-event notices again after moving the controls and notices.
- The pure frame-state and playback-clock code is byte-for-byte unchanged from the prior commit. Regenerated all three standalone HTML examples; their JSON evidence SHA-256 hashes are unchanged.
- `git diff --check` passes. Raw data, database, retrieval rules, and AI scope are unchanged.
- English-only update: scanned app/player source and all three regenerated standalone HTML files for Chinese characters, with no matches. One-off AppTest covered all three case selections, widget labels, visible HTML and table columns with no Chinese text or exceptions. Browser checks covered all three cases, opponent notices, data notes and expanded query details. Player text/markup wrapper tests passed; all three JSON evidence hashes remain unchanged.
- Stadium-background update: the local image endpoint returned HTTP 200 / `image/png`, with 2,528,772 bytes and SHA-256 `cf25a0830a8ad342274de643af0674c35ba9b3d3ab18330a2b4319b6ed8eadb1`, exactly matching the project file. AppTest again checked all three English examples with no exceptions or changed summary values. In the actual 319 px in-app browser, fixed playback-control overflow (main width and scroll width both 319 px; control client/scroll widths both 253 px). Sidebar now defaults to `auto`, keeping narrow content visible. At the tested 1366×768 desktop size, the source clock ends at y≈762 after the taller stadium header. Reset the temporary viewport afterward. The backdrop's prompt and provenance are recorded in `static/README.md`.

![Stadium workspace, player and controls](ui_stadium_preview.jpg)

![Narrow-screen view](ui_stadium_mobile.jpg)
