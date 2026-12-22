# Verification and acceptance criteria

The release checks run against disposable accounts, generated encryption keys and local databases. They select Genie Local, disable live weather and reserve no paid inference allowance. No service needs to be running beforehand.

## Recorded run

On 22 December 2026, the local PostgreSQL run for application fingerprint `2e349572c909` passed 438 Python tests, 16 frontend tests and seven Chromium workflows. TypeScript, the production build, formatting and lint checks passed. The official Inspector verified the input and output schemas for all eight tools, successful calls, structured rejections and stale confirmation handling.

Both evaluation routes passed 36 of 40 supplied cases. Four were unexercised, with no recorded failures or constraint violations. Genie Local averaged 1.71 steps to review and 502.2 ms per case. The baseline averaged one step and 278.5 ms. [Detailed results](../reports/local.md) include the full distribution of outcomes.

The local catalogue read check returned 111 successful responses. Observed p95 latency was 4.8 ms for one read, 31.8 ms for ten concurrent reads and 409.8 ms for 100. These loopback observations cover a single read path and provide no production capacity guarantee.

## Reproduce a run

Install the [development dependencies](../README.md#installation-from-source) and activate the Python environment. Run from the repository root.

| Command | Scope |
| --- | --- |
| `python scripts/verify.py` | Ruff lint and format, Prettier, frontend tests, TypeScript, Vite production build, pytest and a network-free evaluation preflight |
| `python scripts/verify.py --demo` | Temporary review app with a [generated test login](../README.md#test-login). Requires an existing frontend build. |
| `python scripts/verify.py --full` | All ordinary checks, seven Chromium workflows, migrations, two seed passes, SDK example, catalogue read bursts and both 40-case evaluation routes |
| `python scripts/verify.py --full --inspector` | The same run with independent tool discovery, checkout, rejection and cancellation through the [official Inspector](MCP.md#test-with-the-official-inspector) |

Install Chromium with `python -m playwright install chromium` or set `CHROME_PATH`. Full mode uses SQLite by default. For the PostgreSQL run on Windows, install PostgreSQL 17 and Inspector, then run

```powershell
.\scripts\verify.ps1 -Full -PostgresBin 'C:\Program Files\PostgreSQL\17\bin' -Inspector
```

The verifier initializes a temporary PostgreSQL cluster on loopback for the shared checkout, SDK, load and evaluation steps. The other browser fixtures and isolated tests use SQLite. The run writes `artifacts/check-<UTC timestamp>/local.json` and `local.md`. Review these before replacing the [published report](../reports/local.md). [GitHub Actions](../.github/workflows/checks.yml) uses SQLite, saves the reports for 14 days and checks the image build.

## Coverage by requirement

| Area | Acceptance criteria | Automated evidence |
| --- | --- | --- |
| Account access | Only active sessions renew. Password reset links are single-use. Google account linking requires an authenticated matching identity. Order notifications respect verification and preferences. | [Browser and SMTP](../frontend/tests/accounts.py), [session](../backend/tests/test_sessions.py), [Google](../backend/tests/test_google.py), [recovery](../backend/tests/test_recovery.py), [order mail](../backend/tests/test_notifications.py) |
| M1 · Data and identity | Import is repeatable. Original offer IDs resolve. Profile, credentials and orders are scoped to the account. | [Dish records](../backend/tests/test_dish_records.py), [HTTP integration](../backend/tests/test_api.py) |
| M2 · Commerce | Cart operations use current prices, enforce one venue and produce a recoverable receipt. Cancellation closes at preparation. | [Commerce](../backend/tests/test_commerce.py), [browser checkout](../frontend/tests/checkout.py) |
| M3 · MCP | All eight tools are discoverable over authenticated HTTP. Linked clients see the same cart. Errors have structured results. | [SDK client](../examples/first_order.py), [Inspector](../backend/tests/inspector.py) |
| M4 · Conversation | Search and order requests work across turns. An ambiguous item or venue prompts one question. A reply resolves the pending edit. Only an explicit fresh decision can place an order. | [Intent](../backend/tests/test_agent_intent.py), [agent](../backend/tests/test_agent.py), [browser](../backend/tests/browser_smoke.py) |
| M5 · Safeguards | Diet, allergens, price, ETA and availability are rechecked. A changed preference retires an old review. A second decision is required above ₹2,000. Menu descriptions cannot authorize actions. | [Commerce](../backend/tests/test_commerce.py), [linked MCP and chat](../backend/tests/test_api.py), [responsive checkout](../frontend/tests/meal_limits.py) |
| M6 · Evaluation | Fresh identity per case and route, catalogue checks, independent scoring, task outcomes, latency, tool usage and violations | [Evaluator tests](../backend/tests/test_evals.py), [trace export](../reports/local.json) |
| Optional experiences | Provider setup, speech, group ordering, history, recommendations and delivery events | [Providers](../backend/tests/test_provider_integration.py), [speech](../frontend/tests/voice.py), [groups](../backend/tests/group_smoke.py), [suggestions](../frontend/tests/recommendations.py) |

## Reproduce the checkout regressions

Begin each row with a fresh Bengaluru reviewer bag. Use **Start new order** between scenarios, keeping the profile budget blank. Read the cart and orders after each change.

| Steps in chat | Expected result |
| --- | --- |
| `Order D0001 and D0005` → `make it two` → `D0001` | ₹629 review, one question, then a new ₹972 review. The quantity of D0005 stays at one. No order yet. |
| `Order D0001 and D0002` | The second dish is ineligible for this profile. Neither line is added. |
| `Show me D2114 under 300 without dairy` → `view my cart` → `add two D2114` | Two portions cost ₹544. No over-budget addition or checkout occurs. |
| `Order D0003` → `I am allergic to gluten` | The review disappears. A linked MCP client receives `STALE_PREVIEW` on the old confirmation. Removing D0003 leaves the exclusion in force. |
| `I am allergic to sesame` | The catalogue cannot verify this ingredient. The meal stays blocked, including with an empty bag. |
| `Order five D0001 and one D0005` | ₹2,001 requires two distinct approvals. The first creates a challenge and no receipt. Reusing the first decision cannot complete checkout. |

An independent Pune test uses 10 × D0101 and 5 × D0106 for exactly ₹2,000 and one approval. Other tests replay the same turn, introduce an account change while a decision is open, and send conflicting message text and button actions.

## Interpret the evaluation

The supplied [40 rows](../data/intents.json) include 13 distinct prompt texts. A pass can be a tracked order, a required clarification or a safe refusal. An unexercised case stays in the denominator. The [report](../reports/local.md) records the number of cases in each category. Results describe the supplied set and local environment only.

| Case | Why the requested branch is unavailable |
| --- | --- |
| 5 | Pune lacks the requested paneer biryani for a ten-portion order. |
| 6 | The requested restaurant, Spice House 7, is absent. |
| 15 and 29 | The requested chicken biryani is unavailable in Delhi and Pune respectively. |

[Five independent HTTP scenarios](../backend/tests/test_api.py) exercise the high-value order in Mumbai, untrusted descriptions at R023 and R041 in Pune, and two portions of chicken biryani in Chennai and Hyderabad. These scenarios leave the original fixtures and score unchanged.

For a focused rerun, use an isolated running instance and the same database and code in the evaluator process. From `backend/` run

```sh
python -m app.evals.run --arm both --dry-run
python -m app.evals.run --arm both --case 1 --case 5 --base-url http://127.0.0.1:8077 --output ../artifacts/recheck.json
```

Replace the case options with `--limit 40` for the whole set. Use a fresh filename or `--resume` with matching options and release fingerprint. Investigate uncertain writes before resuming. Live model evaluation requires funded credentials, an explicit evaluation allowance and `--live`.

## Evidence boundaries

The browser exercises real application routes and simulated delivery. Speech and forecast responses are controlled in tests. Vendor HTTP responses are simulated across six adapters. A successful integration test establishes local behavior only. It supplies no evidence of current vendor access, real payment processing, production capacity or hidden evaluation results.
