# AccessAgent evaluation results

Date: 2026-12-05 05:27 UTC. Model: gemini:gemini-3.1-flash-lite. Sites: 10. Repetitions: 3.

| Config | Fix rate (mean ± sd over reps) | Regressions/site | Citation accuracy | Rounds | LLM calls/site | Tokens/site | Cost/site (USD) | p50 s | p95 s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| full | 96.2% ± 6.7 | 0.00 ± 0.00 | 100.0% ± 0.0 | 1.42 ± 0.78 | 5.21 ± 1.41 | 5706 | 0.0036 | 33.4 | 118.7 |

Barrier types still open at the end (number of runs):

- full: {'audio-transcript': 1, 'button-name': 1, 'media-autoplay': 1, 'media-captions': 1, 'color-contrast': 1}
