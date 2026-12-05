# AccessAgent evaluation results

Date: 2026-12-05 04:57 UTC. Model: gemini:gemini-3.5-flash-lite. Sites: 10. Repetitions: 3.

| Config | Fix rate (mean ± sd over reps) | Regressions/site | Citation accuracy | Rounds | LLM calls/site | Tokens/site | Cost/site (USD) | p50 s | p95 s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| no_retrieval | 80.8% ± 0.0 | 0.00 ± 0.00 | 58.8% ± 35.9 | 1.47 ± 0.78 | 1.47 ± 0.78 | 4080 | 0.0045 | 29.0 | 75.9 |

Barrier types still open at the end (number of runs):

- no_retrieval: {'aria-valid-attr-value': 3, 'color-contrast': 3, 'image-alt': 3, 'kbd-unreachable': 3, 'link-name': 3}
