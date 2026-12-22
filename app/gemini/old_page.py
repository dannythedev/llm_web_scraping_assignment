"""The older Gemini design, whose prompt box is a Quill editor."""
import asyncio

from app.gemini.base_page import BaseGeminiPage

CHECK_EVERY_SECONDS = 0.25
QUIET_SECONDS = 2.0


class OldGeminiPage(BaseGeminiPage):
    PROMPT_BOX = "rich-textarea .ql-editor"
    ANSWER = "message-content"
    STOP_BUTTON = 'button[aria-label="Stop response"]'

    async def wait_until_finished(self):
        """Finished means: the Stop button is gone and the text has not changed for 2 s."""
        # The Stop button is only there while Gemini is working.
        await self.page.locator(self.STOP_BUTTON).wait_for(state="hidden", timeout=0)

        # Extra safety, in case the button disappears before the last words arrive.
        last_text = ""
        quiet_for = 0.0
        while quiet_for < QUIET_SECONDS:
            await asyncio.sleep(CHECK_EVERY_SECONDS)
            text = await self.answer.inner_text()
            if text == last_text:
                quiet_for += CHECK_EVERY_SECONDS
            else:
                last_text = text
                quiet_for = 0.0  # the text changed, so start counting again
