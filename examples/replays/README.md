# Recorded-event replay examples

Open any HTML below in a browser. Each file includes its renderer and timeline and has a same-basename JSON evidence file. No server, API key, or internet connection is needed to play it. Source: StatsBomb Open Data, commit pinned by `data/manifests/dev.json`.

| Replay | Match / period / official group | Matched source indices | Playback |
| --- | --- | --- | --- |
| [Five-step attack](five_step.html) | 3857264 / 1 / 61 | 1403, 1405, 1406, 1408, 1409 | 8,586 ms |
| [Opponent actions and incomplete passes](final_opponent.html) | 3869685 / 2 / 107 | 2195, 2204 | 10,757 ms |
| [Single shot](final_shot.html) | 3869685 / 1 / 14 | 192 | 948 ms |

After fetching and building the development database, regenerate with:

```bash
uv run python -m football_sequence_search.cli replay --engine index --query examples/five_step_query.json --db data/processed/dev.sqlite --result 6 --output examples/replays/five_step.html
uv run python -m football_sequence_search.cli replay --engine index --query examples/query.json --db data/processed/dev.sqlite --result 50 --output examples/replays/final_opponent.html
uv run python -m football_sequence_search.cli replay --engine index --query examples/shot_query.json --db data/processed/dev.sqlite --result 74 --output examples/replays/final_shot.html
```

The source has event endpoints, not continuous tracking. Motion between endpoints is illustrative; faded players are last known positions. Source event time differs from presentation time. The five-step example's source event span is 7,864 ms; its 8,586 ms playback includes the final shot's duration and receipt reading holds. See the [contract](../../docs/replay_contract.md).
