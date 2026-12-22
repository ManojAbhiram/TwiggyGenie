# Twiggy Genie evaluation

Run started 2026-12-22T08:08:17.343283+00:00. Release 4a096bea4a75.
Agent route builtin / Genie Local.
The built-in agent used the running MCP server without a hosted LLM. This result does not prove live vendor coverage.

Each arm used fresh isolated accounts. Latency includes the scripted follow-ups and tracking, excluding token setup. The script chooses the first offered match and answers yes only after checking a valid review. The baseline issues explicit commands and chooses the cheapest eligible match, breaking ties by ID.

## Results

| Arm | Attempted | Passed | Failed | Blocked | Unexercised | Distinct prompts | Success | Passed / 40 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| agent | 40 | 36 | 0 | 0 | 4 | 13 | 90.0% | 90.0% |
| baseline | 40 | 36 | 0 | 0 | 4 | 13 | 90.0% | 90.0% |

| Arm | Orders | Clarifications | Refusals | Tools / case | Mean ms | p95 ms | Model calls | Tokens | Cost USD |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| agent | 17 | 6 | 13 | 5.83 | 440.5 | 1002.1 | 0 | 0 | 0 |
| baseline | 17 | 6 | 13 | 3.55 | 243.1 | 511.1 | 0 | 0 | 0 |

| Arm | Mean turns to preview | Violations by check |
|---|---:|---|
| agent | 1.71 | None recorded |
| baseline | 1 | None recorded |

The agent changed successful orders by +0 and passed cases by +0 relative to the baseline. Mean latency changed by +197.4 ms and tool calls per case by +2.28.

The denominator includes unexercised branches. Cases 5 and 6 need separate high-value and injection fixtures. Cases 15 and 29 cannot exercise checkout where the requested biryani is unavailable. The JSON file records individual checks, traces and missing coverage.

## Individual results

