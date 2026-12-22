"""Run after the React build with python backend/tests/group_smoke.py.

Starts an isolated loopback service with a temporary database and two separate
browser contexts. Never accepts an external URL or credentials.
"""

import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from uuid import uuid4

import uvicorn
from cryptography.fernet import Fernet
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def smoke(url):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROME_PATH") or None)
        host = browser.new_page(viewport={"width": 1440, "height": 960})
        guest = browser.new_page(viewport={"width": 390, "height": 844})
        errors = []
        for page in (host, guest):
            page.on("pageerror", lambda e: errors.append(type(e).__name__))
            page.set_default_timeout(14000)
        request = host.request
        author = request.post(
            url + "/api/auth/register",
            data={
                "email": str(uuid4()) + "@example.test",
                "password": str(uuid4()),
                "city": "Bengaluru",
                "diet": "veg",
                "allergens": ["peanut"],
                "address": "Private test address",
                "budget": 1000,
            },
        )
        assert author.ok
        assert request.post(
            url + "/api/cart/actions",
            headers={"X-CSRF-Token": author.json()["csrf"]},
            data={"tool": "add_to_cart", "request_id": str(uuid4()), "dish_id": "D0001"},
        ).ok

        def press(page, label):
            page.get_by_role("button", name=label, exact=True).first.click()

        host.goto(url, wait_until="networkidle")
        press(host, "Group order")
        press(host, "Create invite link")
        link = host.get_by_label("Invite link", exact=True).input_value()
        assert link.startswith(url + "/#group=")
        guest.goto(link, wait_until="networkidle")
        assert guest.url == url + "/"
        panel = guest.get_by_role("dialog")
        assert "Private test address" not in panel.inner_text()
        assert panel.evaluate("(element) => element.scrollWidth <= element.clientWidth")
        guest.get_by_label("Your name for the host (optional)").fill("Asha")
        guest.get_by_label("Search the menu").fill("Rava Upma")
        expect(panel.get_by_text("Rava Upma", exact=True)).to_have_count(1)
        panel.get_by_role("radio", name=re.compile("D0004")).check()

        # Lose the response after the first write. Replay must add only once.
        def disconnect(route):
            assert route.fetch().ok
            route.abort()

        guest.route("**/api/groups/add", disconnect, times=1)
        press(guest, "Add Rava Upma D0004")
        press(guest, "Retry safely")
        expect(panel.get_by_text("Your additions this visit")).to_be_visible()
        host.bring_to_front()
        expect(host.get_by_role("dialog").get_by_text("Guest additions")).to_be_visible(timeout=16000)
        assert "Asha" in host.get_by_role("dialog").inner_text()
        press(host, "Stop sharing")
        expect(host.get_by_role("button", name="Create invite link")).to_be_enabled()
        guest.bring_to_front()
        press(guest, "Add Rava Upma D0004")
        expect(panel.get_by_text("Sharing has ended")).to_be_visible()
        assert request.get(url + "/api/cart").json()["total"] == 629
        assert not errors, errors
        browser.close()
        print(
            "PASS group invite, mobile offer selection, lost response, single add, host refresh and revoke"
        )


def run():
    with tempfile.TemporaryDirectory() as tmp:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        sys.path.insert(0, str(ROOT))
        os.environ.update(
            DATABASE_URL="sqlite+aiosqlite:///" + (Path(tmp) / "test.sqlite").as_posix(),
            APP_ENV="test",
            SMTP_HOST="",
            GOOGLE_CLIENT_ID="",
            GOOGLE_CLIENT_SECRET="",
            AI_DEFAULT_PROVIDER="builtin",
            AI_DEFAULT_KEY="",
            AI_ENCRYPTION_KEY=Fernet.generate_key().decode(),
            PUBLIC_URL="",
        )
        for args in (["alembic", "upgrade", "head"], ["app.seed"]):
            subprocess.run([sys.executable, "-m", *args], cwd=ROOT, check=True)
        config = uvicorn.Config("app.main:app", host="127.0.0.1", port=port, log_level="warning")
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                if not thread.is_alive():
                    raise RuntimeError("Temporary service stopped during startup")
                time.sleep(0.25)
            else:
                raise RuntimeError("Temporary service failed to start")
            smoke(f"http://127.0.0.1:{port}")
        finally:
            server.should_exit = True
            thread.join(15)
            assert not thread.is_alive()


if __name__ == "__main__":
    run()
