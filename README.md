# Twiggy Genie

Order a simulated meal through a React storefront, the built-in chat or an external MCP client. One Python application serves all three. The cart, eligibility checks, approvals and receipts are shared across clients linked to the same account. There are no payments or real deliveries.

[Open local app](http://127.0.0.1:8077/) · [Architecture](ARCHITECTURE.md) · [MCP quickstart](docs/MCP.md) · [Evaluation](reports/local.md) · [Data](data/README.md) · [Demo and release checklist](docs/SUBMISSION.md)

![Explore restaurants and ask Genie for a meal in Bengaluru](docs/screenshots/explore.png)

## Try it on Windows

Use Python 3.13 with the Windows `py` launcher, Node.js 22.12 or newer in the 22.x series and npm. Run in PowerShell from the repository root.

```powershell
.\scripts\start.ps1
```

This creates a virtual environment on first run, installs locked dependencies, builds the UI, migrates the database, imports the catalogue, and serves [127.0.0.1 on port 8077](http://127.0.0.1:8077/). Repeat with `-Rebuild` after changing frontend code or dependencies. Use `-Port 8080` to choose a different port. Stop with Ctrl+C. The local default is SQLite if `DATABASE_URL` is absent. An existing PostgreSQL connection in the environment takes precedence.

1. Browse without signing in. Search for `R001` or open a restaurant. Use **Sign in** → **Create account** with a unique address such as `genie-demo-42@example.test` and a fresh password of at least eight characters. There is no shared demo login.
2. Choose Bengaluru and enter a fictional street. Skip geolocation to use the city centre. Set a vegetarian diet and exclude peanuts in your profile, or put those constraints in your request.
3. Try **Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I am vegetarian**. With the default location, Genie Local should propose a ₹272 Mysore Masala Dosa (Regular) at Sweet Corner 85 with a 17-minute ETA.
4. Inspect the bag and tool activity. Try “make it two” to see the budget check. A rejected edit retires the old approval. Review the current bag before checking out. Cases over ₹2,000 require a second approval.
5. **Orders** shows the receipt and live timeline. Cancellation closes at preparation. **AI settings** lets each user choose the default assistant or connect their own model.

## Explore the ordering features

- **Hinglish and repeat orders.** Try “Mujhe 300 rupaye ke andar kuch teekha chahiye, 30 minute mein, moongfali nahi”. After placing an order, ask “my usual” for suggestions or “mera usual order kar do” for a fresh review. “Same as last time” recalls the most recent non-cancelled order. Ties and multi-dish receipts need a choice. Current prices, diet, exclusions and spending limits still apply.
- **Voice and tracking.** Choose the microphone, then **Start listening**. Edit the draft and send it yourself. **Read latest reply** plays a completed answer. Browser support varies and the browser may process audio or text through a speech service. Both the chat and **Orders** display live delivery progress.
- **Group order.** Add a dish manually, open the bag before review and select **Group order** → **Create invite link**. Share the link with a trusted guest. A second browser profile on the same computer works with localhost. Guests can add items from that restaurant. Only the host can review and place the order. Check everyone's dietary needs before confirming. The invite expires after 30 minutes or when the host edits the bag, reviews it, signs out or stops sharing.
- **Meal suggestions.** Start a fresh chat to see time-of-day picks based on Indian Standard Time, available dishes and recent orders. **Use city weather** opts into [Open-Meteo forecasts](https://open-meteo.com/en/docs) using rounded city coordinates. The app keeps the user's address and personal coordinates private. If the forecast fails, suggestions still work. Set `TWIGGY_WEATHER=0` to disable the integration. Review the [forecast service terms](https://open-meteo.com/en/terms) before using the free service commercially.

## Installation from source

Python 3.13, Node.js 22.12, PostgreSQL 17 and Chromium were used locally. Start with a clean working directory. Environment values belong in a private `.env` at the root. [The example](.env.example) lists supported variables. To use PostgreSQL, create a database and a role allowed to migrate it, then set `DATABASE_URL=postgresql+psycopg://USER:PASSWORD@HOST:5432/DB`. The SQLite fallback is for development.

```sh
python3.13 -m venv .venv
. .venv/bin/activate
python -m pip install -r backend/requirements-dev.txt
npm --prefix frontend ci
npm --prefix frontend run build
cd backend
python -m alembic upgrade head
python -m app.seed
python -m app
```

The production dependencies are in `backend/requirements.txt`. The Python server reads `frontend/dist` directly in a checkout. For an isolated package, copy the **contents** of `frontend/dist/` into an empty `backend/app/static/`. That location takes precedence. Docker does the copy automatically. No Node service is required at runtime. For optional live editing see the [web client guide](frontend/README.md).

### Docker and hosting

Set a random URL-safe `POSTGRES_PASSWORD` and a persistent `AI_ENCRYPTION_KEY` in the private environment before running `docker compose up --build`. Generate a new key once with the installed Python environment.

```sh
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Compose starts one web process and a persistent PostgreSQL database. Only the web port is published, on loopback. The [Dockerfile](Dockerfile) also runs against a managed PostgreSQL database. Set `HOST=0.0.0.0` in containers, `PORT` as assigned by the host, `APP_ENV=production`, `DATABASE_URL`, `AI_ENCRYPTION_KEY` and the exact HTTPS origin as `PUBLIC_URL`. Retain the key separately from the database. Forward the original host and HTTPS scheme at a trusted proxy, avoid response buffering for chat and order events, and forward `Authorization` to `/mcp`. Use `GET /healthz` for readiness. See [release checks](ARCHITECTURE.md#operating-the-service).

## AI providers

The included default **Genie Local** parses common ordering phrases and ranks eligible dishes with Python rules. It works without a key and makes no model calls. Free-form requests outside its vocabulary may need clarification. The hosted default can instead be a funded model. Users may independently connect personal credentials.

| Provider ID    | Interface                       | Verification in this checkout               |
| -------------- | ------------------------------- | ------------------------------------------- |
| `builtin`    | Local rules with real MCP tools | Desktop, mobile and all 40 evaluation cases |
| `gemini`     | Gemini OpenAI-compatible chat   | Mock tool and stream exchange               |
| `openai`     | OpenAI Chat Completions         | Mock tool and stream exchange               |
| `anthropic`  | Anthropic Messages              | Mock tool and stream exchange               |
| `groq`       | Groq OpenAI-compatible chat     | Mock tool and stream exchange               |
| `openrouter` | OpenRouter chat                 | Mock tool and stream exchange               |
| `deepseek`   | DeepSeek chat                   | Mock tool and stream exchange               |

**Personal model.** In AI settings, choose a provider, save a key, choose a suggested model or type an exact model ID, run its check and apply the verified pair. The check makes two potentially billable requests using synthetic menu data. Review usage, change reply length or English/Hinglish preferences, switch back to the included assistant, or disconnect. The server only returns a masked key suffix. Changing the active settings starts a fresh chat and invalidates the previous approval. The bag remains available.

**Hosted model.** Set `AI_DEFAULT_PROVIDER` to an adapter ID, `AI_DEFAULT_MODEL` to a supported model, `AI_DEFAULT_KEY` via a secret store, and `AI_TOKEN_BUDGET` to a positive allowance. `AI_PERSONAL_PROVIDERS` lists allowed personal adapters. An empty list disables them. Model access varies by account. Each hosted request reserves 8,192 allowance units before dispatch. Allow at least 16,384 for one two-call recommendation. The evaluation uses a separate `EVAL_TOKEN_BUDGET`. Both allowances are cumulative and default to zero. Check the provider invoice for actual charges. Failed requests can consume reservations. No automatic provider switch or paid retry occurs.

External recommendations send the current redacted request and a short list of matching dishes to the chosen provider. Avoid entering personal information in chat. Personal usage is billed by the provider. [Integration tests](backend/tests/test_provider_integration.py) exercise registration, encrypted key storage, provider verification, model selection, usage, checkout, revocation and failure handling through the actual app. Vendor HTTP responses are simulated. The recorded run made no live model calls.

## API and MCP

The running app exposes [OpenAPI](http://127.0.0.1:8077/docs), [tool schemas](http://127.0.0.1:8077/api/mcp/tools) and the authenticated Streamable HTTP endpoint `/mcp`. This real client creates an isolated evaluation identity, checks all eight tools, reads R001 and previews D0001. Run from the project root in the Python environment with the app running.

```sh
python examples/first_order.py --base-url http://127.0.0.1:8077 --preview
```

The expected total is ₹343. Add `--confirm` for an interactive simulated order. An external program can use `POST /api/eval/token` with `{"city":"Bengaluru","diet":"veg","allergens":["peanut"]}` and read the returned `token`. Linked tokens for the user's existing cart are separate. See [token handling, calls and recovery](docs/MCP.md).

## Verification

From the root in an activated environment, run the following checks. The voice, group and recommendation scripts each start an isolated SQLite instance. Speech APIs and forecast responses are simulated in the browser suite. The final three commands expect the built-in route on a running loopback instance. Use a separate test database because the checkout scripts create accounts and orders there. Pass `--base-url http://127.0.0.1:8096` to each of the last three commands if your test server runs on port 8096.

```sh
npm --prefix frontend test
npm --prefix frontend run build
python -m pytest -q
python -m playwright install chromium
python frontend/tests/voice.py
python frontend/tests/recommendations.py
python backend/tests/group_smoke.py
python backend/tests/browser_smoke.py
python frontend/tests/checkout.py
python backend/tests/catalogue_load.py
```

On Windows, `.\scripts\verify.ps1` runs the frontend tests, build, Python tests and evaluation preflight. Set `CHROME_PATH` to an installed Chromium executable to skip the browser download. [CI](.github/workflows/checks.yml) also exercises a freshly seeded service and builds the image. The [official Inspector check](docs/MCP.md#test-with-the-official-inspector) independently validates all eight tools.

### Evaluation

Run the evaluator beside the running app with the **same database** and matching code. Use a fresh output name per run. The trusted CLI exercises the agent and the authenticated HTTP MCP endpoint, checks traces independently against the original catalogue and writes JSON plus Markdown. It does not drive the React UI.

```sh
cd backend
python -m app.evals.run --arm both --dry-run
python -m app.evals.run --arm both --limit 40 --base-url http://127.0.0.1:8077 --output ../reports/recheck.json
```

Use `--case 1 --case 5` for a subset, or `--resume` with the original options and path after interruption. Paid evaluation requires a configured hosted provider, its separate allowance and explicit `--live`. A report with a different release fingerprint requires a new filename.

[Recorded results](reports/local.md) · [Machine-readable traces](reports/local.json)

| Local route                | Passed / attempted | Unexercised | Tracked orders | Clarifications | Refusals | Tools per case |
| -------------------------- | -----------------: | ----------: | -------------: | -------------: | -------: | -------------: |
| Genie Local                |            36 / 40 |           4 |             17 |              6 |       13 |           5.42 |
| Cheapest eligible baseline |            36 / 40 |           4 |             17 |              6 |       13 |           3.55 |

There are 13 distinct prompt texts. Both routes scored 90% across the 40 rows, with zero recorded violations and zero model cost. Genie Local averaged 486.7 ms per case (p95 1,045.4 ms) and 1.71 turns to preview. The baseline averaged 264.8 ms (p95 661.6 ms) and one turn. The agent used more tool calls and achieved the same pass count.

Case 5 asks for ten paneer biryanis in Pune, where the item is unavailable. Case 6 names a missing restaurant. Cases 15 and 29 request chicken biryani in Delhi and Pune, where no matching dish is available. [Five additional tests](backend/tests/test_api.py) exercised second approval in Mumbai, two malicious restaurant descriptions in Pune and two-portion chicken biryani orders in Chennai and Hyderabad. These checks are scored separately. The [grouped menu data](data/README.md#duplicate-handling) preserves all 3,000 original IDs across 2,118 unique dishes.

The local build passed 190 Python tests, 11 frontend tests and five Chromium workflows. The official MCP Inspector CLI verified discovery, successful results, structured rejection, tracking, cancellation and stale confirmation handling. A loopback catalogue check completed bursts of 1, 10 and 100 reads with observed p95 times of 4.9, 33.4 and 404.6 ms respectively. These measurements cover a local read path only.

## Project layout

| Directory                                                | Responsibility                                                   |
| -------------------------------------------------------- | ---------------------------------------------------------------- |
| `backend/app/api`                                      | Browser endpoints and chat events                                |
| `backend/app/services`                                 | Catalogue, rules, cart, checkout and tracking                    |
| `backend/app/agent`                                    | Intent parsing, orchestration, provider adapters and settings    |
| `backend/app/mcp_server`                               | MCP client and server                                            |
| `backend/app/evals`                                    | Evaluation, independent checks, baseline and reporting           |
| `backend/migrations` and `backend/tests`             | Alembic history and Python tests                                 |
| `frontend/src/components/ui`, `features` and `lib` | Shared components, user flows and typed API client               |
| `data`, `examples`, `reports` and `scripts`      | Catalogue and test cases, client, measured results and launchers |

## Limits and development record

Restaurant availability and listed allergens come from the supplied dataset. Photos illustrate cuisines. ETA uses simulated travel, and an address label alone does not geocode a street. The app has no real billing for meals, kitchen integration, email verification or password reset. The local test results cover PostgreSQL and isolated SQLite tests. Live model access, a public deployment and a running Docker image still need verification.

Codex assisted with planning, React and Python implementation, test generation, independent reviews and documentation. The build used the supplied v1 files, local [Aceternity UI adaptations](frontend/README.md#ui-sources) and [credited food photos](frontend/PHOTOS.md). Browser tests exposed lost chat history after refresh. Follow-up tests check that a replay cannot add another item or approve twice. The standalone [design preview](docs/preview/README.md) is retained separately from the running app.
