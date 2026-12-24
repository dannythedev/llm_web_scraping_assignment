"""One attempt at asking a website a question, and the detection of blocks and errors.

The same code works for every site. Each site has a small child class that fills in its settings.
"""
import asyncio

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeout
from playwright.async_api import async_playwright

from app.errors import ApiError

PAGE_LOAD_TIMEOUT_MS = 30_000
PROMPT_BOX_TIMEOUT_MS = 20_000

# Text shown on block pages (lower case, because we compare in lower case).
BLOCK_TEXTS = ("unusual traffic", "verify you are human")
# Title of Cloudflare's challenge page. Its text sits in a separate frame, where BLOCK_TEXTS can't see it.
BLOCK_TITLE = "just a moment"
# Browser network errors that are usually temporary, so trying again can help.
# "ERR_CONNECTION_" matches a whole family: reset, closed, refused, timed out and so on.
CONNECTION_ERRORS = (
    "ERR_CONNECTION_",
    "ERR_TIMED_OUT",
    "ERR_NETWORK_CHANGED",
    "ERR_EMPTY_RESPONSE",
    "ERR_HTTP2_PROTOCOL_ERROR",
)


class BaseScraper:
    # Each site fills in its own settings.
    URL = None
    CHAT_URLS = ()      # how the addresses of the chat requests start
    PAGES = ()          # the page designs the site can show
    HEADLESS = True     # True: hidden browser, False: visible browser
    ERROR_ANSWERS = ()  # the site's own error messages that look like normal answers

    def __init__(self):
        self.browser = None
        self.browser_lock = asyncio.Lock()

    async def start(self):
        """Called once when the service starts. The browser itself starts at the first request."""
        self.playwright = await async_playwright().start()

    async def launch_browser(self):
        # The only place with browser settings. A proxy would be added here.
        return await self.playwright.chromium.launch(headless=self.HEADLESS)

    async def stop(self):
        if self.browser:
            await self.browser.close()
        await self.playwright.stop()

    async def get_browser(self):
        """Return this site's shared browser. Start it if it is not running yet or has crashed."""
        # The lock lets one request in at a time, so two requests can't both start a new browser.
        async with self.browser_lock:
            if self.browser is None or not self.browser.is_connected():
                try:
                    self.browser = await self.launch_browser()
                except PlaywrightError as error:
                    # For example: the browser is not installed, or there is no screen for a visible one.
                    raise explain_playwright_error(error)
            return self.browser

    async def ask(self, prompt):
        """One attempt: open the site, send the prompt, return the answer text and links or raise ApiError."""
        browser = await self.get_browser()
        # A fresh context is like a new private window: no cookies, signed out, separate from other requests.
        context = await browser.new_context(locale="en-US")

        # Remember the status of every chat response, so a failure can be explained afterwards.
        chat_statuses = []

        def remember_chat_status(response):
            if response.url.startswith(self.CHAT_URLS):  # true if any of them matches
                chat_statuses.append(response.status)

        context.on("response", remember_chat_status)

        try:
            return await self.get_answer(context, prompt)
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

    async def get_answer(self, context, prompt):
        """The scraping itself, step by step."""
        tab = await context.new_page()
        response = await tab.goto(self.URL, wait_until="domcontentloaded", timeout=PAGE_LOAD_TIMEOUT_MS)
        # Look for a block page first: Google's can also use status 429, but it means "blocked".
        await check_for_block(tab)
        check_status([response.status])

        page = await self.detect_page(tab)
        await page.send_prompt(prompt)
        answer = await page.wait_for_answer()

        if not answer:
            raise ApiError("TARGET_ERROR", "The site finished, but its answer was empty.")
        if answer in self.ERROR_ANSWERS:
            raise ApiError("TARGET_ERROR", "The site replied with its own error message.")
        return {"response_text": answer, "links": await page.read_links()}

    async def detect_page(self, tab):
        """Find out which page design we got. Each design has its own prompt box."""
        any_box = tab.locator(", ".join(design.PROMPT_BOX for design in self.PAGES)).first
        try:
            await any_box.wait_for(timeout=PROMPT_BOX_TIMEOUT_MS)
        except PlaywrightTimeout:
            # A challenge can appear after the page has loaded, so rule out a block first.
            await check_for_block(tab)
            raise ApiError("TARGET_CHANGED", "The page loaded, but it has no prompt box we recognise.")

        for design in self.PAGES:
            if await tab.locator(design.PROMPT_BOX).count() > 0:
                return design(tab)


async def check_for_block(tab):
    """Raise an error if we got a block page. Only called before the prompt is sent,
    so the words of a prompt or an answer can't be mistaken for a block."""
    # Google sends suspicious visitors to a /sorry/ page.
    if "/sorry/" in tab.url:
        raise ApiError("TARGET_BLOCKED", "Google redirected us to its block page.")

    title = (await tab.title()).lower()
    page_text = (await tab.locator("body").inner_text()).lower()
    if BLOCK_TITLE in title or any(text in page_text for text in BLOCK_TEXTS):
        raise ApiError("TARGET_BLOCKED", "The site showed a verification page instead of the chat.")


def check_status(statuses):
    """Turn HTTP statuses that mean "refused" or "failed" into the matching error."""
    if 403 in statuses:
        raise ApiError("TARGET_BLOCKED", "The site refused the request (HTTP 403).")
    if 429 in statuses:
        raise ApiError("TARGET_RATE_LIMITED", "The site is limiting our requests (HTTP 429).")
    if any(status >= 500 for status in statuses):
        raise ApiError("TARGET_ERROR", "The site had a server error (HTTP 5xx).")


def explain_playwright_error(error):
    """Translate a browser error into one of our error codes."""
    if isinstance(error, PlaywrightTimeout):
        return ApiError("TARGET_TIMEOUT", "The site took too long to respond.")
    if any(name in error.message for name in CONNECTION_ERRORS):
        return ApiError("TARGET_ERROR", "The connection to the site failed.")
    # The first line holds the cause; the rest is Playwright's call log.
    return ApiError("INTERNAL_ERROR", f"Browser error: {error.message.splitlines()[0]}")
