"""Drive all eight tools through the official Inspector CLI on a disposable local service."""

import argparse
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

TOOLS = {
    "search_restaurants",
    "get_menu",
    "view_cart",
    "add_to_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


def check(origin, prefix):
    url = urlsplit(origin)
    if (
        url.scheme != "http"
        or url.hostname not in {"127.0.0.1", "localhost"}
        or url.path
        or url.query
        or url.fragment
        or url.username
    ):
        raise ValueError("Use a disposable local HTTP origin without a path.")
    modules = prefix / "node_modules"
    launcher = modules / "@modelcontextprotocol" / "inspector" / "clients" / "cli" / "build" / "index.js"
    node = modules / "node" / "bin" / ("node.exe" if os.name == "nt" else "node")
    if not launcher.is_file():
        raise ValueError("Install the Inspector under the test prefix first.")
    node = str(node) if node.is_file() else shutil.which("node")
    if not node:
        raise ValueError("Node.js is required.")
    token = (
        httpx.post(
            origin + "/api/eval/token",
            json={"city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "budget": 500},
            trust_env=False,
        )
        .raise_for_status()
        .json()["token"]
    )
    with tempfile.TemporaryDirectory(prefix="genie-inspector-") as directory:
        # Keep bearer credentials off the command line and out of stdout.
        config = Path(directory) / "mcp.json"
        entry = {"type": "http", "url": origin + "/mcp", "headers": {"Authorization": "Bearer " + token}}
        config.write_text(json.dumps({"mcpServers": {"twiggy": entry}}), encoding="utf-8")

        def rpc(*args):
            result = subprocess.run(
                [
                    node,
                    str(launcher),
                    "--config",
                    str(config),
                    "--server",
                    "twiggy",
                    "--format",
                    "json",
                    "--quiet",
                    "--method",
                    *args,
                ],
                capture_output=True,
                timeout=40,
                check=False,
            )
            try:
                packet = json.loads(result.stdout)
                return packet.get("result", packet)
            except ValueError:
                raise AssertionError(f"Inspector returned no JSON (exit {result.returncode})") from None

        schemas = rpc("tools/list")["tools"]
        assert {t["name"] for t in schemas} == TOOLS
        assert all(t["inputSchema"] and t["outputSchema"] for t in schemas)
        print("PASS: authenticated discovery and eight pairs of schemas")

        def call(name, reject=False, **args):
            if name in {"add_to_cart", "preview_order", "place_order", "cancel_order"}:
                args["request_id"] = str(uuid4())
            response = rpc("tools/call", "--tool-name", name, "--tool-args-json", json.dumps(args))
            if response.get("isError", False) != reject:
                raise AssertionError(f"Unexpected result for {name}")
            return response["structuredContent"]

        assert call("view_cart")["lines"] == []
        assert call("search_restaurants", query="D0001")["restaurants"][0]["id"] == "R001"
        assert len(call("get_menu", restaurant_id="R001")["dishes"]) == 25
        assert call("add_to_cart", reject=True, dish_id="D0010")["code"] == "ALLERGEN_CONFLICT"
        assert call("add_to_cart", dish_id="D0001")["total"] == 343
        assert call("place_order", reject=True, confirmation_id="not-issued")["code"] == "STALE_PREVIEW"
        print("PASS: search, menu, cart, blocked peanut dish and invalid confirmation")
        review = call("preview_order")
        assert review["total"] == 343 and review["lines"][0]["dish_id"] == "D0001"
        # Explicit scripted approval in this isolated simulator only.
        order = call("place_order", confirmation_id=review["confirmation_id"])
        assert call("track_order", order_id=order["order_id"])["can_cancel"]
        assert call("cancel_order", order_id=order["order_id"])["status"] == "CANCELLED"
        assert (
            call("place_order", reject=True, confirmation_id=review["confirmation_id"])["code"]
            == "STALE_PREVIEW"
        )
        print("PASS: preview, approved simulated purchase, tracking, cancellation and stale replay")

        # This is an external client. It must supply the same approval as the storefront.
        call("add_to_cart", dish_id="D0001")
        conflict = call("add_to_cart", reject=True, dish_id="D2114")
        assert conflict["code"] == "RESTAURANT_CONFLICT"
        proposal = call("view_cart")["proposal"]
        switch = {
            "operation": "replace_restaurant",
            "expected_revision": proposal["revision"],
            "lines": proposal["lines"],
        }
        assert call("add_to_cart", reject=True, **switch)["code"] == "STALE_DECISION"
        switched = call("add_to_cart", **switch, decision_id=proposal["decision_id"])
        assert [line["dish_id"] for line in switched["lines"]] == ["D2114"]
        print("PASS: restaurant changes require the matching proposal and decision ID")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True)
    parser.add_argument(
        "--prefix", type=Path, default=Path(__file__).resolve().parents[2] / ".local" / "inspector"
    )
    args = parser.parse_args()
    check(args.base_url.rstrip("/"), args.prefix.resolve())
