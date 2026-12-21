"""Exercise the compiled app. Use a local test service with Genie Local enabled."""

import argparse
import os
import re
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright


def smoke(base_url, capture):
    assert urlsplit(base_url).hostname in ("localhost", "127.0.0.1")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROME_PATH") or None)
        page = browser.new_page(viewport={"width": 1400, "height": 950})
        page.set_default_timeout(10000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))

        def button(name):
            return page.get_by_role("button", name=name, exact=True).first

        def photo(file):
            if capture:
                capture.mkdir(parents=True, exist_ok=True)
                page.wait_for_timeout(500)
                page.screenshot(path=capture / file)

        try:
            page.goto(base_url, wait_until="networkidle")
            expect(page.locator(".restaurant").first).to_be_visible()
            photo("home.png")
            page.get_by_label("Search dishes or restaurants").fill("R001")
            page.get_by_text("Chaat Hub 1", exact=True).first.wait_for()
            button("Sign in").click()
            page.get_by_text("Create account", exact=True).first.click()
            page.locator("input[name=email]").fill(str(uuid4()) + "@example.test")
            page.locator("input[name=password]").fill(str(uuid4()))
            page.locator("input[name=address]").fill("Market street")
            page.locator("form:has(input[name=email]) button[type=submit]").click()
            expect(page.get_by_text("Your bag is empty", exact=True).first).to_be_visible()
            page.get_by_label("Message Genie").fill(
                "order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian"
            )
            button("Ask Genie").click()
            approval = page.get_by_role("button", name=re.compile("^Place order"))
            expect(approval.first).to_be_enabled(timeout=22000)
            photo("chat.png")
            page.reload(wait_until="networkidle")
            expect(page.get_by_text("New chat", exact=True).first).to_be_visible()
            expect(approval.first).to_be_enabled()
            approval.first.click()
            expect(page.get_by_text("Cancel order", exact=True).first).to_be_visible(timeout=18000)
            photo("receipt.png")
            page.on("dialog", lambda d: d.accept())
            button("Cancel order").click()
            expect(page.get_by_text("Cancelled", exact=True).first).to_be_visible()
            page.keyboard.press("Escape")
            page.set_viewport_size({"width": 390, "height": 844})
            page.reload(wait_until="networkidle")
            expect(page.get_by_label("Message Genie")).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            photo("mobile-chat.png")
            assert not errors, errors
            print(
                "PASS: menu search, account, chat, preview, reload, consent, order, cancellation, mobile layout"
            )
        except Exception:
            photo("failed.png")
            print(page.locator("body").inner_text()[:1100], errors)
            raise
        finally:
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8077")
    parser.add_argument("--capture", type=Path)
    args = parser.parse_args()
    smoke(args.base_url, args.capture)
