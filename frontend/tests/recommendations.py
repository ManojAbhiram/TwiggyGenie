"""Run after npm run build with the backend Python and Playwright Chromium.

Reuses the self-contained SQLite test service from voice.py. Production ranking
and checkout run locally. Only the opt-in forecast is a browser fixture.
Set TWIGGY_TEST_SCREENSHOTS to a directory for optional layout captures.
"""

import os
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright
from voice import isolated_server


def layout(page, name, width):
    page.set_viewport_size({"width": width, "height": 900})
    page.evaluate("document.fonts.ready")
    section = page.get_by_role("region", name="Meal recommendations")
    expect(section).to_be_visible()
    expect(section.locator(".pick")).to_have_count(3)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width
    # A scrolling strip on narrow screens is intentional. Full prices and
    # delivery times must fit inside each individual card.
    clipped = section.locator(".pick small:last-child").evaluate_all(
        "items => items.filter(el => el.scrollWidth > el.clientWidth).map(el => el.innerText)"
    )
    if clipped:
        print(f"{width}px truncated price/time labels: {clipped}")
    path = os.getenv("TWIGGY_TEST_SCREENSHOTS")
    if path:
        folder = Path(path)
        folder.mkdir(parents=True, exist_ok=True)
        page.evaluate("window.scrollTo({top:0, behavior:'instant'})")
        page.screenshot(path=folder / f"{name}-{width}.png", animations="disabled")
    return clipped


def check(browser, origin):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.set_default_timeout(12000)
    requests, external, errors = [], [], []
    page.on("pageerror", lambda err: errors.append(str(err)))

    def network(route):
        url = route.request.url
        if not url.startswith(origin + "/"):
            external.append(url)
            return route.abort()
        parsed = urlsplit(url)
        if parsed.path != "/api/recommendations":
            return route.continue_()
        params = parse_qs(parsed.query)
        assert set(params) == {"city", "weather"}
        response = route.fetch()
        assert response.ok
        body = response.json()
        assert body["weather_enabled"] is False and body["weather"] is None
        # TWIGGY_WEATHER=0 prevents the service from contacting Open-Meteo,
        # including if a future client accidentally requests weather by default.
        body["weather_enabled"] = True
        enabled = params["weather"] == ["true"]
        if enabled and not any(requests):
            body["weather"] = {"condition": "Rain", "celsius": 22}
        requests.append(enabled)
        route.fulfill(response=response, json=body)

    page.route("**/*", network)
    page.goto(origin, wait_until="networkidle")
    section = page.get_by_role("region", name="Meal recommendations")
    cards = section.locator(".pick")
    expect(cards).to_have_count(3)
    expect(section.get_by_role("heading")).to_contain_text("picks")
    assert requests and not any(requests)
    for card in cards.all():
        assert card.locator("img").evaluate(
            "img => img.complete && img.naturalWidth > 0"
        )
        expect(card).to_contain_text("₹")
        expect(card).to_contain_text("min")

    clipped = layout(page, "guest", 1440)
    clipped += layout(page, "guest", 320)
    opt_in = section.get_by_role("button", name="Use city weather")
    opt_out = section.get_by_role("button", name="Turn weather off")
    expect(opt_in).to_have_attribute("aria-pressed", "false")

    def switch(button, enabled):
        expected = f"weather={str(enabled).lower()}"
        with page.expect_response(
            lambda res: "/api/recommendations?" in res.url and expected in res.url
        ):
            button.click()
        expect(cards).to_have_count(3)

    switch(opt_in, True)
    status = section.get_by_role("status")
    expect(status).to_contain_text("Bengaluru · 22°C · Rain")
    expect(opt_out).to_have_attribute("aria-pressed", "true")
    assert requests[-1]
    expect(section.get_by_role("link", name="Open-Meteo")).to_have_attribute(
        "href", "https://open-meteo.com/"
    )
    clipped += layout(page, "weather", 390)
    switch(opt_out, False)
    expect(opt_in).to_have_attribute("aria-pressed", "false")
    expect(status).to_have_count(0)
    assert not requests[-1]
    switch(opt_in, True)
    expect(status).to_contain_text("City weather unavailable")
    expect(cards).to_have_count(3)
    switch(opt_out, False)
    expect(opt_in).to_be_visible()
    assert requests[-4:] == [True, False, True, False], requests

    api = origin + "/api/"
    signup = page.request.post(
        api + "auth/register",
        data={
            "email": f"{uuid4()}@example.test",
            "password": str(uuid4()),
            "city": "Bengaluru",
        },
    )
    assert signup.ok
    page.reload(wait_until="networkidle")
    expect(page.locator(".avatar")).to_be_visible()
    for width in (1440, 1171, 1024, 768, 390):
        clipped += layout(page, "account", width)

    # The last mobile card starts outside the strip's visible area.
    last = cards.last
    last.focus()
    expect(last).to_be_in_viewport(ratio=0.95)
    name = last.locator("strong").inner_text()
    price = last.locator("small").last.inner_text().split(" · ")[0]
    last.press("Enter")
    modal = page.get_by_role("dialog")
    expect(modal).to_contain_text(name)
    add = modal.get_by_role("button", name="Add", exact=True)
    description = add.get_attribute("aria-description")
    assert description and name in description and price in description
    add.click()
    bag = modal.locator(".bag")
    expect(bag.locator(".line")).to_contain_text(name)
    expect(bag.locator(".bill")).to_contain_text(price)
    cart = page.request.get(api + "cart").json()
    assert len(cart["lines"]) == 1
    line = cart["lines"][0]
    assert line["name"] == name and line["dish_id"] in description
    assert cart["total"] == line["price"] and line["quantity"] == 1
    bag.get_by_role("button", name="Review order", exact=True).click()
    expect(bag).to_contain_text("Review your order")
    expect(section).to_have_count(0)
    assert not page.request.get(api + "orders").json()["orders"]
    bag.get_by_role("button", name=f"Place order · {price}", exact=True).click()
    expect(modal.locator(".receipt").first).to_contain_text(name, timeout=16000)
    orders = page.request.get(api + "orders").json()["orders"]
    assert len(orders) == 1 and orders[0]["total"] == cart["total"]
    # An order is remembered in a fresh chat, independently of its transcript.
    modal.get_by_role("button", name="Close", exact=True).click()
    page.once("dialog", lambda dialog: dialog.accept())
    page.get_by_role("button", name="New chat").click()
    expect(cards.first).to_contain_text("Ordered before")
    expect(cards.first).to_contain_text(name)
    assert not external and not errors, (external, errors)
    assert not clipped, clipped
    print(
        "PASS: recommendation cards, opt-in forecast, fallback, mobile checkout and order memory"
    )


if __name__ == "__main__":
    with (
        patch.dict(os.environ, TWIGGY_WEATHER="0"),
        isolated_server() as url,
        sync_playwright() as pw,
    ):
        chromium = pw.chromium.launch(
            executable_path=os.environ.get("CHROME_PATH") or None
        )
        try:
            check(chromium, url)
        finally:
            chromium.close()
