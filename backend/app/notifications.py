"""Deliver simulated order updates outside checkout, including after a restart."""

import asyncio
import logging
import time
from contextlib import asynccontextmanager, suppress

from sqlalchemy import delete, insert, select, update
from sqlalchemy.exc import SQLAlchemyError

from . import db, mail

log = logging.getLogger(__name__)
queue = db.order_mail
RETRY_SECONDS = (30, 120, 600, 1800)


def subscribed(state):
    return state.get("email_verified") and state.get("order_emails", True)


async def enqueue(conn, uid, state, order):
    """Called under the owner's lock. Persist only references, never mail bodies or addresses."""
    status = order.get("status")
    if status not in {"PLACED", "CANCELLED"} or not mail.enabled() or not subscribed(state):
        return
    oid = order["order_id"]
    events = [(status, time.time())]
    if status == "PLACED":
        events.append(("DELIVERED", order["arrives_at"]))
    else:
        await conn.execute(delete(queue).where(queue.c.owner == uid, queue.c.order_id == oid))
    for event, due in events:
        await conn.execute(
            insert(queue).values(
                id=db.digest(f"{uid}|{oid}|{event}"),
                owner=uid,
                order_id=oid,
                event=event,
                due=due,
                attempts=0,
            )
        )


async def claim(now):
    """Lease one due row. A stopped worker leaves the event available for retry."""
    async with db.transaction() as conn:
        row = (
            (
                await conn.execute(
                    select(queue)
                    .where(queue.c.due <= now)
                    .order_by(queue.c.due, queue.c.id)
                    .limit(1)
                    .with_for_update(skip_locked=True)
                )
            )
            .mappings()
            .first()
        )
        if not row:
            return None
        await conn.execute(
            update(queue).where(queue.c.id == row.id).values(due=now + 180, attempts=row.attempts + 1)
        )
        return row


async def deliver(row):
    async with db.engine.connect() as conn:
        user = (
            await conn.execute(
                select(db.users.c.state, db.users.c.email).where(db.users.c.id == row.owner)
            )
        ).first()
    if not user or not user.email or not subscribed(user.state):
        return True
    order = user.state.get("orders", {}).get(row.order_id)
    if not order:
        return True
    cancelled = order["schedule"][-1]["status"] == "CANCELLED"
    if cancelled != (row.event == "CANCELLED") or (
        row.event == "PLACED" and order["arrives_at"] <= time.time()
    ):
        return True
    label = {"PLACED": "confirmed", "CANCELLED": "cancelled", "DELIVERED": "delivered"}[row.event]
    lines = "\n".join(
        f"{line['quantity']} × {line['name']}  ₹{line['subtotal']}" for line in order["lines"]
    )
    body = (
        f"Your simulated order {row.order_id} was {label}.\n\n{lines}\n\n"
        f"Total ₹{order['total']}. No payment was taken.\n\n"
        f"View your order at {mail.origin()}/orders\n"
        "To turn off order emails, open Your profile in Twiggy Genie."
    )
    return await mail.send(user.email, f"Twiggy Genie order {row.order_id} {label}", body)


async def process_next():
    row = await claim(time.time())
    if not row:
        return False
    sent = await deliver(row)
    async with db.transaction() as conn:
        current = (queue.c.id == row.id) & (queue.c.attempts == row.attempts + 1)
        if sent or row.attempts >= len(RETRY_SECONDS):
            if not sent:
                log.warning("Order email retry limit reached")
            await conn.execute(delete(queue).where(current))
        else:
            await conn.execute(
                update(queue).where(current).values(due=time.time() + RETRY_SECONDS[row.attempts])
            )
    return True


async def run():
    while True:
        try:
            if not await process_next():
                await asyncio.sleep(2)
        except (SQLAlchemyError, OSError, TimeoutError) as exc:
            log.warning("Order mail worker paused (%s)", type(exc).__name__)
            await asyncio.sleep(5)


@asynccontextmanager
async def worker():
    task = asyncio.create_task(run()) if mail.enabled() else None
    try:
        yield
    finally:
        if task:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
