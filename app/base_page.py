"""The steps that are the same on every page: send the prompt, wait, and read the answer."""
from playwright.async_api import TimeoutError as PlaywrightTimeout
from playwright.async_api import expect

from app.errors import ApiError

# Playwright counts time in milliseconds.
SEND_TIMEOUT_MS = 5_000
ANSWER_START_TIMEOUT_MS = 25_000


class BasePage:
    # Each page class fills in its own selectors.
    PROMPT_BOX = None
    ANSWER = None
    NOT_ANSWER = None  # buttons and labels that the site places inside the answer
    # Gemini and ChatGPT give the send button the same label.
    SEND_BUTTON = 'button[aria-label="Send message"]'

    def __init__(self, page):
        self.page = page  # the Playwright page (browser tab)
        self.prompt_box = page.locator(self.PROMPT_BOX).first
        # Every request uses a fresh session with one question, so there is only one answer to read.
        self.answer = page.locator(self.ANSWER).first

    async def send_prompt(self, prompt):
        """Type the prompt, click send, and make sure the site really accepted it."""
        await self.prompt_box.fill(prompt)

        # The site empties the box when it accepts a prompt, so an empty box proves it was sent.
        # The first click is sometimes ignored while the page is still loading, so we try twice.
        for _ in range(2):
            try:
                await self.page.locator(self.SEND_BUTTON).click(timeout=SEND_TIMEOUT_MS)
                await self.wait_until_box_is_empty()
                return
            except (PlaywrightTimeout, AssertionError):  # expect() raises AssertionError when it fails
                continue
        raise ApiError("TARGET_ERROR", "The site did not accept the prompt.")

    async def wait_until_box_is_empty(self):
        await expect(self.prompt_box).to_have_text("", timeout=SEND_TIMEOUT_MS)

    async def wait_for_answer(self):
        """Return the finished answer text."""
        await self.wait_for_answer_to_start()
        await self.wait_until_finished()
        # Remove the buttons and labels from our copy of the page, so their words don't end up in the answer.
        await self.answer.locator(self.NOT_ANSWER).evaluate_all(
            "elements => elements.forEach(element => element.remove())"
        )
        return (await self.answer.inner_text()).strip()

    async def read_links(self):
        """Return the title and address of every link in the finished answer."""
        return await self.answer.locator("a[href]").evaluate_all(
            "links => links.map(link => ({title: link.innerText.trim(), url: link.href}))"
        )

    async def wait_for_answer_to_start(self):
        """Wait for the first words. A site sometimes accepts a prompt and then never answers."""
        try:
            await self.answer.wait_for(state="visible", timeout=ANSWER_START_TIMEOUT_MS)
        except PlaywrightTimeout:
            raise ApiError("TARGET_TIMEOUT", "The site accepted the prompt but did not start answering.")

    async def wait_until_finished(self):
        """Each page signals "finished" in its own way, so each page class writes its own version.
        They wait with timeout=0 (no limit), because the 90 s limit in retry.py stops them if needed."""
        raise NotImplementedError
