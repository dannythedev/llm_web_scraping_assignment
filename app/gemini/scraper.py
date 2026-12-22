"""Opens Gemini signed out, asks one question, and detects blocks and errors."""
import asyncio
from urllib.parse import urlsplit

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeout
from playwright.async_api import async_playwright

from app.errors import ApiError
from app.gemini.new_page import NewGeminiPage
from app.gemini.old_page import OldGeminiPage

GEMINI_URL = "https://gemini.google.com/app"
# The chat requests go to this host. Their path differs between sessions, so we only check the host.
CHAT_HOST = "geminiweb-pa.clients6.google.com"

PAGE_LOAD_TIMEOUT_MS = 30_000
PROMPT_BOX_TIMEOUT_MS = 20_000

# Text shown on Google's block pages (lower case, because we compare in lower case).
BLOCK_TEXTS = ("unusual traffic", "verify you are human")
# Gemini shows its own failures as if they were normal answers. Add other wordings here if we meet them.
GEMINI_ERROR_ANSWERS = ("I seem to be encountering an error. Can I try something else for you?",)
# Browser network errors that are usually temporary, so trying again can help.
# "ERR_CONNECTION_" matches a whole family: reset, closed, refused, timed out and so on.
CONNECTION_ERRORS = (
    "ERR_CONNECTION_",
    "ERR_TIMED_OUT",
    "ERR_NETWORK_CHANGED",
    "ERR_EMPTY_RESPONSE",
    "ERR_HTTP2_PROTOCOL_ERROR",
)


class GeminiScraper:
    def __init__(self):
        self.browser_lock = asyncio.Lock()

    async def start(self):
        """Start one browser, shared by all requests. Called once when the service starts."""
        self.playwright = await async_playwright().start()
        self.browser = await self.launch_browser()

    async def launch_browser(self):
        # The only place with browser settings. A proxy would be added here.
        return await self.playwright.chromium.launch(headless=True)

    async def stop(self):
        await self.browser.close()
        await self.playwright.stop()

    async def get_browser(self):
        """Return the shared browser, or start a new one if it has crashed."""
        # The lock lets one request in at a time, so two requests can't both start a new browser.
        async with self.browser_lock:
            if not self.browser.is_connected():
                self.browser = await self.launch_browser()
            return self.browser

    async def ask(self, prompt):
        """One attempt: open Gemini, send the prompt, return the answer text and links or raise ApiError."""
        browser = await self.get_browser()
        # A fresh context is like a new private window: no cookies, signed out, separate from other requests.
        context = await browser.new_context(locale="en-US")

        # Remember the status of every chat response, so a failure can be explained afterwards.
        chat_statuses = []

        def remember_chat_status(response):
            if urlsplit(response.url).hostname == CHAT_HOST:
                chat_statuses.append(response.status)

        context.on("response", remember_chat_status)

        try:
            return await get_answer(context, prompt)
        except ApiError:
            # A refused chat request is the real cause, even if we only noticed a missing answer.
            check_status(chat_statuses)
            raise
        except PlaywrightError as error:
            check_status(chat_statuses)
            raise explain_playwright_error(error)
        finally:
            # Runs on success, failure and timeout, so no browser session is left open.
            await context.close()


async def get_answer(context, prompt):
    """The scraping itself, step by step."""
    page = await context.new_page()
    response = await page.goto(GEMINI_URL, wait_until="domcontentloaded", timeout=PAGE_LOAD_TIMEOUT_MS)
    # Look for a block page first: Google's can also use status 429, but it means "blocked".
    await check_for_block(page)
    check_status([response.status])

    gemini_page = await detect_page(page)
    await gemini_page.send_prompt(prompt)
    answer = await gemini_page.wait_for_answer()

    if not answer:
        raise ApiError("TARGET_ERROR", "Gemini finished, but its answer was empty.")
    if answer in GEMINI_ERROR_ANSWERS:
        raise ApiError("TARGET_ERROR", "Gemini replied with its own error message.")
    return {"response_text": answer, "links": await gemini_page.read_links()}


async def detect_page(page):
    """Gemini serves one of two designs. The prompt box tells us which one we got."""
    either_box = page.locator(f"{OldGeminiPage.PROMPT_BOX}, {NewGeminiPage.PROMPT_BOX}").first
    try:
        await either_box.wait_for(timeout=PROMPT_BOX_TIMEOUT_MS)
    except PlaywrightTimeout:
        # A challenge can appear after the page has loaded, so rule out a block first.
        await check_for_block(page)
        raise ApiError("TARGET_CHANGED", "The page loaded, but it has no prompt box we recognise.")

    if await page.locator(NewGeminiPage.PROMPT_BOX).count() > 0:
        return NewGeminiPage(page)
    return OldGeminiPage(page)


async def check_for_block(page):
    """Raise an error if we got a block page. Only called before the prompt is sent,
    so the words of a prompt or an answer can't be mistaken for a block."""
    # Google sends suspicious visitors to a /sorry/ page.
    if "/sorry/" in page.url:
        raise ApiError("TARGET_BLOCKED", "Google redirected us to its block page.")

    page_text = (await page.locator("body").inner_text()).lower()
    if any(text in page_text for text in BLOCK_TEXTS):
        raise ApiError("TARGET_BLOCKED", "Google showed a verification page instead of Gemini.")


def check_status(statuses):
    """Turn HTTP statuses that mean "refused" or "failed" into the matching error."""
    if 403 in statuses:
        raise ApiError("TARGET_BLOCKED", "Gemini refused the request (HTTP 403).")
    if 429 in statuses:
        raise ApiError("TARGET_RATE_LIMITED", "Gemini is limiting our requests (HTTP 429).")
    if any(status >= 500 for status in statuses):
        raise ApiError("TARGET_ERROR", "Gemini had a server error (HTTP 5xx).")


def explain_playwright_error(error):
    """Translate a browser error into one of our error codes."""
    if isinstance(error, PlaywrightTimeout):
        return ApiError("TARGET_TIMEOUT", "Gemini took too long to respond.")
    if any(name in error.message for name in CONNECTION_ERRORS):
        return ApiError("TARGET_ERROR", "The connection to Gemini failed.")
    # The first line holds the cause; the rest is Playwright's call log.
    return ApiError("INTERNAL_ERROR", f"Browser error: {error.message.splitlines()[0]}")
