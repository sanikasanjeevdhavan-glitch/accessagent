# AccessAgent evaluation results

Date: 2026-12-05 05:15 UTC. Model: gemini:gemini-3.5-flash-lite. Sites: 10. Repetitions: 3.

| Config | Fix rate (mean ± sd over reps) | Regressions/site | Citation accuracy | Rounds | LLM calls/site | Tokens/site | Cost/site (USD) | p50 s | p95 s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| full | 81.2% ± 18.5 | 0.00 ± 0.00 | 98.7% ± 5.7 | 1.38 ± 0.67 | 5.05 ± 1.24 | 6533 | 0.0053 | 63.6 | 118.0 |
| no_retrieval | 80.8% ± 0.0 | 0.00 ± 0.00 | 58.8% ± 35.9 | 1.47 ± 0.78 | 1.47 ± 0.78 | 4080 | 0.0045 | 29.0 | 75.9 |
| no_verify | 73.6% ± 39.2 | 0.00 ± 0.00 | 100.0% ± 0.0 | 1.00 ± 0.00 | 4.80 ± 0.77 | 4662 | 0.0037 | 61.6 | 111.5 |

Barrier types still open at the end (number of runs):

- full: {'aria-valid-attr-value': 2, 'color-contrast': 2, 'image-alt': 2, 'kbd-unreachable': 2, 'link-name': 2}
- no_retrieval: {'aria-valid-attr-value': 3, 'color-contrast': 3, 'image-alt': 3, 'kbd-unreachable': 3, 'link-name': 3}
- no_verify: {'aria-valid-attr-value': 1, 'color-contrast': 1, 'image-alt': 1, 'kbd-unreachable': 1, 'link-name': 1, 'audio-transcript': 1, 'button-name': 1, 'media-autoplay': 1}
