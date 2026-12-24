"""What is different about Gemini. The work itself is in base_scraper.py."""
from app.base_scraper import BaseScraper
from app.gemini.new_page import NewGeminiPage
from app.gemini.old_page import OldGeminiPage


class GeminiScraper(BaseScraper):
    URL = "https://gemini.google.com/app"
    # The path of the chat requests differs between sessions, so we only give the host.
    CHAT_URLS = ("https://geminiweb-pa.clients6.google.com/",)
    # Gemini serves one of two designs.
    PAGES = (NewGeminiPage, OldGeminiPage)
    # Gemini shows its own failures as if they were normal answers. Add other wordings here if we meet them.
    ERROR_ANSWERS = ("I seem to be encountering an error. Can I try something else for you?",)
