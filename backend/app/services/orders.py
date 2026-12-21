"""Immutable receipts plus a persisted simulation schedule. Timestamps are Unix seconds."""

import math
import os
from secrets import token_hex

from app.errors import Problem


def create(state: dict, review: dict, now: float) -> dict:
    scale = max(1.0, min(60.0, float(os.getenv("TWIGGY_MINUTE_SECONDS", "60"))))
    order_id = "TG-" + token_hex(8).upper()
    summary = {
        k: review[k] for k in ("lines", "restaurant", "address", "eta_minutes", "total", "action_id")
    }
    prep = max(line["prep_minutes"] for line in review["lines"])
    eta = review["eta_minutes"]
    times = [
        ("PLACED", 0),
        ("ACCEPTED", 0.5),
        ("PREPARING", 2),
        ("OUT_FOR_DELIVERY", min(prep, eta - 0.5)),
        ("DELIVERED", eta),
    ]
    schedule = [{"status": status, "at": now + minutes * scale} for status, minutes in times]
    record = {
        **summary,
        "order_id": order_id,
        "minute_seconds": scale,
        "schedule": schedule,
        "created_at": now,
        "arrives_at": schedule[-1]["at"],
        "cancel_until": schedule[2]["at"],
    }
    state.setdefault("orders", {})[order_id] = record
    return present(record, now)


def present(record: dict, now: float) -> dict:
    timeline = [event for event in record["schedule"] if event["at"] <= now]
    status = timeline[-1]["status"] if timeline else "PLACED"
    remaining = max(0, math.ceil((record["arrives_at"] - now) / record["minute_seconds"]))
    return {
        **{k: v for k, v in record.items() if k not in ("schedule", "minute_seconds")},
        "can_cancel": status in ("PLACED", "ACCEPTED") and now < record["cancel_until"],
        "timeline": timeline,
        "status": status,
        "remaining_minutes": 0 if status == "CANCELLED" else remaining,
    }


def owned(state: dict, order_id: str) -> dict:
    record = state.get("orders", {}).get(order_id)
    if record is None:
        raise Problem("ORDER_NOT_FOUND", "Order not found. Check the order ID in this account.", 404)
    return record


def cancel(state: dict, order_id: str, now: float) -> dict:
    record = owned(state, order_id)
    current = present(record, now)
    if current["status"] == "CANCELLED":
        return current
    if not current["can_cancel"]:
        raise Problem(
            "TOO_LATE_TO_CANCEL",
            "Cancellation closes when preparation starts. Track your order instead.",
            order_status=current["status"],
        )
    record["schedule"] = [*current["timeline"], {"status": "CANCELLED", "at": now}]
    return present(record, now)


def track(state: dict, order_id: str | None, action_id: str | None, now: float) -> dict:
    if order_id:
        return present(owned(state, order_id), now)
    result = state.get("actions", {}).get(action_id)
    if not result:
        raise Problem(
            "ACTION_NOT_FOUND", "Unknown action. Check your order history before retrying.", 404
        )
    return {"action_id": action_id, **result}
