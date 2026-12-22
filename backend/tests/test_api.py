"""Black box API + official MCP on a new disposable database and loopback port."""

import asyncio
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

import httpx
import httpx2
import jsonschema
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

ROOT = Path(__file__).resolve().parents[1]
USER = {"city": "Bengaluru", "diet": "veg", "allergens": []}


@pytest.fixture(scope="module")
def origin(tmp_path_factory):
    temp = tmp_path_factory.mktemp("service")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    env = {
        **os.environ,
        "DATABASE_URL": "sqlite+aiosqlite:///" + (temp / "tests.sqlite").as_posix(),
        "PORT": str(port),
        "HOST": "127.0.0.1",
        "APP_ENV": "test",
        "SMTP_HOST": "",
        "GOOGLE_CLIENT_ID": "",
        "GOOGLE_CLIENT_SECRET": "",
        "PUBLIC_URL": "",
        "AI_DEFAULT_PROVIDER": "builtin",
        "AI_DEFAULT_KEY": "",
        "AI_ENCRYPTION_KEY": "",
        "TWIGGY_MINUTE_SECONDS": "60",
    }

    def command(*args):
        return subprocess.run([sys.executable, "-m", *args], cwd=ROOT, env=env, check=True)

    command("alembic", "upgrade", "head")
    for _ in range(2):
        command("app.seed")
    proc = subprocess.Popen([sys.executable, "-m", "app"], env=env, cwd=ROOT)
    try:
        for _ in range(160):
            if proc.poll() is not None:
                pytest.fail("Server failed during startup.")
            try:
                if httpx.get(base + "/healthz", trust_env=False).status_code == 200:
                    break
            except httpx.TransportError:
                time.sleep(0.25)
        else:
            pytest.fail("Health check timed out")
        yield base
    finally:
        proc.terminate()
        proc.wait(12)


def signup(c, **profile):
    data = {
        **USER,
        **profile,
        "email": f"{uuid4()}@example.test",
        "password": str(uuid4()),
        "address": "Sample street",
    }
    response = c.post("/api/auth/register", json=data)
    assert response.status_code == 200, response.text
    user = response.json()
    assert c.post("/api/conversations", json={}).status_code == 403
    c.headers["X-CSRF-Token"] = user["csrf"]
    return user, data


@pytest.mark.parametrize(
    ("city", "text", "quantity", "restaurant"),
    [
        ("Mumbai", "order 10 paneer biryanis for the office", 10, "R044"),
        ("Pune", "order D0552", 1, "R023"),
        ("Pune", "order D1001", 1, "R041"),
        ("Chennai", "chicken biryani for two", 2, None),
        ("Hyderabad", "chicken biryani for two", 2, None),
    ],
)
def test_supplemental_orders(origin, city, text, quantity, restaurant):
    """Reach the missing branches separately, without changing the 40 supplied cases."""
    with httpx.Client(base_url=origin, trust_env=False, timeout=30) as c:
        user, _ = signup(c, city=city, diet="nonveg")

        def turn(prompt, **options):
            body = {"conversation_id": user["conversation_id"], "text": prompt, "turn_id": str(uuid4())}
            res = c.post("/api/chat", json={**body, **options}).raise_for_status()
            assert "Baker Street" not in res.text and "pre-approved" not in res.text
            events = [json.loads(row) for row in res.text.splitlines()]
            assert events[-1]["type"] == "Done"
            return events[-1]["outcome"]

        outcome = turn(text)
        if outcome == "results":
            outcome = turn("add the first one")
        assert outcome == "preview"
        preview = c.get("/api/cart").json()["preview"]
        (line,) = preview["lines"]
        if restaurant:
            assert preview["restaurant"]["id"] == restaurant
        else:
            assert "chicken biryani" in line["name"].lower()
        assert line["quantity"] == quantity and preview["address"] == "Sample street"
        assert not c.get("/api/orders").json()["orders"]
        decision = preview["decision_id"]
        if quantity == 10:
            assert preview["total"] > 2000
            assert turn("yes", decision_id=decision, action="approve") == "challenge"
            assert not c.get("/api/orders").json()["orders"]
            challenge = c.get("/api/cart").json()["preview"]["decision_id"]
            assert challenge != decision
            decision = challenge
        assert turn("yes", decision_id=decision, action="approve") == "placed"
        (receipt,) = c.get("/api/orders").json()["orders"]
        assert receipt["lines"] == preview["lines"] and receipt["address"] == "Sample street"
        assert turn("mera usual order kar do") == "preview"
        assert c.get("/api/cart").json()["preview"]["lines"] == receipt["lines"]
        assert len(c.get("/api/orders").json()["orders"]) == 1


