"""Run after npm run build. Uses a disposable service and the built-in agent."""

import os
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright
from voice import isolated_server


def check(browser, origin):
    page = browser.new_page(viewport={"width": 1350, "height": 880})
    page.set_default_timeout(16000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    api = origin + "/api/"
    res = page.request.post(
        api + "auth/register",
        data={
            "email": f"{uuid4()}@example.test",
            "password": str(uuid4()),
            "city": "Bengaluru",
            "budget": 1200,
            "allergens": ["peanut"],
        },
    )
    assert res.ok
    page.goto(origin, wait_until="networkidle")
    modal = page.get_by_role("dialog")
    draft = page.get_by_label("Message Genie")
    panel = page.locator(".side .bag")
    cart = modal.locator(".bag")

    def button(label):
        return page.get_by_role("button", name=label, exact=True)

    def state():
        return page.request.get(api + "cart").json()

    def capture(name):
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        if modal.is_visible():
            assert modal.evaluate("node=>node.scrollWidth<=node.clientWidth")
        if path := os.getenv("TWIGGY_TEST_SCREENSHOTS"):
            folder = Path(path)
            folder.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=folder / (name + ".png"), animations="disabled")

    def chat(text):
        draft.fill(text)
        with (
            page.expect_response(lambda res: res.url == api + "chat") as response,
            page.expect_response(lambda res: res.url == api + "cart") as refreshed,
        ):
            button("Ask Genie").click()
        assert response.value.ok
        assert refreshed.value.ok
        expect(button("Ask Genie")).to_be_enabled()
        return state()

    def start_over():
        page.once("dialog", lambda dialog: dialog.accept())
        button("Start new order").click()
        expect(cart.locator(".empty")).to_be_visible()
        expect(cart.locator(".cart-warning")).to_have_count(0)
        button("Close").click()

    limits = panel.get_by_role("region", name="Meal limits")
    expect(limits).to_contain_text("Up to ₹1,200")
    expect(limits).to_contain_text("No peanut")
    original = chat("Order D0003")
    assert original["preview"]
    expect(button("Place order · ₹343")).to_be_enabled()
    draft.fill("I am allergic to gluten")
    expect(button("Place order · ₹343")).to_be_disabled()
    button("Return to message").click()
    expect(draft).to_be_focused()
    blocked = chat("I am allergic to gluten")
    assert blocked["warnings"] and not blocked["preview"]
    expect(limits).to_contain_text("No gluten, peanut")
    expect(panel.get_by_role("alert")).to_contain_text("Checkout paused")
    expect(panel.locator(".decision")).to_have_count(0)
    expect(button("Review order")).to_have_count(0)
    capture("late-allergy")
    page.set_viewport_size({"width": 390, "height": 844})
    expect(page.locator(".resolve-cart")).to_be_visible()
    capture("mobile-alert")
    page.locator(".resolve-cart").click()
    expect(cart.locator(".conflict")).to_contain_text("Excluded · gluten")
    capture("mobile-conflict")
    button("Remove Rava Upma D0003").click()
    expect(cart.locator(".empty")).to_be_visible()
    expect(cart.locator(".meal-limits")).to_contain_text("No gluten, peanut")
    assert not state()["lines"]
    button("Close").click()

    page.set_viewport_size({"width": 1280, "height": 880})
    basket = chat("Order D0001 and D0005")
    assert basket["preview"] and len(basket["lines"]) == 2
    pending = chat("make it two")
    assert not pending["preview"]
    expect(panel.locator(".decision")).to_have_count(0)
    expect(page.locator(".reply").last).to_contain_text("?")
    clarified = chat("D0001")
    assert {l["dish_id"]: l["quantity"] for l in clarified["lines"]} == {
        "D0001": 2,
        "D0005": 1,
    }
    assert clarified["preview"]["decision_id"] != basket["preview"]["decision_id"]
    expect(button("Place order · ₹972")).to_be_enabled()
    capture("fresh-review")

    # A draft composed for one review cannot answer a later decision.
    draft.fill("Yes")
    button("Your profile").click()
    modal.get_by_label("Budget (₹)").fill("700")
    modal.locator("input[value=soy]").check()
    button("Save preferences").click()
    expect(limits).to_contain_text("Up to ₹700")
    expect(limits).to_contain_text("No gluten, peanut, soy")
    expect(panel.locator(".decision")).to_have_count(0)
    assert not state()["preview"]
    button("Ask Genie").click()
    expect(modal).to_be_visible()
    expect(cart.locator(".cart-warning")).to_be_visible()
    assert not page.request.get(api + "orders").json()["orders"]
    page.set_viewport_size({"width": 320, "height": 760})
    capture("reduced-cap")
    start_over()
    blocked = chat("I'm allergic to sesame")
    assert blocked["constraints"]["unverified_exclusion"] and not blocked["lines"]
    page.locator(".resolve-cart").click()
    expect(cart.locator(".cart-warning")).to_contain_text("can’t verify")
    expect(button("Start new order")).to_be_enabled()
    capture("unsupported")
    start_over()
    assert not state()["warnings"]
    assert state()["constraints"]["exclude_allergens"] == ["peanut", "soy"]
    assert not page.request.get(api + "orders").json()["orders"]
    assert not errors, errors
    print(
        "PASS: late allergy, removal, basket clarification, profile change, stale draft and unsupported exclusion"
    )


if __name__ == "__main__":
    with isolated_server() as origin, sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=os.environ.get("CHROME_PATH") or None
        )
        try:
            check(browser, origin)
        finally:
            browser.close()
