"""Block and error detection tests: the real scraper code reads a fake response from the site."""
import asyncio
from types import SimpleNamespace

import pytest
from playwright.async_api import Error as PlaywrightError

from app.base_scraper import explain_playwright_error
from app.chatgpt.page import ChatGPTPage
from app.chatgpt.scraper import ChatGPTScraper
from app.errors import ApiError
from app.gemini.scraper import GeminiScraper

SITE = "https://site.example/"
# Runs a test once for each site, because both use the same detection code.
both_sites = pytest.mark.parametrize("scraper_class", [GeminiScraper, ChatGPTScraper])


class FakePage:
    """Stands in for a Playwright page. It has only the parts that block detection uses."""

    def __init__(self, status, url, text, title=""):
        self.status = status
        self.url = url
        self.text = text
        self.page_title = title

    async def goto(self, url, **options):
        return self  # the scraper only reads .status from the response

    def locator(self, selector):
        return self

    async def inner_text(self):
        return self.text

    async def title(self):
        return self.page_title


class FakeContext:
    def __init__(self, page):
        self.page = page

    async def new_page(self):
        return self.page


@both_sites
@pytest.mark.parametrize("status, url, text, expected_code", [
    (403, SITE, "", "TARGET_BLOCKED"),
    (429, SITE, "", "TARGET_RATE_LIMITED"),
    (503, SITE, "", "TARGET_ERROR"),
    # Google's block page can use status 429, but it is a block and not a rate limit.
    (429, "https://www.google.com/sorry/index", "", "TARGET_BLOCKED"),
    # A challenge page can even arrive with status 200.
    (200, SITE, "Our systems have detected unusual traffic", "TARGET_BLOCKED"),
    (200, SITE, "Please verify you are human", "TARGET_BLOCKED"),
])
def test_block_is_recognised(scraper_class, status, url, text, expected_code):
    context = FakeContext(FakePage(status, url, text))

    # get_answer is async, so asyncio.run is needed to call it from a normal test.
    with pytest.raises(ApiError) as caught:
        asyncio.run(scraper_class().get_answer(context, "Hi"))

    assert caught.value.code == expected_code


@pytest.mark.parametrize("answer", [
    "",
    "I seem to be encountering an error. Can I try something else for you?",  # Gemini's own error
])
def test_bad_answer_is_an_error(monkeypatch, answer):
    class BadAnswerPage:
        async def send_prompt(self, prompt):
            pass

        async def wait_for_answer(self):
            return answer

    async def fake_detect_page(tab):
        return BadAnswerPage()

    gemini = GeminiScraper()
    monkeypatch.setattr(gemini, "detect_page", fake_detect_page)

    with pytest.raises(ApiError) as caught:
        asyncio.run(gemini.get_answer(FakeContext(FakePage(200, SITE, "")), "Hi"))

    assert caught.value.code == "TARGET_ERROR"


def test_chatgpt_text_that_arrives_after_the_finished_mark_is_not_missed():
    class LateTextPage:
        """Stands in for the tab and everything on it. The answer is marked finished, but still empty."""
        text = ""

        @property
        def first(self):
            return self

        def locator(self, selector):
            return self

        def filter(self, has_text):
            self.text = "Paris."  # waiting for text gives it the time to appear
            return self

        async def wait_for(self, **options):
            pass

        async def evaluate_all(self, script):
            pass

        async def inner_text(self):
            return self.text

    assert asyncio.run(ChatGPTPage(LateTextPage()).wait_for_answer()) == "Paris."


@both_sites
def test_refused_chat_request_is_the_reported_cause(monkeypatch, scraper_class):
    """The page loads fine, but the chat server answers 429 after the prompt is sent."""

    class FakeSession:
        """Stands in for both the browser and its context."""

        def is_connected(self):
            return True

        async def new_context(self, **options):
            return self

        def on(self, event, handler):
            self.report_response = handler  # ask() passes in its remember_chat_status function

        async def close(self):
            pass

    async def fake_get_answer(context, prompt):
        # The chat server refuses, and all the page shows is a missing answer.
        context.report_response(SimpleNamespace(url=scraper_class.CHAT_URLS[0], status=429))
        raise ApiError("TARGET_TIMEOUT", "no answer")

    scraper = scraper_class()
    monkeypatch.setattr(scraper, "get_answer", fake_get_answer)
    scraper.browser = FakeSession()

    with pytest.raises(ApiError) as caught:
        asyncio.run(scraper.ask("Hi"))

    assert caught.value.code == "TARGET_RATE_LIMITED"  # the real cause, not TARGET_TIMEOUT


@both_sites
def test_challenge_is_recognised_by_its_title(scraper_class):
    # Cloudflare's text is in a separate frame, so the page itself looks empty.
    context = FakeContext(FakePage(200, SITE, "", title="Just a moment..."))

    with pytest.raises(ApiError) as caught:
        asyncio.run(scraper_class().get_answer(context, "Hi"))

    assert caught.value.code == "TARGET_BLOCKED"


@both_sites
def test_browser_that_cannot_start_is_explained(monkeypatch, scraper_class):
    async def fake_launch():
        raise PlaywrightError("BrowserType.launch: Executable doesn't exist")

    scraper = scraper_class()
    monkeypatch.setattr(scraper, "launch_browser", fake_launch)

    with pytest.raises(ApiError) as caught:
        asyncio.run(scraper.ask("Hi"))

    assert caught.value.code == "INTERNAL_ERROR"
    assert "Executable doesn't exist" in caught.value.message  # the cause, not a generic text


@pytest.mark.parametrize("name", ["ERR_CONNECTION_RESET", "ERR_CONNECTION_TIMED_OUT", "ERR_NETWORK_CHANGED"])
def test_connection_failure_can_be_retried(name):
    error = explain_playwright_error(PlaywrightError(f"Page.goto: net::{name} at {SITE}"))

    assert error.code == "TARGET_ERROR"
    assert error.retryable
