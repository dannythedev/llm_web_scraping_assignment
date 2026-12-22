"""The newer Gemini design, whose prompt box is a Lexical editor."""
from app.gemini.base_page import BaseGeminiPage


class NewGeminiPage(BaseGeminiPage):
    PROMPT_BOX = '[data-test-id="prompt-input"]'
    # The response section also holds the copy and menu buttons.
    # The inner data-inline-copy-host element holds only the answer text.
    ANSWER = '[data-test-id="model-response"] [data-inline-copy-host] [data-inline-copy-host]'
    FINISHED = '[data-test-id="model-response"][data-turn-status="settled"]'
    # Buttons on code blocks (their icon names count as text), and the block with follow-up suggestions.
    NOT_ANSWER = "button, [data-hide-from-message-actions]"

    async def wait_until_finished(self):
        """data-turn-status is "streaming" while Gemini writes and "settled" when it is done."""
        await self.page.locator(self.FINISHED).first.wait_for(timeout=0)
