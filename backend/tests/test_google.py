"""Use in-process ASGI requests, locally signed identities and an isolated SQLite database."""

import base64
import hashlib
import os
import sqlite3
import subprocess
import sys
import time
from collections import defaultdict, deque
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qsl, urlsplit

import httpx
import jwt
import pytest
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import delete, insert, select, update
from sqlalchemy.ext.asyncio import create_async_engine

from app import auth, db, google
from app.errors import Problem

START = "/api/auth/google/start"
CALLBACK = "/api/auth/google/callback"
ORIGIN = "http://127.0.0.1:8077"
EMAIL = "owner@example.test"


@pytest.fixture(scope="module")
def key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


class Provider:
    def __init__(self, key):
        self.key = key
        self.params = {}
        self.claim_changes = {}
        self.calls = []
        self.kid = "test-key"
        self.bad_signature = False
        self.revoke = False
        self.fail = False

    async def handle(self, req):
        self.calls.append(str(req.url))
        if str(req.url) == google.JWKS:
            assert req.method == "GET"
            jwk = jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key(), as_dict=True)
            return httpx.Response(
                200,
                headers={"cache-control": "public, max-age=60"},
                json={"keys": [dict(jwk, kid="test-key", alg="RS256", use="sig")]},
            )
        assert req.method == "POST" and str(req.url) == google.TOKEN
        body = dict(parse_qsl(req.content.decode()))
        verifier = body.pop("code_verifier")
        assert 43 <= len(verifier) <= 128
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        assert self.params["code_challenge"] == challenge.decode().rstrip("=")
        assert body == {
            "code": "one-use-code",
            "client_id": "test-client",
            "client_secret": "private-test-value",
            "grant_type": "authorization_code",
            "redirect_uri": self.params["redirect_uri"],
        }
        if self.fail:
            return httpx.Response(503, text="Sensitive error")
        if self.revoke:
            async with db.transaction() as conn:
                await conn.execute(delete(db.tokens))
        now = int(time.time())
        claims = {
            "iss": "https://accounts.google.com",
            "aud": "test-client",
            "sub": "1234567890",
            "email": EMAIL,
            "email_verified": True,
            "iat": now - 2,
            "exp": now + 300,
            "nonce": self.params["nonce"],
            **self.claim_changes,
        }
        token = jwt.encode(claims, self.key, algorithm="RS256", headers={"kid": self.kid})
        if self.bad_signature:
            body, signature = token.rsplit(".", 1)
            token = body + "." + ("A" if signature[0] != "A" else "B") + signature[1:]
        return httpx.Response(
            200,
            json={
                "id_token": token,
                "access_token": "sensitive-access",
                "refresh_token": "sensitive-refresh",
            },
        )


@pytest.fixture
async def browser(tmp_path, monkeypatch, key):
    engine = create_async_engine("sqlite+aiosqlite:///" + (tmp_path / "test.sqlite").as_posix())
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(db, "PRODUCTION", False)
    monkeypatch.setattr(db, "sqlite", True)
    secret = Fernet.generate_key()
    monkeypatch.setattr(db, "secret_key", lambda: secret)
    monkeypatch.setattr(auth, "hits", defaultdict(deque))
    for city in ("Bengaluru", "Mumbai"):
        monkeypatch.setitem(auth.cities, city, {"lat": 12.9, "lng": 77.6})
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "private-test-value")
    monkeypatch.setenv("PORT", "8077")
    monkeypatch.delenv("PUBLIC_URL", raising=False)
    monkeypatch.setattr(google, "_key_cache", (0, {}))
    provider = Provider(key)
    client = partial(httpx.AsyncClient, transport=httpx.MockTransport(provider.handle))
    monkeypatch.setattr(google, "httpx", SimpleNamespace(AsyncClient=client, HTTPError=httpx.HTTPError))
    app = FastAPI()
    app.include_router(google.router)
    app.include_router(auth.router)

    @app.exception_handler(Problem)
    async def handler(request, exc):
        return JSONResponse(exc.body(), status_code=exc.status)

    async with engine.begin() as conn:
        await conn.run_sync(db.meta.create_all)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as web:
            web.provider = provider
            yield web
    finally:
        await engine.dispose()


