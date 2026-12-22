"""Probe the ASGI health route without starting workers or loading the catalogue."""

import httpx
import pytest
from sqlalchemy.ext.asyncio import create_async_engine

SHA = "0123456789abcdef" * 2 + "12345678"


@pytest.mark.parametrize(
    "release",
    [None, "", SHA, SHA.upper(), SHA[:-1], SHA + "0", SHA + "\n", "g" * 40, "０" * 40],
)
async def test_health_release_and_cache_control(monkeypatch, release):
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
    if release is None:
        monkeypatch.delenv("TWIGGY_RELEASE_SHA", raising=False)
    else:
        monkeypatch.setenv("TWIGGY_RELEASE_SHA", release)

    from app.main import app, db, seed

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(seed, "cities", {"Pune": {}, "Bengaluru": {}})
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver", trust_env=False
        ) as client:
            response = await client.get("/healthz")
    finally:
        await engine.dispose()

    expected = {"status": "ok", "cities": 2, "version": "1.0.0"}
    if release == SHA:
        expected["release"] = SHA
    assert response.status_code == 200
    assert response.json() == expected
    assert response.headers["cache-control"] == "no-store"
