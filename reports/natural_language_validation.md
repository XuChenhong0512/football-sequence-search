# Natural-language workspace validation

The question parser used simulated responses throughout these checks. Search, event evidence and replay used the existing local pipeline. A real provider key and live interpretation quality remain untested.

## Two queries on recorded matches

The local database identifies the eight-match development manifest and StatsBomb source commit `4b73468fc5b0f1950f9f66fada70ad3a4f9327cb`. For each example below, a mock response was validated against the selected match. Its canonical query and the full indexed search response were compared for equality with the checked-in manual query, including the ordered results, source events, and index statistics.

| Selected match | Manual query | Official groups searched | Matching sequences | First match in the event file |
| --- | --- | ---: | ---: | --- |
| Argentina–France, 3869685 | [Right-channel pass or carry → shot, 15 s](../examples/query.json) | 250 | 10 | First half, group 18, indices 339 → 340 |
| Poland–Argentina, 3857264 | [Argentina pass → carry → pass → carry → shot, 15 s](../examples/five_step_query.json) | 133 | 15 | First half, group 14, indices 249 → 251 → 252 → 255 → 264 |

In the final, group 107 matched Argentina at indices 2195 and 2204. The evidence between them retained two French events. In the browser, editing the first example from 15 seconds to zero cleared the previous results. Confirming returned zero matches. Restoring 15 seconds and confirming returned the original ten.

All five offline questions were also run for each of the eight matches. The 24 searchable proposals matched the independently specified conditions and full search responses. Eight prompts asked for clarification and eight reported unsupported tracking requests. These checks exercise fixed examples with different team assignments.

![Editable preview of the Argentina–France question in Touchline](natural_language_preview.jpg)

To reproduce, build the [development database](../README.md#reproduce-the-development-dataset), launch the workspace and select **Natural language**. For the final choose the example beginning “Find a pass or carry by Argentina”. For Poland–Argentina choose “Find a pass, carry, pass, carry and shot by Argentina”. Select **Preview conditions**, review the proposed fields and select **Confirm and search**.

## Automated checks

~~~bash
uv run pytest -q tests/test_ai_parser.py tests/test_app.py
uv run pytest -q
~~~

The tests cover malformed proposals, unknown teams and channels, clarification, unsupported requests, zero and unlimited time windows, and failed requests. Streamlit tests verify that preview alone cannot start a search, edited conditions determine the submitted search, and changing questions or matches clears previous results. In live mode with a simulated HTTP service, one preview issued one request and confirmation retrieved a source event locally. The full project suite passed all 321 tests.
