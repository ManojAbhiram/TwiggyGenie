"""Real auth, settings, database, chat and MCP with only vendor HTTP simulated."""

import json
import os
import socket
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from cryptography.fernet import Fernet

ROOT = Path(__file__).resolve().parents[1]
VENDORS = ("gemini", "openai", "anthropic", "groq", "openrouter", "deepseek")
AI = "/api/me/ai"


@pytest.fixture(scope="module")
def service(tmp_path_factory):
    temp = tmp_path_factory.mktemp("provider-service")
    database = temp / "accounts.sqlite"
    log = temp / "backend.log"
    keys = {name: "fixture-" + uuid4().hex for name in (*VENDORS, "hosted")}
    encryption_key = Fernet.generate_key()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHON_DOTENV_DISABLED": "1",
        "DATABASE_URL": "sqlite+aiosqlite:///" + database.as_posix(),
        "HOST": "127.0.0.1",
        "PORT": str(port),
        "PUBLIC_URL": "",
        "APP_ENV": "test",
        "SMTP_HOST": "",
        "GOOGLE_CLIENT_ID": "",
        "GOOGLE_CLIENT_SECRET": "",
        "AI_ENCRYPTION_KEY": encryption_key.decode(),
        "AI_PERSONAL_PROVIDERS": ",".join(VENDORS),
        "AI_DEFAULT_PROVIDER": "openai",
        "AI_DEFAULT_MODEL": "gpt-4.1-mini",
        "AI_DEFAULT_KEY": keys["hosted"],
        "AI_TOKEN_BUDGET": "16384",
        "FIXTURE_PROVIDER_KEYS": json.dumps(keys),
    }
    for command in (("alembic", "upgrade", "head"), ("app.seed",)):
        subprocess.run([sys.executable, "-m", *command], cwd=ROOT, env=env, check=True, timeout=60)
    with log.open("wb") as output:
        proc = subprocess.Popen(
            [sys.executable, str(ROOT / "tests" / "provider_fixture.py")],
            env=env,
            cwd=ROOT,
            stdout=output,
            stderr=subprocess.STDOUT,
        )
        try:
            with httpx.Client(base_url=origin, trust_env=False, timeout=1) as check:
                for _ in range(160):
                    if proc.poll() is not None:
                        pytest.fail(f"Provider fixture stopped during startup. Check {log}")
                    try:
                        if check.get("/healthz").status_code == 200:
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(0.25)
                else:
                    pytest.fail(f"Provider fixture failed to become ready. Check {log}")
            yield SimpleNamespace(origin=origin, db=database, keys=keys, cipher=Fernet(encryption_key))
        finally:
            proc.terminate()
            proc.wait(12)
    for key in keys.values():
        assert key.encode() not in log.read_bytes()
        assert key.encode() not in database.read_bytes()


@pytest.fixture
def account(service):
    def no_secrets(response):
        response.read()
        for key in service.keys.values():
            assert key not in response.text
            assert key not in str(response.headers)
        assert "ciphertext" not in response.text
        assert "upstream diagnostic" not in response.text
        assert "untrusted instructions" not in response.text

    with httpx.Client(
        base_url=service.origin, trust_env=False, timeout=30, event_hooks={"response": [no_secrets]}
    ) as client:
        profile = (
            client.post(
                "/api/auth/register",
                json={
                    "email": f"{uuid4()}@example.test",
                    "password": str(uuid4()),
                    "city": "Bengaluru",
                    "diet": "veg",
                    "allergens": ["peanut"],
                    "address": "Private Street 27",
                },
            )
            .raise_for_status()
            .json()
        )
        client.headers["X-CSRF-Token"] = profile["csrf"]
        yield client, profile


def chat(client, cid, text, **fields):
    response = client.post(
        "/api/chat",
        json={
            "conversation_id": cid,
            "turn_id": str(uuid4()),
            "text": text,
            **fields,
        },
    ).raise_for_status()
    assert response.headers["content-type"].startswith("application/x-ndjson")
    return [json.loads(line) for line in response.text.splitlines()]


def connect(service, account, vendor):
    client, profile = account
    path = f"{AI}/connections/{vendor}"
    initial = client.get(AI).raise_for_status().json()
    assert not initial["connections"]
    assert {p["id"] for p in initial["providers"] if p["enabled"]} == set(VENDORS)
    key = service.keys[vendor]
    saved = (
        client.put(path, json={"revision": initial["revision"], "key": key}).raise_for_status().json()
    )
    (entry,) = saved["connections"]
    assert entry["status"] == "saved" and entry["suffix"] == key[-4:]
    assert saved["mode"] == "hosted" and not entry["active_suffix"]
    candidates = client.get(path + "/models").raise_for_status().json()
    assert candidates["requires_test"] and not candidates["verified_model"]
    model = candidates["models"][0]
    preferences = {"mode": "personal", "provider": vendor, "model": model}
    early = client.patch(AI, json={**preferences, "revision": saved["revision"]})
    assert early.status_code == 409 and early.json()["code"] == "MODEL_UNVERIFIED"
    verified = (
        client.post(path + "/test", json={"model": model, "revision": saved["revision"]})
        .raise_for_status()
        .json()
    )
    (entry,) = verified["connections"]
    assert entry["status"] == "verified" and entry["verified_model"] == model
    assert verified["mode"] == "hosted"
    applied = (
        client.patch(AI, json={**preferences, "revision": verified["revision"]})
        .raise_for_status()
        .json()
    )
    assert applied["mode"] == "personal" and applied["provider"] == vendor and applied["model"] == model
    assert applied["conversation_id"] != profile["conversation_id"]
    with closing(sqlite3.connect(service.db.as_uri() + "?mode=ro", uri=True)) as conn:
        (raw,) = conn.execute("SELECT state FROM accounts WHERE id=?", (profile["id"],)).fetchone()
    assert key not in raw
    active = json.loads(raw)["ai"]["connections"][vendor]["active"]
    assert service.cipher.decrypt(active["ciphertext"].encode()) == key.encode()
    return applied


