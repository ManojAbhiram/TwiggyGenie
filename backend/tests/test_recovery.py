"""Account recovery with an isolated database and recording SMTP transports."""

import asyncio
import re
import smtplib
from collections import defaultdict, deque

import httpx
import pytest
from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import create_async_engine

from app import auth, db, mail, recovery

EMAIL = "owner@example.test"
PASSWORD = "Original password"
NEW_PASSWORD = "Different password"
PROFILE = {"city": "Bengaluru", "diet": "veg", "allergens": []}
ORIGIN = "https://app.example.test"


@pytest.fixture(autouse=True)
def smtp(monkeypatch):
    """Neither transport can open a real connection, even on unexpected code paths."""
    inbox = []
    calls = []

    class SMTP:
        def __init__(self, host, port, *, timeout, context=None):
            calls.append(("ssl" if context else "connect", host, port))
            assert 0 < timeout <= 15
            if context:
                assert context.check_hostname

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def starttls(self, *, context):
            assert context.check_hostname
            calls.append("starttls")

        def login(self, username, password):
            assert username == "mailer" and password == "test-secret"
            calls.append("login")

        def send_message(self, message, *, from_addr, to_addrs):
            assert from_addr == "noreply@example.test" and to_addrs == [EMAIL]
            inbox.append(message)
            calls.append("send")

    monkeypatch.setattr(smtplib, "SMTP", SMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", SMTP)
    monkeypatch.setattr(db, "PRODUCTION", False)
    for var, value in {
        "APP_ENV": "test",
        "PUBLIC_URL": ORIGIN + "/",
        "SMTP_HOST": "127.0.0.1",
        "SMTP_PORT": "1025",
        "SMTP_SECURITY": "plain",
        "SMTP_USERNAME": "",
        "SMTP_PASSWORD": "",
        "SMTP_FROM": "noreply@example.test",
    }.items():
        monkeypatch.setenv(var, value)
    return inbox, calls


@pytest.fixture
async def client(tmp_path, monkeypatch):
    from app.main import app

    engine = create_async_engine("sqlite+aiosqlite:///" + (tmp_path / "recovery.db").as_posix())
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(db, "sqlite", True)
    monkeypatch.setattr(auth, "cities", {"Bengaluru": {"lat": 12.97, "lng": 77.59}})
    monkeypatch.setattr(auth, "hits", defaultdict(deque))
    try:
        async with engine.begin() as conn:
            await conn.run_sync(db.meta.create_all)
        async with httpx.AsyncClient(
            base_url="https://testserver", transport=httpx.ASGITransport(app=app)
        ) as browser:
            yield browser
    finally:
        await engine.dispose()


async def register(client):
    response = await client.post(
        "/api/auth/register", json={**PROFILE, "email": EMAIL, "password": PASSWORD}
    )
    assert response.is_success, response.text
    return response.json()


def link(message, purpose):
    text = message.get_content()
    assert "testserver" not in text and "?" not in text
    return re.search(re.escape(ORIGIN) + rf"/#{purpose}=([\w-]{{48}})\s", text)[1]


async def test_registration_verification_resend_cooldown_and_single_use(client, smtp):
    inbox, _ = smtp
    account = await register(client)
    assert account["email_verified"] is False and account["order_emails"] is False
    assert len(inbox) == 1
    original = link(inbox[0], "verify")
    assert original not in str(account)
    resend = "/api/auth/resend-verification"
    assert (await client.post(resend)).status_code == 403
    client.headers["X-CSRF-Token"] = account["csrf"]
    assert (await client.post(resend)).is_success and len(inbox) == 1
    async with db.transaction() as conn:
        row = (await conn.execute(select(db.tokens).where(db.tokens.c.kind == recovery.VERIFY))).one()
        assert row.digest == db.digest(original) and row.expires - row.created == 86400
        await conn.execute(update(db.tokens).where(db.tokens.c.id == row.id).values(created=0))
    assert (await client.post(resend)).is_success and len(inbox) == 2
    latest = link(inbox[-1], "verify")
    verify = "/api/auth/verify-email"
    assert (await client.post(verify, json={"token": original})).status_code == 400
    wrong = await client.post(
        "/api/auth/reset-password", json={"token": latest, "password": NEW_PASSWORD}
    )
    assert wrong.json()["code"] == "INVALID_LINK"
    results = await asyncio.gather(*(client.post(verify, json={"token": latest}) for _ in range(2)))
    assert sorted(r.status_code for r in results) == [200, 400]
    assert (await db.snapshot(account["id"]))["email_verified"] is True
    assert (await client.get("/api/profile")).json()["email_verified"] is True
    assert (await client.post(resend)).is_success and len(inbox) == 2


async def test_forgot_does_not_disclose_accounts_or_reset_an_oauth_only_account(client, smtp):
    inbox, _ = smtp
    await register(client)
    inbox.clear()
    async with db.transaction() as conn:
        await conn.execute(
            insert(db.users).values(
                id="federated",
                email="oauth@example.test",
                google_sub="test-google-id",
                state={**db.initial(PROFILE), "email_verified": True},
            )
        )
        session, _ = await auth.issue(conn, "federated", "web", 60)
        forged, _ = await auth.issue(conn, "federated", recovery.RESET, 60)
    client.cookies.clear()
    client.cookies.set(auth.cookie, session)
    client.headers["X-CSRF-Token"] = auth.csrf(session)
    profile = (await client.get("/api/profile")).json()
    assert profile["email_verified"] is True and profile["email"] == "oauth@example.test"
    assert (await client.post("/api/auth/resend-verification")).is_success
    assert not inbox
    for address in ("absent@example.test", "oauth@example.test", EMAIL.upper(), EMAIL):
        response = await client.post("/api/auth/forgot-password", json={"email": address})
        assert response.status_code == 200 and response.json() == {"ok": True}
    assert len(inbox) == 1
    token = link(inbox[0], "reset")
    assert (await client.post("/api/auth/verify-email", json={"token": token})).status_code == 400
    async with db.transaction() as conn:
        row = (await conn.execute(select(db.tokens).where(db.tokens.c.digest == db.digest(token)))).one()
        assert row.expires - row.created == 1800
        await conn.execute(update(db.tokens).where(db.tokens.c.id == row.id).values(expires=0))
    for bad in (token, forged, "unknown"):
        response = await client.post(
            "/api/auth/reset-password", json={"token": bad, "password": NEW_PASSWORD}
        )
        assert response.status_code == 400 and response.json()["code"] == "INVALID_LINK"
    async with db.engine.connect() as conn:
        assert (
            await conn.scalar(select(db.users.c.password_hash).where(db.users.c.id == "federated"))
            is None
        )
    assert await auth.resolve(session, ("web",)) == "federated"


async def test_password_change_atomically_revokes_only_owners_access(client, smtp):
    inbox, _ = smtp
    uid = (await register(client))["id"]
    async with db.account_tx(uid) as (conn, state):
        for kind in ("web", "agent", "group", "linked"):
            await auth.issue(conn, uid, kind, 3600)
        await conn.execute(insert(db.users).values(id="other", state=db.initial(PROFILE)))
        other, _ = await auth.issue(conn, "other", "web", 3600)
        state.update(
            group={"id": "g"},
            turn_id="busy",
            agent={"pending_edit": {}},
            preview={"action_id": "review"},
            actions={"review": {"status": "pending"}},
            budget_override=999,
            constraints={"exclude_allergens": ["peanut"]},
        )
    await client.post("/api/auth/forgot-password", json={"email": EMAIL})
    token = link(inbox[-1], "reset")
    reset = "/api/auth/reset-password"
    assert (await client.post(reset, json={"token": token, "password": "short"})).status_code == 422
    assert (await client.get("/api/profile")).is_success
    results = await asyncio.gather(
        *(client.post(reset, json={"token": token, "password": NEW_PASSWORD}) for _ in range(2))
    )
    assert sorted(r.status_code for r in results) == [200, 400]
    assert all("set-cookie" not in r.headers for r in results)
    assert (await client.get("/api/profile")).status_code == 401
    assert await auth.resolve(other, ("web",)) == "other"
    async with db.engine.connect() as conn:
        assert not await conn.scalar(select(db.tokens.c.id).where(db.tokens.c.owner == uid))
    state = await db.snapshot(uid)
    assert state["email_verified"] and state["turn_id"] is None
    assert state["actions"]["review"]["status"] == "unplaced"
    assert not any(k in state for k in ("budget_override", "group", "agent", "preview", "proposal"))
    assert state["constraints"]["exclude_allergens"] == ["peanut"]
    assert len(inbox) == 3 and "password was changed" in inbox[-1]["subject"]
    assert all(v not in inbox[-1].get_content() for v in (token, PASSWORD, NEW_PASSWORD))
    for password, status in ((PASSWORD, 401), (NEW_PASSWORD, 200)):
        login = await client.post("/api/auth/login", json={"email": EMAIL, "password": password})
        assert login.status_code == status


async def test_mail_disabled_leaves_registration_and_generic_forgot_available(client, smtp, monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "")
    account = await register(client)
    client.headers["X-CSRF-Token"] = account["csrf"]
    assert (await client.post("/api/auth/resend-verification")).status_code == 503
    assert (await client.post("/api/auth/forgot-password", json={"email": EMAIL})).json() == {"ok": True}
    assert not smtp[0]
    async with db.engine.connect() as conn:
        assert list(await conn.scalars(select(db.tokens.c.kind))) == ["web"]


@pytest.mark.parametrize("mode", ["ssl", "starttls"])
async def test_tls_before_authentication_and_delivery(smtp, monkeypatch, mode):
    _, calls = smtp
    monkeypatch.setenv("SMTP_SECURITY", mode)
    monkeypatch.setenv("SMTP_USERNAME", "mailer")
    monkeypatch.setenv("SMTP_PASSWORD", "test-secret")
    monkeypatch.delenv("SMTP_PORT")
    assert await mail.send(EMAIL, "Test", "Body")
    first = [("ssl", "127.0.0.1", 465)] if mode == "ssl" else [("connect", "127.0.0.1", 587), "starttls"]
    assert calls == [*first, "login", "send"]


@pytest.mark.parametrize(
    "key,value",
    [
        ("SMTP_PORT", "0"),
        ("SMTP_PORT", "bad"),
        ("SMTP_SECURITY", "none"),
        ("SMTP_USERNAME", "no-password"),
        ("SMTP_FROM", "sender@"),
        ("PUBLIC_URL", "https://user@app.example.test"),
        ("PUBLIC_URL", "https://app.example.test/path"),
        ("PUBLIC_URL", "http://app.example.test"),
        ("SMTP_HOST", "mail.example.test"),
    ],
)
def test_unsafe_configuration_is_disabled(smtp, monkeypatch, key, value):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv(key, value)
    assert not mail.enabled()


def test_no_plaintext_or_fallback_origin_in_production(smtp, monkeypatch):
    monkeypatch.delenv("PUBLIC_URL")
    monkeypatch.setenv("PORT", "8555")
    assert mail.origin() == "http://127.0.0.1:8555"
    monkeypatch.setattr(db, "PRODUCTION", True)
    assert mail.origin() == ""
    monkeypatch.setenv("PUBLIC_URL", ORIGIN)
    assert not mail.enabled()


async def test_malformed_recipient_and_smtp_failure_cannot_leak_data(smtp, monkeypatch, caplog):
    inbox, calls = smtp
    assert not await mail.send(EMAIL + ",guest@example.test", "Subject", "Body")
    assert not await mail.send(EMAIL, "Subject\r\nBcc: guest@example.test", "Body")
    assert not calls

    def failing(*args, **kwargs):
        raise smtplib.SMTPException("server echoed " + EMAIL + " bad-link-token")

    monkeypatch.setattr(smtplib.SMTP, "send_message", failing)
    assert not await mail.send(EMAIL, "Subject", "bad-link-token")
    assert not inbox and "SMTPException" in caplog.text
    assert EMAIL not in caplog.text and "bad-link-token" not in caplog.text
