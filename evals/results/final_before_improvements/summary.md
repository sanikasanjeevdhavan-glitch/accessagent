# AccessAgent evaluation results

Date: 2026-12-05 05:28 UTC. Model: gemini:gemini-3.1-flash-lite. Sites: 10. Repetitions: 3.

| Config | Fix rate (mean ± sd over reps) | Regressions/site | Citation accuracy | Rounds | LLM calls/site | Tokens/site | Cost/site (USD) | p50 s | p95 s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| full | 96.2% ± 6.7 | 0.00 ± 0.00 | 100.0% ± 0.0 | 1.40 ± 0.77 | 5.17 ± 1.32 | 5742 | 0.0030 | 49.7 | 126.4 |
| no_retrieval | 95.5% ± 4.4 | 0.00 ± 0.00 | 73.4% ± 32.1 | 1.37 ± 0.72 | 1.37 ± 0.72 | 3385 | 0.0023 | 15.4 | 122.2 |
| no_verify | 86.5% ± 1.9 | 0.00 ± 0.00 | 100.0% ± 0.0 | 1.00 ± 0.00 | 4.70 ± 0.79 | 4654 | 0.0025 | 44.1 | 73.1 |

Barrier types still open at the end (number of runs):

- full: {'audio-transcript': 1, 'button-name': 1, 'media-autoplay': 1, 'media-captions': 1, 'color-contrast': 1}
- no_retrieval: {'media-captions': 3, 'audio-transcript': 1, 'button-name': 1, 'media-autoplay': 1}
- no_verify: {'button-name': 4, 'link-name': 3, 'audio-transcript': 3, 'media-autoplay': 3, 'media-captions': 2}