async def begin(browser, **data):
    response = await browser.post(START, json=data or None)
    assert response.status_code == 200
    url = response.json()["url"]
    assert url.startswith(google.AUTHORIZE + "?")
    assert "private-test-value" not in url and "verifier" not in url
    params = dict(parse_qsl(urlsplit(url).query))
    assert params["scope"] == "openid email" and params["response_type"] == "code"
    assert params["code_challenge_method"] == "S256"
    assert params["state"] != params["nonce"]
    assert len(params["state"]) >= 32 and len(params["nonce"]) >= 32
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "max-age=300" in cookie
    assert params["state"] not in browser.cookies[google.COOKIE]
    browser.provider.params = params
    return params["state"]


async def finish(browser, state, status, **extra):
    result = await browser.get(CALLBACK, params={"state": state, **(extra or {"code": "one-use-code"})})
    assert result.status_code == 303 and result.headers["location"] == "/#google=" + status
    assert "no-store" in result.headers["cache-control"]
    assert google.COOKIE not in browser.cookies
    assert "sensitive" not in str(result.headers).lower()


async def registered(browser):
    uid = db.new_id()
    state = db.initial(auth.Profile(city="Mumbai").resolved())
    async with db.transaction() as conn:
        await conn.execute(
            insert(db.users).values(
                id=uid,
                email=EMAIL,
                state=state,
                password_hash="test-hash",
            )
        )
        raw, _ = await auth.issue(conn, uid, "web", 600)
    browser.cookies.set(auth.cookie, raw, domain="127.0.0.1", path="/")
    browser.headers["X-CSRF-Token"] = auth.csrf(raw)
    return uid


async def account():
    async with db.engine.connect() as conn:
        return (await conn.execute(select(db.users))).one_or_none()


async def test_sign_in_and_return_preserves_profile_no_provider_tokens(browser):
    state = await begin(browser, city="Mumbai")
    assert browser.provider.params["redirect_uri"] == ORIGIN + CALLBACK
    async with db.engine.connect() as conn:
        row = (await conn.execute(select(db.google_flows))).one()
        assert row.digest == db.digest(state) and row.digest != state
    await finish(browser, state, "success")
    row = await account()
    assert row.google_sub == "1234567890" and row.email == EMAIL and row.password_hash is None
    assert row.state["email_verified"] and row.state["profile"]["city"] == "Mumbai"
    assert "sensitive-" not in str(row) and "id_token" not in str(row)
    assert (await browser.get("/api/profile")).json()["id"] == row.id
    assert (await browser.post(START)).json()["code"] == "ALREADY_SIGNED_IN"
    browser.cookies.clear()
    assert (
        await browser.post("/api/auth/login", json={"email": EMAIL, "password": "notarealpassword"})
    ).status_code == 401
    await finish(browser, await begin(browser), "success")
    assert (await account()).state == row.state
    assert browser.provider.calls == [google.TOKEN, google.JWKS, google.TOKEN]


async def test_existing_email_requires_explicit_matching_link_and_csrf(browser):
    uid = await registered(browser)
    raw = browser.cookies[auth.cookie]
    browser.cookies.clear()
    await finish(browser, await begin(browser), "conflict")
    assert auth.cookie not in browser.cookies and (await account()).google_sub is None
    assert (await browser.post(START, json={"link": True})).status_code == 401
    browser.cookies.set(auth.cookie, raw, domain="127.0.0.1", path="/")
    assert (
        await browser.post(START, json={"link": True}, headers={"X-CSRF-Token": ""})
    ).status_code == 403
    browser.provider.claim_changes["email"] = "other@example.test"
    await finish(browser, await begin(browser, link=True), "mismatch")
    assert (await account()).google_sub is None
    browser.provider.claim_changes["email"] = EMAIL.upper()
    await finish(browser, await begin(browser, link=True), "linked")
    row = await account()
    assert row.id == uid and row.google_sub == "1234567890" and row.password_hash == "test-hash"
    assert row.state["email_verified"] and browser.cookies[auth.cookie] == raw
    assert (await browser.post(START, json={"link": True})).json()["code"] == "ALREADY_LINKED"
    browser.cookies.clear()
    await finish(browser, await begin(browser), "success")
    assert (await browser.get("/api/profile")).json()["id"] == uid
    browser.cookies.clear()
    browser.provider.claim_changes["sub"] = "different-sub"
    await finish(browser, await begin(browser), "conflict")
    assert auth.cookie not in browser.cookies


