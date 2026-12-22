"""Asks the target with a limited number of attempts, growing waits and one hard time limit."""
import asyncio
import logging

from app.errors import ApiError

MAX_ATTEMPTS = 3
FIRST_WAIT_SECONDS = 1.0     # doubles after every failed attempt: 1 s, then 2 s
TOTAL_TIMEOUT_SECONDS = 90.0  # covers all attempts and waits together
MAX_RUNNING_ATTEMPTS = 3      # for the whole service, not per request

# Like a lock with 3 places: the fourth attempt waits here until a place is free.
free_places = asyncio.Semaphore(MAX_RUNNING_ATTEMPTS)

logger = logging.getLogger(__name__)


async def run_with_retries(ask, prompt):
    """Call ask(prompt) until it succeeds, or raise the ApiError that stopped us."""
    try:
        # asyncio.timeout cancels whatever is running inside it when the time is up.
        async with asyncio.timeout(TOTAL_TIMEOUT_SECONDS):
            for attempt in range(1, MAX_ATTEMPTS + 1):
                try:
                    async with free_places:
                        return await ask(prompt)
                except ApiError as error:
                    logger.warning("Attempt %d failed: %s (%s)", attempt, error.code, error.message)
                    # Give up if trying again can't help, or if this was the last attempt.
                    if not error.retryable or attempt == MAX_ATTEMPTS:
                        raise
                    await asyncio.sleep(FIRST_WAIT_SECONDS * 2 ** (attempt - 1))
    except TimeoutError:
        raise ApiError("TARGET_TIMEOUT", f"No answer within {TOTAL_TIMEOUT_SECONDS:.0f} seconds.")
