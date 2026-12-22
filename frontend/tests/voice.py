"""Run after npm run build with the backend Python and Playwright Chromium.

This test boots a disposable SQLite instance. The browser's speech APIs are
stubbed. Chat, checkout, SSE and the one-second-per-minute simulator are real.
"""

import asyncio
import os
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from threading import Thread
from uuid import uuid4

import httpx
from cryptography.fernet import Fernet
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]


def serve():
    """Exit cleanly on stdin close, including through the Windows venv launcher."""
    import uvicorn

    port = int(os.environ["PORT"])
    server = uvicorn.Server(
        uvicorn.Config(
            "app.main:app",
            host="127.0.0.1",
            port=port,
            access_log=False,
            timeout_graceful_shutdown=5,
        )
    )

    def stop():
        sys.stdin.read()
        server.should_exit = True

    Thread(target=stop, daemon=True).start()
    # Match the application launcher. On Windows a browser closing an SSE
    # connection can otherwise strand a Proactor transport during shutdown.
    loop = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    asyncio.run(server.serve(), loop_factory=loop)


@contextmanager
def isolated_server(*, smtp_port=None):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory(prefix="twiggy-voice-") as scratch:
        env = {
            **os.environ,
            "PORT": str(port),
            "MCP_URL": url + "/mcp",
            "HOST": "127.0.0.1",
            "PYTHONPATH": str(ROOT / "backend"),
            "APP_ENV": "development",
            "SMTP_HOST": "",
            "GOOGLE_CLIENT_ID": "",
            "GOOGLE_CLIENT_SECRET": "",
            "PUBLIC_URL": "",
            "DATABASE_URL": "sqlite+aiosqlite:///"
            + (Path(scratch) / "test.sqlite3").as_posix(),
            "AI_ENCRYPTION_KEY": Fernet.generate_key().decode(),
            "AI_DEFAULT_PROVIDER": "builtin",
            "AI_DEFAULT_KEY": "",
            "TWIGGY_MINUTE_SECONDS": "1",
            "PYTHON_DOTENV_DISABLED": "1",
        }
        if smtp_port:
            env.update(
                APP_ENV="test",
                PUBLIC_URL=url,
                SMTP_HOST="127.0.0.1",
                SMTP_PORT=str(smtp_port),
                SMTP_SECURITY="plain",
                SMTP_FROM="noreply@example.test",
                SMTP_USERNAME="",
                SMTP_PASSWORD="",
                GOOGLE_CLIENT_ID="test-client",
                GOOGLE_CLIENT_SECRET="test-only",
                TWIGGY_MINUTE_SECONDS="60",
            )
        for args in [["alembic", "upgrade", "head"], ["app.seed"]]:
            subprocess.run(
                [sys.executable, "-m", *args], cwd=ROOT / "backend", env=env, check=True
            )
        proc = subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()), "--serve"],
            stdin=subprocess.PIPE,
            cwd=scratch,
            env=env,
        )
        try:
            with httpx.Client(base_url=url, trust_env=False, timeout=1) as client:
                deadline = time.monotonic() + 45
                while time.monotonic() < deadline:
                    if proc.poll() is not None:
                        raise RuntimeError("Isolated service exited during startup")
                    try:
                        if (
                            client.get("/healthz").is_success
                            and (Path(scratch) / "test.sqlite3").exists()
                        ):
                            break
                    except httpx.HTTPError:
                        pass
                    time.sleep(0.2)
                else:
                    raise TimeoutError("Isolated service did not start")
            yield url
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait(timeout=5)


STUBS = """
window.mockVoice = { starts:0, stopped:0, readings:[], cancelled:0 }
window.SpeechRecognition = class {
  start() { mockVoice.starts++; mockVoice.engine = this }
  stop() { mockVoice.stopped++; this.onend() }
  abort() { this.onend() }
}
window.dictate = (text, final=true) => {
  mockVoice.engine.onresult({ results:[{ isFinal: final, 0:{ transcript:text } }] })
}
window.SpeechSynthesisUtterance = class { constructor(text) { this.text = text } }
Object.defineProperty(window, 'speechSynthesis', { value: {
  speak(utterance) { mockVoice.readings.push(utterance.text) },
  cancel() { mockVoice.cancelled++ }
}})
"""