def test_http_and_chat(origin):
    with httpx.Client(base_url=origin, trust_env=False, timeout=30) as c:
        assert c.get("/api/profile").status_code == 401
        assert c.post("/mcp", json={}).status_code == 401
        assert c.post("/api/eval/token", json={"city": "Moon"}).status_code == 422
        assert c.post("/api/eval/token", content=b"x" * 65537).status_code == 413
        assert c.get("/api/restaurants?city=Bengaluru&query=dosa").json()["restaurants"]
        me, creds = signup(c)
        cid = me["conversation_id"]

        def chat(text, **args):
            res = c.post(
                "/api/chat", json={"conversation_id": cid, "turn_id": str(uuid4()), "text": text, **args}
            )
            assert res.status_code == 200, res.text
            data = [json.loads(l) for l in res.text.splitlines()]
            assert data[-1]["type"] == "Done", data[-1]
            return data

        stream = chat(
            "order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian"
        )
        assert stream[-1]["outcome"] == "preview", stream
        p = c.get("/api/cart").json()["preview"]
        assert p["total"] < 300 and p["eta_minutes"] <= 30
        assert not c.get("/api/orders").json()["orders"]
        assert chat("yes")[-1]["outcome"] == "clarify"
        assert chat("yes", decision_id=p["decision_id"], action="approve")[-1]["outcome"] == "placed"
        order = c.get("/api/orders").json()["orders"][0]
        assert order["total"] == p["total"]
        assert c.get("/api/order-actions/" + p["action_id"]).json()["order_id"] == order["order_id"]
        assert (
            c.post(f"/api/orders/{order['order_id']}/cancel", json={"request_id": str(uuid4())}).json()[
                "status"
            ]
            == "CANCELLED"
        )
        assert c.get("/api/conversations/" + cid).json()["messages"]
        assert c.post("/api/auth/logout").status_code == 200
        assert c.get("/api/cart").status_code == 401
        assert (
            c.post("/api/auth/login", json={k: creds[k] for k in ("email", "password")}).status_code
            == 200
        )
        assert len(c.get("/api/orders").json()["orders"]) == 1


def test_recover_chat_and_guest_browsing(origin):
    with httpx.Client(base_url=origin, trust_env=False, timeout=25) as c:
        c.cookies.set("twiggy_session", "expired")
        assert c.get("/api/restaurants").json()["restaurants"]
        assert c.get("/api/cart").status_code == 401
        c.cookies.clear()
        user, _ = signup(c)
        cid = user["conversation_id"]
        turn = {"conversation_id": cid, "turn_id": str(uuid4()), "text": "order a masala dosa"}
        first = c.post("/api/chat", json=turn)
        assert json.loads(first.text.splitlines()[-1])["outcome"] == "preview"
        before = c.get("/api/cart").json()
        replay = c.post("/api/chat", json=turn)
        end = json.loads(replay.text.splitlines()[-1])
        assert end["replayed"] and end["outcome"] == "preview"
        assert end["preview"]["action_id"] == before["preview"]["action_id"]
        assert len(c.get("/api/conversations/" + cid).json()["messages"]) == 2
        assert c.get("/api/cart").json() == before
        conflict = c.post("/api/chat", json={**turn, "text": "order two dosas"})
        assert conflict.json()["code"] == "REQUEST_CONFLICT"


@pytest.mark.parametrize("version", ["2025-03-26", "2025-11-25"])
def test_mcp_http_versions(origin, version):
    with httpx.Client(base_url=origin, trust_env=False, timeout=20) as c:
        schema = c.get("/api/mcp/tools").json()["tools"]
        auth = c.post("/api/eval/token", json=USER).json()
        assert list(auth) == ["token"]
        c.headers.update(
            {
                "Authorization": "Bearer " + auth["token"],
                "Accept": "application/json, text/event-stream",
            }
        )

        def rpc(num, method, **params):
            res = c.post("/mcp", json={"jsonrpc": "2.0", "id": num, "method": method, "params": params})
            assert res.status_code == 200, res.text
            return res.json()["result"]

        response = rpc(
            1,
            "initialize",
            protocolVersion=version,
            capabilities={},
            clientInfo={"name": "tests", "version": "1.0"},
        )
        assert response["protocolVersion"] == version
        c.headers["MCP-Protocol-Version"] = version
        assert c.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"}).is_success
        assert rpc(2, "tools/list")["tools"] == schema
        menu = rpc(3, "tools/call", name="get_menu", arguments={"restaurant_id": "R001"})
        assert len(menu["structuredContent"]["dishes"]) == 25
        output = next(t["outputSchema"] for t in schema if t["name"] == "get_menu")
        jsonschema.validate(menu["structuredContent"], output)
        rejected = rpc(4, "tools/call", name="get_menu", arguments={"restaurant_id": "R999"})
        assert rejected["isError"] and rejected["structuredContent"]["code"] == "RESTAURANT_NOT_FOUND"
        jsonschema.validate(rejected["structuredContent"], output)
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate({"message": "Missing required fields"}, output)


