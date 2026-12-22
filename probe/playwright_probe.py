"""Throwaway probe: ask signed-out Gemini one question through a real browser.

Usage (from the project root):
    .venv\\Scripts\\python.exe probe\\playwright_probe.py "What is the capital of France?" [--headed]
"""
import sys
import time

from playwright.sync_api import sync_playwright

PROMPT = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else "What is the capital of France?"
HEADED = "--headed" in sys.argv
GEMINI_URL = "https://gemini.google.com/app"
CHAT_ENDPOINT = "executeGraphqlStream"  # the WebChannel endpoint seen in DevTools


def log_request(request):
    # Print every chat-channel request: method plus the WebChannel params that identify its role.
    if CHAT_ENDPOINT in request.url:
        query = request.url.split("?", 1)[-1][:120]
        print(f"[req ] {request.method} {query}")


def log_response(response):
    # Print the status of every chat-channel response (403/429 here would mean a block).
    if CHAT_ENDPOINT in response.url:
        print(f"[resp] {response.status} {response.request.method}")


def wait_for_stable_text(locator, quiet_seconds=2.0, timeout_seconds=60.0):
    # The answer streams in piece by piece; treat it as finished once the text stops changing.
    deadline = time.monotonic() + timeout_seconds
    last_text, last_change = "", time.monotonic()
    while time.monotonic() < deadline:
        text = locator.inner_text() if locator.count() else ""
        if text != last_text:
            last_text, last_change = text, time.monotonic()
        elif text and time.monotonic() - last_change >= quiet_seconds:
            return text
        time.sleep(0.25)
    raise TimeoutError(f"answer did not settle within {timeout_seconds}s (last text: {last_text[:80]!r})")


with sync_playwright() as p:
    # A fresh browser context has no cookies and no profile, so we are signed out.
    browser = p.chromium.launch(headless=not HEADED)
    context = browser.new_context(locale="en-US")
    page = context.new_page()
    page.on("request", log_request)
    page.on("response", log_response)

    try:
        response = page.goto(GEMINI_URL, wait_until="domcontentloaded")
        print(f"[page] {response.status} {page.url}")

        # The prompt box is a contenteditable div inside <rich-textarea>.
        prompt_box = page.locator("rich-textarea .ql-editor")
        prompt_box.wait_for(timeout=20_000)
        prompt_box.click()
        prompt_box.fill(PROMPT)
        page.keyboard.press("Enter")
        print(f"[sent] {PROMPT!r}")

        # Each answer is rendered in a <message-content> element; read the newest one.
        answer = page.locator("message-content").last
        answer.wait_for(timeout=30_000)
        print("[answer]\n" + wait_for_stable_text(answer))
    except Exception as error:
        # Save what the page looked like so we can fix selectors or spot a block page.
        page.screenshot(path="probe/failure.png", full_page=True)
        with open("probe/failure.html", "w", encoding="utf-8") as f:
            f.write(page.content())
        print(f"[fail] {type(error).__name__}: {error}\n       saved probe/failure.png and probe/failure.html")
    finally:
        browser.close()
