"""The signed-out ChatGPT page."""
from playwright.async_api import expect

from app.base_page import SEND_TIMEOUT_MS, BasePage


class ChatGPTPage(BasePage):
    PROMPT_BOX = 'textarea[name="prompt"]'
    ANSWER = '[data-message-role="assistant"] [data-assistant-markdown-root]'
    NOT_ANSWER = "button"
    FINISHED = '[data-message-role="assistant"][data-message-complete]'

    async def wait_until_box_is_empty(self):
        # This box is a normal text field, so it holds a value. Gemini's editors hold text.
        await expect(self.prompt_box).to_have_value("", timeout=SEND_TIMEOUT_MS)

    async def wait_until_finished(self):
        """ChatGPT adds data-message-complete to the answer when it is done."""
        await self.page.locator(self.FINISHED).first.wait_for(timeout=0)
