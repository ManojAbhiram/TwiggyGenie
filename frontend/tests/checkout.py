"""Browser regression tests for a local, isolated Twiggy Genie server.

Run with the Python environment used by the backend. The test creates one test
account and simulated orders, and requires no model key.
"""

import os
from argparse import ArgumentParser
from urllib.parse import urlsplit
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright


def check(url: str):
    if urlsplit(url).hostname not in ("localhost", "127.0.0.1"):
        raise ValueError("Use an isolated local test instance.")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=os.environ.get("CHROME_PATH") or None
        )
        try:
            page = browser.new_page(viewport={"width": 1350, "height": 880})
            page.set_default_timeout(12000)
            page.goto(url, wait_until="networkidle")
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))

            def click(name):
                page.get_by_role("button", name=name, exact=True).first.click()

            click("Sign in")
            click("Create account")
            page.get_by_label("Email address").fill(f"{uuid4()}@example.test")
            page.get_by_label("Password", exact=True).fill(str(uuid4()))
            page.get_by_label("Delivery address").fill("Koramangala test")
            page.locator("form:has(input[name=email]) button[type=submit]").click()
            page.locator(".avatar").wait_for()
            api = page.url.rstrip("/") + "/api/"
            csrf = page.request.get(api + "profile").json()["csrf"]

            def linked_edit(**body):
                response = page.request.post(
                    api + "cart/actions",
                    data={**body, "request_id": str(uuid4())},
                    headers={"X-CSRF-Token": csrf},
                )
                assert response.ok, response.status

            # A response typed before another client asks a question cannot answer it.
            page.get_by_label("Message Genie").fill("Yes")
            linked_edit(
                tool="add_to_cart", operation="add", dish_id="D0001", quantity=7
            )
            linked_edit(tool="preview_order")
            click("Refresh cart")
            page.get_by_text("Cart changed elsewhere", exact=True).first.wait_for()
            click("Ask Genie")
            expect(page.locator("dialog")).to_be_visible()
            click("Close")
            assert not page.request.get(api + "orders").json()["orders"]
            click("Review updated cart")
            click("Review high-value order")
            page.get_by_text(
                "No order placed yet · final confirmation", exact=True
            ).first.wait_for()
            assert not page.request.get(api + "orders").json()["orders"]

            # Finish on a touch-width viewport after reloading the persisted state.
            page.set_viewport_size({"width": 390, "height": 844})
            page.reload(wait_until="networkidle")
            page.get_by_label("Cart, 7 items").click()
            click("Place order · ₹2,401")
            page.get_by_text("Cancel order", exact=True).first.wait_for()
            assert len(page.request.get(api + "orders").json()["orders"]) == 1
            assert not errors, errors
            print(
                "PASS: stale typed approval blocked, two distinct approvals, mobile receipt"
            )
        finally:
            browser.close()


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8077")
    check(parser.parse_args().base_url)
