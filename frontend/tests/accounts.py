"""Real browser and loopback SMTP. No public mail, OAuth traffic or persistent account data."""

import os
import re
import socketserver
from email import policy
from email.parser import BytesParser
from queue import Queue
from threading import Thread
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright
from voice import isolated_server


class Inbox(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(10)
        self.wfile.write(b"220 localhost ESMTP\r\n")
        while line := self.rfile.readline():
            command = line.split(maxsplit=1)[0].upper()
            if command == b"QUIT":
                self.wfile.write(b"221 Bye\r\n")
                return
            if command == b"DATA":
                self.wfile.write(b"354 Go ahead\r\n")
                payload = b""
                while (part := self.rfile.readline()) != b".\r\n":
                    if not part:
                        return
                    payload += part
                self.server.messages.put(
                    BytesParser(policy=policy.default).parsebytes(payload)
                )
            self.wfile.write(b"250 OK\r\n")


def check(browser, url, messages):
    email = f"{uuid4()}@example.test"
    password = str(uuid4())
    page = browser.new_page(viewport={"width": 390, "height": 844})
    page.set_default_timeout(14000)
    errors = []
    page.on("pageerror", lambda error: errors.append(type(error).__name__))
    api = url + "/api"
    modal = page.get_by_role("dialog")

    def button(label):
        return page.get_by_role("button", name=label, exact=True).first

    def toggle(field, label, value, *, show, pointer=False):
        control = button(("Show " if show else "Hide ") + label)
        expect(control).to_have_attribute("type", "button")
        if pointer:
            control.click(delay=150)
        else:
            control.press("Space" if show else "Enter")
            expect(button(("Hide " if show else "Show ") + label)).to_be_focused()
        expect(field).to_have_attribute("type", "text" if show else "password")
        expect(field).to_have_value(value)
        # The tap animation must not move the icon below the input's center.
        offset = field.evaluate("""input => {
            const box = input.getBoundingClientRect()
            const eye = input.parentElement.querySelector('button svg').getBoundingClientRect()
            return (eye.top + eye.bottom - box.top - box.bottom) / 2
        }""")
        assert abs(offset) < 1, f"Password icon off center by {offset}px"

    def receive(subject):
        message = messages.get(timeout=15)
        assert subject in message["Subject"] and str(message["To"]) == email
        return message.get_content()

    def follow(subject, kind):
        text = receive(subject)
        link = re.search(re.escape(url) + "/#" + kind + r"=[\w-]{48}", text)
        assert link
        page.goto(link[0])
        expect(modal).to_be_visible()
        assert page.evaluate("location.hash") == ""
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    res = page.request.post(
        api + "/auth/register",
        data={"email": email, "password": password, "city": "Bengaluru", "diet": "veg"},
    )
    assert res.ok and not res.json()["email_verified"]
    follow("Verify", "verify")
    button("Verify email").click()
    button("View profile").click()
    expect(modal).to_contain_text("Email verified")
    checkbox = modal.get_by_role("checkbox", name="Order emails")
    expect(checkbox).to_be_checked()
    for flag in [False, True]:
        with page.expect_response(api + "/me/notifications") as updated:
            checkbox.click()
        assert updated.value.ok and updated.value.json()["order_emails"] is flag
        expect(checkbox).to_be_checked(checked=flag)
    button("Close").click()

    # A committed placement or cancellation can be retried without duplicating mail.
    def post(path, data):
        response = page.request.post(
            api + path, headers={"X-CSRF-Token": res.json()["csrf"]}, data=data
        )
        assert response.ok
        return response.json()

    def perform(tool, **values):
        data = {"tool": tool, "request_id": str(uuid4()), **values}
        return post("/cart/actions", data)

    perform("add_to_cart", dish_id="D0001")
    review = perform("preview_order")
    order = perform(
        "place_order",
        decision_id=review["decision_id"],
        confirmation_id=review["confirmation_id"],
    )
    oid = order["order_id"]
    assert oid in receive("confirmed")
    post("/orders/" + oid + "/cancel", {"request_id": str(uuid4())})
    assert oid in receive("cancelled")
    button("Your profile").click()
    button("Sign out").click()
    button("Sign in").click()
    secret = modal.locator("input[name=password]")
    expect(secret).to_have_attribute("type", "password")
    secret.fill(password)
    toggle(secret, "password", password, show=True, pointer=True)
    toggle(secret, "password", password, show=False, pointer=True)
    toggle(secret, "password", password, show=True)
    tabs = modal.get_by_role("group", name="Account access")
    tabs.get_by_role("button", name="Create account").click()
    expect(secret).to_have_attribute("type", "password")
    tabs.get_by_role("button", name="Sign in").click()
    button("Forgot password?").click()
    modal.locator("input[name=email]").fill(email)
    button("Send reset link").click()
    expect(modal).to_contain_text("Check your inbox")
    follow("Reset", "reset")
    new = str(uuid4())
    confirm = modal.locator("input[name=confirm]")
    secret.fill(new)
    confirm.fill(password)
    toggle(secret, "new password", new, show=True)
    expect(confirm).to_have_attribute("type", "password")
    toggle(confirm, "password confirmation", password, show=True)
    expect(secret).to_have_attribute("type", "text")
    toggle(secret, "new password", new, show=False)
    expect(confirm).to_have_attribute("type", "text")
    toggle(confirm, "password confirmation", password, show=False)
    button("Reset password").click()
    expect(modal).to_contain_text("don’t match")
    confirm.fill(new)
    button("Reset password").click()
    expect(modal).to_contain_text("Welcome to Twiggy Genie")
    assert "revoked" in receive("password was changed")
    modal.locator("input[name=email]").fill(email)
    secret.fill(new)
    modal.locator("form button[type=submit]").click()
    expect(button("Your profile")).to_be_visible()

    # Time travel in Chromium only. Server-clock boundaries have independent Python tests.
    page.clock.install()
    page.reload(wait_until="networkidle")
    expect(button("Your profile")).to_be_visible()
    page.clock.fast_forward(545_000)
    expect(modal).to_contain_text("Still ordering?")
    with page.expect_response(api + "/auth/activity") as keep:
        button("Stay signed in").click()
    assert keep.value.ok
    expect(modal).not_to_be_visible()
    page.clock.fast_forward(603_000)
    expect(button("Sign in")).to_be_visible()
    expect(page.get_by_text("Session expired. Please sign in again.")).to_be_visible()
    assert not errors and messages.empty()
    page.close()

    # Simulate denial without sending a request or credentials to Google.
    guest = browser.new_page()
    guest.route(
        "https://accounts.google.com/**",
        lambda route: route.fulfill(body="Test account chooser"),
    )
    guest.goto(url + "/login")
    guest.get_by_role("button", name="Continue with Google").click()
    guest.wait_for_url("https://accounts.google.com/**")
    query = parse_qs(urlsplit(guest.url).query)
    assert query["redirect_uri"] == [api + "/auth/google/callback"] and query[
        "code_challenge_method"
    ] == ["S256"]
    guest.goto(
        query["redirect_uri"][0] + "?error=access_denied&state=" + query["state"][0]
    )
    expect(guest.get_by_role("dialog")).to_contain_text("cancelled")
    assert guest.evaluate("location.hash") == ""
    guest.close()
    print(
        "PASS: SMTP verification, preferences, receipt, cancellation, password visibility, reset, sign-in, inactivity and Google denial"
    )


if __name__ == "__main__":
    with socketserver.ThreadingTCPServer(("127.0.0.1", 0), Inbox) as inbox:
        inbox.messages = Queue()
        Thread(target=inbox.serve_forever, daemon=True).start()
        try:
            with (
                isolated_server(smtp_port=inbox.server_address[1]) as origin,
                sync_playwright() as pw,
            ):
                chromium = pw.chromium.launch(
                    executable_path=os.getenv("CHROME_PATH") or None
                )
                try:
                    check(chromium, origin, inbox.messages)
                finally:
                    chromium.close()
        finally:
            inbox.shutdown()
