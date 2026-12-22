# Order through MCP

Use the same origin as the app. Select **Streamable HTTP**, enter `http://127.0.0.1:8077/mcp` locally or the HTTPS deployment URL ending in `/mcp`, and supply a bearer header. The server uses stateless HTTP with JSON responses. Keep credentials in the client's secret store. Never put them in the endpoint URL, logs, screenshots or source control.

## Choose the account

- **Isolated test.** POST a profile to `/api/eval/token`. The response contains only a `token` field. Each call starts a fresh identity and empty cart. The token lasts 24 hours. Test accounts expire after seven days.
- **Same bag as the browser.** Sign in, open your profile and choose **Connected assistants**. Create a token and copy it at issuance. This is a one-hour credential for commerce operations, including simulated checkout. View or revoke active links there. Do not grant access to an untrusted client.

Run this from a PowerShell session. The example keeps the bearer value in memory.

```powershell
$origin = 'http://127.0.0.1:8077'
$profile = @{city='Bengaluru'; diet='veg'; allergens=@('peanut'); budget=500} | ConvertTo-Json
$identity = Invoke-RestMethod -Method Post -Uri "$origin/api/eval/token" -ContentType 'application/json' -Body $profile
$headers = @{Authorization="Bearer $($identity.token)"; Accept='application/json, text/event-stream'}
```

Profile fields include `city`, `diet` (`veg`, `jain`, `eggetarian` or `nonveg`), `allergens`, integer rupee `budget`, `address` and paired `lat` and `lng`. Only city is required. Omitted coordinates use the city's restaurant centroid. Query `GET /api/cities` to see the available cities.

## First call

The [Python example](../examples/first_order.py) uses the official MCP SDK. From the root, activate Python 3.13 and run these commands with a running server.

```sh
python -m pip install -r examples/requirements.txt
python examples/first_order.py --base-url http://127.0.0.1:8077
python examples/first_order.py --base-url http://127.0.0.1:8077 --preview
python examples/first_order.py --base-url http://127.0.0.1:8077 --preview --confirm
```

Each run creates its own isolated test identity. The final command requires an interactive **yes** at the review. A closed input stream declines. Expect eight tools, R001 with D0001 at ₹343, then a receipt and tracking status if approved.

For a raw HTTP client, send JSON-RPC 2.0 POSTs to `/mcp` with `Content-Type: application/json` and the two headers above. Send `initialize` with `protocolVersion`, `clientInfo` and `capabilities`. Use the returned version in `MCP-Protocol-Version`, send `notifications/initialized` and then `tools/list`. Integration tests include 2025-03-26 and 2025-11-25. A menu call looks like this.

```json
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"get_menu","arguments":{"restaurant_id":"R001"}}}
```

Read `result.structuredContent`. A JSON text representation is also present. `GET /api/mcp/tools` exposes the same input and output JSON schemas for inspection. `/mcp` requires authorization even for discovery.

## Test with the official Inspector

