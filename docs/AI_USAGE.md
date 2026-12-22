# AI usage log

This log separates development assistance from model use by the running application. Dates refer to the work recorded in this repository. Examples summarize development tasks and the checks used to evaluate the results.

## Development assistance

| Date | Tool and task | Outcome and verification |
| --- | --- | --- |
| 21 Dec 2026 | OpenAI Codex assisted with interpreting the brief, reviewing the data and planning one Python service with a React client. | The application preserves original dish IDs while grouping duplicate menu entries. Import and migration tests verify the record counts and lookups. |
| 21 Dec 2026 | Codex assisted with Python commerce logic, MCP tools, React screens and provider adapters. | An early browser check exposed lost chat history after refresh. Browser and integration tests now check reload, replay and order recovery. |
| 21 Dec 2026 | Codex assisted with the evaluation harness and baseline. | Several requested items were unavailable. Those rows stay in the denominator. Five separate HTTP scenarios reach the missing branches with other catalogue entries. |
| 22 Dec 2026 | Codex reproduced multi-turn ordering failures and assisted with intent parsing, batch edits and checkout controls. | Four end-to-end regressions cover late allergy disclosure, lost search constraints, incomplete multi-item requests and an unresolved quantity reply. A linked MCP client independently checks the resulting cart and stale confirmation. |
| 22 Dec 2026 | Additional Codex reviews challenged the implementation with negation, partial quantities, mixed requests, stale drafts and changes during approval. | The parser asks for clarification on unsupported quantities. Generic exclusions such as “no peanuts in this dish” retire an earlier review. Controlled browser tests cover mobile and desktop recovery. |
| 22 Dec 2026 | Codex assisted with an isolated verification runner, reviewer login, CI workflow and technical documentation. | The runner creates disposable state. A Windows browser test exposed an open SQLite handle during shutdown. The test server now uses the application’s Windows event loop and bounded shutdown. |
| 22 Dec 2026 | Codex assisted with browser timeout, account recovery, Google sign-in and order emails. | A loopback SMTP inbox verified delivery in Chromium. Simulated Google responses tested identity and replay checks. Tests also caught a repeated cancellation with extra spaces that could send duplicate mail. |
| 22 Dec 2026 | Codex checked the deployed service against the brief with isolated test identities. | The public MCP client used all eight tools, cancelled a simulated order, rejected reuse of a consumed confirmation and paused a ₹2,058 review for a separate decision. The [reviewer guide](SUBMISSION.md#hosted-checks) identifies the deployed revision and limits of these checks. |
| 22 Dec 2026 | Codex tested rejected edits and expired proposals outside the supplied scenarios. | A local MCP client reproduced loss of a new gluten exclusion during a spice conflict, loss of a tighter cap on a rejected addition and replacement of a cart after a proposal expired. These cases informed the [cart regression checks](MCP.md#verify-rejected-edits). |
| 22 Dec 2026 | Codex updated the cart safeguards and evaluation runner. | Regression tests now cover rejected edits, expired decisions and budget approvals across the commerce service, chat and MCP. Four supplemental scenarios measure the missing branches separately from the original 40 requests. |

The review relied on executed tests, observed tool responses, browser behavior and [evaluation traces](../reports/local.json). Generated suggestions were checked against the supplied data. No artificial commit dates or substituted evaluation rows are used.

## Runtime model use

- **Genie Local** uses Python rules and authenticated MCP tools. Unfamiliar phrasing can require clarification. Both Genie Local and the baseline completed the [published evaluation](../reports/local.md) without generative model calls. A live provider would require separate cost measurements.
- **Personal and hosted models** can propose a search and select a candidate ID from the server's eligible results. The server validates the selection, obtains prices and enforces checkout. The model has no placement or approval credential.
- **Data handling** limits outbound input to a redacted request and selected menu fields. Users should keep personal details out of chat. Provider credentials are encrypted at rest. The [architecture](../ARCHITECTURE.md#choosing-a-meal-and-model) details the trust boundary and allowance limits.
- **Verification** used simulated HTTP responses for Gemini, OpenAI, Anthropic, Groq, OpenRouter and DeepSeek. See the [adapter tests](../backend/tests/test_provider_integration.py). The [offline settings preview](preview/README.md) uses sample credentials and synthetic results. A real model check requires an authorized account and may incur charges. Record that run separately from local evaluation results.

## Supporting material

The project uses the supplied [catalogue and intents](../data/README.md), [adapted UI components](../frontend/README.md#ui-sources) and [credited food photographs](../frontend/PHOTOS.md). See the [verification guide](VERIFICATION.md) for the reproduction steps and scope of each result.
