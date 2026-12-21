# Phase 8: cost before and after model routing

5 of 5 trips, 1 run each. Mock travel data, caches, replay and tracing off, temperature 0. Commit `19f81b9ec5955ae518a6f785b85ae1cd45bf10fc`, fingerprint `342ff12f6d52e4f2`.

- **before:** `openai/gpt-oss-120b` for every agent
- **after:** `openai/gpt-oss-120b` for the input guardrail and the sanitizer, `openai/gpt-oss-20b` for the other agents

| Setup | Requests 120b | Requests 20b | Tokens per trip | List price per trip | Median time | Delivers a plan | Passes all checks |
|---|---|---|---|---|---|---|---|
| before | 46 | 0 | 10,940 | $0.00547 | 14.0 s | 4 of 5 | 4 of 5 |
| after | 20 | 30 | 11,470 | $0.00372 | 9.2 s | 5 of 5 | 4 of 5 |

Cost, after compared with before: -32% on all 5 trips.

Only the 4 trips where both setups delivered a plan: -42%. A run without a plan stops early, so it looks cheap and fast.

We use the free plan and pay nothing: the price is what the tokens would cost (`app/tracking.py`). Times are without our own waiting for the free limits. A failed answer reports no tokens, so its cost is missing. With this few trips, time and quality only show big differences.

## Every trip

| Trip | Setup | Requests | Tokens | List price | Time | Passes all checks | Error |
|---|---|---|---|---|---|---|---|
| plan-001 | before | 8 | 8,273 | $0.00406 | 13.11 s | yes |  |
| plan-001 | after | 8 | 8,573 | $0.00295 | 9.23 s | yes |  |
| plan-002 | before | 11 | 13,683 | $0.00684 | 13.99 s | yes |  |
| plan-002 | after | 8 | 8,640 | $0.00295 | 8.75 s | yes |  |
| plan-003 | before | 12 | 15,107 | $0.00772 | 17.63 s | yes |  |
| plan-003 | after | 12 | 14,377 | $0.00453 | 14.52 s | no |  |
| plan-004 | before | 2 | 1,472 | $0.00067 | 1.98 s | no plan |  |
| plan-004 | after | 8 | 9,357 | $0.00320 | 9.07 s | yes |  |
| plan-005 | before | 13 | 16,164 | $0.00806 | 16.93 s | yes |  |
| plan-005 | after | 14 | 16,405 | $0.00499 | 18.17 s | yes |  |