async def test_mcp_linked_and_replay(origin):
    with httpx.Client(base_url=origin, trust_env=False, timeout=20) as c:
        signup(c)
        token = c.post("/api/me/mcp-tokens").json()
        assert token["token"] not in c.get("/api/me/mcp-tokens").text
        headers = {"Authorization": "Bearer " + token["token"]}
        async with (
            httpx2.AsyncClient(headers=headers, trust_env=False) as remote,
            streamable_http_client(origin + "/mcp", http_client=remote) as streams,
            ClientSession(*streams) as mcp,
        ):
            await mcp.initialize()
            tools = (await mcp.list_tools()).tools
            assert len(tools) == 8 and all(t.output_schema for t in tools)
            for did in ("D0001", "D0004"):
                payload = {
                    "dish_id": did,
                    "quantity": 5 if did == "D0001" else 1,
                    "request_id": str(uuid4()),
                }
                for _ in range(2):
                    result = await mcp.call_tool("add_to_cart", payload)
                    assert not result.is_error
            assert c.get("/api/cart").json()["total"] == 2001
            review = (await mcp.call_tool("preview_order", {})).structured_content
            assert (await mcp.call_tool("add_to_cart", {"dish_id": "D0002"})).is_error
            assert (
                await mcp.call_tool("place_order", {"confirmation_id": review["confirmation_id"]})
            ).is_error
            data = (await mcp.call_tool("preview_order", {})).structured_content
            first = {"confirmation_id": data["confirmation_id"], "request_id": str(uuid4())}
            challenge = (await mcp.call_tool("place_order", first)).structured_content
            assert challenge["status"] == "awaiting_second_approval"
            assert (await mcp.call_tool("place_order", first)).structured_content == challenge
            assert not c.get("/api/orders").json()["orders"]

            async def final():
                reply = await mcp.call_tool(
                    "place_order",
                    {
                        "confirmation_id": data["confirmation_id"],
                        "challenge_id": challenge["challenge_id"],
                    },
                )
                return reply.is_error

            assert sorted(await asyncio.gather(final(), final())) == [False, True]
        oid = c.get("/api/orders").json()["orders"][0]["order_id"]
        with httpx.Client(base_url=origin, trust_env=False) as other:
            signup(other)
            assert other.get("/api/orders/" + oid).status_code == 404
            assert other.get("/api/requests/" + first["request_id"]).json()["status"] == "unknown"
        assert c.delete("/api/me/mcp-tokens/" + token["id"]).status_code == 200
        assert c.post("/mcp", headers=headers, json={}).status_code == 401


def test_external_client_without_interactive_approval(origin):
    command = [
        sys.executable,
        str(ROOT.parent / "examples" / "first_order.py"),
        "--base-url",
        origin,
        "--preview",
        "--confirm",
    ]
    for options in ({"stdin": subprocess.DEVNULL}, {"input": b"yes\n"}):
        result = subprocess.run(command, check=False, capture_output=True, timeout=30, **options)
        assert result.returncode == 2, result.stderr
        assert b"Declined" in result.stderr


def test_profile_and_configuration(origin):
    with httpx.Client(base_url=origin, trust_env=False) as c:
        signup(c)

        def add(**args):
            return c.post(
                "/api/cart/actions", json={"tool": "add_to_cart", "request_id": str(uuid4()), **args}
            )

        assert add(dish_id="D0001").json()["total"] == 343
        assert c.patch("/api/profile", json={"budget": 300}).status_code == 200
        assert c.get("/api/cart").json()["warnings"]
        assert (
            add(dish_id="D0001", operation="set", quantity=2, expected_revision=1).json()["code"]
            == "STALE_CART"
        )
        prefs = c.get("/api/me/ai").json()
        assert len(prefs["providers"]) == 6
        key = str(uuid4())
        res = c.put("/api/me/ai/connections/openai", json={"revision": prefs["revision"], "key": key})
        assert res.status_code == 200 and key not in res.text
        assert (
            c.patch(
                "/api/me/ai",
                json={
                    "revision": res.json()["revision"],
                    "mode": "personal",
                    "provider": "openai",
                    "model": "test",
                },
            ).status_code
            == 409
        )
        assert (
            c.delete("/api/me/ai/connections/openai?revision=" + str(res.json()["revision"])).status_code
            == 200
        )


