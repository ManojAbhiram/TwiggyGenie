"""Exercise the transactional order-mail queue with a temporary database and no SMTP."""

import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import create_async_engine

from app import auth, db, mail, notifications, operations, seed
from app.errors import Problem
from app.services import commerce

OWNER = "customer"
EMAIL = "owner@example.test"
ADDRESS = "Private address, Bengaluru"
PUBLIC = "https://orders.example.test"
QUEUE = notifications.queue


@pytest.fixture(scope="module", autouse=True)
def catalogue():
    commerce.load_catalogue(*seed.read_release())


@pytest.fixture
async def account(tmp_path, monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///" + (tmp_path / "outbox.db").as_posix())
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(db, "sqlite", True)
    monkeypatch.setenv("TWIGGY_MINUTE_SECONDS", "60")
    env = SimpleNamespace(now=1_800_000_000.0, messages=[], success=True, enabled=True)
    monkeypatch.setattr(notifications, "time", SimpleNamespace(time=lambda: env.now))
    monkeypatch.setattr(commerce, "time", lambda: env.now)
    monkeypatch.setattr(mail, "enabled", lambda: env.enabled)
    monkeypatch.setattr(mail, "origin", lambda: PUBLIC)

    async def send(to, subject, body):
        env.messages.append((to, subject, body))
        return env.success

    monkeypatch.setattr(mail, "send", send)
    state = db.initial(
        {
            "city": "Bengaluru",
            "address": ADDRESS,
            "lat": 12.968013,
            "lng": 77.587095,
            "diet": "veg",
            "allergens": ["peanut"],
            "budget": None,
        }
    )
    state.update(email_verified=True, messages=[{"content": "private conversation"}])
    try:
        async with engine.begin() as conn:
            await conn.run_sync(db.meta.create_all)
            await conn.execute(insert(db.users).values(id=OWNER, email=EMAIL, state=state))
            await conn.execute(
                insert(db.users).values(id="other", email="other@example.test", state=state)
            )
            env.cookie, session = await auth.issue(conn, OWNER, "web", 600)
            env.session = session["id"]
        yield env
    finally:
        await engine.dispose()


async def events():
    async with db.engine.connect() as conn:
        rows = await conn.execute(select(QUEUE).order_by(QUEUE.c.due))
        return [dict(row) for row in rows.mappings()]


async def review(quantity=1):
    await operations.operate(OWNER, "add_to_cart", {"dish_id": "D0001", "quantity": quantity})
    return await operations.operate(OWNER, "preview_order", {})


async def approve(preview, request_id="place"):
    args = {
        "confirmation_id": preview["confirmation_id"],
        "decision_id": preview["decision_id"],
        "request_id": request_id,
    }
    if preview["challenge_id"]:
        args["challenge_id"] = preview["challenge_id"]
    return await operations.operate(OWNER, "place_order", args, first_party=True)


async def cancel(oid, request_id="cancel"):
    return await operations.operate(OWNER, "cancel_order", {"order_id": oid, "request_id": request_id})


async def test_default_verified_delivery_has_minimal_payload_and_matches_simulated_time(account):
    preview = await review()
    assert not await events()
    order = await approve(preview)
    oid = order["order_id"]
    queued = await events()
    assert [(r["event"], r["due"]) for r in queued] == [
        ("PLACED", account.now),
        ("DELIVERED", order["arrives_at"]),
    ]
    assert all(row["owner"] == OWNER and row["order_id"] == oid for row in queued)
    assert not account.messages
    assert await notifications.process_next()
    assert not await notifications.process_next()
    account.now = order["arrives_at"] - 1
    assert not await notifications.process_next()
    account.now += 1
    assert await notifications.process_next()
    assert not await events()
    assert [m[1].split()[-1] for m in account.messages] == ["confirmed", "delivered"]
    for recipient, subject, body in account.messages:
        assert recipient == EMAIL and oid in subject and oid in body
        assert "1 × Mysore Masala Dosa" in body and "Total ₹343" in body
        assert "simulated" in body and "No payment" in body and PUBLIC + "/orders" in body
        assert "turn off order emails" in body
        for value in (
            EMAIL,
            ADDRESS,
            account.cookie,
            account.session,
            "peanut",
            "private conversation",
            preview["decision_id"],
            preview["confirmation_id"],
            preview["action_id"],
        ):
            assert value not in json.dumps(queued) and value not in subject + body


async def test_opt_in_requires_verified_email_and_opt_out_suppresses_queued_events(account):
    from app.main import app

    async with db.locked(OWNER) as state:
        state["email_verified"] = False
    await approve(await review())
    assert not await events()
    async with httpx.AsyncClient(
        base_url="https://testserver",
        transport=httpx.ASGITransport(app=app),
        cookies={auth.cookie: account.cookie},
    ) as client:

        async def change(enabled):
            return await client.patch("/api/me/notifications", json={"order_emails": enabled})

        assert (await change(True)).status_code == 403
        client.headers.update(
            {"X-CSRF-Token": auth.csrf(account.cookie), "X-Session-ID": account.session}
        )
        assert (await change(True)).json()["code"] == "EMAIL_UNVERIFIED"
        assert (await change(False)).json() == {"order_emails": False}
        async with db.locked(OWNER) as state:
            state["email_verified"] = True
        await approve(await review(), "opted-out")
        assert not await events()
        assert (await change("true")).status_code == 422
        assert (await change(True)).json() == {"order_emails": True}
        placed = await approve(await review(), "opted-in")
        assert len(await events()) == 2
        assert (await change(False)).is_success
        assert await notifications.process_next()
        account.now = placed["arrives_at"]
        assert await notifications.process_next()
        assert not account.messages and not await events()


async def test_worker_disabled_and_order_not_blocked_without_mail_configuration(account):
    account.enabled = False
    async with notifications.worker():
        order = await approve(await review())
        assert order["status"] == "PLACED"
        assert (await cancel(order["order_id"]))["status"] == "CANCELLED"
    assert not await events() and not account.messages


async def test_high_value_challenge_and_replayed_and_concurrent_approval(account):
    preview = await review(6)
    assert preview["total"] == 2058
    challenge = await approve(preview, "first")
    assert challenge["status"] == "awaiting_second_approval"
    assert await approve(preview, "first") == challenge
    with pytest.raises(Problem) as stale:
        await approve(preview, "stale")
    assert stale.value.code == "STALE_PREVIEW"
    assert not await events() and not await notifications.process_next()
    one, two = await asyncio.gather(approve(challenge), approve(challenge))
    assert one == two and one["status"] == "PLACED"
    assert len(await events()) == 2
    assert await notifications.process_next()
    assert await approve(challenge) == one
    assert len(account.messages) == 1 and "6 × Mysore Masala Dosa" in account.messages[0][2]
    assert [r["event"] for r in await events()] == ["DELIVERED"]


async def test_cancel_supersedes_queued_mail_and_retries_never_send_it_twice(account):
    preview = await review()
    order = await approve(preview)
    oid = order["order_id"]
    with pytest.raises(Problem) as other:
        await operations.operate("other", "cancel_order", {"order_id": oid})
    assert other.value.code == "ORDER_NOT_FOUND" and len(await events()) == 2
    pending = await notifications.claim(account.now)
    assert pending.event == "PLACED"
    cancelled = await cancel(oid)
    assert cancelled["status"] == "CANCELLED"
    assert await notifications.deliver(pending)
    assert not account.messages
    assert [r["event"] for r in await events()] == ["CANCELLED"]
    assert await notifications.process_next()
    assert await cancel(oid) == cancelled
    assert await cancel(oid, "another-attempt") == cancelled
    assert await cancel(" " + oid + " ", "trimmed") == cancelled
    assert await approve(preview) == order
    account.now = order["arrives_at"] + 10
    assert not await notifications.process_next() and not await events()
    assert len(account.messages) == 1 and "cancelled" in account.messages[0][1]


async def test_order_and_queue_rollback_together_before_receipt(account, monkeypatch):
    preview = await review()

    async def fail_after_enqueue(conn, *args):
        assert len((await conn.execute(select(QUEUE))).all()) == 2
        raise RuntimeError("simulated transaction failure")

    with monkeypatch.context() as patch:
        patch.setattr(operations, "record", fail_after_enqueue)
        with pytest.raises(RuntimeError, match="simulated transaction failure"):
            await approve(preview)
    assert not await events() and not account.messages
    state = await db.snapshot(OWNER)
    assert not state.get("orders") and state["preview"]["decision_id"] == preview["decision_id"]
    assert (await approve(preview))["status"] == "PLACED"
    assert len(await events()) == 2


async def test_mail_retry_after_restart_and_eventual_drop(account, caplog):
    order = await approve(await review())
    await cancel(order["order_id"])
    account.success = False
    for n, delay in enumerate(notifications.RETRY_SECONDS, 1):
        assert await notifications.process_next()
        (row,) = await events()
        assert row["attempts"] == n and row["due"] == account.now + delay
        await db.engine.dispose()
        account.now += delay - 1
        assert not await notifications.process_next()
        account.now += 1
    assert await notifications.process_next()
    assert not await events() and not await notifications.process_next()
    assert len(account.messages) == len(notifications.RETRY_SECONDS) + 1
    assert "retry limit reached" in caplog.text
    assert all(value not in caplog.text for value in (order["order_id"], ADDRESS, EMAIL, account.cookie))


async def test_transient_error_retries_confirmation_and_keeps_delivery(account):
    await approve(await review())
    account.success = False
    assert await notifications.process_next()
    account.success = True
    account.now += notifications.RETRY_SECONDS[0]
    assert await notifications.process_next()
    assert len(account.messages) == 2 and account.messages[0] == account.messages[1]
    assert [r["event"] for r in await events()] == ["DELIVERED"]


async def test_abandoned_lease_recovered_by_exactly_one_worker(account):
    await approve(await review())
    job = await notifications.claim(account.now)
    assert job.event == "PLACED" and not await notifications.claim(account.now)
    lease = (await events())[0]
    assert lease["due"] > account.now and lease["attempts"] == 1
    await db.engine.dispose()
    account.now = lease["due"] - 1
    assert not await notifications.process_next()
    account.now += 1
    results = await asyncio.gather(notifications.process_next(), notifications.process_next())
    assert sorted(results) == [False, True] and len(account.messages) == 1
    assert [row["event"] for row in await events()] == ["DELIVERED"]


async def test_stale_confirmation_is_skipped_after_arrival(account):
    order = await approve(await review())
    account.now = order["arrives_at"]
    assert await notifications.process_next()
    assert await notifications.process_next()
    assert not await events()
    assert len(account.messages) == 1 and "delivered" in account.messages[0][1]
