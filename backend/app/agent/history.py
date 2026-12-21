"""Only infer a preference from the signed-in customer's own placed orders."""

from collections import Counter


def prior_dishes(state: dict, *, last: bool) -> list[dict]:
    """Count occasions, not portions. A tie needs a choice, never an arbitrary winner."""
    history = [
        order
        for order in state.get("orders", {}).values()
        if order.get("status") != "CANCELLED"
        and not any(event["status"] == "CANCELLED" for event in order.get("schedule", ()))
    ]
    history.sort(key=lambda order: order["created_at"], reverse=True)
    if last:
        return history[0]["lines"] if history else []
    counts = Counter()
    latest = {}
    for order in history:
        for line in order["lines"]:
            dish = line["dish_id"]
            counts[dish] += 1
            latest.setdefault(dish, line)
    peak = max(counts.values(), default=0)
    return [latest[key] for key, count in counts.items() if count == peak]
