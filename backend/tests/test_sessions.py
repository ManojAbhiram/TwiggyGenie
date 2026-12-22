"""Session renewal uses database time windows, independent of browser countdown timers."""

import time
from types import SimpleNamespace

import pytest
from fastapi import Response
from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import create_async_engine
from starlette.requests import Request

from app import auth, db
from app.errors import Problem


@pytest.fixture
async def account(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'session.sqlite').as_posix()}")
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(db, "sqlite", True)
    async with engine.begin() as conn:
        await conn.run_sync(db.meta.create_all)
        state = db.initial({"city": "Pune"})
        state.update(turn_id="chat", group={"name": "test"})
        await conn.execute(insert(db.users).values(id="a", email="user@example.test", state=state))
        first, _ = await auth.issue(conn, "a", "web", auth.IDLE_SECONDS)
        second, _ = await auth.issue(conn, "a", "web", auth.IDLE_SECONDS)
        linked, _ = await auth.issue(conn, "a", "linked", 3600)
    try:
        yield first, second, linked
    finally:
        await engine.dispose()


def request(raw, method="GET", *, csrf=None, session_id=None):
    headers = [(b"cookie", f"{auth.cookie}={raw}".encode())]
    if method == "POST":
        headers.append((b"x-csrf-token", (csrf if csrf is not None else auth.csrf(raw)).encode()))
    if session_id:
        headers.append((b"x-session-id", session_id.encode()))
    return Request({"type": "http", "method": method, "path": "/", "headers": headers})


async def test_ten_minutes_read_only_traffic_and_expired_writes(account, monkeypatch):
    raw, _, linked = account
    assert auth.IDLE_SECONDS == 600
    async with db.engine.connect() as conn:
        start = await conn.scalar(
            select(db.tokens.c.created).where(db.tokens.c.digest == db.digest(raw))
        )
    clock = SimpleNamespace(now=start)
    monkeypatch.setattr(auth, "time", SimpleNamespace(time=lambda: clock.now))
    clock.now += 599
    for _ in range(3):
        req = request(raw)
        assert await auth.current_user(req) == "a"
        assert req.state.session["remaining_ms"] == 1000
    for bad in [request(raw, "POST", csrf="wrong"), request(raw, "POST", session_id="wrong")]:
        with pytest.raises(Problem):
            await auth.current_user(bad)
    clock.now += 1
    for method in ["GET", "POST"]:
        with pytest.raises(Problem, match="expired"):
            await auth.current_user(request(raw, method))
    assert await auth.resolve(linked, ("linked",)) == "a"


async def test_explicit_activity_slides_one_session_only_and_respects_absolute_limit(
    account, monkeypatch
):
    raw, second, _ = account
    start = time.time()
    clock = SimpleNamespace(now=start + 500)
    monkeypatch.setattr(auth, "time", SimpleNamespace(time=lambda: clock.now))
    req = request(raw, "POST")
    assert await auth.current_user(req) == "a"
    assert req.state.session["remaining_ms"] == 600000
    clock.now += 150
    assert await auth.current_user(request(raw)) == "a"
    with pytest.raises(Problem):
        await auth.current_user(request(second))
    async with db.transaction() as conn:
        await conn.execute(
            update(db.tokens)
            .where(db.tokens.c.digest == db.digest(raw))
            .values(created=clock.now - auth.MAX_WEB_AGE + 5)
        )
    assert await auth.current_user(req) == "a"
    assert req.state.session["remaining_ms"] == 5000


async def test_logout_everywhere_revokes_all_access(account):
    raw, second, linked = account
    req = request(raw, "POST")
    uid = await auth.current_user(req)
    await auth.logout_all(uid, req, Response())
    for value in [raw, second, linked]:
        with pytest.raises(Problem):
            await auth.resolve(value, ("web", "linked"))
    state = await db.snapshot(uid)
    assert not state["turn_id"] and "group" not in state