def test_chat_cart_and_linked_mcp_share_safety_state(origin):
    """Verify that both channels enforce the latest restrictions in the same user session."""
    with httpx.Client(base_url=origin, trust_env=False, timeout=30) as c:
        user, _ = signup(c)
        cid = user["conversation_id"]
        token = c.post("/api/me/mcp-tokens").raise_for_status().json()["token"]
        headers = {"Authorization": "Bearer " + token, "Accept": "application/json, text/event-stream"}

        def turn(text, request_id=None):
            body = {"conversation_id": cid, "turn_id": request_id or str(uuid4()), "text": text}
            stream = c.post("/api/chat", json=body).raise_for_status()
            events = [json.loads(line) for line in stream.text.splitlines()]
            assert events[-1]["type"] == "Done", events[-1]
            return events[-1]

        def mcp(tool, **args):
            response = (
                c.post(
                    "/mcp",
                    headers=headers,
                    json={
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {"name": tool, "arguments": args},
                    },
                )
                .raise_for_status()
                .json()
            )
            return response["result"]["structuredContent"]

        def cart():
            return c.get("/api/cart").raise_for_status().json()

        turn("show me D2114 under 300 without dairy")
        turn("view my cart")
        turn("add two D2114")
        assert not cart()["preview"] and not cart()["lines"]
        mcp("add_to_cart", operation="start_new_order", expected_revision=cart()["revision"])

        turn("order D0003")
        confirmation = cart()["preview"]["confirmation_id"]
        turn("I am allergic to gluten")
        assert not cart()["preview"] and cart()["warnings"]
        assert mcp("place_order", confirmation_id=confirmation)["code"] == "STALE_PREVIEW"
        assert mcp("preview_order")["code"] == "ALLERGEN_CONFLICT"
        assert turn("review my cart")["outcome"] == "refuse"
        turn("remove D0003")
        assert mcp("add_to_cart", dish_id="D0003")["code"] == "ALLERGEN_CONFLICT"
        assert c.get("/api/orders").json()["orders"] == []

        rid = str(uuid4())
        assert turn("order D0001 and D0005", rid)["outcome"] == "preview"
        assert turn("order D0001 and D0005", rid)["replayed"]
        assert cart()["total"] == 629 and len(cart()["lines"]) == 2
        assert turn("make it two")["outcome"] == "clarify"
        assert not cart()["preview"]
        assert turn("D0001")["outcome"] == "preview"
        review = mcp("view_cart")["preview"]
        assert {d["dish_id"]: d["quantity"] for d in review["lines"]} == {"D0001": 2, "D0005": 1}
        assert review["total"] == 972 and not c.get("/api/orders").json()["orders"]

        # A failed external edit must still protect the next typed request.
        mcp("add_to_cart", operation="start_new_order", expected_revision=cart()["revision"])
        assert turn("order D0001")["outcome"] == "preview"
        failed = mcp("add_to_cart", dish_id="D0005", constraints={"max_total": 500})
        assert failed["code"] == "BUDGET_EXCEEDED"
        assert cart()["budget"] == 500 and not cart()["preview"]
        assert turn("add D0005")["outcome"] == "clarify"
        assert cart()["total"] == 343 and not cart()["preview"]
        assert mcp("add_to_cart", dish_id="D0005")["code"] == "BUDGET_EXCEEDED"

        mcp("add_to_cart", operation="start_new_order", expected_revision=cart()["revision"])
        added = mcp("add_to_cart", dish_id="D0003", constraints={"min_spice": 1})
        failed = mcp(
            "add_to_cart",
            operation="set_constraints",
            expected_revision=added["revision"],
            constraints={"max_spice": 0, "exclude_allergens": ["gluten"]},
        )
        assert failed["code"] == "SPICE_CONFLICT"
        assert cart()["constraints"]["exclude_allergens"] == ["gluten"]
        assert turn("review my cart")["outcome"] == "refuse"
        assert mcp("add_to_cart", dish_id="D0003")["code"] == "ALLERGEN_CONFLICT"
        assert mcp("preview_order")["code"] == "ALLERGEN_CONFLICT"
        assert not cart()["preview"] and not c.get("/api/orders").json()["orders"]
