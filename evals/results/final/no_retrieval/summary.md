# AccessAgent evaluation results

Date: 2026-12-05 08:21 UTC. Model: gemini:gemini-3.1-flash-lite. Sites: 10. Repetitions: 3.

| Config | Fix rate (mean ± sd over reps) | Regressions/site | Citation accuracy | Rounds | LLM calls/site | Tokens/site | Cost/site (USD) | p50 s | p95 s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| no_retrieval | 97.4% ± 2.9 | 0.00 ± 0.00 | 66.2% ± 36.7 | 1.37 ± 0.67 | 1.97 ± 1.10 | 5868 | 0.0032 | 24.1 | 74.1 |

Barrier types still open at the end (number of runs):

- no_retrieval: {'color-contrast': 2, 'audio-transcript': 1, 'media-autoplay': 1}