def check(browser, url):
    page = browser.new_page(viewport={"width": 1350, "height": 900})
    page.set_default_timeout(12000)
    errors, streams, turns = [], [], []
    page.on("pageerror", lambda e: errors.append(str(e)))

    def watch(request):
        if request.url.endswith("/events"):
            streams.append(request.url)
        if request.url.endswith("/api/chat"):
            turns.append(request.post_data_json["text"])

    page.on("request", watch)
    page.add_init_script(STUBS)
    api = url + "/api/"
    registration = page.request.post(
        api + "auth/register",
        data={
            "email": f"{uuid4()}@example.test",
            "password": str(uuid4()),
            "city": "Bengaluru",
        },
    )
    assert registration.ok
    csrf = registration.json()["csrf"]

    def action(**params):
        res = page.request.post(
            api + "cart/actions",
            data={**params, "request_id": str(uuid4())},
            headers={"X-CSRF-Token": csrf},
        )
        assert res.ok, res.text()
        return res.json()

    page.goto(url, wait_until="networkidle")

    def button(label):
        return page.get_by_role("button", name=label, exact=True)

    draft = page.get_by_label("Message Genie")
    draft.fill("Show me")
    button("Voice controls").click()
    expect(page.locator(".voice-tools")).to_contain_text("speech service")
    assert page.evaluate("mockVoice.starts") == 0
    button("Start listening").click()
    expect(button("Ask Genie")).to_be_disabled()
    page.evaluate("dictate('dosa', false)")
    expect(draft).to_have_value("Show me")
    page.evaluate("dictate('dosa')")
    button("Stop listening").click()
    expect(draft).to_have_value("Show me dosa")
    assert not turns
    button("Start listening").click()
    page.evaluate(
        "mockVoice.engine.onerror({error:'network'}); mockVoice.engine.onend()"
    )
    expect(draft).to_be_focused()
    expect(draft).to_have_value("Show me dosa")
    expect(page.locator(".voice-tools")).to_contain_text("message field")
    button("Close voice controls").click()
    page.evaluate("""() => {
      const R = window.SpeechRecognition
      R.prototype.processLocally = false
      R.available = async () => 'downloadable'
      R.install = async ({langs,processLocally}) => {
        mockVoice.install = langs[0]
        return processLocally
      }
    }""")
    button("Voice controls").click()
    expect(button("Download English pack")).to_be_visible()
    assert not page.evaluate("Boolean(mockVoice.install)")
    button("Download English pack").click()
    button("Listen on device").click()
    assert page.evaluate(
        "mockVoice.engine.processLocally && mockVoice.engine.lang === 'en-IN'"
    )
    page.evaluate("dictate('without peanuts'); mockVoice.engine.onend()")
    expect(draft).to_have_value("Show me dosa without peanuts")
    assert not turns
    draft.fill("Show me vegetarian dosa")
    button("Ask Genie").click()
    expect(button("Read latest reply")).to_be_enabled(timeout=18000)
    assert turns == ["Show me vegetarian dosa"]
    assert not page.evaluate("mockVoice.readings")
    button("Read latest reply").click()
    assert page.evaluate("mockVoice.readings[0].length") > 5
    button("Stop reading").click()
    assert page.evaluate("mockVoice.cancelled") == 1
    button("Start listening").click()
    page.evaluate("mockVoice.engine.onerror({error:'not-allowed'})")
    expect(page.locator(".voice-tools")).to_contain_text("permissions")
    page.evaluate("dictate('yes'); mockVoice.engine.onend()")
    expect(draft).to_have_value("")

    # Set up a review, then let the normal chat endpoint handle explicit consent.
    places = page.request.get(api + "restaurants?city=Bengaluru&limit=20").json()
    dish = min(
        (
            d
            for place in places["restaurants"]
            for d in place["dishes"]
            if d["available"]
        ),
        key=lambda d: d["eta_minutes"],
    )
    action(tool="add_to_cart", operation="add", dish_id=dish["id"], quantity=1)
    review = action(tool="preview_order")
    page.reload(wait_until="networkidle")
    button("Voice controls").click()
    button("Start listening").click()
    page.evaluate("dictate('yes'); mockVoice.engine.onend()")
    expect(draft).to_have_value("yes")
    assert len(turns) == 1
    assert not page.request.get(api + "orders").json()["orders"]
    button("Ask Genie").click()
    live = page.locator(".conversation .chat-order")
    expect(live).to_be_visible(timeout=15000)
    assert turns[-1] == "yes"
    order = page.request.get(api + "orders").json()["orders"][0]
    expect(live).to_contain_text(order["order_id"])
    assert order["total"] == review["total"]
    expect(live.locator(".filled")).to_have_count(3, timeout=7000)
    assert any(order["order_id"] in s for s in streams)
    page.set_viewport_size({"width": 390, "height": 844})
    expect(live).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    expect(live.get_by_role("status")).to_have_text(
        "delivered", timeout=1000 * (order["eta_minutes"] + 10)
    )
    assert len(turns) == 2
    assert not errors, errors
    page.close()

    unsupported = browser.new_page(viewport={"width": 320, "height": 780})
    unsupported.add_init_script("""
      window.SpeechRecognition = window.webkitSpeechRecognition = undefined
      Object.defineProperty(window,'speechSynthesis',{value:undefined})
    """)
    unsupported.goto(url, wait_until="networkidle")
    unsupported.get_by_role("button", name="Voice controls").click()
    expect(unsupported.locator(".voice-tools")).to_contain_text("can still type")
    expect(unsupported.get_by_label("Message Genie")).to_be_editable()
    assert unsupported.evaluate("document.documentElement.scrollWidth <= innerWidth")
    unsupported.close()
    print(
        "PASS: editable dictation, explicit send, read and stop, fallbacks, real SSE through delivery"
    )


if __name__ == "__main__":
    if sys.argv[1:] == ["--serve"]:
        serve()
        sys.exit(0)
    with isolated_server() as origin, sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=os.environ.get("CHROME_PATH") or None
        )
        try:
            check(browser, origin)
        finally:
            browser.close()
