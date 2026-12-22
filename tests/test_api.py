"""API tests with a fake scraper: no browser and no network.

Run from the project root with:  python -m pytest
"""
import asyncio

import pytest
from fastapi.testclient import TestClient

from app import retry
from app.errors import ApiError
from app.main import app


# What a scraper returns for one answered question.
ANSWER = {"response_text": "Paris.", "links": [{"title": "Paris", "url": "https://example.com/paris"}]}


class FakeScraper:
    """Stands in for GeminiScraper. Each call to ask() uses the next outcome from the list."""

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = 0

    async def ask(self, prompt):
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    # Remove the wait between attempts so the tests are fast.
    monkeypatch.setattr(retry, "FIRST_WAIT_SECONDS", 0)


def send_query(scraper, body):
    app.state.scrapers = {"gemini": scraper}
    # Without a "with" block, TestClient skips the startup code, so no real browser is opened.
    return TestClient(app).post("/v1/queries", json=body)


def test_success_returns_the_answer_and_its_links():
    response = send_query(FakeScraper([ANSWER]), {"source": "gemini", "prompt": "Capital of France?"})

    assert response.status_code == 200
    result = response.json()["results"][0]
    assert result["source"] == "gemini"
    assert result["content"] == {
        "prompt": "Capital of France?",
        "response_text": "Paris.",
        "links": [{"title": "Paris", "url": "https://example.com/paris"}],
    }


def test_source_chooses_the_scraper():
    gemini, chatgpt = FakeScraper([]), FakeScraper([ANSWER])
    app.state.scrapers = {"gemini": gemini, "chatgpt": chatgpt}
    response = TestClient(app).post("/v1/queries", json={"source": "chatgpt", "prompt": "Hi"})

    assert response.json()["results"][0]["source"] == "chatgpt"
    assert (gemini.calls, chatgpt.calls) == (0, 1)


@pytest.mark.parametrize("body", [
    {"source": "gemini", "prompt": "   "},   # empty prompt
    {"source": "gemini"},                    # missing prompt
    {"source": "unknown", "prompt": "Hi"},   # unknown source
])
def test_bad_request_is_rejected_without_calling_the_target(body):
    scraper = FakeScraper([])
    response = send_query(scraper, body)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_REQUEST"
    assert scraper.calls == 0


def test_blocked_target_is_reported_after_the_last_attempt():
    scraper = FakeScraper([ApiError("TARGET_BLOCKED", "blocked")] * 3)
    response = send_query(scraper, {"source": "gemini", "prompt": "Hi"})

    assert response.status_code == 502
    assert response.json()["error"] == {"code": "TARGET_BLOCKED", "message": "blocked", "retryable": True}
    assert scraper.calls == 3


def test_temporary_error_is_retried_until_it_succeeds():
    scraper = FakeScraper([ApiError("TARGET_RATE_LIMITED", "slow down"), ANSWER])
    response = send_query(scraper, {"source": "gemini", "prompt": "Hi"})

    assert response.status_code == 200
    assert scraper.calls == 2


def test_wait_grows_after_each_failed_attempt(monkeypatch):
    waits = []

    async def fake_sleep(seconds):
        waits.append(seconds)  # write the wait down instead of really waiting

    monkeypatch.setattr(retry, "FIRST_WAIT_SECONDS", 1.0)  # undo the 0 set by no_waiting
    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    scraper = FakeScraper([ApiError("TARGET_BLOCKED", "blocked")] * 3)

    with pytest.raises(ApiError):
        asyncio.run(retry.run_with_retries(scraper.ask, "Hi"))

    assert waits == [1.0, 2.0]


def test_permanent_error_is_not_retried():
    scraper = FakeScraper([ApiError("TARGET_CHANGED", "unknown design")])
    response = send_query(scraper, {"source": "gemini", "prompt": "Hi"})

    assert response.json()["error"]["code"] == "TARGET_CHANGED"
    assert scraper.calls == 1


def test_ten_calls_never_run_more_than_three_at_once():
    running = 0
    most_running = 0

    async def fake_ask(prompt):
        nonlocal running, most_running
        running += 1
        most_running = max(most_running, running)
        await asyncio.sleep(0.01)  # stay busy for a moment, so the calls overlap
        running -= 1
        return "Paris."

    async def send_ten_calls():
        return await asyncio.gather(*[retry.run_with_retries(fake_ask, "Hi") for _ in range(10)])

    answers = asyncio.run(send_ten_calls())

    assert answers == ["Paris."] * 10  # the calls that had to wait were answered too
    assert most_running == 3


def test_slow_target_returns_a_timeout(monkeypatch):
    class SlowScraper:
        async def ask(self, prompt):
            await asyncio.sleep(5)

    monkeypatch.setattr(retry, "TOTAL_TIMEOUT_SECONDS", 0.05)
    response = send_query(SlowScraper(), {"source": "gemini", "prompt": "Hi"})

    assert response.status_code == 504
    assert response.json()["error"]["code"] == "TARGET_TIMEOUT"
