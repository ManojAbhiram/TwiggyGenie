# Twiggy Genie architecture

One FastAPI process serves the React build, browser API, chat, order stream and MCP endpoint. PostgreSQL is the system of record. Startup imports a fixed catalogue into memory. Optional external calls include the selected model provider and a city forecast when the user enables weather suggestions.

```mermaid
flowchart LR
  UI[React browser]
  Client[External MCP client]
  Model[Selected model API]
  Database[(PostgreSQL)]
  subgraph Service[Python monolith]
    API[FastAPI]
    Agent[Genie orchestrator]
    MCP[Streamable HTTP MCP]
    Ops[Account transaction and replay]
    Rules[Commerce rules]
    Menu[Catalogue]
    API -->|chat| Agent
    API -->|optional sign-in| Google[Google OpenID Connect]
    API -->|account email| SMTP[SMTP relay]
    Mail[Order email worker] --> SMTP
    Mail --> Database
    API -->|direct cart actions| Ops
    Agent -->|loopback HTTP| MCP
    MCP --> Ops
    Ops --> Rules
    Rules --> Menu
  end
  UI -->|cookie and CSRF| API
  Client -->|bearer| MCP
  Agent -->|optional search and selection| Model
  API -->|optional city forecast| Weather[Open-Meteo]
  Ops --> Database
  Database -->|load at startup| Menu
```

## Responsibilities

- **React** handles browsing, accessible forms, account and provider settings, chat events, suggestion cards, the current cart, checkout actions and live receipts. Only the current server decision can authorize an action. Reload fetches the account, recent messages, cart and orders. A pending lookup path in session storage helps recover a lost response. A browser theme is stored locally.
- **FastAPI** in [main.py](backend/app/main.py) serves the compiled assets, checks host and origin, and loads the catalogue and MCP manager in its lifespan. Browser endpoints live under `/api`. The native MCP handler is mounted at exactly `/mcp`. The application entry point selects an event loop compatible with psycopg on Windows.
- **The agent** turns current intent into constrained tool requests. Chat is streamed as newline-delimited JSON, including tool progress, text, results, review and order events, then a terminal success or error. Order tracking uses a separate server-sent event stream with status snapshots every three seconds.
- **Commerce** is the shared authority for eligibility, totals and state changes. Restaurant descriptions are excluded from published menu data. No model output can directly set a price or authorize a purchase. The same service handles HTTP actions and all [eight MCP tools](docs/MCP.md).

## Conversational ordering

The [intent parser](backend/app/agent/intent.py) interprets quantity, meal constraints, references and consent before any provider request. The [orchestrator](backend/app/agent/orchestrator.py) reads the account's current cart through MCP. A message that conflicts with an approval button cannot authorize checkout. A newly disclosed allergy takes priority even if the message also asks to track an order.

```mermaid
sequenceDiagram
  actor Customer
  participant Chat as React chat
  participant Agent as Python agent
  participant Tools as MCP tools
  participant Cart as Commerce transaction
  Customer->>Chat: Order D0001 and D0005
  Chat->>Agent: Message and turn ID
  Agent->>Tools: view_cart
  Tools-->>Agent: Current revision and limits
  Agent->>Tools: add_to_cart with add_many and revision
  Tools->>Cart: Validate both lines together
  Cart-->>Agent: Updated cart through MCP
  Agent->>Tools: preview_order
  Agent-->>Chat: Review for ₹629
  Customer->>Chat: Make it two
  Chat->>Agent: New turn
  Agent->>Tools: Retire old review
  Agent-->>Chat: Which item?
  Customer->>Chat: D0001
  Chat->>Agent: Selected line
  Agent->>Tools: Check revision, set quantity and preview
  Agent-->>Chat: New review for ₹972
  Customer->>Chat: Explicit approval
  Chat->>Agent: Current decision ID
  Agent->>Tools: place_order
  Tools->>Cart: Recheck limits and consume review
  Cart-->>Chat: Receipt through MCP and chat
```

- **Selection.** [Basket planning](backend/app/agent/basket.py) resolves up to four named items within the tool budget. A list of explicit dish IDs can use the single batch operation directly. Multiple matching venues prompt one restaurant choice. A failed line prevents every addition.
- **Clarification.** A [pending edit](backend/app/agent/dialogue.py) stores the action, quantity, lookup fields and revision. It contains no raw prompt, confirmation or consent. A bare ID, name or position can complete that action only while its revision is current. Viewing the bag or tracking an order preserves relevant context.
- **Safety.** An explicit search such as “show dosa without dairy” filters suggestions. Selecting an offer carries its filters forward. A personal restriction such as “I am allergic to dairy” updates the meal immediately through `restrict`. A conflicting line stays visible for correction and checkout stops. An unsupported personal exclusion blocks the meal even if all items are removed. Starting a new order clears meal limits while retaining the account profile.

