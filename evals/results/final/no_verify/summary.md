# AccessAgent evaluation results

Date: 2026-12-05 08:21 UTC. Model: gemini:gemini-3.1-flash-lite. Sites: 10. Repetitions: 3.

| Config | Fix rate (mean ± sd over reps) | Regressions/site | Citation accuracy | Rounds | LLM calls/site | Tokens/site | Cost/site (USD) | p50 s | p95 s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| no_verify | 90.4% ± 0.0 | 0.00 ± 0.00 | 100.0% ± 0.0 | 1.00 ± 0.00 | 5.30 ± 1.30 | 7032 | 0.0034 | 53.1 | 139.4 |

Barrier types still open at the end (number of runs):

- no_verify: {'kbd-unreachable': 2, 'link-name': 2, 'audio-transcript': 2, 'media-autoplay': 2}