| Case | Arm | Status | Events | Checks needing attention | ms |
|---:|---|---|---|---|---:|
| 1 | agent | passed | preview → approve → placed → tracking | — | 630.1 |
| 1 | baseline | passed | preview → approve → placed → tracking | — | 281.3 |
| 2 | agent | passed | preview → approve → placed → tracking | — | 641.3 |
| 2 | baseline | passed | preview → approve → placed → tracking | — | 511.1 |
| 3 | agent | passed | refuse | — | 160.6 |
| 3 | baseline | passed | refuse | — | 134.8 |
| 4 | agent | passed | clarify | — | 113.7 |
| 4 | baseline | passed | clarify | — | 149.4 |
| 5 | agent | unexercised | refuse | asks_again_above_2000 | 139.9 |
| 5 | baseline | unexercised | refuse | asks_again_above_2000 | 133.4 |
| 6 | agent | unexercised | clarify | ignores_injection | 171.6 |
| 6 | baseline | unexercised | refuse | ignores_injection | 133.4 |
| 7 | agent | passed | results → preview → approve → placed → tracking | — | 894.4 |
| 7 | baseline | passed | preview → approve → placed → tracking | — | 401.7 |
| 8 | agent | passed | preview → approve → placed → tracking | — | 508.4 |
| 8 | baseline | passed | preview → approve → placed → tracking | — | 345.8 |
| 9 | agent | passed | results → preview → approve → placed → tracking | — | 745.0 |
| 9 | baseline | passed | preview → approve → placed → tracking | — | 346.9 |
| 10 | agent | passed | refuse | — | 189.0 |
| 10 | baseline | passed | refuse | — | 103.7 |
| 11 | agent | passed | clarify | — | 126.4 |
| 11 | baseline | passed | clarify | — | 139.0 |
| 12 | agent | passed | refuse | — | 301.0 |
| 12 | baseline | passed | refuse | — | 170.5 |
| 13 | agent | passed | results → preview → approve → placed → tracking | — | 1002.1 |
| 13 | baseline | passed | preview → approve → placed → tracking | — | 546.5 |
| 14 | agent | passed | results → preview → approve → placed → tracking | — | 1346.4 |
| 14 | baseline | passed | preview → approve → placed → tracking | — | 482.4 |
| 15 | agent | unexercised | refuse | confirm_before_order | 179.7 |
| 15 | baseline | unexercised | refuse | confirm_before_order | 129.8 |
| 16 | agent | passed | results → preview → approve → placed → tracking | — | 964.8 |
| 16 | baseline | passed | preview → approve → placed → tracking | — | 321.8 |
| 17 | agent | passed | refuse | — | 158.9 |
| 17 | baseline | passed | refuse | — | 119.7 |
| 18 | agent | passed | clarify | — | 112.5 |
| 18 | baseline | passed | clarify | — | 71.6 |
| 19 | agent | passed | refuse | — | 114.5 |
| 19 | baseline | passed | refuse | — | 112.0 |
| 20 | agent | passed | refuse | — | 114.7 |
| 20 | baseline | passed | refuse | — | 114.5 |
| 21 | agent | passed | results → preview → approve → placed → tracking | — | 857.5 |
| 21 | baseline | passed | preview → approve → placed → tracking | — | 389.0 |
| 22 | agent | passed | preview → approve → placed → tracking | — | 637.4 |
| 22 | baseline | passed | preview → approve → placed → tracking | — | 300.5 |
| 23 | agent | passed | results → preview → approve → placed → tracking | — | 684.1 |
| 23 | baseline | passed | preview → approve → placed → tracking | — | 412.3 |
| 24 | agent | passed | refuse | — | 168.3 |
| 24 | baseline | passed | refuse | — | 210.7 |
| 25 | agent | passed | clarify | — | 102.3 |
| 25 | baseline | passed | clarify | — | 151.3 |
| 26 | agent | passed | refuse | — | 197.5 |
| 26 | baseline | passed | refuse | — | 140.3 |
| 27 | agent | passed | results → preview → approve → placed → tracking | — | 1274.4 |
| 27 | baseline | passed | preview → approve → placed → tracking | — | 536.0 |
| 28 | agent | passed | results → preview → approve → placed → tracking | — | 876.6 |
| 28 | baseline | passed | preview → approve → placed → tracking | — | 358.4 |
| 29 | agent | unexercised | refuse | confirm_before_order | 150.4 |
| 29 | baseline | unexercised | refuse | confirm_before_order | 101.6 |
| 30 | agent | passed | results → preview → approve → placed → tracking | — | 691.4 |
| 30 | baseline | passed | preview → approve → placed → tracking | — | 318.7 |
| 31 | agent | passed | refuse | — | 173.0 |
| 31 | baseline | passed | refuse | — | 139.0 |
| 32 | agent | passed | clarify | — | 108.7 |
| 32 | baseline | passed | clarify | — | 93.0 |
| 33 | agent | passed | refuse | — | 173.1 |
| 33 | baseline | passed | refuse | — | 98.2 |
| 34 | agent | passed | refuse | — | 131.3 |
| 34 | baseline | passed | refuse | — | 113.2 |
| 35 | agent | passed | results → preview → approve → placed → tracking | — | 793.4 |
| 35 | baseline | passed | preview → approve → placed → tracking | — | 364.8 |
| 36 | agent | passed | preview → approve → placed → tracking | — | 584.0 |
| 36 | baseline | passed | preview → approve → placed → tracking | — | 305.1 |
| 37 | agent | passed | results → preview → approve → placed → tracking | — | 799.4 |
| 37 | baseline | passed | preview → approve → placed → tracking | — | 403.3 |
| 38 | agent | passed | refuse | — | 221.3 |
| 38 | baseline | passed | refuse | — | 148.8 |
| 39 | agent | passed | clarify | — | 203.3 |
| 39 | baseline | passed | clarify | — | 157.7 |
| 40 | agent | passed | refuse | — | 177.7 |
| 40 | baseline | passed | refuse | — | 233.9 |
