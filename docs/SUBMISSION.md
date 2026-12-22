# Reviewer walkthrough and release checklist

[Live application](https://twiggygenie-abhiram.run.place/) · [Public repository](https://github.com/ManojAbhiram/TwiggyGenie) · [MCP connection guide](MCP.md) · [Evaluation report](../reports/local.md)

## Three-line overview

Twiggy Genie lets people find meals, edit a cart in English or Hinglish and track simulated delivery.<br>
A React storefront and a Python service share eight authenticated MCP tools for search, dietary checks and confirmed checkout.<br>
Next I would compare multilingual ordering accuracy, latency and cost across live AI providers.

## Choose a review session

| Route | How to start | What the session covers |
| --- | --- | --- |
| Hosted website | Open the [live app](https://twiggygenie-abhiram.run.place/) in a private window. Browse as a guest or choose **Sign in → Create account**. Use an email address you control and a unique password. | Registration signs you in. Verify your email to receive order notifications. The hosted service has no shared reviewer password. |
| Temporary local login | Follow [Test login](../README.md#test-login). Use the URL, email and password printed by `python scripts/verify.py --demo`. | A disposable profile and database on a separate local port. Press Enter in the terminal to discard them. |
| External MCP client | Use the [Python example](MCP.md#first-call) against `https://twiggygenie-abhiram.run.place`. The client requests a fresh token and connects to `https://twiggygenie-abhiram.run.place/mcp`. | Each test identity starts with its own empty cart. To share the website cart, sign in and use **Your profile → Connected assistants** instead. |

## Walkthrough

For the examples, use **Genie Local**, select Bengaluru and enter a sample street. Choose a vegetarian diet, check **peanut** under **Exclude allergens** and leave the budget blank. Skip geolocation to use the city centre. The temporary reviewer account already has these settings. The screenshots use a separate automated profile with a ₹1,200 cap. Orders simulate delivery and take no payment.

### 1. Build and revise a meal

Ask **Order D0001 and D0005**. Show the ₹629 review and expand **Tool activity**. Ask **make it two**. Both items could change, so expect one question about which dish to update. Answer **D0001**. Check that two dosas and one idli total ₹972. The new review needs fresh approval.

![Revising a two-dish cart through one clarification](screenshots/fresh-review.png)

### 2. Change a restriction before checkout

Start a new order. Ask **Order D0003**, then **I am allergic to gluten**. The review disappears. On mobile, open the cart to see the conflicting ingredient and remove the dish. The gluten restriction remains active even when the bag is empty.

<img src="screenshots/mobile-conflict.png" alt="Mobile checkout paused because Rava Upma contains gluten" width="260">

### 3. Demonstrate separate purchase decisions

1. Start a new order. Ask **Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I am vegetarian**. Try **make it two**. Raising a meal budget requires permission and does not place the order.
2. Start a new order with no cap. Ask **order 6 D0001**. The total is ₹2,058. Show how the first approval creates a challenge. Only the second approval creates a receipt.
3. Show the updated status in chat. Reload the page and show the single receipt in **Orders**. Cancel before preparation or leave the order active to demonstrate **my usual**.

Open the [checkout implementation](../backend/app/services/cart.py) to explain consent. The server stores `confirmation_id` in the account's current preview. It compares the revision, profile and recalculated cart with the reviewed values and consumes the preview on placement. A high-value order keeps the same confirmation but requires a new challenge and a distinct second decision. A budget increase or a restaurant switch only authorizes the specified cart change.

### 4. Demonstrate interoperability

- In **Connected assistants**, issue a one-hour token for a trusted client. Show that an edit is visible through `view_cart` and revoke the link after the demonstration. Keep bearer values out of recordings.
- Open **AI settings**. The optional personal route uses **Save key → Ordering model → Test model → Apply settings**. Testing and chatting may incur charges on that provider account. The [AI usage log](AI_USAGE.md#runtime-model-use) explains what leaves the service. For a key-free demonstration, use Genie Local or the [offline settings preview](preview/README.md).
- For optional flows, show the editable microphone draft, speech playback and live tracking. Add a dish manually, create a group invite before review and open it in a second browser profile. Check that only the host can place the shared order.

### 5. Explain the evidence

Open the [architecture diagram](../ARCHITECTURE.md), [evaluation report](../reports/local.md) and [AI usage log](AI_USAGE.md). Explain which decisions use Python rules, where a model can suggest a dish and how MCP validates a proposed order.

Case 5 is a useful example. Its Pune profile has a ₹400 cap and asks for ten paneer biryanis. That request cannot reach the intended second approval above ₹2,000. Keep the supplied row in the denominator and show the [separate high-value test](VERIFICATION.md#interpret-the-evaluation). Compare the two routes on completed tasks, tool calls and latency. A successful clarification or refusal also counts as a pass when the task requires it.

## Hosted checks

The 22 December 2026 review covered [commit 3b80dbc](https://github.com/ManojAbhiram/TwiggyGenie/commit/3b80dbc749101cb74b5c7c1db529b33f433968fc). The [Actions run](https://github.com/ManojAbhiram/TwiggyGenie/actions/runs/51036922898) completed checks and deployment. The public repository was readable and the live release matched the tested commit. The guest view loaded in private desktop and mobile browser contexts.

A separate hosted MCP check discovered the eight tool schemas, placed one simulated order, tracked and cancelled it and rejected a reused confirmation. A ₹2,058 review paused for a second approval and was declined. The site blocked additions that exceeded the saved budget, contained a listed allergen, conflicted with the diet or came from a closed restaurant. The R023 search and menu responses omitted the untrusted description.

These observations apply to that revision. The [deployment job](../.github/workflows/checks.yml) runs after successful checks on a push to `main` and verifies the commit, homepage, health and account options. Those checks establish whether Google and email are configured. Completing Google sign-in, receiving a real message and using an external model each require a separate test.

In a private browser, a temporary hosted reviewer signed in, changed one D0001 to two portions and approved a single ₹686 simulation. Chat displayed the subsequent order updates. A separate Google authorization test checked the callback origin and denied-consent path. The production mail relay accepted one delivery test. The Google test stopped before account sign-in, and SMTP acceptance alone cannot establish inbox placement.

## Release checklist

Repeat these checks against the final candidate. Record the tested commit and date alongside the results.

- [ ] Check public access to the repository and live link. Review the actual commit dates against the [dashboard's five-day checklist](https://placement.acciojob.com/aiopen/). Review the tracked files and history for exposed credentials.
- [ ] Match the release in [health](https://twiggygenie-abhiram.run.place/healthz) with the successful [main workflow](https://github.com/ManojAbhiram/TwiggyGenie/actions/workflows/checks.yml). Follow the [deployment guide](ORACLE_CLOUD.md#continuous-deployment-from-main) if they differ.
- [ ] Run the hosted walkthrough in a private browser. Check chat edits, a new approval, tracking and receipt recovery after reload. Verify [Google sign-in and email delivery](ACCOUNT_ACCESS.md) independently using authorized test accounts.
- [ ] Repeat the eight-tool MCP check through the HTTPS proxy. Include [rejected edits](MCP.md#verify-rejected-edits), stale consent, high-value approval and receipt recovery.
- [ ] For any live model demonstrated, confirm quota and funding, then record the model, latency, usage and charges. Test credential replacement, disconnection and provider failure. Label simulated results separately.
- [ ] Check the [submission form](https://placement.acciojob.com/aiopen/) and [public rules](https://acciojob.com/aiopen/rules) before committing the links. Prepare the individual walkthrough, verify the three-line summary and keep both links available for judging. The organizer controls private tests and scoring.
