"""Read the deployed menu, optionally preview and explicitly confirm a simulated order."""

import argparse
import asyncio
import sys
from urllib.parse import urlsplit

import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

NAMES = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


async def run(args):
    base = args.base_url.rstrip("/")
    url = urlsplit(base)
    if (
        (
            url.scheme != "https"
            and not (
                url.scheme == "http"
                and url.hostname in {"localhost", "127.0.0.1", "::1"}
            )
        )
        or url.path
        or url.username
        or url.password
        or url.query
        or url.fragment
    ):
        raise ValueError("Use the HTTPS application origin, or HTTP on localhost.")
    async with httpx2.AsyncClient(timeout=20) as http:
        r = await http.post(
            base + "/api/eval/token",
            json={
                "city": "Bengaluru",
                "diet": "veg",
                "budget": 500,
                "allergens": ["peanut"],
            },
        )
        r.raise_for_status()
        http.headers["Authorization"] = "Bearer " + r.json()["token"]
        async with (
            streamable_http_client(base + "/mcp", http_client=http) as streams,
            ClientSession(*streams) as session,
        ):
            await session.initialize()
            names = {t.name for t in (await session.list_tools()).tools}
            if NAMES != names:
                raise ValueError(
                    "The MCP endpoint does not advertise the required eight tools."
                )

            async def tool(name, **args):
                res = await session.call_tool(name, args)
                if res.is_error:
                    raise ValueError(name + " rejected. Inspect the tool arguments.")
                return res.structured_content

            cart = await tool("view_cart")
            if cart["lines"] or cart["revision"] != 0:
                raise ValueError("Expected a fresh cart.")
            dishes = (await tool("get_menu", restaurant_id="R001"))["dishes"]
            dish = next(d for d in dishes if d["id"] == "D0001")
            if dish["price"] != 343 or not dish["available"]:
                raise ValueError("Unexpected price or availability.")
            print("8 tools • empty cart • R001 / D0001 /", dish["name"], "/ ₹343")
            if not args.preview:
                return
            await tool("add_to_cart", dish_id=dish["id"], quantity=1)
            preview = (await tool("preview_order"))["preview"]
            if preview["total"] != 343 or [l["id"] for l in preview["lines"]] != [
                "D0001"
            ]:
                raise ValueError("Review changed. Nothing placed.")
            print(
                f"1 × {dish['name']} · ₹343 · {preview['address']} · {preview['eta_minutes']} minutes"
            )
            if not args.confirm:
                print("Preview only. No order placed.")
                return
            approved = False
            if sys.stdin is not None and sys.stdin.isatty():
                try:
                    reply = input("Place this simulated order? Type yes to approve: ")
                    approved = reply.strip().lower() == "yes"
                except (EOFError, OSError):
                    # Windows NUL can present itself as an interactive terminal.
                    pass
            if not approved:
                await tool(
                    "preview_order",
                    action="decline",
                    confirmation_id=preview["confirmation_id"],
                )
                print(
                    "Declined. For confirmation run interactively and type yes.",
                    file=sys.stderr,
                )
                return 2
            order = await tool(
                "place_order", confirmation_id=preview["confirmation_id"]
            )
            tracking = await tool("track_order", order_id=order["order_id"])
            print(tracking["order_id"], tracking["status"])
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args()
    if args.confirm and not args.preview:
        parser.error("--confirm requires --preview")
    try:
        sys.exit(asyncio.run(run(args)))
    except Exception as exc:  # noqa: BLE001 - avoid exposing OAuth or bearer details from nested SDK errors
        print(
            "Client failed. Check the origin, network and MCP release.",
            type(exc).__name__,
            file=sys.stderr,
        )
        sys.exit(3)
