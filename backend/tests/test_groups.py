"""Exercise guest links against an isolated SQLite database, including concurrent writes."""

import asyncio
from uuid import uuid4

import httpx
import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from app import auth, db, seed
from app.api import groups
from app.main import app


@pytest.fixture
async def clients(tmp_path, monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///" + (tmp_path / "group.sqlite").as_posix())
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(db, "sqlite", True)
    monkeypatch.setattr(seed, "cities", {})
    monkeypatch.setattr(auth, "cities", seed.cities)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(db.meta.create_all)
        await seed.seed()
        await seed.load()
        transport = httpx.ASGITransport(app=app)
        async with (
            httpx.AsyncClient(transport=transport, base_url="https://testserver") as host,
            httpx.AsyncClient(transport=transport, base_url="https://testserver") as guest,
        ):
            response = await host.post(
                "/api/auth/register",
                json={
                    "email": f"{uuid4()}@example.test",
                    "password": str(uuid4()),
                    "address": "Private host address",
                    "city": "Bengaluru",
                    "diet": "veg",
                    "budget": 1000,
                    "allergens": ["peanut"],
                },
            )
            assert response.is_success, response.text
            host.headers["X-CSRF-Token"] = response.json()["csrf"]
            yield host, guest
    finally:
        await engine.dispose()


async def edit(client, **values):
    data = {"tool": "add_to_cart", "request_id": str(uuid4()), **values}
    return await client.post("/api/cart/actions", json=data)


async def share(host):
    cart = (await edit(host, dish_id="D0001")).json()
    result = await host.post("/api/groups", json={"expected_revision": cart["revision"]})
    assert result.status_code == 200, result.text
    return result.json()


def addition(link, dish="D0004", **fields):
    return {"invite": link["invite"], "dish_id": dish, "request_id": str(uuid4()), **fields}


async def test_host_logout_stops_guest_access(clients):
    host, guest = clients
    link = await share(host)
    assert (await host.post("/api/auth/logout")).is_success
    assert (await guest.post("/api/groups/menu", json={"invite": link["invite"]})).status_code == 410
    assert (await guest.post("/api/groups/add", json=addition(link))).status_code == 410


async def test_private_host_and_limited_menu(clients):
    host, guest = clients
    assert (await host.post("/api/groups", json={"expected_revision": 0})).status_code == 409
    link = await share(host)
    token = link["invite"]
    assert token not in (await host.get("/api/groups")).text
    assert not (await host.get("/api/me/mcp-tokens")).json()["tokens"]
    guest.headers["Authorization"] = "Bearer " + token
    for path in ("/api/cart", "/api/profile", "/api/groups", "/api/orders"):
        assert (await guest.get(path)).status_code == 401
    assert (await guest.post("/mcp", json={})).status_code == 401
    assert (await edit(guest, tool="preview_order")).status_code == 401
    assert (await edit(guest, tool="place_order")).status_code == 401
    assert (await guest.request("DELETE", "/api/groups", json={"id": link["id"]})).status_code == 401
    menu = (await guest.post("/api/groups/menu", json={"invite": token})).json()
    assert set(menu) == {"restaurant", "expires_at", "dishes"}
    assert menu["restaurant"] == "Chaat Hub 1"
    assert len({d["name"] for d in menu["dishes"]}) == len(menu["dishes"])
    offers = {o["id"]: o for d in menu["dishes"] for o in d["offers"]}
    assert len(offers) == 25 and "D0010" in offers
    assert offers["D0003"]["price"] == 343 and offers["D0004"]["price"] == 286
    for item in menu["dishes"]:
        assert set(item) == {
            "offers",
            "name",
            "veg_type",
            "jain_friendly",
            "allergens",
        }
        for offer in item["offers"]:
            assert set(offer) == {"id", "price", "spice_level", "prep_minutes", "rating"}
    assert (await guest.post("/api/groups/add", json=addition(link, quantity=0))).status_code == 422
    for data in ({"operation": "remove"}, {"constraints": {"max_total": 9999}}, {"user_id": "x"}):
        assert (await guest.post("/api/groups/add", json=addition(link, **data))).status_code == 422
    host.headers.pop("X-CSRF-Token")
    assert (await host.request("DELETE", "/api/groups", json={"id": link["id"]})).status_code == 403


async def test_exact_alias_hidden_and_unavailable(clients):
    host, guest = clients
    assert (await host.patch("/api/profile", json={"allergens": []})).is_success
    assert (await edit(host, dish_id="D0763")).is_success
    group = (await host.post("/api/groups", json={"expected_revision": 2})).json()
    menu = (await guest.post("/api/groups/menu", json={"invite": group["invite"]})).json()
    ids = {o["id"] for d in menu["dishes"] for o in d["offers"]}
    assert "D0763" in ids and "D0774" not in ids
    assert (await guest.post("/api/groups/add", json=addition(group, "D0774"))).status_code == 409


async def test_rejected_edits_leave_cart_and_budget_unchanged(clients):
    host, guest = clients
    group = await share(host)
    before = (await host.get("/api/cart")).json()
    # Non-veg, peanut, different venue, unknown ID, and current cart over budget.
    for dish, qty in [("D0002", 1), ("D0010", 1), ("D2114", 1), ("D9999", 1), ("D0001", 2)]:
        body = addition(group, dish, quantity=qty)
        failure = await guest.post("/api/groups/add", json=body)
        assert failure.status_code == 409
        assert failure.json()["code"] == "GROUP_ITEM_UNAVAILABLE" and not failure.json()["details"]
        assert (await guest.post("/api/groups/add", json=body)).json() == failure.json()
    assert (await host.get("/api/cart")).json() == before
    assert not (await host.get("/api/groups")).json()["additions"]


async def test_concurrent_guest_receipts_and_host_checkout(clients):
    host, guest = clients
    group = await share(host)
    first, second = addition(group, nickname="Anna"), addition(group, nickname="Dev")
    results = await asyncio.gather(
        *(guest.post("/api/groups/add", json=body) for body in (first, first, second))
    )
    assert all(r.is_success for r in results)
    assert results[0].json() == results[1].json()
    assert set(results[0].json()) == {"dish_id", "quantity", "subtotal", "name"}
    changed = await guest.post("/api/groups/add", json={**first, "dish_id": "D0001"})
    assert changed.json()["code"] == "REQUEST_CONFLICT"
    progress = (await host.get("/api/groups")).json()
    assert sorted(a["nickname"] for a in progress["additions"]) == ["Anna", "Dev"]
    cart = (await host.get("/api/cart")).json()
    assert cart["total"] == 915 and cart["revision"] == 3
    stale = await edit(host, tool="preview_order", expected_revision=1)
    assert stale.json()["code"] == "STALE_CART"
    review = (await edit(host, tool="preview_order", expected_revision=3)).json()
    assert (await guest.post("/api/groups/add", json=addition(group))).status_code == 410
    assert (await host.get("/api/cart")).json()["preview"] == review["preview"]
    receipt = await edit(
        host,
        tool="place_order",
        confirmation_id=review["confirmation_id"],
        decision_id=review["decision_id"],
    )
    assert receipt.json()["total"] == 915
    assert (await host.get("/api/groups")).json() == {"active": False}
    await edit(host, dish_id="D0001")
    assert (await guest.post("/api/groups/add", json=addition(group))).status_code == 410


async def test_revoke_expire_and_host_changes(clients, monkeypatch):
    host, guest = clients
    first = await share(host)
    assert (await host.post("/api/groups", json={"expected_revision": 1})).status_code == 409
    assert (await host.request("DELETE", "/api/groups", json={"id": first["id"]})).is_success
    assert (await guest.post("/api/groups/add", json=addition(first))).status_code == 410
    second = (await host.post("/api/groups", json={"expected_revision": 1})).json()
    assert second["invite"] != first["invite"]
    assert (await host.request("DELETE", "/api/groups", json={"id": first["id"]})).status_code == 409
    await edit(host, operation="set", dish_id="D0001", quantity=2, expected_revision=1)
    assert (await guest.post("/api/groups/add", json=addition(second))).status_code == 410
    monkeypatch.setattr(groups, "TTL", -1)
    third = (await host.post("/api/groups", json={"expected_revision": 2})).json()
    for values in ({"invite": third["invite"]}, {"invite": "0" * 48}):
        assert (await guest.post("/api/groups/menu", json=values)).status_code == 410
