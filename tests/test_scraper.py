"""Block and error detection tests: the real scraper code reads a fake response from Gemini."""
import asyncio
from types import SimpleNamespace

import pytest
from playwright.async_api import Error as PlaywrightError

from app.errors import ApiError
from app.gemini import scraper
from app.gemini.scraper import explain_playwright_error, get_answer

GEMINI = "https://gemini.google.com/app"


class FakePage:
    """Stands in for a Playwright page. It has only the parts that block detection uses."""

    def __init__(self, status, url, text):
        self.status = status
        self.url = url
        self.text = text

    async def goto(self, url, **options):
        return self  # the scraper only reads .status from the response

    def locator(self, selector):
        return self

    async def inner_text(self):
        return self.text


class FakeContext:
    def __init__(self, page):
        self.page = page

    async def new_page(self):
        return self.page


@pytest.mark.parametrize("status, url, text, expected_code", [
    (403, GEMINI, "", "TARGET_BLOCKED"),
    (429, GEMINI, "", "TARGET_RATE_LIMITED"),
    (503, GEMINI, "", "TARGET_ERROR"),
    # Google's block page can use status 429, but it is a block and not a rate limit.
    (429, "https://www.google.com/sorry/index", "", "TARGET_BLOCKED"),
    # A challenge page can even arrive with status 200.
    (200, GEMINI, "Our systems have detected unusual traffic", "TARGET_BLOCKED"),
    (200, GEMINI, "Please verify you are human", "TARGET_BLOCKED"),
])
def test_block_is_recognised(status, url, text, expected_code):
    context = FakeContext(FakePage(status, url, text))

    # get_answer is async, so asyncio.run is needed to call it from a normal test.
    with pytest.raises(ApiError) as caught:
        asyncio.run(get_answer(context, "Hi"))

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

    async def fake_detect_page(page):
        return BadAnswerPage()

    monkeypatch.setattr(scraper, "detect_page", fake_detect_page)

    with pytest.raises(ApiError) as caught:
        asyncio.run(get_answer(FakeContext(FakePage(200, GEMINI, "")), "Hi"))

    assert caught.value.code == "TARGET_ERROR"


def test_refused_chat_request_is_the_reported_cause(monkeypatch):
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
        context.report_response(SimpleNamespace(url=f"https://{scraper.CHAT_HOST}/v1/chat", status=429))
        raise ApiError("TARGET_TIMEOUT", "no answer")

    monkeypatch.setattr(scraper, "get_answer", fake_get_answer)
    gemini = scraper.GeminiScraper()
    gemini.browser = FakeSession()

    with pytest.raises(ApiError) as caught:
        asyncio.run(gemini.ask("Hi"))

    assert caught.value.code == "TARGET_RATE_LIMITED"  # the real cause, not TARGET_TIMEOUT


@pytest.mark.parametrize("name", ["ERR_CONNECTION_RESET", "ERR_CONNECTION_TIMED_OUT", "ERR_NETWORK_CHANGED"])
def test_connection_failure_can_be_retried(name):
    error = explain_playwright_error(PlaywrightError(f"Page.goto: net::{name} at {GEMINI}"))

    assert error.code == "TARGET_ERROR"
    assert error.retryable
