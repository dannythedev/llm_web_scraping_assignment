"""Block and error detection tests: the real scraper code reads a fake response from Gemini."""
import asyncio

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


def test_empty_answer_is_an_error(monkeypatch):
    class EmptyAnswerPage:
        async def send_prompt(self, prompt):
            pass

        async def wait_for_answer(self):
            return ""

    async def fake_detect_page(page):
        return EmptyAnswerPage()

    monkeypatch.setattr(scraper, "detect_page", fake_detect_page)

    with pytest.raises(ApiError) as caught:
        asyncio.run(get_answer(FakeContext(FakePage(200, GEMINI, "")), "Hi"))

    assert caught.value.code == "TARGET_ERROR"


@pytest.mark.parametrize("name", ["ERR_CONNECTION_RESET", "ERR_CONNECTION_TIMED_OUT", "ERR_NETWORK_CHANGED"])
def test_connection_failure_can_be_retried(name):
    error = explain_playwright_error(PlaywrightError(f"Page.goto: net::{name} at {GEMINI}"))

    assert error.code == "TARGET_ERROR"
    assert error.retryable