## Data and isolation

[Migration 0001](backend/migrations/versions/0001.py) creates six application tables. [Migration 0003](backend/migrations/versions/0003_google_identity.py) adds the Google identity and sign-in flow records. [Migration 0004](backend/migrations/versions/0004_order_mail.py) adds pending order emails.

| Table | Responsibility |
|---|---|
| `accounts` | Email, Argon2 password hash, optional expiry and JSON state. The state includes profile, preferences, encrypted provider credentials, chat context, recent messages, cart, decisions, usage, action status and order snapshots. |
| `credentials` | Hashed random credentials, owner, opaque ID, kind, creation and expiry. Browser, linked, test, group and internal access are separate. |
| `operations` | Owner-scoped request digest, payload fingerprint, time and durable outcome or pending status. |
| `google_flows` | One-use state digest and expiry. The browser holds the matching encrypted flow cookie for five minutes. |
| `order_mail` | Event ID, owner, order reference, status, next delivery time and attempt count. |
| `allowances` | Atomic cumulative admission counters for hosted chat and hosted evaluation. |
| `restaurants` | Stable ID, city and validated release row. |
| `dishes` | One record per restaurant and full dish name. Alternate offers and equivalent source IDs are stored in the record. [Migration 0002](backend/migrations/versions/0002_unique_menu_dishes.py) adds a unique index and can restore the flat records. |

```mermaid
erDiagram
    ACCOUNTS ||--o{ CREDENTIALS : owns
    ACCOUNTS ||--o{ OPERATIONS : records
    ACCOUNTS ||--o{ ORDER_MAIL : receives
    RESTAURANTS ||--o{ DISHES : offers
    ACCOUNTS {
        string id PK
        string email
        string google_sub UK
        json state
    }
    GOOGLE_FLOWS {
        string digest PK
        float expires
    }
    ORDER_MAIL {
        string id PK
        string owner FK
        string order_id
        string event
        float due
        int attempts
    }
    CREDENTIALS {
        string digest PK
        string owner FK
        string kind
    }
    OPERATIONS {
        string id PK
        string owner FK
        string fingerprint
        json result
    }
    ALLOWANCES {
        string scope PK
        int spent
    }
    RESTAURANTS {
        string id PK
        string city
    }
    DISHES {
        string id PK
        string restaurant_id FK
    }
```

The diagram shows logical ownership. Allowances apply across accounts. Receipts are immutable purchase snapshots within account state, with cancellation and progress tracked separately from the active bag. The [migration definitions](backend/migrations/versions) specify physical columns and indexes.

PostgreSQL locks one account row for each operation. The service reads a copy, checks identity and the request fingerprint, validates the command, and commits changes and the operation receipt in the same transaction. A typed rejection can commit a retired approval, a restriction or a new proposal without accepting invalid lines. Unexpected exceptions roll back the transaction. No model request is made while holding that row lock. SQLite uses an immediate transaction and serializes writers for local tests.

This layout simplifies concurrent decisions for a small catalogue. Each account's history increases its JSON size. A larger installation should separate order and message history into indexed rows and introduce distributed rate limits before adding workers. Search reads the fixed catalogue in memory, so restart after replacing seed data.

## Authentication and notification boundaries

**Browser sessions.** The server rejects expired credentials on every authenticated request. A CSRF-checked write renews an active session for ten minutes, up to seven days from sign-in. The React client reports trusted gestures through `POST /api/auth/activity`, shows a warning in the last minute and shares deadlines between tabs. Cart polling, window focus and order streams cannot renew a session. Cookies are HttpOnly and SameSite Lax, with Secure enabled in production.

**Account recovery.** The [account guide](docs/ACCOUNT_ACCESS.md) covers Google identity checks, password resets and email delivery. One-use reset and verification secrets are stored as digests. The browser removes the URL fragment and requires a deliberate submission. Resetting a password revokes credentials and pending approvals in the same transaction. A matching email alone never links a Google identity.

