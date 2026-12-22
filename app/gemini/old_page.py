"""The older Gemini design, whose prompt box is a Quill editor."""
import asyncio

from app.gemini.base_page import BaseGeminiPage

QUIET_SECONDS = 2.0


class OldGeminiPage(BaseGeminiPage):
    PROMPT_BOX = "rich-textarea .ql-editor"
    ANSWER = "message-content"
    # Source labels such as "Python.org", and the block with follow-up suggestions.
    NOT_ANSWER = "sources-carousel-inline, [hide-from-message-actions]"
    STOP_BUTTON = 'button[aria-label="Stop response"]'

    async def wait_until_finished(self):
        """Finished means: the Stop button is gone and the text has not changed for 2 s."""
        # The Stop button is only there while Gemini is working.
        await self.page.locator(self.STOP_BUTTON).wait_for(state="hidden", timeout=0)

        # Extra safety, in case the button disappears before the last words arrive:
        # read the text, wait 2 s and read it again, until both readings are the same.
        previous_text = None
        text = await self.answer.inner_text()
        while text != previous_text:
            previous_text = text
            await asyncio.sleep(QUIET_SECONDS)
            text = await self.answer.inner_text()