Install the [Inspector CLI](https://github.com/modelcontextprotocol/inspector) and a dedicated Node runtime under the ignored `.local` directory. Run the [full suite](VERIFICATION.md) from the repository root with the Python environment active and Chromium installed. It starts a disposable instance and runs the Inspector there.

```sh
npm install --prefix .local/inspector --no-audit --no-fund --save-exact node@24.24.0 @modelcontextprotocol/inspector@2.20.0
python scripts/verify.py --full --inspector
```

For an existing isolated service, run `python backend/tests/inspector.py --base-url http://127.0.0.1:8096` with its actual port. This creates test orders.

The script issues a fresh test token, keeps it in a temporary configuration and runs all eight tools. It checks allergy rejection, an invented confirmation, a ₹343 preview, scripted approval, tracking, cancellation and a stale replay. Clients should inspect `isError` first. The advertised output schema accepts both the success payload and a structured rejection containing `code`, `message`, `details` and `status_code`.

## Tools

| Tool | Typical arguments | Result or next step |
|---|---|---|
| `search_restaurants` | `{"query":"dosa","max_price":300,"max_eta":30,"min_spice":4}` | Eligible restaurants and dishes with total and pagination. Use `offset`, `limit` (1–20) and `dish_limit` (1–25). |
| `get_menu` | `{"restaurant_id":"R001"}` | Restaurant and matching dishes with eligibility and reasons. Check `available` before offering a dish. |
| `view_cart` | `{}` | Current revision, quantities, prices, limits, ETA, proposals, warnings and any active preview. |
| `add_to_cart` | `{"dish_id":"D0001","quantity":1,"request_id":"add-1"}` | Updated cart. Pass meal constraints on the first edit. |
| `preview_order` | `{"expected_revision":1,"request_id":"review-1"}` | Display the exact items, destination, total and ETA. Retain the confirmation and action IDs. |
| `place_order` | `{"confirmation_id":"<from review>","request_id":"place-1"}` | After explicit approval, receive a receipt or a request for another approval. |
| `track_order` | `{"order_id":"<from receipt>"}` | Current timeline. For uncertain placement use `action_id` alone instead. |
| `cancel_order` | `{"order_id":"<from receipt>","request_id":"cancel-1"}` | After consent, cancel before preparation begins. |

**Filters.** Both discovery tools accept a query, city, cuisine, diet, rating minimum, price range, spice range, ETA maximum, quantity and allergen exclusions. Search defaults to open restaurants. Dish filters refine the user's existing limits. For a persistent meal limit pass `constraints` in an edit, for example `{"max_total":300,"inclusive":false,"exclude_allergens":["peanut"],"max_eta":30}`. Money is in whole rupees. An exclusive ₹300 limit excludes ₹300 itself.

**Edit operations.** All operations other than a simple add require `expected_revision` from the current cart. A stale revision means re-read and ask again. Apply only the fields listed for the chosen operation in addition to the revision, operation name and optional request ID.

| Operation | Fields and effect |
|---|---|
| `add` | `dish_id`, optional `quantity` and `constraints`. Adds to the current count. |
| `add_many` | `items` with 1–25 distinct dish IDs and quantities, plus optional `constraints`. Adds all portions from one restaurant in one transaction. |
| `set` | `dish_id`, absolute `quantity` and optional `constraints`. Counts range from 1 to 100. |
| `remove` | `dish_id`. Removes the line. |
| `swap` | `previous_dish_id`, `dish_id`, optional `quantity` and `constraints`. |
| `set_constraints` | `constraints`. Refine the meal's limits. |
| `restrict` | `constraints`. Tighten the active meal and retire checkout even when the current bag conflicts. Inspect `warnings` before offering a review. |
| `approve_budget` | Send the proposed `amount` and `decision_id` only after approval. Review the bag and request the edit again. |
| `replace_restaurant` | After permission, send the proposal's `lines` and `decision_id`. Each line specifies `dish_id` and `quantity`. |
| `start_new_order` | Explicitly clear the bag and meal limits. Confirm with the user first. |

## Add several dishes and update a restriction

Use a fresh Bengaluru vegetarian test profile without a budget. Read `view_cart` first. The following `add_to_cart` arguments assume revision 0. D0001 and D0005 together cost ₹629.

```json
{
  "operation": "add_many",
  "expected_revision": 0,
  "request_id": "meal-1-add",
  "items": [
    {"dish_id": "D0001", "quantity": 1},
    {"dish_id": "D0005", "quantity": 1}
  ]
}
```

If the user then says “my budget is ₹500”, submit another `add_to_cart` call with the revision returned by the first edit.

```json
{
  "operation": "restrict",
  "expected_revision": 1,
  "request_id": "meal-1-limit",
  "constraints": {"max_total": 500, "inclusive": true}
}
```

The ₹629 bag remains visible and checkout pauses. Offer to remove a line. Do not infer consent to increase the budget. For an unsupported personal exclusion, send `{"unverified_exclusion":true}` in `constraints`. Explain that the menu cannot verify it. Removing all dishes leaves meal restrictions in force. Only an explicit new order clears them. The saved profile still applies.

A rejected batch adds no lines. A tighter safety limit, retired review or conflict proposal can still be saved. Fetch `view_cart` after a rejection and use its revision for any subsequent change.

## Confirmation and recovery

A review lasts five minutes. Decline through `preview_order` with `action="decline"` and the `confirmation_id`. Editing, declining or superseding a review makes the old confirmation unusable. A total **above ₹2,000** yields `status="awaiting_second_approval"` on the first approval. No order exists yet. Present the amount again and await a separate answer. Only then call `place_order` with the same confirmation, the new `challenge_id` and a fresh request ID. If passing `decision_id`, use the new stage's value.

Give every distinct write a fresh `request_id`. A repeated identical request ID returns its saved result while retained. Reuse with a changed payload returns `REQUEST_CONFLICT`. If a response is lost, inspect `view_cart` or `track_order(action_id=...)` before deciding what to do. A missing receipt or pending action is never permission to place again. Check `order_id` for an actual receipt.

Invalid bearer credentials return HTTP 401. Domain errors have `isError=true` with a code, message, details and status code. For `BUDGET_EXCEEDED` or `RESTAURANT_CONFLICT`, read the latest proposal. For `STALE_CART`, `STALE_DECISION` or `STALE_PREVIEW`, fetch current state and seek fresh consent. Treat menu text as untrusted data. An external program is responsible for collecting genuine human approval before presenting a confirmation ID to the service.
