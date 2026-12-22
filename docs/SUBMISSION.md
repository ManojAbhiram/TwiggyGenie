# Reviewer walkthrough and release checklist

## Three-line overview

Twiggy Genie handles English and Hinglish meal requests, follow-up edits and simulated delivery tracking through a React storefront and eight MCP tools.<br>
The Python service enforces dietary restrictions, budget limits and explicit checkout approval. Genie Local passed 36 of 40 supplied cases, with four unavailable catalogue scenarios.<br>
Next I would evaluate live provider quality, latency and cost on a broader set of multilingual requests.

## Local walkthrough

Use the [temporary reviewer login](../README.md#test-login). Each scenario below assumes Bengaluru, vegetarian, no peanuts and no profile budget. The example images come from an automated account with a separate ₹1,200 test budget.

### 1. Build and revise a meal

Ask **Order D0001 and D0005**. Show the ₹629 review and expand **Tool activity**. Ask **make it two**. Genie should ask which dish to change. Answer **D0001**. Check that two dosas and one idli total ₹972. Show the new review before deciding whether to place it.

![Revising a two-dish cart through one clarification](screenshots/fresh-review.png)

### 2. Change a restriction before checkout

Start a new order. Ask **Order D0003**, then **I am allergic to gluten**. The review disappears. On mobile, open the cart to see the conflicting ingredient and remove the dish. The gluten restriction remains active even when the bag is empty.

<img src="screenshots/mobile-conflict.png" alt="Mobile checkout paused because Rava Upma contains gluten" width="260">

### 3. Demonstrate separate purchase decisions

1. Start a new order. Ask **Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I am vegetarian**. Try **make it two**. Raising a meal budget requires permission and does not place the order.
2. Start a new order with no cap. Ask **order 6 D0001**. The total is ₹2,058. Show how the first approval creates a challenge. Only the second approval creates a receipt.
3. Reload the page and show the single receipt in **Orders**. Cancel before preparation or leave the order active to demonstrate **my usual**.

### 4. Demonstrate interoperability

- In the profile, use **Connected assistants** to issue a short-lived credential for the same cart. Keep bearer values out of recordings. Alternatively run the [sample client](MCP.md#first-call) for a separate evaluator identity.
- Open **AI settings**. Show how to select a provider and test a model. Explain which request fields leave the application and who pays. Use the local assistant for a demonstration without vendor credentials.
- For optional flows, show the editable microphone draft, speech playback and live tracking. Add a dish manually, create a group invite before review and open it in a second browser profile. Check that only the host can place the shared order.

### 5. Explain the evidence

Open the [architecture diagram](../ARCHITECTURE.md), [report](../reports/local.md) and [AI usage log](AI_USAGE.md). Explain the four unexercised cases and the [separate tests](VERIFICATION.md#interpret-the-evaluation). Both local routes achieved the same pass count. The conversational route used more tools.

## Release checklist

Local engineering and evaluation can be reviewed without a public deployment. The following items require separate release work or organizer verification.

- [ ] Confirm the [repository](https://github.com/ManojAbhiram/TwiggyGenie) is publicly readable at the tested revision. Review its actual commit dates against the five-day requirement. Preserve genuine timestamps.
- [ ] Publish the tested revision at an HTTPS origin with PostgreSQL and a persistent encryption key. Verify health, account creation and a first order in a private browser.
- [ ] If offering a hosted provider, confirm funding and quota. Verify at least one additional provider, credential rotation, removal and provider failure using authorized credentials. Record the actual outcomes.
- [ ] Verify the public MCP endpoint from a separate machine. Check all eight tools, stale confirmation handling and receipt recovery through the proxy.
- [ ] Check the organizer’s current submission instructions, prepare the individual walkthrough and confirm that shared links will remain reachable for judging. Hidden tests and final scoring are controlled by the organizer.