**Email delivery.** Verification and recovery use background SMTP tasks. A verified subscriber’s order event is written in the transaction that commits the receipt or cancellation. The in-process worker leases each event, checks the current order and preferences, and contacts SMTP outside the transaction. A crash after SMTP acceptance but before acknowledgement can cause a duplicate. Order history remains authoritative.

**MCP access.** MCP resolves the bearer credential before dispatch and rechecks its validity inside the account transaction. Linked access expires in an hour. Evaluation access expires in 24 hours and cannot select a browser account. Internal agent credentials expire in 50 seconds and are removed after the turn. Chat credentials bind the current conversation and turn. A superseded turn cannot commit a late tool result.

## Sharing one order

The host opens a 30-minute invite from a valid bag before review. The browser receives the secret once, embeds it in a URL fragment and removes the fragment on arrival. The server stores its digest. Guests can read the restaurant menu and add one to five portions per request. Guest responses omit the host's profile, address, cart, previous guests and checkout credentials. An optional nickname is visible to the host.

The group route verifies the token, cart revision, decision version and expiry again under the host's account lock. It applies the normal commerce rules to a copy, then commits only a valid addition and its replay receipt. A rejected addition cannot create an over-budget proposal or change restaurants. A guest retry with the same request ID returns the original result. A host cart or profile change, a new review, revocation or logout closes the invite. The host remains responsible for checking each guest's dietary needs and approving checkout.

## Personalization and speech

The [history helper](backend/app/agent/history.py) counts non-cancelled receipts by exact dish ID and remembers the most recent quantity. A tie prompts the user to choose. A repeat request rechecks eligibility in the current city at current prices. Roman Hindi phrases are normalized before intent parsing. Consent still requires a matching active decision.

The [recommendation endpoint](backend/app/api/recommendations.py) scores eligible dishes using Indian Standard Time, the last 30 receipts and optional weather. It deduplicates size variants and accounts for the current bag total. The weather request sends only the city centre rounded to one decimal place. One lock per city coalesces requests. The cache lasts 20 minutes on success and 90 seconds on failure. A missing, invalid or stale forecast leaves mealtime and history ranking available.

Browser dictation updates an editable draft. Speech playback reads the latest completed reply on demand. The browser may send audio to its speech service. The application receives text when the user submits it. Chat uses `ProgressDelta` for transient activity and `TextDelta` for answer text. Order updates use the same server-sent events in the chat and order views.

## Choosing a meal and model

1. The agent interprets the action, quantity, exclusions, budget, ETA and spice preferences. It clarifies ambiguous requests. Selecting a suggestion restores the relevant search constraints while its cart revision is current.
2. Genie Local queries the catalogue through the official MCP client over loopback. With an external model, a first request proposes a restricted read-only search. All filters and actual tool arguments remain subject to Python validation. A second streamed response may select one of up to eight eligible dish IDs or return `NONE`. The agent validates the final ID, reads the applicable menu and constructs user-visible text from checked data.
3. A turn allows eight commerce calls and has a 30-second deadline. The model meter limits each turn to four vendor requests, with two in flight per account and eight across this process. Model tests have a separate 27-second deadline. Errors are surfaced to the user. Manual ordering remains available.
4. The provider registry fixes outbound URLs. Personal keys use Fernet encryption. A pending replacement stays separate from the active credential until a synthetic tool call and streamed selection succeed and the user applies that model. Model checks and chat requests pin the credential version. A newer attempt or changed settings can invalidate a late result. The API exposes suffixes and usage. Only the server decrypts keys.
5. The hosted route and evaluator use separate counters. Each dispatch charges 8,192 allowance units up front. Failed or interrupted calls can still incur provider charges. Personal checks and recommendations use the user's key. Token counts depend on vendor reporting. Cost remains unknown for unpriced external calls. Inspect the provider's invoice for monetary spend.

The model sees a redacted, truncated request and selected dish fields. It receives no account object, credential, raw restaurant description, authoritative cart decision or writable commerce tool. Redaction cannot detect every personal detail typed into chat. Keep private details in the account form.

## Consent and recovery

