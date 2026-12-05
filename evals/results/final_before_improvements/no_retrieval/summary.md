# AccessAgent evaluation results

Date: 2026-12-05 05:25 UTC. Model: gemini:gemini-3.1-flash-lite. Sites: 10. Repetitions: 3.

| Config | Fix rate (mean ± sd over reps) | Regressions/site | Citation accuracy | Rounds | LLM calls/site | Tokens/site | Cost/site (USD) | p50 s | p95 s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| no_retrieval | 95.5% ± 4.4 | 0.00 ± 0.00 | 73.4% ± 32.1 | 1.37 ± 0.72 | 1.37 ± 0.72 | 3385 | 0.0027 | 15.4 | 122.2 |

Barrier types still open at the end (number of runs):

- no_retrieval: {'media-captions': 3, 'audio-transcript': 1, 'button-name': 1, 'media-autoplay': 1}
