"""The API: checks the request, asks the scraper, and builds the JSON response.

Start it from the project root with:  python -m uvicorn app.main:app
On Windows, don't add --reload: uvicorn then uses an event loop that can't start Playwright's browser.
"""
import time
import uuid
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, field_validator

from app.chatgpt.scraper import ChatGPTScraper
from app.errors import ApiError
from app.gemini.scraper import GeminiScraper
from app.retry import run_with_retries


@asynccontextmanager
async def lifespan(app):
    # Code before "yield" runs when the service starts, code after it when the service stops.
    # Maps each source to its scraper. A new site would be one more entry here.
    app.state.scrapers = {"gemini": GeminiScraper(), "chatgpt": ChatGPTScraper()}
    for scraper in app.state.scrapers.values():
        await scraper.start()
    yield
    for scraper in app.state.scrapers.values():
        await scraper.stop()


app = FastAPI(title="LLM Web Scraping API", lifespan=lifespan)


class QueryRequest(BaseModel):
    source: Literal["chatgpt", "gemini"]
    prompt: str

    @field_validator("prompt")
    @classmethod
    def prompt_must_have_text(cls, prompt):
        if not prompt.strip():
            raise ValueError("prompt must not be empty")
        return prompt


@app.post("/v1/queries")
async def create_query(query: QueryRequest):
    started = time.monotonic()

    scraper = app.state.scrapers[query.source]
    answer = await run_with_retries(scraper.ask, query.prompt)

    return {
        "results": [
            {
                "source": query.source,
                # ** copies the scraper's fields (response_text and links) into content.
                "content": {"prompt": query.prompt, **answer},
                "status_code": 200,
            }
        ],
        "meta": {
            "request_id": new_request_id(),
            "duration_ms": round((time.monotonic() - started) * 1000),
        },
    }


def new_request_id():
    return str(uuid.uuid4())


def error_response(error):
    """Every error leaves the API in this one format."""
    return JSONResponse(
        status_code=error.http_status,
        content={
            "error": {"code": error.code, "message": error.message, "retryable": error.retryable},
            "meta": {"request_id": new_request_id()},
        },
    )


# FastAPI calls the matching function below when a request ends with that type of exception.

@app.exception_handler(ApiError)
async def handle_api_error(request, error):
    return error_response(error)


@app.exception_handler(RequestValidationError)
async def handle_invalid_request(request, error):
    # Replaces FastAPI's default 422 response. We report the first problem, e.g. "body.prompt: Field required".
    problem = error.errors()[0]
    field = ".".join(str(part) for part in problem["loc"])
    return error_response(ApiError("INVALID_REQUEST", f"{field}: {problem['msg']}"))


@app.exception_handler(Exception)
async def handle_unexpected_error(request, error):
    # A bug we did not foresee. uvicorn logs the details; the client gets no internals.
    return error_response(ApiError("INTERNAL_ERROR", "An unexpected error occurred."))
