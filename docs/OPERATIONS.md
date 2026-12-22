# Local operations

One Python process serves React, the API and MCP. Orders are simulated. Run commands from the repository root unless indicated.

For the Hyderabad Micro instance, see [Oracle Cloud deployment and recovery](ORACLE_CLOUD.md). The hosted setup uses PostgreSQL and terminates HTTPS at Nginx.

## Start and check readiness

Use [Python 3.13, Node.js 22.12 and npm](../README.md#installation-from-source). Activate the virtual environment. Check `DATABASE_URL` privately before starting. Shell values override the root `.env` ([template](../.env.example)).

On Windows, `.\scripts\start.ps1` migrates, seeds and starts the app on `http://127.0.0.1:8077`. Use `-Rebuild` after dependency or frontend changes. If busy, choose `-Port 8080`. [The launcher](../backend/app/__main__.py) uses the same port for loopback MCP.

| Check | Expected result and corrective action |
| --- | --- |
| `GET /healthz` | HTTP 200, `status=ok`, six cities. Startup loads the catalogue. Readiness runs `SELECT 1`. Check database connectivity and migrations on failure. |
| `GET /` | For `BUILD_REQUIRED`, run `npm --prefix frontend ci` then `npm --prefix frontend run build`. Restart. Packaged `backend/app/static/index.html` takes precedence over `frontend/dist`. |
| `GET /api/restaurants/R001/menu?city=Bengaluru` | Expect a guest menu. For `TOOL_UNAVAILABLE` in chat, check loopback access to `/mcp`. These readiness checks do not exercise a model. |

## Preserve data before maintenance

1. Stop writers. Back up SQLite while closed (`backend/twiggy.sqlite3` with the standard launcher, relative to the working directory otherwise). For PostgreSQL, verify a database backup by restoring it separately. Preserve [Compose](../compose.yaml) volume `pgdata` for PostgreSQL 17 at internal `db:5432`.
2. Store the [Fernet key](../backend/app/db.py) separately from backups. The app uses one `AI_ENCRYPTION_KEY` or the development fallback `.local/key`. Rotation has no automatic re-encryption. If old personal credentials return `KEY_UNAVAILABLE`, restore the matching key and restart or ask affected users to reconnect.
3. From `backend/`, run `python -m alembic current`, `python -m alembic upgrade head`, then `python -m app.seed`. Expect 120 restaurants, 2,118 unique dishes and 3,000 dish IDs. If [migration 0002](../backend/migrations/versions/0002_unique_menu_dishes.py) reports mismatched IDs, stop and verify the code and dataset versions. Restore from backup if necessary. Downgrading through 0001 drops account and order data.
4. Restart and repeat readiness checks. Run [`python -m app.seed --cleanup`](../backend/app/seed.py) from `backend/` only after reconciling incidents. It deletes expired credentials, expired accounts and operation records older than seven days.

## Incident response

### Sign-in and email

See [account access and email](ACCOUNT_ACCESS.md) for the migration impact, Google callback, SMTP relay and verification steps. Check `/api/auth/options` first. A true flag indicates configuration only. For expired credentials, sign in again. If a customer reports unwanted access, use **Sign out all devices** or password recovery. Keep OAuth callback queries, email links and SMTP replies out of support tickets.

### Missing order response

Avoid resubmitting. Use **Refresh status**, **Orders** or the [authenticated recovery endpoints](../backend/app/api/commerce.py) under the original account.

- `GET /api/requests/{request_id}` also accepts the chat turn ID. For an unknown or interrupted edit, reconcile the current cart and order history.
- `GET /api/order-actions/{action_id}` uses the original preview’s action ID. For `placed`, retrieve `GET /api/orders/{order_id}`. For `pending`, recheck status. For `awaiting_second_approval`, return to the current review. For `unplaced`, request a fresh review. A timeout alone never establishes failure.
- Refresh after changes or expiry. Reviews last five minutes. Totals above ₹2,000 require two approvals. Cancellation closes when preparation begins. If live updates stop, refresh **Orders** and check the session.

### Model failure

Use manual cart controls and inspect `GET /api/me/ai/usage` for the last outcome.

- **Personal key** — In **AI settings**, save the replacement, test the model and apply settings. Tests may incur charges. Applying starts a new chat and retires pending approvals. Disconnecting locally leaves the provider key valid. Revoke compromised keys at the provider.
- **Hosted model** — Check `AI_DEFAULT_PROVIDER`, `AI_DEFAULT_MODEL` and `AI_DEFAULT_KEY`. For local processing, set `AI_DEFAULT_PROVIDER=builtin` and restart. Personal users must explicitly select **Included with Genie**.

### Rate limits and diagnostics

Check the error code in HTTP 429 responses and streamed chat errors.

| Code | Response |
| --- | --- |
| `RATE_LIMIT` | Wait `details.retry_after` seconds. [In-memory counters](../backend/app/auth.py) use 60-second windows. Registration allows 12 and login 25 per IP, each with a process cap of ten times that limit. Chat allows 40 per account and 500 per process. Shared IPs share limits. Counters reset on restart and workers count independently. |
| `TEST_LIMIT` / `PROVIDER_BUSY` | Wait before retrying. [Model checks](../backend/app/agent/settings.py) have a database-backed limit of six per account per minute. Concurrent model calls are capped at two per account and eight per process. |
| `QUOTA_EXCEEDED` | Check the cumulative `AI_TOKEN_BUDGET` or separate `EVAL_TOKEN_BUDGET`. Hosted and evaluation calls reserve 8,192 units before dispatch, even if the call fails. Restarting does not replenish them. |
| `PROVIDER_QUOTA` | Check the provider account’s credit and request limits before retrying. |

Record time, route, error code and any `trace_id`. [Chat](../backend/app/api/chat.py) logs unexpected exceptions as `Turn failed [reference]` with the exception type. The launcher disables access logs. Keep logs, backups and reports private. Omit prompts, addresses, credentials, cookies and invite links from shared diagnostics.

## Verify in isolation

Install [development dependencies](../backend/requirements-dev.txt), run `npm --prefix frontend ci`, then `python -m playwright install chromium` or set `CHROME_PATH`.

Run [`python scripts/verify.py --full`](../scripts/verify.py) for disposable SQLite and loopback services, the built-in model and disabled live weather. Reports go to `artifacts/check-*/`. Optional full checks accept `--postgres-bin PATH` for a temporary PostgreSQL cluster and `--inspector` after [installing Inspector locally](MCP.md#test-with-the-official-inspector). Standalone checkout scripts create accounts and orders on their target server.
