# AccessAgent evaluation results

Date: 2026-12-05 08:24 UTC. Model: gemini:gemini-3.1-flash-lite. Sites: 10. Repetitions: 3.

| Config | Fix rate (mean ± sd over reps) | Regressions/site | Citation accuracy | Rounds | LLM calls/site | Tokens/site | Cost/site (USD) | p50 s | p95 s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| full | 99.4% ± 1.1 | 0.00 ± 0.00 | 96.6% ± 9.1 | 1.37 ± 0.56 | 5.70 ± 1.58 | 7937 | 0.0038 | 55.6 | 153.2 |
| no_retrieval | 97.4% ± 2.9 | 0.00 ± 0.00 | 66.2% ± 36.7 | 1.37 ± 0.67 | 1.97 ± 1.10 | 5868 | 0.0032 | 24.1 | 74.1 |
| no_verify | 90.4% ± 0.0 | 0.00 ± 0.00 | 100.0% ± 0.0 | 1.00 ± 0.00 | 5.30 ± 1.29 | 7034 | 0.0034 | 53.1 | 126.6 |

Barrier types still open at the end (number of runs):

- full: {'color-contrast': 1}
- no_retrieval: {'color-contrast': 2, 'audio-transcript': 1, 'media-autoplay': 1}
- no_verify: {'kbd-unreachable': 3, 'link-name': 3, 'audio-transcript': 3, 'media-autoplay': 3}
