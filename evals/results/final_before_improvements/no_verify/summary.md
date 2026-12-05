# AccessAgent evaluation results

Date: 2026-12-05 05:24 UTC. Model: gemini:gemini-3.1-flash-lite. Sites: 10. Repetitions: 3.

| Config | Fix rate (mean ± sd over reps) | Regressions/site | Citation accuracy | Rounds | LLM calls/site | Tokens/site | Cost/site (USD) | p50 s | p95 s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| no_verify | 85.6% ± 1.4 | 0.00 ± 0.00 | 100.0% ± 0.0 | 1.00 ± 0.00 | 4.70 ± 0.80 | 4658 | 0.0029 | 37.2 | 167.2 |

Barrier types still open at the end (number of runs):

- no_verify: {'button-name': 3, 'link-name': 2, 'audio-transcript': 2, 'media-autoplay': 2, 'media-captions': 2}