@pytest.mark.parametrize("when", ["before-login", "before-link", "during-link"])
async def test_session_change_invalidates_flow(browser, when):
    if when == "before-login":
        state = await begin(browser)
        await registered(browser)
    else:
        await registered(browser)
        state = await begin(browser, link=True)
        if when == "during-link":
            browser.provider.revoke = True
        else:
            browser.cookies.delete(auth.cookie)
    await finish(browser, state, "expired")
    assert (await account()).google_sub is None
    if when != "during-link":
        assert browser.provider.calls == []


async def test_wrong_state_missing_binding_expiry_and_replay(browser):
    await begin(browser)
    await finish(browser, "wrong", "expired")
    state = await begin(browser)
    browser.cookies.clear()
    await finish(browser, state, "expired")
    state = await begin(browser)
    async with db.transaction() as conn:
        await conn.execute(update(db.google_flows).values(expires=time.time() - 1))
    await finish(browser, state, "expired")
    state = await begin(browser)
    original = browser.cookies[google.COOKIE]
    await finish(browser, state, "cancelled", error="access_denied", error_description="sensitive")
    browser.cookies.set(google.COOKIE, original, domain="127.0.0.1", path=google.COOKIE_PATH)
    await finish(browser, state, "expired")
    assert browser.provider.calls == [] and await account() is None


@pytest.mark.parametrize(
    "changes",
    [
        {"nonce": "wrong"},
        {"exp": 123},
        {"iss": "other"},
        {"aud": "other"},
        {"azp": "other"},
        {"email_verified": False},
        {"email_verified": "false"},
        {"sub": ""},
        {"email": None},
    ],
)
async def test_invalid_signed_identity_cannot_sign_in(browser, changes):
    browser.provider.claim_changes = changes
    await finish(browser, await begin(browser), "invalid")
    assert auth.cookie not in browser.cookies and await account() is None


async def test_key_mismatch_and_service_failure_do_not_leak_secrets(browser):
    browser.provider.bad_signature = True
    await finish(browser, await begin(browser), "invalid")
    browser.provider.bad_signature = False
    browser.provider.kid = "unknown"
    await finish(browser, await begin(browser), "invalid")
    browser.provider.fail = True
    await finish(browser, await begin(browser), "unavailable")
    assert auth.cookie not in browser.cookies and await account() is None


async def test_configured_https_origin_or_disabled(browser, monkeypatch):
    monkeypatch.setattr(db, "PRODUCTION", True)
    assert not google.enabled()
    monkeypatch.setenv("PUBLIC_URL", "http://example.test")
    assert not google.enabled()
    monkeypatch.setenv("PUBLIC_URL", "https://example.test/")
    res = await browser.post(START, headers={"Host": "malicious.test"})
    assert "Secure" in res.headers["set-cookie"]
    params = dict(parse_qsl(urlsplit(res.json()["url"]).query))
    assert params["redirect_uri"] == "https://example.test" + CALLBACK
    monkeypatch.delenv("GOOGLE_CLIENT_SECRET")
    assert not google.enabled()
    assert (await browser.post(START)).status_code == 503
    browser.cookies.clear()
    await finish(browser, "no-state", "disabled")
    assert browser.provider.calls == []


def test_upgrade_only_ends_legacy_long_web_sessions(tmp_path):
    path = tmp_path / "legacy.sqlite"
    env = {
        **os.environ,
        "DATABASE_URL": "sqlite+aiosqlite:///" + path.as_posix(),
        "APP_ENV": "test",
        "PYTHON_DOTENV_DISABLED": "1",
    }

    def migrate(command, target):
        subprocess.run(
            [sys.executable, "-B", "-m", "alembic", command, target],
            check=True,
            cwd=Path(__file__).resolve().parents[1],
            env=env,
        )

    migrate("upgrade", "0002")
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO accounts(id, state) VALUES ('user', '{}')")
        for key, kind, seconds in [("old", "web", 604800), ("new", "web", 600), ("eval", "eval", 86400)]:
            conn.execute(
                "INSERT INTO credentials (digest, owner, id, kind, created, expires) "
                "VALUES (?, 'user', ?, ?, 0, ?)",
                (key, key, kind, seconds),
            )
    conn.close()
    migrate("upgrade", "0003")
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT google_sub FROM accounts").fetchone() == (None,)
        assert conn.execute("SELECT count(*) FROM google_flows").fetchone() == (0,)
        assert conn.execute("SELECT id FROM credentials ORDER BY id").fetchall() == [("eval",), ("new",)]
    conn.close()
    migrate("downgrade", "0002")
    migrate("upgrade", "0003")
