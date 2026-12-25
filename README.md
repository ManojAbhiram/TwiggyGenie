# Twiggy Genie

[![Verification](https://github.com/ManojAbhiram/TwiggyGenie/actions/workflows/checks.yml/badge.svg)](https://github.com/ManojAbhiram/TwiggyGenie/actions/workflows/checks.yml)

Twiggy Genie is a simulated food-ordering service for six Indian cities. Customers can build a meal in React, describe it in English or Hinglish, or use an authorized MCP assistant. A single Python application checks every cart and issues the receipt. No money changes hands and no restaurant receives an order.

[Quick start](#try-it-on-windows) · [Test login](#test-login) · [MCP guide](docs/MCP.md) · [Architecture](ARCHITECTURE.md) · [Verification](docs/VERIFICATION.md) · [Operations](docs/OPERATIONS.md) · [AI usage](docs/AI_USAGE.md)

## Try the live service

| Entry point | How to try it |
| --- | --- |
| [Hosted storefront](https://twiggygenie-abhiram.run.place/) | Browse as a guest. For chat and checkout, choose **Sign in → Create account** with an email you control. A new account gets its own cart. The hosted app has no shared password. |
| [Public MCP endpoint](https://twiggygenie-abhiram.run.place/mcp) | Connect with a Streamable HTTP client. Send a JSON POST to [the token endpoint](https://twiggygenie-abhiram.run.place/api/eval/token) with `{"city":"Bengaluru","diet":"veg","allergens":["peanut"],"budget":500}`. Pass the returned token in the `Authorization: Bearer <token>` header. This creates an isolated evaluation profile. |
| [Local reviewer login](#test-login) | Generate disposable credentials locally to test without an email account. They work only on the temporary local server. |

For a quick check, ask **Order D0001** in Bengaluru, then **make it two**. With no profile budget, the review changes from ₹343 to ₹686. Inspect **Tool activity** before approving a simulated order. See the [reviewer walkthrough](docs/SUBMISSION.md) for more examples.

![Explore restaurants and ask Genie for a meal in Bengaluru](docs/screenshots/explore.png)

## Feature status

| Capability | Local implementation | Evidence |
| --- | --- | --- |
| Account access | Password and Google sign-in, email verification and recovery, ten-minute inactivity timeout and order notifications | [Account setup](docs/ACCOUNT_ACCESS.md) |
| Catalogue and storefront | 120 restaurants, 2,118 unique dishes, all 3,000 original dish IDs, search and menu filters | [Dataset and duplicate handling](data/README.md) |
| Checkout and fulfilment | Single-restaurant bag, review, explicit consent, simulated tracking and cancellation | [Order lifecycle](ARCHITECTURE.md#consent-and-recovery) |
| MCP integration | Eight tools through authenticated Streamable HTTP, linked and isolated accounts | [First call](docs/MCP.md#first-call) |
| M4 · Conversational ordering | Multi-item requests, follow-up edits, one clarification at a time, visible tool calls, shared cart | [Conversation tests](backend/tests/test_agent.py) |
| M5 · Order safeguards | Diet, allergen and budget checks, review invalidation, second approval above ₹2,000, untrusted menu handling | [Acceptance checks](docs/VERIFICATION.md) |
| Evaluation | Genie Local and cheapest eligible baseline on 40 supplied rows and four separately scored scenarios each | [Results](reports/local.md) · [Traces](reports/local.json) |
| Additional features | Voice drafts, speech playback, repeat meals, group invites and contextual suggestions | [Walkthrough](docs/SUBMISSION.md) |

The built-in assistant works without a model key. Six optional adapters have simulated integration coverage. Live provider validation requires authorized credentials.

One [Hyderabad Micro VM](docs/ORACLE_CLOUD.md) runs the application and PostgreSQL behind Nginx with automatic HTTPS certificate renewal.

## Try it on Windows

Install Python 3.13 with the `py` launcher, Node.js 22.12 or newer in the 22.x series and npm. From the repository root in PowerShell, run

```powershell
.\scripts\start.ps1
```

Open [the local app](http://127.0.0.1:8077/). The launcher prepares dependencies and builds React on first use, applies migrations and imports the catalogue. It uses the configured `DATABASE_URL` or a local SQLite file. Use `-Rebuild` after frontend or dependency changes, `-Port 8080` to change the port and Ctrl+C to stop. Other platforms can use the [source installation](#installation-from-source).

1. Browse as a guest or choose **Sign in → Create account**. Use a unique address such as `genie-demo-42@example.test` and a new password of at least eight characters. Choose Bengaluru, a sample street, vegetarian and no peanuts. Skip geolocation to use the city centre. Leave the profile budget blank for this example.
2. Ask **Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I am vegetarian**. With Genie Local, expect Mysore Masala Dosa (Regular) at Sweet Corner 85 for ₹272 with a 17-minute ETA.
3. Ask **make it two**. The ₹544 total exceeds the meal limit. Inspect the proposal. The prior checkout approval has expired. Review the unchanged quantity before approving.
4. Open **Orders** to see the receipt and timeline. Cancellation closes when preparation starts. See the [reviewer walkthrough](docs/SUBMISSION.md) for more scenarios.

### Test login

For a disposable reviewer account, run the command below from the root after installing dependencies and building React. It starts a second app on a free loopback port with a temporary SQLite database.

```powershell
.\.venv\Scripts\python.exe scripts\verify.py --demo
```

On macOS or Linux, use `python scripts/verify.py --demo` in the activated environment. Open the URL printed by the command, choose **Sign in** and use `reviewer@example.test` with the **temporary password printed in that terminal**. The reviewer is a vegetarian in Bengaluru who excludes peanuts. Press Enter to stop the reviewer app and discard its data. Regular installations have no shared password.

## Account access and email

Signed-in customers receive a warning after nine idle minutes. **Stay signed in** extends the session. After ten idle minutes the browser clears private views and the server rejects the expired session. The saved bag and receipts are available after signing in again. **Your profile → Sign out all devices** also revokes linked assistant access and active group invitations.

Password login works without additional services. Configure the optional integrations in the private root `.env` using [the template](.env.example) and [step-by-step setup guide](docs/ACCOUNT_ACCESS.md). Restart the app after changes. Check enabled options at [`/api/auth/options`](http://127.0.0.1:8077/api/auth/options).

| Integration | Configuration and behavior |
| --- | --- |
| Google sign-in | Supply `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`. Register `http://127.0.0.1:8077/api/auth/google/callback` for the default local origin. Existing password users choose **Connect Google** in their profile. |
| SMTP | Set `SMTP_HOST`, `SMTP_SECURITY`, `SMTP_PORT` and any required credentials. Use a single bare email address for `SMTP_FROM`, without a display name. This enables verification, **Forgot password?** and password change notices. Verified users can control order, cancellation and delivery notifications in their profile. |

Set `PUBLIC_URL` to the exact browser origin when it differs from the local default. The automated checks use a loopback inbox and simulated Google responses. Check live services separately with authorized accounts.

## Explore the ordering features

- **Hinglish and repeat orders.** Try “Mujhe 300 rupaye ke andar kuch teekha chahiye, 30 minute mein, moongfali nahi”. After placing an order, ask “my usual” for suggestions or “mera usual order kar do” for a fresh review. “Same as last time” recalls the most recent non-cancelled order. Ties and multi-dish receipts need a choice. Current prices, diet, exclusions and spending limits still apply.
- **Voice and tracking.** Choose the microphone, then **Start listening**. The browser may send audio or reply text to a speech service. If that service is unreachable, supported browsers offer **Download English pack** and **Listen on device** for local dictation. On Windows, click **Message Genie** and press **Windows + H** to use Windows voice typing. Review the draft and send it yourself. **Read latest reply** plays a completed answer. Both chat and **Orders** display live delivery progress.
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

Compose starts one web process and a persistent PostgreSQL database. Only the web port is published, on loopback. The [Dockerfile](Dockerfile) also runs against a managed PostgreSQL database. Set `HOST=0.0.0.0` in containers, `PORT` as assigned by the host, `APP_ENV=production`, `DATABASE_URL`, `AI_ENCRYPTION_KEY` and the exact HTTPS origin as `PUBLIC_URL`. Retain the key separately from the database. Forward the original host and HTTPS scheme at a trusted proxy, avoid response buffering for chat and order events, and forward `Authorization` to `/mcp`. Use `GET /healthz` for readiness. For backups, recovery and release checks, see the [operations guide](docs/OPERATIONS.md).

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

**Twiggy with Groq.** Run `.venv/Scripts/python.exe scripts/setup_groq.py` from the repository root and enter a [Groq Free plan key](https://console.groq.com/keys) at the hidden prompt. Restart the backend or recreate the Compose app. This sets the included assistant to Groq with `openai/gpt-oss-20b` and a cumulative 819,200-unit allowance (50 two-call searches). Without a key it stays local. The app cannot verify billing tier. Only use a Free plan account for free usage. Personal connections remain independent and may incur charges on their owners’ accounts.

**Hosted model.** Set `AI_DEFAULT_PROVIDER` to an adapter ID, `AI_DEFAULT_MODEL` to a supported model, `AI_DEFAULT_KEY` via a secret store, and `AI_TOKEN_BUDGET` to a positive allowance. `AI_PERSONAL_PROVIDERS` lists allowed personal adapters. An empty list disables them. Model access varies by account. Each hosted request reserves 8,192 allowance units before dispatch. Allow at least 16,384 for one two-call recommendation. The evaluation uses a separate `EVAL_TOKEN_BUDGET`. Both allowances are cumulative and default to zero. Check the provider invoice for actual charges. Failed requests can consume reservations. No automatic provider switch or paid retry occurs.

External recommendations send the current redacted request and a short list of matching dishes to the chosen provider. Avoid entering personal information in chat. Personal usage is billed by the provider. [Integration tests](backend/tests/test_provider_integration.py) exercise registration, encrypted key storage, provider verification, model selection, usage, checkout, revocation and failure handling through the actual app. Vendor HTTP responses are simulated. The recorded run made no live model calls.

## API and MCP

The local app exposes [OpenAPI](http://127.0.0.1:8077/docs), [tool schemas](http://127.0.0.1:8077/api/mcp/tools) and the authenticated Streamable HTTP endpoint `/mcp`. The SDK client creates an isolated evaluation identity, discovers all eight tools, reads R001 and previews D0001. Run either example from the project root with the Python environment active.

```sh
python examples/first_order.py --base-url https://twiggygenie-abhiram.run.place --preview
python examples/first_order.py --base-url http://127.0.0.1:8077 --preview
```

The expected total is ₹343. Add `--confirm` for an interactive simulated order. An external program can use `POST /api/eval/token` with `{"city":"Bengaluru","diet":"veg","allergens":["peanut"]}` and read the returned `token`. Linked tokens for the user's existing cart are separate. See [token handling, calls and recovery](docs/MCP.md).

## Verification

Use the activated Python environment at the repository root. The first command checks formatting, lint, TypeScript, the production build, Python and frontend tests, and evaluator preflight. Full mode adds seven Chromium workflows, migrations, repeat seeding, the MCP SDK client, a catalogue load check and both evaluation routes.

```sh
python scripts/verify.py
python -m playwright install chromium
python scripts/verify.py --full
```

On Windows the corresponding launchers are `.\scripts\verify.ps1` and `.\scripts\verify.ps1 -Full`. Set `CHROME_PATH` to an installed Chromium executable to skip the download. [Verification instructions](docs/VERIFICATION.md) include PostgreSQL, the official MCP Inspector, individual scenarios and report interpretation. [CI](.github/workflows/checks.yml) runs full verification, retains reports and builds the container image.

### Evaluation

| Route | Passed | Failed | Unexercised | Violations | Mean tools | Mean latency | p95 latency | Model cost |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Genie Local | 36 / 40 | 0 | 4 | 0 | 5.83 | 361.7 ms | 843.9 ms | $0 |
| Cheapest eligible baseline | 36 / 40 | 0 | 4 | 0 | 3.55 | 199.0 ms | 383.3 ms | $0 |

Both routes passed 90% of the supplied rows, which contain 13 distinct requests across different profiles. Four rows could not exercise the intended scenario under the supplied budget or catalogue. They remain in the denominator. Each route also **passed 4/4 supplemental cases** covering two-stage approval, an injected restaurant description and two-portion orders in two cities.

Genie Local used more tools for the same pass count. Latency includes scripted replies and tracking on the local test server. Model cost was zero because no route used a hosted model. See the [measured report](reports/local.md), [individual traces](reports/local.json) and [reproduction notes](docs/VERIFICATION.md#interpret-the-evaluation).

## Project layout

| Path | Responsibility |
| --- | --- |
| `backend/app/api` | Browser endpoints and chat events |
| `backend/app/services` | Catalogue, cart, rules, checkout and tracking |
| `backend/app/agent` | Intent, conversation state, tool planning and model adapters |
| `backend/app/mcp_server` | MCP client and server |
| `backend/app/evals` | Evaluator, independent checks, baseline and reports |
| `backend/migrations` and `backend/tests` | Schema history and tests |
| `frontend/src` and `frontend/tests` | React components, flows, typed client and browser checks |
| `data`, `examples`, `reports` and `scripts` | Catalogue, sample client, evaluations and launchers |

## Scope and credits

Availability, diet and allergen checks use the supplied menu fields. Ingredient completeness and kitchen cross-contact cannot be verified. An address is a display label. Coordinates determine simulated travel. See [architecture trade-offs](ARCHITECTURE.md#design-decisions), [AI assistance and review](docs/AI_USAGE.md), [UI sources](frontend/README.md#ui-sources), [food photo credits](frontend/PHOTOS.md) and the [standalone design preview](docs/preview/README.md).
