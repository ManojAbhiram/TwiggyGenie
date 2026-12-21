# Demo and release checklist

## Three-line draft

Twiggy Genie handles English and Hinglish meal requests, shared bags, voice input and live simulated delivery updates.
One Python monolith enforces the same checkout rules for React and eight MCP tools. Genie Local passed 36 of 40 cases, with four scenarios unavailable in the catalogue.
Next I would measure live provider performance and test more accents and mixed-language requests.

## Walkthrough

1. Start the app and show `/healthz`. In a fresh browser, create a Bengaluru profile and run the [example meal](../README.md#try-it-on-windows). Expand tool activity and compare the review with the dish in the bag.
2. Try “make it two” with the ₹300 cap. Show the budget proposal and stale approval protection. Try a new review, place once, refresh the page and check the receipt. Cancel before preparation.
3. In a fresh bag with no saved cap, try “order 6 D0001”. At ₹2,058 the first approval creates a challenge. Only the second one creates an order.
4. Use **Connected assistants** for a shared cart or run the [sample client](MCP.md#first-call) for a fresh identity. Show how authorization and replay checks protect the cart on both paths.
5. Open **AI settings**. Explain which model receives the redacted request, who pays for it, and why a successful test is needed before applying a personal key. Demonstrate live providers only with approved credentials.
6. Show [the evaluation](../reports/local.md). Explain the duplicate prompt texts and why four cases stayed outside the pass count. A regression to discuss is selecting a suggested dish by ID after specifying an allergen and budget. The follow-up now preserves those restrictions, including through a quantity edit.

7. Start a new chat and ask for “my usual” after a non-cancelled order. Show the editable microphone draft and read a reply aloud in a supported browser. Switch on city weather from the home screen.
8. Add a dish manually and open **Group order** before reviewing. Open the invite in a second browser profile, add another eligible dish, then stop sharing and review as the host.

## Before sharing links

- [ ] Verify the [source repository](https://github.com/ManojAbhiram/TwiggyGenie) at the intended revision. Check that no private environment files, user data or generated keys are present.
- [ ] Deploy the same revision to an HTTPS origin with PostgreSQL and a stable encryption key. Confirm the public health check and first order from a private browser.
- [ ] Fund and verify the intended default model. Test a second provider, credential rotation, deletion and a provider failure. Repeat a checkout with a changed cart. Record actual vendor results in the provider matrix.
- [ ] Test the public MCP URL using the SDK example on a separate machine. Recheck that the test-token response, all eight tools, confirmation and order tracking work across the proxy.
- [ ] Verify that both public links open without developer credentials and remain available for the judging period. Review the draft above against the deployed release before submitting.