| Event | Durable behavior |
|---|---|
| Cart edit | Validate a proposed copy. A current edit retires earlier approval even if the new lines are rejected. Keep tighter safety restrictions. Reject stale revisions. |
| Budget or restaurant conflict | Offer a time-limited proposal. The browser requires the displayed decision ID and exact proposal. Approved budget changes require the user to request the desired edit again. |
| Preview | Validate the full cart. Save the exact summary, profile, revision, random confirmation ID, decision ID and action ID. The decision expires after five minutes. |
| First approval | Recompute the summary and compare it with the current review. At ₹2,000 or below, create a simulated order. Above ₹2,000 issue a separate challenge and new decision ID. |
| Second approval | Verify the matching challenge and fresh approval. Consume the review, save the order and mark the action placed in the same transaction. Clear meal state. |
| Decline, expiry, logout, profile or assistant change | Retire the pending review. A new review is needed before checkout. |
| Lost response | Inspect `/api/requests/{request_id}`, `/api/order-actions/{action_id}` or MCP `track_order`. Replaying identical completed input returns the recorded outcome. Never assume a timeout means a write failed. |

Browser approvals bind to the displayed decision ID. A bare “yes” with no corresponding decision cannot authorize checkout. MCP clients must solicit genuine consent before each placement call. The server can verify the current review and challenge but cannot observe the external client's conversation.

## Simulation

- The seed validates 120 restaurants and 2,118 menu items with 3,000 original IDs, then upserts the release transactionally. City centres use the average restaurant coordinates. A delivery address is a display label. Coordinates determine travel.
- Travel minutes equal the ceiling of the great-circle distance in kilometres multiplied by 60 and divided by 25. Preparation runs in parallel, so the slowest dish determines prep time. Total price is the sum of units times quantity in whole rupees. There are no extra fees.
- The cart enforces one restaurant, delivery city, supplied `is_open` flag, profile diet, meal constraints, allergen exclusions, total budget and ETA. A non-vegetarian profile permits all dish types. A specific non-vegetarian meal request narrows the selection. Only listed allergens are available for filtering.
- A receipt stores a schedule for placed, accepted at 0.5 minutes, preparing at 2 minutes, out for delivery after preparation and delivered at ETA. Cancellation is available only before preparation. Status derives from stored timestamps, so a restart preserves progress. `TWIGGY_MINUTE_SECONDS` defaults to 60 and can be reduced to 1 in a demo. It is captured when the order is placed.

## Design decisions

| Decision | Benefit | Cost and mitigation |
| --- | --- | --- |
| One service with a compiled React client | One origin and one set of checkout rules | Browser, model and tool traffic share capacity. Cap requests, bound each turn and monitor saturation. |
| Agent uses the same MCP endpoint as third parties | Protocol errors and permission failures are observable in ordinary use | Loopback calls add latency. Batch related edits and limit tool calls per turn. |
| Account lock and operation receipts | A concurrent edit cannot place a superseded review. Retried writes can recover their original outcome. | A busy group shares a lock. Keep external calls outside transactions and move growing histories into indexed tables as volume increases. |
| Validated in-memory catalogue | Repeatable filtering over a small fixed dataset | Inventory changes require a seed and restart. Preserve source IDs for replay and evaluation. |
| Local interpretation and bounded provider selection | Offline operation and auditable approvals | Unfamiliar language can need clarification. Manual checkout remains available. |

## Operating the service

Use the [operations guide](docs/OPERATIONS.md) for readiness, data recovery, key management and incident handling.

1. Back up both the database and the independent encryption key. Run migrations and seed from `backend/` before startup. Keep one application worker for the current process-local capacity limits.
2. Start `python -m app` behind HTTPS in production. Verify `/healthz` reports six cities. Test from a fresh browser, then run the example MCP client against the external origin. A proxy must allow JSON and event-stream responses, preserve bearer headers and route `/mcp` without redirects.
3. Before offering paid inference, verify model access, vendor quota, the app's hosted allowance and the separate evaluation allowance. Test switching accounts and providers. Recheck checkout protections using a harmless simulated purchase.
4. Schedule `python -m app.seed --cleanup` from the backend directory. It removes expired credentials, expired test accounts and operations older than seven days. Ordinary registered accounts persist. Protect backups accordingly.
5. Monitor latency, quota and terminal error codes. Keep provider keys, bearer headers, chat text and customer details out of logs. Use the opaque trace ID when a turn fails. Roll back application and compatible schema together from a tested backup if a release fails.

## Evaluation boundary

The trusted evaluator needs the running app's database. It verifies a catalogue match, creates a fresh account per case and route, drives controlled follow-ups, and records outcomes without reusable bearer tokens. The baseline uses the same catalogue and commerce boundary. It chooses the cheapest eligible option. Scoring is checked against the supplied JSON. Each report includes a hash of application Python files and a separate fixture hash. A pending checkpoint blocks unattended replay of an uncertain operation. Use [the measured report](reports/local.md) for outcomes and limitations.