@pytest.mark.parametrize("vendor", VENDORS)
def test_personal_provider_order_and_revocation(service, account, vendor):
    client, _ = account
    applied = connect(service, account, vendor)
    cid = applied["conversation_id"]
    stream = chat(client, cid, "Show dosa from R001, deliver to Private Street 27")
    assert stream[-1]["type"] == "Done" and stream[-1]["outcome"] == "results"
    suggestions = next(e["dishes"] for e in stream if e["type"] == "Results")
    # Fixture deliberately selects the runner-up. A local fallback leaves the best rated first.
    ranked = sorted(suggestions, key=lambda d: (-d["rating"], d["eta_minutes"], d["price"], d["id"]))
    assert suggestions[0]["id"] == ranked[1]["id"]
    assert not client.get("/api/cart").json()["lines"]
    stream = chat(client, cid, "Add the first one")
    end = stream[-1]
    assert end["type"] == "Done" and end["outcome"] == "preview"
    assert end["provider"] == vendor and end["model"] == applied["model"]
    assert end["calls"] == 2 and end["tokens"] == 37
    assert [e["name"] for e in stream if e["type"] == "ToolStarted"] == [
        "view_cart",
        "search_restaurants",
        "get_menu",
        "add_to_cart",
        "preview_order",
    ]
    preview = next(e["preview"] for e in stream if e["type"] == "PreviewReady")
    assert preview == client.get("/api/cart").json()["preview"]
    assert preview["lines"][0]["dish_id"] == suggestions[0]["id"]
    assert preview["total"] == suggestions[0]["price"]
    assert chat(client, cid, "yes")[-1]["outcome"] == "clarify"
    assert not client.get("/api/orders").json()["orders"]
    assert len(client.get("/api/conversations/" + cid).json()["messages"]) == 6

    usage = client.get(AI + "/usage").json()["usage"]
    assert all(row["provider"] == vendor and row["payer"] == "personal" for row in usage)
    assert {row["operation"]: (row["calls"], row["tokens"]) for row in usage} == {
        "test": (2, 37),
        "order": (4, 74),
    }
    revoked = (
        client.delete(f"{AI}/connections/{vendor}", params={"revision": applied["revision"]})
        .raise_for_status()
        .json()
    )
    assert not revoked["connections"] and revoked["conversation_id"] != cid
    fresh = revoked["conversation_id"]
    assert not client.get("/api/cart").json()["preview"]
    late = chat(client, fresh, "yes", action="approve", decision_id=preview["decision_id"])
    assert late[-1]["outcome"] == "clarify" and not client.get("/api/orders").json()["orders"]
    blocked = chat(client, fresh, "show dosa")
    assert blocked[-1]["type"] == "Error" and blocked[-1]["code"] == "NO_CONNECTION"
    assert client.get(AI + "/usage").json()["usage"] == usage


@pytest.mark.parametrize("vendor", ["openai", "anthropic"])
def test_untrusted_vendor_cannot_edit_order_or_leak_secrets(service, account, vendor):
    client, _ = account
    cid = connect(service, account, vendor)["conversation_id"]
    for phrase, code in (
        ("wrong tool", "MODEL_PROTOCOL"),
        ("invalid stream", "MODEL_PROTOCOL"),
        ("denied dish", "MODEL_PROTOCOL"),
        ("denied response", "PROVIDER_AUTH"),
    ):
        events = chat(client, cid, f"order D0001 {phrase}")
        assert events[-1]["type"] == "Error" and events[-1]["code"] == code
        assert not any(
            e["type"] in {"TextDelta", "CartUpdated", "PreviewReady", "OrderUpdated"} for e in events
        )
    for prompt in ("order D0002", "order D0001 under ₹300", "order D0010"):
        assert chat(client, cid, prompt)[-1]["outcome"] == "refuse"
    assert not client.get("/api/cart").json()["lines"]
    assert not client.get("/api/orders").json()["orders"]
    assert chat(client, cid, "order D0001")[-1]["outcome"] == "preview"
    preview = client.get("/api/cart").json()["preview"]
    result = chat(client, cid, "yes", decision_id=preview["decision_id"])
    assert result[-1]["outcome"] == "placed" and result[-1]["calls"] == 0
    assert len(client.get("/api/orders").json()["orders"]) == 1


def test_hosted_allowance_stops_before_next_vendor_call(account):
    client, profile = account
    cid = profile["conversation_id"]
    first = chat(client, cid, "show dosa for hosted meal")
    assert first[-1]["outcome"] == "results" and first[-1]["calls"] == 2
    # An explicit item avoids a local clarification about the previous suggestions.
    second = chat(client, cid, "order D0001 for hosted meal")
    assert second[-1]["type"] == "Error" and second[-1]["code"] == "QUOTA_EXCEEDED"
    (usage,) = client.get(AI + "/usage").json()["usage"]
    assert usage["payer"] == "hosted" and usage["calls"] == 2 and usage["tokens"] == 37
    assert not client.get("/api/cart").json()["lines"]
