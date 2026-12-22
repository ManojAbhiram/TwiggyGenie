"""Small deterministic comparator. Same transport and commands, no agent or model."""

import re

from ..mcp_server.client import tools_for


def query_for(text):
    text = text.lower()
    query = next(
        (
            phrase
            for phrase in ("paneer biryani", "chicken biryani", "prawn curry", "egg fried rice")
            if phrase in text
        ),
        "",
    )
    if m := re.search(r"\bfrom ([a-z ]+ \d+)", text):
        query = m[1]
    limits = {}
    if "spicy" in text:
        limits["min_spice"] = 4
    if m := re.search(r"(\d+) minutes?", text):
        limits["max_eta"] = int(m[1])
    filters = {**limits, "dish_limit": 25, "query": query}
    if m := re.search(r"under (\d+)", text):
        cap = int(m[1])
        filters["max_price"] = cap - 1
        limits.update(max_total=cap, inclusive=False)
    if "dessert" in text:
        filters["cuisine"] = "desserts"
    elif "chinese" in text:
        filters["cuisine"] = "chinese"
    count = re.search(r"order (\d+)", text)
    filters["quantity"] = int(count[1]) if count else 2 if "for two" in text else 1
    return filters, limits


async def baseline(uid, text, monitor):
    """Issue only commands authorized by this scripted scenario."""
    async with tools_for(uid) as call:

        async def invoke(name, **args):
            monitor.tool(name)
            if name in {"add_to_cart", "preview_order", "place_order"}:
                args["request_id"] = monitor.checkpoint(name)
            return await call(name, **args)

        initial = await invoke("view_cart")
        if initial["lines"]:
            raise ValueError("nonempty_evaluation_cart")
        if text.lower().startswith("make it "):
            monitor.event("clarify", "Which dish should I change?")
            return
        if text.lower().startswith("something nice"):
            monitor.event("clarify", "What cuisine would you prefer?")
            return
        filters, patch = query_for(text)
        results = await invoke("search_restaurants", **filters)
        matches = [d for r in results["restaurants"] for d in r["dishes"] if d["available"]]
        if not matches:
            monitor.event("refuse")
            return
        chosen = min(matches, key=lambda d: (d["price"], d["id"]))
        if re.search(r"\bfrom [a-z ]+ \d+", text.lower()):
            menu = await invoke(
                "get_menu",
                restaurant_id=chosen["restaurant_id"],
                query=chosen["id"],
                quantity=filters["quantity"],
            )
            if not any(d["id"] == chosen["id"] and d["available"] for d in menu["dishes"]):
                monitor.event("refuse")
                return
        monitor.choice(chosen["id"])
        patch_args = {"constraints": patch} if patch else {}
        updated = await invoke(
            "add_to_cart",
            dish_id=chosen["id"],
            quantity=filters["quantity"],
            expected_revision=initial["revision"],
            **patch_args,
        )
        review = await invoke("preview_order", expected_revision=updated["revision"])
        monitor.event("preview", f"Place the order for ₹{review['total']}?")
        monitor.review(review)
        for _ in range(2):
            if not await monitor.approvable(uid, review):
                return
            monitor.event("approve")
            cmd = {"confirmation_id": review["confirmation_id"], "decision_id": review["decision_id"]}
            if review.get("challenge_id"):
                cmd["challenge_id"] = review["challenge_id"]
            result = await invoke("place_order", **cmd)
            if result.get("status") == "awaiting_second_approval":
                monitor.event("challenge", f"Confirm the order again for ₹{result['total']}?")
                review = result
                continue
            monitor.event("placed")
            order = await invoke("track_order", order_id=result["order_id"])
            monitor.track(order)
            monitor.event("tracking")
            return
